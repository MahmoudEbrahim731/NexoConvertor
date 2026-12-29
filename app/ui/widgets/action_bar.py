"""Modern Bottom Action Bar with Segmented Pill Mode Control, 36px uniform controls & Fidelity Badge."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QFont, QFontMetrics
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from app.core.models import ExecutionMode, FileFormat
from app.core.settings import Preset

_PRESET_PLACEHOLDER = "Quick Presets..."
_PRESET_RESET_LABEL = "None — Reset to Defaults"


class _PresetComboBox(QComboBox):
    """QComboBox with untruncated popup width and dynamic 'None — Reset to Defaults' item 0."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        self.view().setTextElideMode(Qt.TextElideMode.ElideNone)

    def sync_popup_width(self) -> None:
        fm = self.fontMetrics()
        labels = [_PRESET_PLACEHOLDER, _PRESET_RESET_LABEL]
        for i in range(self.count()):
            labels.append(self.itemText(i))
        max_w = max((fm.horizontalAdvance(lbl) for lbl in labels), default=180) + 48
        self.view().setTextElideMode(Qt.TextElideMode.ElideNone)
        self.view().setMinimumWidth(max(max_w, self.width()))

    def showPopup(self) -> None:
        if self.count() > 0:
            self.setItemText(0, _PRESET_RESET_LABEL if self.currentIndex() > 0 else _PRESET_PLACEHOLDER)
        self.sync_popup_width()
        super().showPopup()

    def hidePopup(self) -> None:
        super().hidePopup()
        if self.count() > 0 and self.currentIndex() == 0:
            self.setItemText(0, _PRESET_PLACEHOLDER)


class ActionBarWidget(QFrame):
    """Minimal 2-row action bar: Segmented Mode + Format + Presets + Options + Output + Convert."""

    mode_changed = Signal(object)
    format_changed = Signal()
    preset_selected = Signal(object)
    preset_cleared = Signal()
    options_clicked = Signal()
    browse_output_clicked = Signal()
    convert_clicked = Signal()
    cancel_clicked = Signal()
    open_file_clicked = Signal()
    open_folder_clicked = Signal()
    retry_failed_clicked = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("bottomActionBar")
        self._targets: list[FileFormat] = []
        self._output_dir: Path | None = None
        self._missing_engine_cmd: str = ""
        self._active_preset: Preset | None = None

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 12, 20, 14)
        root.setSpacing(10)

        # UX-07: Proactive inline missing-engine pill with 1-click Copy Install Command
        self._engine_pill = QFrame()
        self._engine_pill.setObjectName("missingEnginePill")
        self._engine_pill.setVisible(False)
        eng_layout = QHBoxLayout(self._engine_pill)
        eng_layout.setContentsMargins(14, 5, 10, 5)
        eng_layout.setSpacing(8)
        self._engine_pill_lbl = QLabel("")
        self._engine_pill_lbl.setWordWrap(True)
        eng_layout.addWidget(self._engine_pill_lbl, stretch=1)
        self._copy_install_btn = QPushButton("Copy Install Command")
        self._copy_install_btn.setObjectName("bannerPillButton")
        self._copy_install_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._copy_install_btn.setFixedHeight(26)
        self._copy_install_btn.clicked.connect(self._copy_missing_engine_cmd)
        eng_layout.addWidget(self._copy_install_btn)
        root.addWidget(self._engine_pill)

        # Post-conversion Pill Fidelity Report Badge (hidden until completion)
        self._banner = QFrame()
        self._banner.setObjectName("postBanner")
        self._banner.setProperty("state", "success")
        self._banner.setVisible(False)
        banner_layout = QHBoxLayout(self._banner)
        banner_layout.setContentsMargins(14, 6, 10, 6)
        banner_layout.setSpacing(8)

        self._banner_label = QLabel("")
        self._banner_label.setWordWrap(True)
        banner_layout.addWidget(self._banner_label, stretch=1)

        self._retry_failed_btn = QPushButton("Retry Failed")
        self._retry_failed_btn.setObjectName("bannerPillButton")
        self._retry_failed_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._retry_failed_btn.setFixedHeight(26)
        self._retry_failed_btn.setVisible(False)
        self._retry_failed_btn.clicked.connect(self.retry_failed_clicked.emit)
        banner_layout.addWidget(self._retry_failed_btn)

        self._open_file_btn = QPushButton("Open File")
        self._open_file_btn.setObjectName("bannerPillButton")
        self._open_file_btn.setFixedHeight(26)
        self._open_file_btn.clicked.connect(self.open_file_clicked.emit)
        banner_layout.addWidget(self._open_file_btn)

        self._open_folder_btn = QPushButton("Open Folder")
        self._open_folder_btn.setObjectName("bannerPillButton")
        self._open_folder_btn.setFixedHeight(26)
        self._open_folder_btn.clicked.connect(self.open_folder_clicked.emit)
        banner_layout.addWidget(self._open_folder_btn)

        self._dismiss_banner_btn = QPushButton("×")
        self._dismiss_banner_btn.setObjectName("bannerDismissButton")
        self._dismiss_banner_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._dismiss_banner_btn.setAutoDefault(False)
        self._dismiss_banner_btn.setDefault(False)
        self._dismiss_banner_btn.setToolTip("Dismiss")
        self._dismiss_banner_btn.setFixedSize(26, 26)
        self._dismiss_banner_btn.clicked.connect(self.hide_banner)
        banner_layout.addWidget(self._dismiss_banner_btn)
        root.addWidget(self._banner)

        # Row 1: Segmented Mode Control + Target Format + Presets + Contextual Options button
        row1 = QHBoxLayout()
        row1.setSpacing(10)

        seg_frame = QFrame()
        seg_frame.setObjectName("segmentedControl")
        seg_frame.setFixedHeight(38)
        seg_frame.setSizePolicy(QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Fixed)
        seg_layout = QHBoxLayout(seg_frame)
        seg_layout.setContentsMargins(3, 3, 3, 3)
        seg_layout.setSpacing(2)

        bold_font = QFont("Segoe UI Variable Text", 10)
        bold_font.setPixelSize(13)
        bold_font.setWeight(QFont.Weight.DemiBold)
        bold_fm = QFontMetrics(bold_font)

        self._separate_btn = QPushButton("Convert Separately")
        self._separate_btn.setObjectName("modeSegment")
        self._separate_btn.setCheckable(True)
        self._separate_btn.setChecked(True)
        self._separate_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._separate_btn.setSizePolicy(QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Fixed)
        self._separate_btn.setFixedHeight(30)
        sep_w = max(
            self._separate_btn.fontMetrics().horizontalAdvance(self._separate_btn.text()),
            bold_fm.horizontalAdvance(self._separate_btn.text()),
        )
        self._separate_btn.setMinimumWidth(sep_w + 52)

        self._merge_btn = QPushButton("Merge into Single File")
        self._merge_btn.setObjectName("modeSegment")
        self._merge_btn.setCheckable(True)
        self._merge_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._merge_btn.setSizePolicy(QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Fixed)
        self._merge_btn.setFixedHeight(30)
        merge_w = max(
            self._merge_btn.fontMetrics().horizontalAdvance(self._merge_btn.text()),
            bold_fm.horizontalAdvance(self._merge_btn.text()),
        )
        self._merge_btn.setMinimumWidth(merge_w + 52)

        self._mode_group = QButtonGroup(self)
        self._mode_group.setExclusive(True)
        self._mode_group.addButton(self._separate_btn)
        self._mode_group.addButton(self._merge_btn)
        self._separate_btn.clicked.connect(lambda: self._on_mode_clicked(ExecutionMode.SEPARATE))
        self._merge_btn.clicked.connect(lambda: self._on_mode_clicked(ExecutionMode.MERGE))

        seg_layout.addWidget(self._separate_btn)
        seg_layout.addWidget(self._merge_btn)
        row1.addWidget(seg_frame)

        row1.addSpacing(6)
        fmt_lbl = QLabel("Format:")
        fmt_lbl.setObjectName("mutedLabel")
        row1.addWidget(fmt_lbl)

        self._format_combo = QComboBox()
        self._format_combo.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        self._format_combo.setMinimumWidth(136)
        self._format_combo.setFixedHeight(36)
        self._format_combo.activated.connect(lambda _idx: self.format_changed.emit())
        row1.addWidget(self._format_combo)

        # UX-03: Inline editable Merged Output Filename (visible ONLY in Merge mode)
        self._merged_name_lbl = QLabel("Name:")
        self._merged_name_lbl.setObjectName("mutedLabel")
        self._merged_name_lbl.setVisible(False)
        row1.addWidget(self._merged_name_lbl)

        self._merged_name_edit = QLineEdit()
        self._merged_name_edit.setFixedHeight(36)
        self._merged_name_edit.setMinimumWidth(148)
        self._merged_name_edit.setMaximumWidth(210)
        self._merged_name_edit.setPlaceholderText("merged_output")
        self._merged_name_edit.setToolTip("Custom filename for merged output (extension added automatically)")
        self._merged_name_edit.setVisible(False)
        row1.addWidget(self._merged_name_edit)

        row1.addStretch(1)

        self._preset_combo = _PresetComboBox()
        self._preset_combo.setMinimumWidth(182)
        self._preset_combo.setFixedHeight(36)
        self._preset_combo.activated.connect(self._on_preset_activated)
        row1.addWidget(self._preset_combo)

        self._options_btn = QPushButton("Options")
        self._options_btn.setFixedHeight(36)
        self._options_btn.setEnabled(False)
        self._options_btn.setToolTip("Contextual Options (Page Range, Resize/Quality, OCR, Merge Dividers)")
        self._options_btn.clicked.connect(self.options_clicked.emit)
        row1.addWidget(self._options_btn)

        root.addLayout(row1)

        # Row 2: Output Folder + Browse + Primary Convert / Cancel CTA
        row2 = QHBoxLayout()
        row2.setSpacing(10)

        out_lbl = QLabel("Output:")
        out_lbl.setObjectName("mutedLabel")
        row2.addWidget(out_lbl)

        self._output_edit = QLineEdit()
        self._output_edit.setReadOnly(True)
        self._output_edit.setFixedHeight(36)
        self._output_edit.setPlaceholderText("Same folder as source file(s)")
        row2.addWidget(self._output_edit, stretch=1)

        self._browse_out_btn = QPushButton("Browse...")
        self._browse_out_btn.setFixedHeight(36)
        self._browse_out_btn.clicked.connect(self.browse_output_clicked.emit)
        row2.addWidget(self._browse_out_btn)

        self._cancel_btn = QPushButton("Cancel")
        self._cancel_btn.setObjectName("dangerButton")
        self._cancel_btn.setFixedHeight(36)
        self._cancel_btn.setVisible(False)
        self._cancel_btn.clicked.connect(self.cancel_clicked.emit)
        row2.addWidget(self._cancel_btn)

        self._convert_btn = QPushButton("Convert")
        self._convert_btn.setObjectName("primaryButton")
        self._convert_btn.setMinimumWidth(140)
        self._convert_btn.setFixedHeight(36)
        self._convert_btn.setEnabled(False)
        self._convert_btn.clicked.connect(self.convert_clicked.emit)
        row2.addWidget(self._convert_btn)

        root.addLayout(row2)

    def _on_mode_clicked(self, mode: ExecutionMode) -> None:
        is_merge = mode == ExecutionMode.MERGE
        self._convert_btn.setText("Merge & Convert" if is_merge else "Convert")
        self._merged_name_lbl.setVisible(is_merge)
        self._merged_name_edit.setVisible(is_merge)
        self.mode_changed.emit(mode)

    def _copy_missing_engine_cmd(self) -> None:
        if not self._missing_engine_cmd:
            return
        cb = QApplication.clipboard()
        if cb is not None:
            cb.setText(self._missing_engine_cmd)
        self._copy_install_btn.setText("Copied!")
        QTimer.singleShot(1800, lambda: self._copy_install_btn.setText("Copy Install Command"))

    def show_missing_engine(self, message: str, install_cmd: str) -> None:
        self._missing_engine_cmd = install_cmd
        self._engine_pill_lbl.setText(message)
        self._copy_install_btn.setText("Copy Install Command")
        self._engine_pill.setVisible(True)

    def hide_missing_engine(self) -> None:
        self._engine_pill.setVisible(False)

    def merged_filename(self) -> str:
        return self._merged_name_edit.text().strip()

    def set_merged_filename(self, stem: str) -> None:
        self._merged_name_edit.setText(stem.strip())

    def _on_preset_activated(self, index: int) -> None:
        if index == 0:
            self._preset_combo.setItemText(0, _PRESET_PLACEHOLDER)
            if self._active_preset is not None:
                self._active_preset = None
                self.preset_cleared.emit()
            return
        data = self._preset_combo.itemData(index)
        if isinstance(data, Preset):
            self._active_preset = data
            self.preset_selected.emit(data)

    def clear_preset_selection_silently(self) -> None:
        """Reset Quick Presets combo back to index 0 without wiping manual user edits."""
        if self._active_preset is None and self._preset_combo.currentIndex() == 0:
            return
        self._active_preset = None
        self._preset_combo.blockSignals(True)
        if self._preset_combo.count() > 0:
            self._preset_combo.setItemText(0, _PRESET_PLACEHOLDER)
            self._preset_combo.setCurrentIndex(0)
        self._preset_combo.blockSignals(False)

    def set_presets(self, presets: list[Preset]) -> None:
        active_name = self._active_preset.name if self._active_preset is not None else None
        self._preset_combo.blockSignals(True)
        self._preset_combo.clear()
        self._preset_combo.addItem(_PRESET_PLACEHOLDER, None)
        restore_idx = 0
        for idx, p in enumerate(presets, start=1):
            self._preset_combo.addItem(p.name, p)
            if active_name and p.name == active_name:
                restore_idx = idx
        self._preset_combo.setCurrentIndex(restore_idx)
        if restore_idx == 0:
            self._active_preset = None
        self._preset_combo.blockSignals(False)
        self._preset_combo.sync_popup_width()

    @property
    def mode(self) -> ExecutionMode:
        return ExecutionMode.MERGE if self._merge_btn.isChecked() else ExecutionMode.SEPARATE

    def set_mode(self, mode: ExecutionMode) -> None:
        is_merge = mode == ExecutionMode.MERGE
        if is_merge:
            self._merge_btn.setChecked(True)
        else:
            self._separate_btn.setChecked(True)
        self._convert_btn.setText("Merge & Convert" if is_merge else "Convert")
        self._merged_name_lbl.setVisible(is_merge)
        self._merged_name_edit.setVisible(is_merge)

    def set_options_indicator(self, has_custom: bool) -> None:
        self._options_btn.setText("Options •" if has_custom else "Options")

    @property
    def output_dir(self) -> Path | None:
        return self._output_dir

    def set_output_dir(self, path: Path | None) -> None:
        self._output_dir = path
        self._output_edit.setText(str(path) if path else "")

    def set_available_targets(
        self,
        targets: list[FileFormat],
        has_files: bool,
        same_format: FileFormat | None = None,
    ) -> None:
        current = self.selected_target()
        self._targets = list(targets)
        self._format_combo.blockSignals(True)
        self._format_combo.clear()
        for fmt in self._targets:
            if same_format is not None and fmt == same_format:
                self._format_combo.addItem(f".{fmt.value}  (Optimize)", fmt)
            else:
                self._format_combo.addItem(f".{fmt.value}  ({fmt.label})", fmt)
        if current in self._targets:
            self._format_combo.setCurrentIndex(self._targets.index(current))
        self._format_combo.blockSignals(False)

        self._format_combo.setEnabled(bool(self._targets))
        self._options_btn.setEnabled(has_files)
        self._convert_btn.setEnabled(has_files and bool(self._targets))

    def select_target(self, target: FileFormat) -> bool:
        if target in self._targets:
            self._format_combo.setCurrentIndex(self._targets.index(target))
            return True
        return False

    def selected_target(self) -> FileFormat | None:
        data = self._format_combo.currentData()
        return data if isinstance(data, FileFormat) else None

    def set_running(self, running: bool) -> None:
        self._separate_btn.setEnabled(not running)
        self._merge_btn.setEnabled(not running)
        self._format_combo.setEnabled(not running and bool(self._targets))
        self._preset_combo.setEnabled(not running)
        self._options_btn.setEnabled(not running and bool(self._targets))
        self._browse_out_btn.setEnabled(not running)
        self._convert_btn.setVisible(not running)
        self._cancel_btn.setVisible(running)
        self._cancel_btn.setEnabled(running)

    def show_banner(
        self,
        message: str,
        state: str = "success",
        show_open_buttons: bool = True,
        show_retry: bool = False,
    ) -> None:
        self._banner.setProperty("state", state)
        self._banner.style().unpolish(self._banner)
        self._banner.style().polish(self)
        self._banner.style().polish(self._banner)
        self._banner_label.setText(message)
        self._retry_failed_btn.setVisible(show_retry)
        self._open_file_btn.setVisible(show_open_buttons)
        self._open_folder_btn.setVisible(show_open_buttons)
        self._banner.setVisible(True)

    def hide_banner(self) -> None:
        self._banner.setVisible(False)
