"""Slide-over Settings drawer for Windows HKCU menu, Tray, Global Hotkey, Concurrency & Presets."""

from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from app.core.settings import AppSettings


class SettingsDrawerWidget(QFrame):
    """Clean slide-over settings panel keeping the main window clutter-free."""

    context_menu_toggled = Signal(bool)
    minimize_to_tray_toggled = Signal(bool)
    hotkey_toggled = Signal(bool)
    max_workers_changed = Signal(int)
    save_preset_requested = Signal(str)
    open_appdata_requested = Signal()
    close_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("historyDrawer")
        self.setMinimumWidth(290)
        self.setMaximumWidth(340)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(12)

        hdr = QHBoxLayout()
        title = QLabel("Settings")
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

        # Performance
        perf_row = QHBoxLayout()
        perf_row.addWidget(QLabel("Max Concurrent Jobs:"))
        self._workers_spin = QSpinBox()
        self._workers_spin.setRange(1, 4)
        self._workers_spin.setValue(3)
        self._workers_spin.valueChanged.connect(self.max_workers_changed.emit)
        perf_row.addWidget(self._workers_spin)
        layout.addLayout(perf_row)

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
        preset_row.addWidget(self._preset_name_edit, stretch=1)
        save_p_btn = QPushButton("Save")
        save_p_btn.clicked.connect(self._on_save_preset)
        preset_row.addWidget(save_p_btn)
        layout.addLayout(preset_row)

        # Offline Engine Status
        self._status_lbl = QLabel("")
        self._status_lbl.setObjectName("mutedLabel")
        self._status_lbl.setWordWrap(True)
        layout.addWidget(self._status_lbl)

        layout.addStretch(1)

        open_cfg_btn = QPushButton("Open %APPDATA% Config Folder")
        open_cfg_btn.clicked.connect(self.open_appdata_requested.emit)
        layout.addWidget(open_cfg_btn)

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

        self._workers_spin.blockSignals(True)
        self._workers_spin.setValue(settings.max_workers)
        self._workers_spin.blockSignals(False)

    def set_engine_status(self, text: str) -> None:
        self._status_lbl.setText(text)

    def _on_save_preset(self) -> None:
        name = self._preset_name_edit.text().strip()
        if name:
            self.save_preset_requested.emit(name)
            self._preset_name_edit.clear()
