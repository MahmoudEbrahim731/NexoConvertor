"""Quick Preview Modal for queued files with lazy heavy-library imports."""

from __future__ import annotations

from pathlib import Path
import threading

from PySide6.QtCore import QObject, QRunnable, Qt, QThreadPool, Signal
from PySide6.QtGui import QCloseEvent, QImage, QPixmap, QTransform
from PySide6.QtWidgets import (
    QDialog,
    QFrame,
    QGridLayout,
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
import shiboken6

from app.core.converters.base import ConversionError
from app.core.matrix import AUDIO_FORMATS, RASTER_IMAGE_FORMATS, VIDEO_FORMATS
from app.core.models import FileFormat
from app.core.page_range import parse_page_range
from app.core.text_fidelity import read_text_lossless

MAX_PREVIEW_CHARS = 180_000
MAX_PDF_THUMBNAILS = 48


class _PdfThumbBridge(QObject):
    """Delivers asynchronously rendered PDF QImage thumbnails & text preview to GUI thread."""

    thumb_ready = Signal(int, object)
    text_ready = Signal(str)


class _PdfThumbnailRunnable(QRunnable):
    """Renders low-DPI PDF thumbnails lazily off the GUI thread with instant abort & handle cleanup."""

    def __init__(
        self,
        pdf_path: Path,
        render_count: int,
        abort_event: threading.Event,
        done_event: threading.Event,
        bridge: _PdfThumbBridge,
    ) -> None:
        super().__init__()
        self._pdf_path = pdf_path
        self._render_count = render_count
        self._abort_event = abort_event
        self._done_event = done_event
        self._bridge = bridge

    def run(self) -> None:
        try:
            if self._abort_event.is_set():
                return
            import pymupdf

            with pymupdf.open(self._pdf_path) as doc:
                page_count = len(doc)
                if not self._abort_event.is_set():
                    pages_text = [doc[i].get_text("text").strip() for i in range(min(page_count, 5))]
                    joined = "\n\n---\n\n".join(t for t in pages_text if t) or "[No embedded text found on first pages]"
                    if shiboken6.isValid(self._bridge):
                        try:
                            self._bridge.text_ready.emit((f"PDF Pages: {page_count}\n\n" + joined)[:MAX_PREVIEW_CHARS])
                        except RuntimeError:
                            return

                limit = min(page_count, self._render_count)
                for i in range(limit):
                    if self._abort_event.is_set():
                        return
                    page = doc[i]
                    scale = min(140.0 / max(1.0, float(page.rect.width)), 175.0 / max(1.0, float(page.rect.height)))
                    pix = page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), alpha=False)
                    qimg = QImage(pix.samples, pix.width, pix.height, pix.stride, QImage.Format.Format_RGB888).copy()
                    del pix
                    if self._abort_event.is_set() or not shiboken6.isValid(self._bridge):
                        return
                    try:
                        self._bridge.thumb_ready.emit(i + 1, qimg)
                    except RuntimeError:
                        return
        except Exception:
            pass
        finally:
            self._done_event.set()


def _indices_to_range_spec(one_based_pages: list[int], total_pages: int) -> str:
    """Compress sorted 1-based page numbers into a compact range spec (e.g. '1-3, 5')."""
    unique = sorted(set(p for p in one_based_pages if 1 <= p <= total_pages))
    if not unique or len(unique) == total_pages:
        return ""
    ranges: list[str] = []
    start = prev = unique[0]
    for p in unique[1:]:
        if p == prev + 1:
            prev = p
        else:
            ranges.append(f"{start}-{prev}" if start != prev else str(start))
            start = prev = p
    ranges.append(f"{start}-{prev}" if start != prev else str(start))
    return ", ".join(ranges)


class QuickPreviewDialog(QDialog):
    """Lightweight non-destructive preview modal with interactive PDF thumbnail grid (UX-02)."""

    def __init__(
        self,
        file_path: Path,
        parent: QWidget | None = None,
        initial_page_range: str = "",
        initial_rotations: dict[int, int] | None = None,
    ) -> None:
        super().__init__(parent)
        self._file_path = file_path
        self._fmt = FileFormat.from_path(file_path)
        self._pdf_total_pages: int = 0
        self._pdf_included: set[int] = set()
        self._pdf_rotations: dict[int, int] = dict(initial_rotations or {})
        self._pdf_initial_range = initial_page_range.strip()
        self._pdf_edited = False
        self._thumb_cards: dict[int, tuple[QFrame, QLabel, QPixmap, QPushButton]] = {}
        self._abort_event = threading.Event()
        self._thumb_done_event = threading.Event()
        self._thumb_done_event.set()
        self._thumb_bridge = _PdfThumbBridge(self)
        self._thumb_bridge.thumb_ready.connect(self._on_thumbnail_ready)
        self._thumb_bridge.text_ready.connect(self._on_pdf_text_ready)
        self._pdf_text_view: QPlainTextEdit | None = None
        self.setWindowTitle(f"Preview — {file_path.name}")
        self.resize(760, 560)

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
            self._load_pdf_view()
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

    def pdf_was_edited(self) -> bool:
        return self._pdf_edited

    def selected_page_range(self) -> str:
        """Return compact 1-based page range spec for included PDF pages (empty = All)."""
        if self._pdf_total_pages <= 0:
            return self._pdf_initial_range
        return _indices_to_range_spec(sorted(self._pdf_included), self._pdf_total_pages)

    def page_rotations(self) -> dict[int, int]:
        """Return {1-based page: non-zero degrees} map."""
        return {p: deg % 360 for p, deg in self._pdf_rotations.items() if deg % 360 != 0}

    def _toggle_pdf_page(self, page_num: int) -> None:
        if page_num in self._pdf_included:
            if len(self._pdf_included) <= 1:
                return  # Always keep at least 1 page selected
            self._pdf_included.remove(page_num)
        else:
            self._pdf_included.add(page_num)
        self._pdf_edited = True
        self._refresh_thumb_card(page_num)

    def _rotate_pdf_page(self, page_num: int) -> None:
        self._pdf_rotations[page_num] = (self._pdf_rotations.get(page_num, 0) + 90) % 360
        self._pdf_edited = True
        self._refresh_thumb_card(page_num)

    def _cleanup_async(self) -> None:
        """Cancel any active thumbnail worker immediately and release pixmap/file resources."""
        self._abort_event.set()
        self._thumb_done_event.wait(timeout=1.5)
        self._thumb_cards.clear()

    def closeEvent(self, event: QCloseEvent) -> None:
        self._cleanup_async()
        super().closeEvent(event)

    def accept(self) -> None:
        self._cleanup_async()
        super().accept()

    def reject(self) -> None:
        self._cleanup_async()
        super().reject()

    def _on_thumbnail_ready(self, page_num: int, qimg: QImage) -> None:
        if self._abort_event.is_set() or not shiboken6.isValid(self):
            return
        entry = self._thumb_cards.get(page_num)
        if entry is None:
            return
        card, img_lbl, _old_pix, toggle_btn = entry
        if not shiboken6.isValid(img_lbl):
            return
        base_pix = QPixmap.fromImage(qimg)
        self._thumb_cards[page_num] = (card, img_lbl, base_pix, toggle_btn)
        self._refresh_thumb_card(page_num)

    def _on_pdf_text_ready(self, text: str) -> None:
        if self._abort_event.is_set() or not shiboken6.isValid(self):
            return
        if self._pdf_text_view is not None and shiboken6.isValid(self._pdf_text_view):
            self._pdf_text_view.setPlainText(text)

    def _refresh_thumb_card(self, page_num: int) -> None:
        entry = self._thumb_cards.get(page_num)
        if entry is None:
            return
        card, img_lbl, base_pix, toggle_btn = entry
        included = page_num in self._pdf_included
        rot = self._pdf_rotations.get(page_num, 0) % 360
        card.setProperty("selected", included)
        card.setProperty("excluded", not included)
        card.style().unpolish(card)
        card.style().polish(card)
        toggle_btn.setText(f"Page {page_num}" if included else f"Page {page_num} (Skip)")
        if not base_pix.isNull():
            pix = base_pix.transformed(QTransform().rotate(rot), Qt.TransformationMode.SmoothTransformation) if rot else base_pix
            img_lbl.setPixmap(
                pix.scaled(140, 175, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
            )
            img_lbl.setText("")

    def _load_pdf_view(self) -> None:
        """Build interactive async low-DPI PDF thumbnail grid + Text View toggle (UX-02)."""
        try:
            import pymupdf

            with pymupdf.open(self._file_path) as doc:
                if doc.needs_pass:
                    self._add_text_view("This PDF is password-protected and cannot be previewed.")
                    return
                page_count = len(doc)

            self._pdf_total_pages = page_count
            try:
                if self._pdf_initial_range:
                    idxs = parse_page_range(self._pdf_initial_range, page_count)
                    self._pdf_included = {i + 1 for i in idxs}
                else:
                    self._pdf_included = set(range(1, page_count + 1))
            except (ValueError, ConversionError):
                self._pdf_included = set(range(1, page_count + 1))

            # Page 0 of stack: Visual Thumbnail Grid (instant placeholders, async low-DPI render)
            scroll = QScrollArea()
            scroll.setWidgetResizable(True)
            scroll.setFrameShape(QFrame.Shape.NoFrame)
            grid_host = QWidget()
            grid_outer = QVBoxLayout(grid_host)
            grid_outer.setContentsMargins(4, 4, 4, 4)
            grid_outer.setSpacing(10)

            hint = QLabel("Click a page button to include/exclude it, or click ↻ to rotate +90°.")
            hint.setObjectName("mutedLabel")
            grid_outer.addWidget(hint)

            grid = QGridLayout()
            grid.setSpacing(10)
            render_count = min(page_count, MAX_PDF_THUMBNAILS)
            empty_pix = QPixmap()
            for i in range(render_count):
                page_num = i + 1
                card = QFrame()
                card.setObjectName("pdfThumbCard")
                card_l = QVBoxLayout(card)
                card_l.setContentsMargins(8, 8, 8, 8)
                card_l.setSpacing(6)

                img_lbl = QLabel(f"Page {page_num}...")
                img_lbl.setObjectName("mutedLabel")
                img_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
                img_lbl.setFixedSize(148, 180)
                card_l.addWidget(img_lbl, alignment=Qt.AlignmentFlag.AlignCenter)

                ctrl_row = QHBoxLayout()
                ctrl_row.setSpacing(4)
                toggle_btn = QPushButton(f"Page {page_num}")
                toggle_btn.setObjectName("rowIconButton")
                toggle_btn.setFixedHeight(26)
                toggle_btn.clicked.connect(lambda _c=False, pn=page_num: self._toggle_pdf_page(pn))
                ctrl_row.addWidget(toggle_btn, stretch=1)

                rot_btn = QPushButton("↻")
                rot_btn.setObjectName("rowIconButton")
                rot_btn.setToolTip("Rotate page +90°")
                rot_btn.setFixedSize(26, 26)
                rot_btn.clicked.connect(lambda _c=False, pn=page_num: self._rotate_pdf_page(pn))
                ctrl_row.addWidget(rot_btn)
                card_l.addLayout(ctrl_row)

                self._thumb_cards[page_num] = (card, img_lbl, empty_pix, toggle_btn)
                self._refresh_thumb_card(page_num)
                grid.addWidget(card, i // 3, i % 3)

            grid_outer.addLayout(grid)
            if page_count > render_count:
                more_lbl = QLabel(f"Showing first {render_count} of {page_count} pages.")
                more_lbl.setObjectName("mutedLabel")
                grid_outer.addWidget(more_lbl)
            grid_outer.addStretch(1)
            scroll.setWidget(grid_host)
            self._stack.addWidget(scroll)

            # Page 1 of stack: Extracted Text View (populated asynchronously)
            text_edit = QPlainTextEdit()
            text_edit.setReadOnly(True)
            text_edit.setPlainText(f"PDF Pages: {page_count}\n\nLoading text preview...")
            self._pdf_text_view = text_edit
            self._stack.addWidget(text_edit)

            self._toggle_btn.setText("Text View")
            self._toggle_btn.setVisible(True)
            self._toggle_btn.toggled.connect(lambda checked: self._stack.setCurrentIndex(1 if checked else 0))

            # Launch background thumbnail renderer
            self._abort_event.clear()
            self._thumb_done_event.clear()
            QThreadPool.globalInstance().start(
                _PdfThumbnailRunnable(
                    self._file_path,
                    render_count,
                    self._abort_event,
                    self._thumb_done_event,
                    self._thumb_bridge,
                )
            )
        except Exception as exc:
            self._add_text_view(f"Unable to preview PDF: {exc}")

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
