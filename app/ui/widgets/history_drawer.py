"""Collapsible Conversion History drawer showing recent local conversions & quick open buttons."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QResizeEvent
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from app.core.models import HistoryEntry


class _ElidedFilenameLabel(QLabel):
    """Single-line middle-elided label so long filenames never clip vertically in History cards."""

    def __init__(self, full_text: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._full_text = full_text
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.setMinimumHeight(20)
        self._update_elision()

    def _update_elision(self) -> None:
        avail = max(120, self.width() - 4)
        self.setText(self.fontMetrics().elidedText(self._full_text, Qt.TextElideMode.ElideMiddle, avail))

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        self._update_elision()


class HistoryDrawerWidget(QFrame):
    """Collapsible side drawer listing recent conversions with Open File / Open Folder actions."""

    open_file_requested = Signal(str)
    open_folder_requested = Signal(str)
    clear_requested = Signal()
    close_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("historyDrawer")
        self.setMinimumWidth(280)
        self.setMaximumWidth(330)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(10)

        header = QHBoxLayout()
        title = QLabel("Conversion History")
        title.setObjectName("sectionHeader")
        header.addWidget(title)
        header.addStretch(1)

        clear_btn = QPushButton("Clear")
        clear_btn.setObjectName("rowIconButton")
        clear_btn.clicked.connect(self.clear_requested.emit)
        header.addWidget(clear_btn)

        close_btn = QPushButton("Close")
        close_btn.setObjectName("rowIconButton")
        close_btn.clicked.connect(self.close_requested.emit)
        header.addWidget(close_btn)
        layout.addLayout(header)

        divider = QFrame()
        divider.setObjectName("hairlineDivider")
        layout.addWidget(divider)

        self._empty_lbl = QLabel("No conversions recorded yet.")
        self._empty_lbl.setObjectName("mutedLabel")
        self._empty_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self._empty_lbl)

        self._list = QListWidget()
        self._list.setSelectionMode(QListWidget.SelectionMode.NoSelection)
        self._list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        layout.addWidget(self._list, stretch=1)

    def set_entries(self, entries: list[HistoryEntry]) -> None:
        self._list.clear()
        self._empty_lbl.setVisible(len(entries) == 0)
        self._list.setVisible(len(entries) > 0)

        for entry in entries:
            item = QListWidgetItem()
            card = QWidget()
            v = QVBoxLayout(card)
            v.setContentsMargins(8, 8, 8, 8)
            v.setSpacing(5)

            out_name = Path(entry.output_path).name if entry.output_path else "(output)"
            top_lbl = _ElidedFilenameLabel(out_name)
            top_lbl.setObjectName("queueFileName")
            top_lbl.setToolTip(f"{out_name}\n{entry.output_path}" if entry.output_path else out_name)
            v.addWidget(top_lbl)

            mode_txt = "Merged" if entry.mode == "merge" else "Converted"
            sub_lbl = QLabel(
                f"{mode_txt} ({entry.input_count}) -> {entry.target_format}  |  {entry.timestamp}"
            )
            sub_lbl.setObjectName("mutedLabel")
            v.addWidget(sub_lbl)

            actions = QHBoxLayout()
            actions.setSpacing(6)
            open_file_btn = QPushButton("Open File")
            open_file_btn.setObjectName("rowIconButton")
            open_file_btn.setFixedHeight(26)
            open_file_btn.clicked.connect(lambda _c=False, p=entry.output_path: self.open_file_requested.emit(p))
            actions.addWidget(open_file_btn)

            open_dir_btn = QPushButton("Open Folder")
            open_dir_btn.setObjectName("rowIconButton")
            open_dir_btn.setFixedHeight(26)
            open_dir_btn.clicked.connect(lambda _c=False, p=entry.output_path: self.open_folder_requested.emit(p))
            actions.addWidget(open_dir_btn)
            actions.addStretch(1)
            v.addLayout(actions)

            card_h = max(card.sizeHint().height(), 86)
            item.setSizeHint(QSize(0, card_h))
            self._list.addItem(item)
            self._list.setItemWidget(item, card)
