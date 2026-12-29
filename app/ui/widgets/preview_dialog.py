"""Quick Preview Modal for queued files with lazy heavy-library imports."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QStackedWidget,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from app.core.matrix import AUDIO_FORMATS, RASTER_IMAGE_FORMATS, VIDEO_FORMATS
from app.core.models import FileFormat
from app.core.text_fidelity import read_text_lossless

MAX_PREVIEW_CHARS = 180_000


class QuickPreviewDialog(QDialog):
    """Lightweight non-destructive preview modal for any queued file."""

    def __init__(self, file_path: Path, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._file_path = file_path
        self._fmt = FileFormat.from_path(file_path)
        self.setWindowTitle(f"Preview — {file_path.name}")
        self.resize(740, 540)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 16)
        layout.setSpacing(12)

        hdr = QHBoxLayout()
        title = QLabel(file_path.name)
        title.setObjectName("sectionHeader")
        hdr.addWidget(title)
        hdr.addStretch(1)

        size_kb = file_path.stat().st_size / 1024 if file_path.exists() else 0.0
        meta = QLabel(f"{self._fmt.label if self._fmt else 'FILE'}  |  {size_kb:,.1f} KB")
        meta.setObjectName("mutedLabel")
        hdr.addWidget(meta)

        self._toggle_btn = QPushButton("Rendered View")
        self._toggle_btn.setCheckable(True)
        self._toggle_btn.setVisible(False)
        hdr.addWidget(self._toggle_btn)
        layout.addLayout(hdr)

        self._stack = QStackedWidget()
        layout.addWidget(self._stack, stretch=1)

        self._load_content()

        footer = QHBoxLayout()
        path_lbl = QLabel(str(file_path))
        path_lbl.setObjectName("mutedLabel")
        footer.addWidget(path_lbl, stretch=1)

        close_btn = QPushButton("Close")
        close_btn.clicked.connect(self.accept)
        footer.addWidget(close_btn)
        layout.addLayout(footer)

    def _load_content(self) -> None:
        if not self._file_path.exists():
            self._add_text_view("File not found on disk.")
            return

        fmt = self._fmt
        if fmt in set(RASTER_IMAGE_FORMATS) | {FileFormat.GIF}:
            self._load_image_view()
            return

        if fmt in (FileFormat.MD, FileFormat.HTML):
            try:
                raw = read_text_lossless(self._file_path)
            except (PermissionError, OSError) as exc:
                self._add_text_view(f"Unable to read file (it may be locked): {exc}")
                return
            truncated = len(raw) > MAX_PREVIEW_CHARS
            snippet = raw[:MAX_PREVIEW_CHARS] + ("\n\n[... preview truncated ...]" if truncated else "")

            raw_view = QPlainTextEdit()
            raw_view.setReadOnly(True)
            raw_view.setPlainText(snippet)

            rendered_view = QTextBrowser()
            rendered_view.setOpenExternalLinks(False)
            if fmt == FileFormat.MD:
                import markdown

                html = markdown.markdown(snippet, extensions=["tables", "fenced_code", "sane_lists"])
                rendered_view.setHtml(html)
            else:
                rendered_view.setHtml(snippet)

            self._stack.addWidget(raw_view)
            self._stack.addWidget(rendered_view)
            self._toggle_btn.setVisible(True)
            self._toggle_btn.toggled.connect(lambda checked: self._stack.setCurrentIndex(1 if checked else 0))
            return

        if fmt in (FileFormat.TXT, FileFormat.CSV, FileFormat.JSON, FileFormat.XML, FileFormat.RTF):
            try:
                raw = read_text_lossless(self._file_path)
            except (PermissionError, OSError) as exc:
                self._add_text_view(f"Unable to read file (it may be locked): {exc}")
                return
            snippet = raw[:MAX_PREVIEW_CHARS] + ("\n\n[... preview truncated ...]" if len(raw) > MAX_PREVIEW_CHARS else "")
            self._add_text_view(snippet)
            return

        if fmt == FileFormat.PDF:
            try:
                import pymupdf

                with pymupdf.open(self._file_path) as doc:
                    if doc.needs_pass:
                        self._add_text_view("This PDF is password-protected and cannot be previewed.")
                        return
                    page_count = len(doc)
                    pages_text = []
                    for i in range(min(page_count, 5)):
                        pages_text.append(doc[i].get_text("text").strip())
                    joined = "\n\n---\n\n".join(t for t in pages_text if t) or "[No embedded text found on first pages]"
                    header = f"PDF Pages: {page_count}\n\n"
                    self._add_text_view((header + joined)[:MAX_PREVIEW_CHARS])
            except Exception as exc:
                self._add_text_view(f"Unable to preview PDF: {exc}")
            return

        if fmt == FileFormat.DOCX:
            try:
                from app.core.converters.document import blocks_to_text, extract_document_blocks

                blocks = extract_document_blocks(self._file_path, FileFormat.DOCX)
                self._add_text_view(blocks_to_text(blocks)[:MAX_PREVIEW_CHARS])
            except Exception as exc:
                self._add_text_view(f"Unable to preview DOCX: {exc}")
            return

        if fmt == FileFormat.XLSX:
            try:
                from app.core.converters.data import load_datasets

                sheets = load_datasets(self._file_path, FileFormat.XLSX)
                parts = []
                for name, df in sheets.items():
                    parts.append(f"=== Sheet: {name} ({len(df)} rows x {len(df.columns)} cols) ===")
                    parts.append(df.head(50).to_string(index=False))
                self._add_text_view("\n\n".join(parts)[:MAX_PREVIEW_CHARS])
            except Exception as exc:
                self._add_text_view(f"Unable to preview XLSX: {exc}")
            return

        if fmt in set(VIDEO_FORMATS) | set(AUDIO_FORMATS):
            self._add_text_view(
                f"Media File: {self._file_path.name}\n"
                f"Format: {fmt.label}\n"
                f"Size: {self._file_path.stat().st_size:,} bytes\n\n"
                "Ready for offline FFmpeg conversion or concatenation."
            )
            return

        self._add_text_view("Preview is not available for this file format.")

    def _add_text_view(self, text: str) -> None:
        edit = QPlainTextEdit()
        edit.setReadOnly(True)
        edit.setPlainText(text)
        self._stack.addWidget(edit)

    def _load_image_view(self) -> None:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        container = QWidget()
        v = QVBoxLayout(container)
        v.setAlignment(Qt.AlignmentFlag.AlignCenter)

        pixmap = QPixmap(str(self._file_path))
        if not pixmap.isNull():
            scaled = pixmap.scaled(
                640, 400, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation
            )
            img_lbl = QLabel()
            img_lbl.setPixmap(scaled)
            img_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            v.addWidget(img_lbl)

            try:
                from PIL import Image

                with Image.open(self._file_path) as im:
                    info = QLabel(f"Dimensions: {im.width} x {im.height} px  |  Mode: {im.mode}")
                    info.setObjectName("mutedLabel")
                    info.setAlignment(Qt.AlignmentFlag.AlignCenter)
                    v.addWidget(info)
            except Exception:
                pass
        else:
            err = QLabel("Unable to decode image preview.")
            err.setObjectName("mutedLabel")
            v.addWidget(err)

        scroll.setWidget(container)
        self._stack.addWidget(scroll)
