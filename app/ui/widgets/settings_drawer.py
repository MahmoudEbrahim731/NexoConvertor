"""Slide-over Settings drawer for Windows HKCU menu, Tray, Global Hotkey, Concurrency & Presets."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QCheckBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from app.core.models import FileFormat
from app.core.naming import DEFAULT_NAMING_PATTERN, format_output_stem
from app.core.settings import AppSettings


class SettingsDrawerWidget(QFrame):
    """Clean slide-over settings panel keeping the main window clutter-free."""

    context_menu_toggled = Signal(bool)
    minimize_to_tray_toggled = Signal(bool)
    hotkey_toggled = Signal(bool)
    default_output_folder_changed = Signal(str)
    remember_output_toggled = Signal(bool)
    max_workers_changed = Signal(int)
    naming_pattern_changed = Signal(str)
    save_preset_requested = Signal(str)
    check_updates_requested = Signal()
    open_appdata_requested = Signal()
    close_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("historyDrawer")
        self.setMinimumWidth(290)
        self.setMaximumWidth(340)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(14, 14, 14, 14)
        outer.setSpacing(10)

        hdr = QHBoxLayout()
        title = QLabel("Settings")
        title.setObjectName("sectionHeader")
        hdr.addWidget(title)
        hdr.addStretch(1)
        close_btn = QPushButton("Close")
        close_btn.setObjectName("rowIconButton")
        close_btn.setMinimumHeight(28)
        close_btn.clicked.connect(self.close_requested.emit)
        hdr.addWidget(close_btn)
        outer.addLayout(hdr)

        divider = QFrame()
        divider.setObjectName("hairlineDivider")
        outer.addWidget(divider)

        # Frameless transparent QScrollArea so controls never squish or clip at default window height
        self._scroll = QScrollArea()
        self._scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._scroll.setWidgetResizable(True)
        self._scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._scroll.viewport().setStyleSheet("background: transparent;")

        body = QWidget()
        layout = QVBoxLayout(body)
        layout.setContentsMargins(0, 2, 4, 4)
        layout.setSpacing(10)
        self._scroll.setWidget(body)
        outer.addWidget(self._scroll, stretch=1)

        def _pin_height(widget: QWidget, min_h: int = 34) -> None:
            widget.setMinimumHeight(min_h)
            pol = widget.sizePolicy()
            pol.setVerticalPolicy(QSizePolicy.Policy.Fixed)
            widget.setSizePolicy(pol)

        # Windows Integration
        win_lbl = QLabel("WINDOWS INTEGRATION")
        win_lbl.setObjectName("drawerSubheader")
        layout.addWidget(win_lbl)

        self._ctx_cb = QCheckBox("Right-Click Menu (HKCU, No Admin)")
        self._ctx_cb.setToolTip("Register 'Convert with NexoConvertor' in File Explorer for current user.")
        self._ctx_cb.toggled.connect(self.context_menu_toggled.emit)
        layout.addWidget(self._ctx_cb)

        self._tray_cb = QCheckBox("Minimize to System Tray on Close")
        self._tray_cb.toggled.connect(self.minimize_to_tray_toggled.emit)
        layout.addWidget(self._tray_cb)

        self._hotkey_cb = QCheckBox("Global Hotkey (Ctrl+Shift+N)")
        self._hotkey_cb.toggled.connect(self.hotkey_toggled.emit)
        layout.addWidget(self._hotkey_cb)

        self._remember_out_cb = QCheckBox("Remember Last Output Folder")
        self._remember_out_cb.setToolTip("Keep the last selected output folder across sessions (default: same folder as source).")
        self._remember_out_cb.toggled.connect(self.remember_output_toggled.emit)
        layout.addWidget(self._remember_out_cb)

        # Performance
        perf_row = QHBoxLayout()
        perf_row.addWidget(QLabel("Max Concurrent Jobs:"))
        self._workers_spin = QSpinBox()
        self._workers_spin.setRange(1, 4)
        self._workers_spin.setValue(3)
        _pin_height(self._workers_spin, 34)
        self._workers_spin.valueChanged.connect(self.max_workers_changed.emit)
        perf_row.addWidget(self._workers_spin)
        layout.addLayout(perf_row)

        # Default Output Folder
        div_out = QFrame()
        div_out.setObjectName("hairlineDivider")
        layout.addWidget(div_out)

        out_lbl = QLabel("DEFAULT OUTPUT FOLDER")
        out_lbl.setObjectName("drawerSubheader")
        layout.addWidget(out_lbl)

        self._default_out_edit = QLineEdit()
        self._default_out_edit.setReadOnly(True)
        self._default_out_edit.setPlaceholderText("Same folder as source file(s)")
        _pin_height(self._default_out_edit, 34)
        layout.addWidget(self._default_out_edit)

        out_btn_row = QHBoxLayout()
        out_btn_row.setSpacing(8)
        browse_def_btn = QPushButton("Browse")
        _pin_height(browse_def_btn, 34)
        browse_def_btn.clicked.connect(self._on_browse_default_output)
        out_btn_row.addWidget(browse_def_btn, stretch=1)

        clear_def_btn = QPushButton("Clear")
        _pin_height(clear_def_btn, 34)
        clear_def_btn.clicked.connect(self._on_clear_default_output)
        out_btn_row.addWidget(clear_def_btn)
        layout.addLayout(out_btn_row)

        # Output Naming Pattern
        div_name = QFrame()
        div_name.setObjectName("hairlineDivider")
        layout.addWidget(div_name)

        name_lbl = QLabel("OUTPUT NAMING PATTERN")
        name_lbl.setObjectName("drawerSubheader")
        layout.addWidget(name_lbl)

        self._naming_edit = QLineEdit(DEFAULT_NAMING_PATTERN)
        self._naming_edit.setPlaceholderText("{name} (tokens: {name}, {ext}, {date}, {time}, {index})")
        self._naming_edit.setToolTip("Supported tokens: {name}, {ext}, {date}, {time}, {index}")
        _pin_height(self._naming_edit, 34)
        self._naming_edit.textChanged.connect(self._on_naming_pattern_edited)
        layout.addWidget(self._naming_edit)

        self._naming_preview_lbl = QLabel("Preview: report.pdf")
        self._naming_preview_lbl.setObjectName("mutedLabel")
        layout.addWidget(self._naming_preview_lbl)

        # Custom Presets
        div2 = QFrame()
        div2.setObjectName("hairlineDivider")
        layout.addWidget(div2)

        preset_lbl = QLabel("SAVE CURRENT SETUP AS PRESET")
        preset_lbl.setObjectName("drawerSubheader")
        layout.addWidget(preset_lbl)

        preset_row = QHBoxLayout()
        self._preset_name_edit = QLineEdit()
        self._preset_name_edit.setPlaceholderText("My Custom Preset...")
        _pin_height(self._preset_name_edit, 34)
        preset_row.addWidget(self._preset_name_edit, stretch=1)
        save_p_btn = QPushButton("Save")
        _pin_height(save_p_btn, 34)
        save_p_btn.clicked.connect(self._on_save_preset)
        preset_row.addWidget(save_p_btn)
        layout.addLayout(preset_row)

        # Offline Engine Status
        self._status_lbl = QLabel("")
        self._status_lbl.setObjectName("mutedLabel")
        self._status_lbl.setWordWrap(True)
        layout.addWidget(self._status_lbl)

        # Manual Opt-In Update Check (zero background calls)
        div3 = QFrame()
        div3.setObjectName("hairlineDivider")
        layout.addWidget(div3)

        self._update_url = ""
        upd_row = QHBoxLayout()
        self._check_upd_btn = QPushButton("Check for Updates")
        self._check_upd_btn.setToolTip("Manually check GitHub Releases (only connects when clicked).")
        _pin_height(self._check_upd_btn, 34)
        self._check_upd_btn.clicked.connect(self.check_updates_requested.emit)
        upd_row.addWidget(self._check_upd_btn)

        self._open_release_btn = QPushButton("Open Release")
        self._open_release_btn.setObjectName("rowIconButton")
        _pin_height(self._open_release_btn, 34)
        self._open_release_btn.setVisible(False)
        self._open_release_btn.clicked.connect(self._on_open_release)
        upd_row.addWidget(self._open_release_btn)
        layout.addLayout(upd_row)

        self._update_status_lbl = QLabel("")
        self._update_status_lbl.setObjectName("mutedLabel")
        self._update_status_lbl.setWordWrap(True)
        self._update_status_lbl.setVisible(False)
        layout.addWidget(self._update_status_lbl)

        open_cfg_btn = QPushButton("Open %APPDATA% Config Folder")
        _pin_height(open_cfg_btn, 34)
        open_cfg_btn.clicked.connect(self.open_appdata_requested.emit)
        layout.addWidget(open_cfg_btn)

        layout.addStretch(1)

    def load_settings(self, settings: AppSettings, ctx_registered: bool) -> None:
        self._ctx_cb.blockSignals(True)
        self._ctx_cb.setChecked(ctx_registered)
        self._ctx_cb.blockSignals(False)

        self._tray_cb.blockSignals(True)
        self._tray_cb.setChecked(settings.minimize_to_tray)
        self._tray_cb.blockSignals(False)

        self._hotkey_cb.blockSignals(True)
        self._hotkey_cb.setChecked(settings.global_hotkey_enabled)
        self._hotkey_cb.blockSignals(False)

        self._remember_out_cb.blockSignals(True)
        self._remember_out_cb.setChecked(settings.remember_output_dir)
        self._remember_out_cb.blockSignals(False)

        self._workers_spin.blockSignals(True)
        self._workers_spin.setValue(settings.max_workers)
        self._workers_spin.blockSignals(False)

        self._default_out_edit.setText(settings.default_output_folder or "")
        self._default_out_edit.setToolTip(settings.default_output_folder or "Same folder as source file(s)")

        pat = settings.output_naming_pattern or DEFAULT_NAMING_PATTERN
        self._naming_edit.blockSignals(True)
        self._naming_edit.setText(pat)
        self._naming_edit.blockSignals(False)
        self._update_naming_preview(pat)

    def _on_browse_default_output(self) -> None:
        start = self._default_out_edit.text().strip()
        folder = QFileDialog.getExistingDirectory(self, "Select Default Output Folder", start)
        if folder:
            normalized = str(Path(folder))
            self._default_out_edit.setText(normalized)
            self._default_out_edit.setToolTip(normalized)
            self.default_output_folder_changed.emit(normalized)

    def _on_clear_default_output(self) -> None:
        self._default_out_edit.clear()
        self._default_out_edit.setToolTip("Same folder as source file(s)")
        self.default_output_folder_changed.emit("")

    def _update_naming_preview(self, pattern: str) -> None:
        sample = format_output_stem(pattern, Path("report.docx"), FileFormat.PDF, index=1)
        self._naming_preview_lbl.setText(f"Preview: {sample}.pdf")

    def _on_naming_pattern_edited(self, text: str) -> None:
        self._update_naming_preview(text)
        self.naming_pattern_changed.emit(text.strip() or DEFAULT_NAMING_PATTERN)

    def set_update_checking(self) -> None:
        self._check_upd_btn.setEnabled(False)
        self._open_release_btn.setVisible(False)
        self._update_status_lbl.setText("Checking GitHub Releases...")
        self._update_status_lbl.setVisible(True)

    def set_update_status(self, status: str, message: str, release_url: str = "") -> None:
        self._check_upd_btn.setEnabled(True)
        self._update_url = release_url
        self._update_status_lbl.setText(message)
        self._update_status_lbl.setVisible(True)
        self._open_release_btn.setVisible(status == "update_available" and bool(release_url))

    def _on_open_release(self) -> None:
        if self._update_url:
            QDesktopServices.openUrl(QUrl(self._update_url))

    def set_engine_status(self, text: str) -> None:
        self._status_lbl.setText(text)

    def _on_save_preset(self) -> None:
        name = self._preset_name_edit.text().strip()
        if name:
            self.save_preset_requested.emit(name)
            self._preset_name_edit.clear()
