"""Slide-over Watch Folder drawer for automated debounced folder conversion."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from app.core.models import FileFormat


class WatchDrawerWidget(QFrame):
    """Collapsible drawer configuring event-driven Watch Folder (1.5s stability debounce)."""

    watch_toggled = Signal(bool, str, str, object)
    close_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("historyDrawer")
        self.setMinimumWidth(290)
        self.setMaximumWidth(340)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(10)

        hdr = QHBoxLayout()
        title = QLabel("Watch Folder")
        title.setObjectName("sectionHeader")
        hdr.addWidget(title)
        hdr.addStretch(1)
        close_btn = QPushButton("Close")
        close_btn.setObjectName("rowIconButton")
        close_btn.clicked.connect(self.close_requested.emit)
        hdr.addWidget(close_btn)
        layout.addLayout(hdr)

        divider = QFrame()
        divider.setObjectName("hairlineDivider")
        layout.addWidget(divider)

        desc = QLabel("Auto-convert newly dropped files after 1.5s write stability (0% idle CPU).")
        desc.setObjectName("mutedLabel")
        desc.setWordWrap(True)
        layout.addWidget(desc)

        def _pin_h(widget: QWidget) -> None:
            widget.setMinimumHeight(34)
            pol = widget.sizePolicy()
            pol.setVerticalPolicy(QSizePolicy.Policy.Fixed)
            widget.setSizePolicy(pol)

        layout.addWidget(QLabel("Input Folder:"))
        in_row = QHBoxLayout()
        self._in_edit = QLineEdit()
        self._in_edit.setReadOnly(True)
        self._in_edit.setPlaceholderText("Choose folder to watch...")
        _pin_h(self._in_edit)
        in_row.addWidget(self._in_edit, stretch=1)
        in_btn = QPushButton("Browse")
        _pin_h(in_btn)
        in_btn.clicked.connect(self._pick_input)
        in_row.addWidget(in_btn)
        layout.addLayout(in_row)

        layout.addWidget(QLabel("Output Folder:"))
        out_row = QHBoxLayout()
        self._out_edit = QLineEdit()
        self._out_edit.setReadOnly(True)
        self._out_edit.setPlaceholderText("Same as watched folder")
        _pin_h(self._out_edit)
        out_row.addWidget(self._out_edit, stretch=1)
        out_btn = QPushButton("Browse")
        _pin_h(out_btn)
        out_btn.clicked.connect(self._pick_output)
        out_row.addWidget(out_btn)
        layout.addLayout(out_row)

        fmt_row = QHBoxLayout()
        fmt_row.addWidget(QLabel("Target:"))
        self._fmt_combo = QComboBox()
        _pin_h(self._fmt_combo)
        for fmt in (
            FileFormat.MD,
            FileFormat.PDF,
            FileFormat.DOCX,
            FileFormat.TXT,
            FileFormat.WEBP,
            FileFormat.PNG,
            FileFormat.JPG,
            FileFormat.XLSX,
            FileFormat.MP3,
            FileFormat.MP4,
        ):
            self._fmt_combo.addItem(f".{fmt.value} ({fmt.label})", fmt)
        fmt_row.addWidget(self._fmt_combo, stretch=1)
        layout.addLayout(fmt_row)

        self._active_cb = QCheckBox("Watch Folder Active")
        self._active_cb.toggled.connect(self._emit_toggle)
        layout.addWidget(self._active_cb)

        self._status_lbl = QLabel("Paused")
        self._status_lbl.setObjectName("mutedLabel")
        layout.addWidget(self._status_lbl)

        layout.addWidget(QLabel("Recent Auto-Conversions:"))
        self._log_list = QListWidget()
        layout.addWidget(self._log_list, stretch=1)

    def configure(self, input_dir: str, output_dir: str, target_ext: str, active: bool) -> None:
        self._in_edit.setText(input_dir)
        self._out_edit.setText(output_dir)
        for i in range(self._fmt_combo.count()):
            if self._fmt_combo.itemData(i).value == target_ext:
                self._fmt_combo.setCurrentIndex(i)
                break
        self._active_cb.blockSignals(True)
        self._active_cb.setChecked(active)
        self._active_cb.blockSignals(False)

    def set_status(self, active: bool, text: str) -> None:
        self._active_cb.blockSignals(True)
        self._active_cb.setChecked(active)
        self._active_cb.blockSignals(False)
        self._status_lbl.setText(text)

    def append_activity(self, text: str) -> None:
        self._log_list.insertItem(0, text)
        if self._log_list.count() > 50:
            self._log_list.takeItem(self._log_list.count() - 1)

    @property
    def input_dir(self) -> str:
        return self._in_edit.text().strip()

    @property
    def output_dir(self) -> str:
        return self._out_edit.text().strip()

    @property
    def target_format(self) -> FileFormat:
        return self._fmt_combo.currentData() or FileFormat.MD

    def _pick_input(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Select Watch Input Folder", self.input_dir)
        if folder:
            self._in_edit.setText(str(Path(folder)))
            if not self._out_edit.text().strip():
                self._out_edit.setText(str(Path(folder) / "converted"))
            if self._active_cb.isChecked():
                self._emit_toggle(True)

    def _pick_output(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Select Watch Output Folder", self.output_dir)
        if folder:
            self._out_edit.setText(str(Path(folder)))

    def _emit_toggle(self, checked: bool) -> None:
        self.watch_toggled.emit(checked, self.input_dir, self.output_dir, self.target_format)
