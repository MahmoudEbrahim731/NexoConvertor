"""Minimalist Monochrome Obsidian & Titanium Drag-and-Drop intake zone accepting files and folders."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QDragEnterEvent, QDragLeaveEvent, QDropEvent, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from app.core.models import FileFormat
from app.ui.theme import ThemeMode


def expand_dropped_paths(paths: list[Path]) -> list[Path]:
    """Expand dropped files and folders recursively into supported file paths in deterministic order."""
    collected: list[Path] = []
    seen: set[Path] = set()
    for p in paths:
        if p.is_file():
            resolved = p.resolve()
            if FileFormat.from_path(resolved) is not None and resolved not in seen:
                seen.add(resolved)
                collected.append(resolved)
        elif p.is_dir():
            for child in sorted(p.rglob("*")):
                if child.is_file():
                    resolved = child.resolve()
                    if FileFormat.from_path(resolved) is not None and resolved not in seen:
                        seen.add(resolved)
                        collected.append(resolved)
    return collected


class _UploadGlyphWidget(QWidget):
    """Crisp antialiased vector upload icon painted in Monochrome Obsidian/Titanium."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._dark = False
        self.setFixedSize(52, 52)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

    def set_dark_mode(self, dark: bool) -> None:
        self._dark = dark
        self.update()

    def paintEvent(self, _event) -> None:  # type: ignore[override]
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        bg = QColor("#1A1E27") if self._dark else QColor("#ECEEF2")
        border = QColor("#262B36") if self._dark else QColor("#DCDEE5")
        stroke = QColor("#F4F5F7") if self._dark else QColor("#14171F")

        # Rounded squircle badge
        rect = QRectF(1.0, 1.0, self.width() - 2.0, self.height() - 2.0)
        painter.setBrush(bg)
        painter.setPen(QPen(border, 1.2))
        painter.drawRoundedRect(rect, 14.0, 14.0)

        # Minimalist upload arrow + tray
        pen = QPen(stroke, 2.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)

        cx = self.width() / 2.0
        # Upward shaft
        painter.drawLine(QPointF(cx, 30.0), QPointF(cx, 16.0))
        # Arrow chevron
        arrow = QPainterPath()
        arrow.moveTo(cx - 5.5, 21.5)
        arrow.lineTo(cx, 16.0)
        arrow.lineTo(cx + 5.5, 21.5)
        painter.drawPath(arrow)

        # Clean open tray
        tray = QPainterPath()
        tray.moveTo(cx - 10.0, 29.0)
        tray.lineTo(cx - 10.0, 33.5)
        tray.quadTo(cx - 10.0, 36.0, cx - 7.5, 36.0)
        tray.lineTo(cx + 7.5, 36.0)
        tray.quadTo(cx + 10.0, 36.0, cx + 10.0, 33.5)
        tray.lineTo(cx + 10.0, 29.0)
        painter.drawPath(tray)
        painter.end()


class DropZoneWidget(QFrame):
    """Empty-state intake card supporting drag-and-drop of files/folders plus browse buttons."""

    paths_dropped = Signal(list)
    browse_files_clicked = Signal()
    browse_folder_clicked = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("dropZoneCard")
        self.setAcceptDrops(True)
        self.setProperty("dragActive", False)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(36, 40, 36, 40)
        layout.setSpacing(12)
        layout.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self._upload_glyph = _UploadGlyphWidget(self)
        glyph_row = QHBoxLayout()
        glyph_row.setAlignment(Qt.AlignmentFlag.AlignCenter)
        glyph_row.addWidget(self._upload_glyph)
        layout.addLayout(glyph_row)
        layout.addSpacing(4)

        title = QLabel("Drop Files or Folders Here")
        title.setObjectName("sectionHeader")
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(title)

        subtitle = QLabel(
            "Convert individually or merge multiple files in exact queue order — 100% offline."
        )
        subtitle.setObjectName("mutedLabel")
        subtitle.setAlignment(Qt.AlignmentFlag.AlignCenter)
        subtitle.setWordWrap(True)
        layout.addWidget(subtitle)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(10)
        btn_row.setAlignment(Qt.AlignmentFlag.AlignCenter)

        add_files_btn = QPushButton("Browse Files")
        add_files_btn.setObjectName("primaryButton")
        add_files_btn.setFixedHeight(36)
        add_files_btn.clicked.connect(self.browse_files_clicked.emit)
        btn_row.addWidget(add_files_btn)

        add_folder_btn = QPushButton("Add Folder")
        add_folder_btn.setFixedHeight(36)
        add_folder_btn.clicked.connect(self.browse_folder_clicked.emit)
        btn_row.addWidget(add_folder_btn)

        layout.addSpacing(6)
        layout.addLayout(btn_row)
        layout.addSpacing(10)

        legend = QLabel(
            "Documents: PDF, DOCX, MD, TXT, HTML, RTF, EPUB  |  "
            "Data: CSV, XLSX, JSON, XML, MD\n"
            "Images: PNG, JPG, WEBP, HEIC, AVIF, SVG, BMP, TIFF, ICO, PDF  |  "
            "Media: MP4, MKV, MOV, AVI, GIF, MP3, WAV, FLAC, OGG"
        )
        legend.setObjectName("mutedLabel")
        legend.setAlignment(Qt.AlignmentFlag.AlignCenter)
        legend.setWordWrap(True)
        layout.addWidget(legend)

    def set_theme_mode(self, mode: ThemeMode) -> None:
        self._upload_glyph.set_dark_mode(mode == ThemeMode.DARK)

    def _set_drag_active(self, active: bool) -> None:
        self.setProperty("dragActive", active)
        self.style().unpolish(self)
        self.style().polish(self)

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
            self._set_drag_active(True)
        else:
            event.ignore()

    def dragLeaveEvent(self, event: QDragLeaveEvent) -> None:
        self._set_drag_active(False)
        super().dragLeaveEvent(event)

    def dropEvent(self, event: QDropEvent) -> None:
        self._set_drag_active(False)
        if not event.mimeData().hasUrls():
            event.ignore()
            return
        raw_paths = [Path(url.toLocalFile()) for url in event.mimeData().urls() if url.isLocalFile()]
        expanded = expand_dropped_paths(raw_paths)
        if expanded:
            self.paths_dropped.emit(expanded)
            event.acceptProposedAction()
        else:
            event.ignore()
