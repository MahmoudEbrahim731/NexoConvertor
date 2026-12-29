"""Collapsible Conversion History drawer showing recent local conversions & quick open buttons."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from app.core.models import HistoryEntry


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
        layout.addWidget(self._list, stretch=1)

    def set_entries(self, entries: list[HistoryEntry]) -> None:
        self._list.clear()
        self._empty_lbl.setVisible(len(entries) == 0)
        self._list.setVisible(len(entries) > 0)

        for entry in entries:
            item = QListWidgetItem()
            card = QWidget()
            v = QVBoxLayout(card)
            v.setContentsMargins(6, 4, 6, 4)
            v.setSpacing(4)

            out_name = Path(entry.output_path).name if entry.output_path else "(output)"
            top_lbl = QLabel(out_name)
            top_lbl.setToolTip(entry.output_path)
            top_lbl.setWordWrap(True)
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
            open_file_btn.clicked.connect(lambda _c=False, p=entry.output_path: self.open_file_requested.emit(p))
            actions.addWidget(open_file_btn)

            open_dir_btn = QPushButton("Open Folder")
            open_dir_btn.setObjectName("rowIconButton")
            open_dir_btn.clicked.connect(lambda _c=False, p=entry.output_path: self.open_folder_requested.emit(p))
            actions.addWidget(open_dir_btn)
            actions.addStretch(1)
            v.addLayout(actions)

            item.setSizeHint(card.sizeHint())
            self._list.addItem(item)
            self._list.setItemWidget(item, card)
