"""Main desktop shell for NexoConvertor — Progressive Disclosure Classic-Modern Hybrid UI."""

from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path

from PySide6.QtCore import QObject, QRunnable, QSize, Qt, QThread, QThreadPool, Signal
import shiboken6
from PySide6.QtGui import (
    QAction,
    QCloseEvent,
    QColor,
    QDragEnterEvent,
    QDragLeaveEvent,
    QDropEvent,
    QIcon,
    QKeySequence,
    QPainter,
    QPixmap,
    QResizeEvent,
    QShowEvent,
)
from PySide6.QtWidgets import (
    QApplication,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPushButton,
    QStackedWidget,
    QSystemTrayIcon,
    QVBoxLayout,
    QWidget,
)

from app.config import APP_NAME, get_appdata_dir, get_asset_path
from app.core.clipboard_intake import ingest_from_qt_clipboard, prune_clipboard_staging
from app.core.ffmpeg_locator import get_ffmpeg_status
from app.core.history import HistoryStore
from app.core.matrix import RASTER_IMAGE_FORMATS, get_valid_merge_targets, get_valid_single_targets, requires_ffmpeg
from app.core.models import (
    BatchSummary,
    ConversionJob,
    ConversionOptions,
    ConversionResult,
    ExecutionMode,
    FileFormat,
)
from app.core.ocr_engine import TESSERACT_INSTALL_CMD, get_ocr_status
from app.core.settings import AppSettings, Preset, PresetStore, SettingsStore
from app.core.watch_folder import WatchFolderService
from app.core.win_integration import (
    GlobalHotkeyFilter,
    apply_windows_titlebar_theme,
    is_context_menu_registered,
    register_context_menu,
    unregister_context_menu,
)
from app.core.worker import ConversionWorker
from app.ui.theme import ThemeMode, build_palette, build_stylesheet
from app.ui.widgets.action_bar import ActionBarWidget
from app.ui.widgets.drop_zone import DropZoneWidget, expand_dropped_paths
from app.ui.widgets.history_drawer import HistoryDrawerWidget
from app.ui.widgets.options_popover import OptionsPopoverDialog
from app.ui.widgets.preview_dialog import QuickPreviewDialog
from app.ui.widgets.queue_table import QueuePanelWidget
from app.ui.widgets.settings_drawer import SettingsDrawerWidget
from app.ui.widgets.watch_drawer import WatchDrawerWidget


def open_path_in_os(path: Path) -> None:
    if not path.exists():
        return
    if os.name == "nt":
        os.startfile(str(path))  # type: ignore[attr-defined]


def reveal_in_explorer(path: Path) -> None:
    if not path.exists():
        if path.parent.exists() and os.name == "nt":
            os.startfile(str(path.parent))  # type: ignore[attr-defined]
        return
    if os.name == "nt":
        if path.is_file():
            subprocess.Popen(["explorer", "/select,", str(path.resolve())])
        else:
            os.startfile(str(path.resolve()))  # type: ignore[attr-defined]


class _UpdateCheckBridge(QObject):
    """Signal bridge delivering opt-in manual update check results to the Qt GUI thread."""

    finished = Signal(str, str, str)


class _ManualUpdateCheckRunnable(QRunnable):
    """Runs opt-in GitHub Releases check off the GUI thread ONLY when user clicks Check for Updates."""

    def __init__(self, bridge: _UpdateCheckBridge) -> None:
        super().__init__()
        self._bridge = bridge

    def run(self) -> None:
        from app.core.updater import check_latest_release

        res = check_latest_release()
        if shiboken6.isValid(self._bridge):
            try:
                self._bridge.finished.emit(res.status, res.message, res.release_url)
            except RuntimeError:
                pass


class MainWindow(QMainWindow):
    """Minimal Classic-Modern desktop shell with Progressive Disclosure drawers & Windows integration."""

    def __init__(
        self,
        history_store: HistoryStore | None = None,
        settings_store: SettingsStore | None = None,
        preset_store: PresetStore | None = None,
        enable_tray: bool = True,
        enable_hotkey: bool = True,
    ) -> None:
        super().__init__()
        self._history = history_store or HistoryStore()
        self._settings_store = settings_store or SettingsStore()
        self._preset_store = preset_store or PresetStore()
        self._settings: AppSettings = self._settings_store.load()
        self._theme = ThemeMode.DARK if self._settings.theme == "dark" else ThemeMode.LIGHT

        self._worker_thread: QThread | None = None
        self._worker: ConversionWorker | None = None
        self._active_row_map: list[int] = []
        self._watch_threads: list[tuple[QThread, ConversionWorker]] = []
        self._last_output_path: Path | None = None
        self._force_quit = False
        self._applying_preset = False
        self._tray: QSystemTrayIcon | None = None
        self._tray_watch_action: QAction | None = None
        self._last_applied_dwm_dark: bool | None = None
        self._last_tray_summon_ts: float = 0.0
        self._hotkey_filter: GlobalHotkeyFilter | None = None
        self._update_bridge = _UpdateCheckBridge(self)
        self._update_bridge.finished.connect(self._on_update_check_finished)

        self.watch_service = WatchFolderService(parent=self)
        self.watch_service.file_ready.connect(self._on_watch_file_ready)
        self.watch_service.status_changed.connect(self._on_watch_status_changed)

        self.setWindowTitle(APP_NAME)
        self.resize(1040, 680)
        self.setMinimumSize(860, 560)
        self.setAcceptDrops(True)

        # FIX-19: Prune stale clipboard staging files (>24h old) on startup
        prune_clipboard_staging(max_age_hours=24.0)

        ico_path = get_asset_path("logo.ico")
        if ico_path.is_file():
            self.setWindowIcon(QIcon(str(ico_path)))

        self._build_ui()
        self._setup_shortcuts()
        self._refresh_presets()
        self._refresh_history_drawer()
        self._sync_settings_ui()
        # Default Output Folder takes priority; otherwise fall back to Remember Last Output Folder
        self._apply_configured_output_dir()
        self.apply_theme(self._theme, persist=False)

        if enable_tray:
            self._setup_system_tray()
        if enable_hotkey and self._settings.global_hotkey_enabled:
            self._enable_global_hotkey(True)
        if self._settings.watch_folder_enabled and self._settings.watch_folder_input:
            self.watch_service.start(Path(self._settings.watch_folder_input))

    def _build_ui(self) -> None:
        central = QWidget()
        self.setCentralWidget(central)
        outer = QVBoxLayout(central)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        # --- Clean Minimal Top Bar ---
        top_bar = QFrame()
        top_bar.setObjectName("topHeaderBar")
        top_layout = QHBoxLayout(top_bar)
        top_layout.setContentsMargins(20, 11, 20, 11)
        top_layout.setSpacing(10)

        png_path = get_asset_path("logo.png")
        self._logo_widget = QLabel()
        self._logo_widget.setFixedSize(36, 36)
        self._logo_widget.setAlignment(Qt.AlignmentFlag.AlignCenter)
        if png_path.is_file():
            pix = QPixmap(str(png_path))
            if not pix.isNull():
                scaled = pix.scaled(
                    72,
                    72,
                    Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation,
                )
                scaled.setDevicePixelRatio(2.0)
                self._logo_widget.setPixmap(scaled)
        top_layout.addWidget(self._logo_widget)

        brand_col = QVBoxLayout()
        brand_col.setSpacing(0)
        wordmark = QLabel(APP_NAME)
        wordmark.setObjectName("brandWordmark")
        subtitle = QLabel("Offline Lossless File Converter & Multi-File Merger")
        subtitle.setObjectName("brandSubtitle")
        brand_col.addWidget(wordmark)
        brand_col.addWidget(subtitle)
        top_layout.addLayout(brand_col)

        top_layout.addStretch(1)

        self._watch_btn = QPushButton("Watch")
        self._watch_btn.setObjectName("ghostPillButton")
        self._watch_btn.setCheckable(True)
        self._watch_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._watch_btn.setAutoDefault(False)
        self._watch_btn.setDefault(False)
        self._watch_btn.setProperty("watchActive", False)
        self._watch_btn.setFixedHeight(34)
        self._watch_btn.setToolTip("Watch Folder Auto-Conversion")
        self._watch_btn.toggled.connect(lambda v: self._toggle_drawer("watch", v))
        top_layout.addWidget(self._watch_btn)

        self._history_btn = QPushButton("History")
        self._history_btn.setObjectName("ghostPillButton")
        self._history_btn.setCheckable(True)
        self._history_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._history_btn.setAutoDefault(False)
        self._history_btn.setDefault(False)
        self._history_btn.setFixedHeight(34)
        self._history_btn.setToolTip("Conversion History (Ctrl+H)")
        self._history_btn.toggled.connect(lambda v: self._toggle_drawer("history", v))
        top_layout.addWidget(self._history_btn)

        self._settings_btn = QPushButton("Settings")
        self._settings_btn.setObjectName("ghostPillButton")
        self._settings_btn.setCheckable(True)
        self._settings_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._settings_btn.setAutoDefault(False)
        self._settings_btn.setDefault(False)
        self._settings_btn.setFixedHeight(34)
        self._settings_btn.setToolTip("Settings & Windows Integration")
        self._settings_btn.toggled.connect(lambda v: self._toggle_drawer("settings", v))
        top_layout.addWidget(self._settings_btn)

        self._theme_btn = QPushButton("Dark")
        self._theme_btn.setObjectName("ghostPillButton")
        self._theme_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._theme_btn.setAutoDefault(False)
        self._theme_btn.setDefault(False)
        self._theme_btn.setFixedHeight(34)
        self._theme_btn.setToolTip("Toggle Light / Dark Theme (Ctrl+T)")
        self._theme_btn.clicked.connect(self.toggle_theme)
        top_layout.addWidget(self._theme_btn)

        outer.addWidget(top_bar)

        # --- Center DropZone / Queue + Slide-Over Drawers ---
        middle = QHBoxLayout()
        middle.setContentsMargins(0, 0, 0, 0)
        middle.setSpacing(0)

        workspace_wrap = QWidget()
        ws_layout = QVBoxLayout(workspace_wrap)
        ws_layout.setContentsMargins(20, 18, 20, 18)
        ws_layout.setSpacing(0)

        self._center_stack = QStackedWidget()
        self.drop_zone = DropZoneWidget()
        self.queue_panel = QueuePanelWidget()
        self._center_stack.addWidget(self.drop_zone)
        self._center_stack.addWidget(self.queue_panel)
        ws_layout.addWidget(self._center_stack)
        middle.addWidget(workspace_wrap, stretch=1)

        self.history_drawer = HistoryDrawerWidget()
        self.history_drawer.setVisible(False)
        middle.addWidget(self.history_drawer)

        self.watch_drawer = WatchDrawerWidget()
        self.watch_drawer.setVisible(False)
        middle.addWidget(self.watch_drawer)

        self.settings_drawer = SettingsDrawerWidget()
        self.settings_drawer.setVisible(False)
        middle.addWidget(self.settings_drawer)

        outer.addLayout(middle, stretch=1)

        # --- Minimal Bottom Action Bar + Contextual Options Popover ---
        self.action_bar = ActionBarWidget()
        outer.addWidget(self.action_bar)

        self.options_popover = OptionsPopoverDialog(self)
        self.options_popover.options_changed.connect(self._on_options_changed)

        # UX-04: Full-window frosted drag-and-drop overlay when dragging over populated window
        self._drop_overlay = QFrame(central)
        self._drop_overlay.setObjectName("dropOverlay")
        self._drop_overlay.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        ov_layout = QVBoxLayout(self._drop_overlay)
        ov_layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
        ov_title = QLabel("Drop to add to queue")
        ov_title.setObjectName("dropOverlayTitle")
        ov_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        ov_sub = QLabel("Files and folders will be appended to your current batch")
        ov_sub.setObjectName("mutedLabel")
        ov_sub.setAlignment(Qt.AlignmentFlag.AlignCenter)
        ov_layout.addWidget(ov_title)
        ov_layout.addWidget(ov_sub)
        self._drop_overlay.setVisible(False)

        # Signal wiring
        self.drop_zone.paths_dropped.connect(self.add_files_to_queue)
        self.drop_zone.browse_files_clicked.connect(self._browse_files)
        self.drop_zone.browse_folder_clicked.connect(self._browse_folder)

        self.queue_panel.add_files_clicked.connect(self._browse_files)
        self.queue_panel.add_folder_clicked.connect(self._browse_folder)
        self.queue_panel.external_paths_dropped.connect(self.add_files_to_queue)
        self.queue_panel.queue_changed.connect(self._on_queue_changed)
        self.queue_panel.queue_cleared.connect(self.action_bar.hide_banner)
        self.queue_panel.preview_requested.connect(self._open_preview)
        self.queue_panel.reveal_output_requested.connect(reveal_in_explorer)
        self.queue_panel.convert_rows_requested.connect(self._on_convert_rows_requested)
        self.queue_panel.pdf_page_range_changed.connect(self.options_popover.set_page_range)

        self.history_drawer.open_file_requested.connect(lambda p: open_path_in_os(Path(p)))
        self.history_drawer.open_folder_requested.connect(lambda p: reveal_in_explorer(Path(p)))
        self.history_drawer.clear_requested.connect(self._clear_history)
        self.history_drawer.close_requested.connect(lambda: self._history_btn.setChecked(False))

        self.watch_drawer.watch_toggled.connect(self._on_watch_drawer_toggled)
        self.watch_drawer.close_requested.connect(lambda: self._watch_btn.setChecked(False))

        self.settings_drawer.context_menu_toggled.connect(self._on_context_menu_toggled)
        self.settings_drawer.minimize_to_tray_toggled.connect(self._on_tray_setting_changed)
        self.settings_drawer.hotkey_toggled.connect(self._on_hotkey_setting_changed)
        self.settings_drawer.default_output_folder_changed.connect(self._on_default_output_folder_changed)
        self.settings_drawer.remember_output_toggled.connect(self._on_remember_output_changed)
        self.settings_drawer.max_workers_changed.connect(self._on_max_workers_changed)
        self.settings_drawer.naming_pattern_changed.connect(self._on_naming_pattern_changed)
        self.settings_drawer.save_preset_requested.connect(self._save_custom_preset)
        self.settings_drawer.check_updates_requested.connect(self._on_check_updates_clicked)
        self.settings_drawer.open_appdata_requested.connect(lambda: reveal_in_explorer(get_appdata_dir()))
        self.settings_drawer.close_requested.connect(lambda: self._settings_btn.setChecked(False))

        self.action_bar.mode_changed.connect(self._on_user_mode_changed)
        self.action_bar.format_changed.connect(self._on_user_format_changed)
        self.action_bar.preset_selected.connect(self.apply_preset)
        self.action_bar.preset_cleared.connect(self._on_preset_cleared)
        self.action_bar.options_clicked.connect(self._open_options_popover)
        self.action_bar.browse_output_clicked.connect(self._browse_output_dir)
        self.action_bar.convert_clicked.connect(self.start_conversion)
        self.action_bar.cancel_clicked.connect(self.cancel_conversion)
        self.action_bar.open_file_clicked.connect(self._open_last_output_file)
        self.action_bar.open_folder_clicked.connect(self._open_last_output_folder)
        self.action_bar.retry_failed_clicked.connect(self._retry_failed_items)

    def _setup_shortcuts(self) -> None:
        shortcuts = [
            ("Ctrl+O", self._browse_files),
            ("Ctrl+Shift+O", self._browse_folder),
            ("Ctrl+V", self.paste_from_clipboard),
            ("Delete", self.queue_panel.remove_selected),
            ("Alt+Up", self.queue_panel.move_selected_up),
            ("Alt+Down", self.queue_panel.move_selected_down),
            ("Ctrl+Return", self.start_conversion),
            ("Ctrl+H", lambda: self._history_btn.setChecked(not self._history_btn.isChecked())),
            ("Ctrl+T", self.toggle_theme),
        ]
        for seq, handler in shortcuts:
            act = QAction(self)
            act.setShortcut(QKeySequence(seq))
            act.triggered.connect(handler)
            self.addAction(act)

    def _toggle_drawer(self, name: str, visible: bool) -> None:
        drawers = {
            "history": (self._history_btn, self.history_drawer),
            "watch": (self._watch_btn, self.watch_drawer),
            "settings": (self._settings_btn, self.settings_drawer),
        }
        for key, (btn, widget) in drawers.items():
            if key == name:
                widget.setVisible(visible)
                if visible and key == "history":
                    self._refresh_history_drawer()
                elif visible and key == "settings":
                    self._sync_settings_ui()
            elif visible:
                btn.blockSignals(True)
                btn.setChecked(False)
                btn.blockSignals(False)
                widget.setVisible(False)

    def _sync_settings_ui(self) -> None:
        self.settings_drawer.load_settings(self._settings, is_context_menu_registered())
        ff_ok, _ = get_ffmpeg_status()
        ocr_ok, _ = get_ocr_status()
        self.settings_drawer.set_engine_status(
            f"Offline Engines — FFmpeg: {'Ready' if ff_ok else 'Missing'}  |  Tesseract OCR: {'Ready' if ocr_ok else 'Missing'}"
        )
        self.watch_drawer.configure(
            self._settings.watch_folder_input,
            self._settings.watch_folder_output,
            self._settings.watch_folder_target,
            self.watch_service.is_active,
        )

    def _refresh_presets(self) -> None:
        self.action_bar.set_presets(self._preset_store.all_presets())

    def _sync_convert_button_label(self) -> None:
        self.action_bar.update_convert_button_label(
            len(self.queue_panel.items),
            len(self.queue_panel.runnable_row_indices()),
        )

    def _reset_done_on_setting_change(self) -> None:
        if self._worker_thread is None:
            self.queue_panel.reset_done_items()
            self._sync_convert_button_label()

    def _on_options_changed(self) -> None:
        self.action_bar.set_options_indicator(self.options_popover.has_custom_options())
        if not self._applying_preset:
            self.action_bar.clear_preset_selection_silently()
            self._reset_done_on_setting_change()

    def _on_user_mode_changed(self, _mode: ExecutionMode) -> None:
        if not self._applying_preset:
            self.action_bar.clear_preset_selection_silently()
        self._refresh_target_formats()
        self._sync_convert_button_label()

    def _on_user_format_changed(self) -> None:
        if not self._applying_preset:
            self.action_bar.clear_preset_selection_silently()
        self._reset_done_on_setting_change()
        self._check_proactive_missing_engines(self.queue_panel.formats(), self.action_bar.selected_target())

    def _on_preset_cleared(self) -> None:
        """Reset options, mode, and naming pattern back to clean defaults when preset is cleared."""
        self._applying_preset = True
        try:
            self.options_popover.reset_defaults()
            self.action_bar.set_mode(ExecutionMode.SEPARATE)
            if self._settings.output_naming_pattern != "{name}":
                self._settings.output_naming_pattern = "{name}"
                self._settings_store.save(self._settings)
            self._refresh_target_formats()
            self._reset_done_on_setting_change()
        finally:
            self._applying_preset = False

    def apply_preset(self, preset: Preset) -> None:
        self._applying_preset = True
        try:
            mode = ExecutionMode.MERGE if preset.mode == "merge" else ExecutionMode.SEPARATE
            self.action_bar.set_mode(mode)
            self.options_popover.apply_preset_values(
                quality_preset=preset.quality_preset,
                resize_enabled=preset.resize_enabled,
                resize_unit=preset.resize_unit,
                resize_width=preset.resize_width,
                resize_height=preset.resize_height,
                resize_percent=preset.resize_percent,
                lock_aspect_ratio=preset.lock_aspect_ratio,
                video_resolution=preset.video_resolution,
                auto_ocr=preset.auto_ocr,
                force_ocr=preset.force_ocr,
                ocr_language=preset.ocr_language,
                include_source_headers=preset.include_source_headers,
                pdf_split_mode=preset.pdf_split_mode,
                pdf_split_every_n=preset.pdf_split_every_n,
                pdf_split_ranges=preset.pdf_split_ranges,
                pdf_rotate_degrees=preset.pdf_rotate_degrees,
                pdf_searchable_ocr=preset.pdf_searchable_ocr,
                pdf_target_dpi=preset.pdf_target_dpi,
                pdf_grayscale=preset.pdf_grayscale,
                pdf_strip_metadata=preset.pdf_strip_metadata,
                pdf_watermark_text=preset.pdf_watermark_text,
                pdf_add_page_numbers=preset.pdf_add_page_numbers,
                image_strip_exif=preset.image_strip_exif,
                image_quality_override=preset.image_quality_override,
                png_quantize_8bit=preset.png_quantize_8bit,
                csv_delimiter=preset.csv_delimiter,
                csv_utf8_bom=preset.csv_utf8_bom,
                json_format=preset.json_format,
            )
            if preset.output_naming_pattern:
                self._settings.output_naming_pattern = preset.output_naming_pattern
                self._settings_store.save(self._settings)
            self._refresh_target_formats()
            target_fmt = FileFormat.from_path(f"file.{preset.target_format}")
            if target_fmt is not None:
                self.action_bar.select_target(target_fmt)
            self._reset_done_on_setting_change()
        finally:
            self._applying_preset = False

    def _save_custom_preset(self, name: str) -> None:
        opts = self.options_popover.build_options(max_workers=self._settings.max_workers)
        target = self.action_bar.selected_target() or FileFormat.MD
        preset = Preset(
            name=name,
            mode=self.action_bar.mode.value,
            target_format=target.value,
            quality_preset=opts.quality_preset.value,
            resize_enabled=opts.resize_enabled,
            resize_unit=opts.resize_unit.value,
            resize_width=opts.resize_width,
            resize_height=opts.resize_height,
            resize_percent=opts.resize_percent,
            lock_aspect_ratio=opts.lock_aspect_ratio,
            video_resolution=opts.video_resolution.value,
            auto_ocr=opts.auto_ocr,
            force_ocr=opts.force_ocr,
            ocr_language=opts.ocr_language,
            include_source_headers=opts.include_source_headers,
            pdf_split_mode=opts.pdf_split_mode,
            pdf_split_every_n=opts.pdf_split_every_n,
            pdf_split_ranges=opts.pdf_split_ranges,
            pdf_rotate_degrees=opts.pdf_rotate_degrees,
            pdf_searchable_ocr=opts.pdf_searchable_ocr,
            pdf_target_dpi=opts.pdf_target_dpi,
            pdf_grayscale=opts.pdf_grayscale,
            pdf_strip_metadata=opts.pdf_strip_metadata,
            pdf_watermark_text=opts.pdf_watermark_text,
            pdf_add_page_numbers=opts.pdf_add_page_numbers,
            pdf_remove_password=opts.pdf_remove_password,
            image_strip_exif=opts.image_strip_exif,
            image_quality_override=opts.image_quality_override,
            png_quantize_8bit=opts.png_quantize_8bit,
            csv_delimiter=opts.csv_delimiter,
            csv_utf8_bom=opts.csv_utf8_bom,
            json_format=opts.json_format,
            output_naming_pattern=self._settings.output_naming_pattern,
        )
        try:
            self._preset_store.save_custom(preset)
            self._refresh_presets()
            self.action_bar.show_banner(f"Saved custom preset '{name}' to %APPDATA%.", state="success", show_open_buttons=False)
        except ValueError as exc:
            QMessageBox.warning(self, APP_NAME, str(exc))

    def _open_options_popover(self) -> None:
        self.options_popover.update_context(self.queue_panel.formats(), self.action_bar.mode)
        apply_windows_titlebar_theme(int(self.options_popover.winId()), self._theme == ThemeMode.DARK)
        self.options_popover.exec()

    def paste_from_clipboard(self) -> None:
        """Ctrl+V: ingest copied file paths, screenshots, HTML, or plain text straight into queue."""
        staged = ingest_from_qt_clipboard()
        if staged:
            self.add_files_to_queue(staged)

    def apply_theme(self, mode: ThemeMode, persist: bool = True) -> None:
        self._theme = mode
        qss = build_stylesheet(mode)
        pal = build_palette(mode)
        app = QApplication.instance()
        if isinstance(app, QApplication):
            app.setPalette(pal)
            app.setStyleSheet(qss)
        else:
            self.setPalette(pal)
            self.setStyleSheet(qss)
        self.drop_zone.set_theme_mode(mode)
        self.action_bar.sync_segment_widths()
        self._theme_btn.setText("Light" if mode == ThemeMode.DARK else "Dark")
        is_dark = mode == ThemeMode.DARK
        if self._last_applied_dwm_dark != is_dark:
            apply_windows_titlebar_theme(int(self.winId()), is_dark)
            self._last_applied_dwm_dark = is_dark
        if persist:
            self._settings.theme = mode.value
            self._settings_store.save(self._settings)

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        if hasattr(self, "_drop_overlay") and self.centralWidget() is not None:
            self._drop_overlay.setGeometry(self.centralWidget().rect().adjusted(16, 16, -16, -16))

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
            if self.queue_panel.items and hasattr(self, "_drop_overlay"):
                self._drop_overlay.setGeometry(self.centralWidget().rect().adjusted(16, 16, -16, -16))
                self._drop_overlay.raise_()
                self._drop_overlay.setVisible(True)
        else:
            event.ignore()

    def dragLeaveEvent(self, event: QDragLeaveEvent) -> None:
        if hasattr(self, "_drop_overlay"):
            self._drop_overlay.setVisible(False)
        super().dragLeaveEvent(event)

    def dropEvent(self, event: QDropEvent) -> None:
        if hasattr(self, "_drop_overlay"):
            self._drop_overlay.setVisible(False)
        if event.mimeData().hasUrls():
            raw_paths = [Path(u.toLocalFile()) for u in event.mimeData().urls() if u.isLocalFile()]
            expanded = expand_dropped_paths(raw_paths)
            if expanded:
                self.add_files_to_queue(expanded)
                event.acceptProposedAction()
                return
        event.ignore()

    def showEvent(self, event: QShowEvent) -> None:
        super().showEvent(event)
        apply_windows_titlebar_theme(int(self.winId()), self._theme == ThemeMode.DARK)

    def toggle_theme(self) -> None:
        next_mode = ThemeMode.DARK if self._theme == ThemeMode.LIGHT else ThemeMode.LIGHT
        self.apply_theme(next_mode)

    def _refresh_history_drawer(self) -> None:
        self.history_drawer.set_entries(self._history.load())

    def _clear_history(self) -> None:
        self._history.clear()
        self._refresh_history_drawer()

    def _browse_files(self) -> None:
        exts = " ".join(f"*{f.extension}" for f in FileFormat)
        paths, _ = QFileDialog.getOpenFileNames(
            self,
            "Select Files to Convert or Merge",
            "",
            f"All Supported Files ({exts});;All Files (*.*)",
        )
        if paths:
            self.add_files_to_queue([Path(p) for p in paths])

    def _browse_folder(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Select Folder to Add Supported Files")
        if folder:
            expanded = expand_dropped_paths([Path(folder)])
            if expanded:
                self.add_files_to_queue(expanded)
            else:
                QMessageBox.information(self, APP_NAME, "No supported files were found inside the selected folder.")

    def _browse_output_dir(self) -> None:
        start_dir = str(self.action_bar.output_dir) if self.action_bar.output_dir else ""
        folder = QFileDialog.getExistingDirectory(self, "Select Output Folder", start_dir)
        if folder:
            chosen = Path(folder)
            self.action_bar.set_output_dir(chosen)
            if self._settings.remember_output_dir:
                self._settings.last_output_dir = str(chosen)
                self._settings_store.save(self._settings)
            self._reset_done_on_setting_change()

    def _apply_configured_output_dir(self) -> None:
        """Apply Default Output Folder (if set & exists) or Remember Last Output Folder, else None."""
        default_dir = (self._settings.default_output_folder or "").strip()
        if default_dir:
            p = Path(default_dir)
            if p.is_dir():
                self.action_bar.set_output_dir(p)
                return
        if self._settings.remember_output_dir and self._settings.last_output_dir:
            last_dir = Path(self._settings.last_output_dir)
            if last_dir.is_dir():
                self.action_bar.set_output_dir(last_dir)
                return
        self.action_bar.set_output_dir(None)

    def _on_default_output_folder_changed(self, folder: str) -> None:
        cleaned = folder.strip()
        self._settings.default_output_folder = cleaned
        self._settings_store.save(self._settings)
        self._apply_configured_output_dir()
        self._reset_done_on_setting_change()

    def _on_remember_output_changed(self, enabled: bool) -> None:
        self._settings.remember_output_dir = enabled
        if enabled and self.action_bar.output_dir is not None:
            self._settings.last_output_dir = str(self.action_bar.output_dir)
        elif not enabled:
            self._settings.last_output_dir = ""
        self._settings_store.save(self._settings)

    def add_files_to_queue(self, paths: list[Path]) -> None:
        expanded = expand_dropped_paths(paths) if any(p.is_dir() for p in paths) else paths
        added = self.queue_panel.add_paths(expanded)
        if added > 0:
            self.action_bar.hide_banner()
            if self.action_bar.output_dir is None and self.queue_panel.items:
                self.action_bar.set_output_dir(self.queue_panel.items[0].source_path.parent)

    def _on_queue_changed(self) -> None:
        formats = self.queue_panel.formats()
        has_files = len(formats) > 0
        if not has_files:
            self.action_bar.hide_banner()
        self._center_stack.setCurrentIndex(1 if has_files else 0)
        self.options_popover.update_context(formats, self.action_bar.mode)
        self._refresh_target_formats()
        self._sync_convert_button_label()

    def _refresh_target_formats(self) -> None:
        formats = self.queue_panel.formats()
        if not formats:
            self.action_bar.set_available_targets([], has_files=False)
            return

        unique = list(dict.fromkeys(formats))
        if self.action_bar.mode == ExecutionMode.MERGE:
            targets = get_valid_merge_targets(formats)
            same_fmt = None
        else:
            targets = get_valid_single_targets(formats, include_same_format=True)
            same_fmt = unique[0] if len(unique) == 1 else None
        self.action_bar.set_available_targets(targets, has_files=True, same_format=same_fmt)
        self._check_proactive_missing_engines(formats, self.action_bar.selected_target())

    def _check_proactive_missing_engines(self, formats: list[FileFormat], target: FileFormat | None) -> None:
        """UX-07: Surface inline missing-engine pill with 1-click Copy Install Command when needed."""
        if not formats or target is None:
            self.action_bar.hide_missing_engine()
            return
        if requires_ffmpeg(formats, target, self.action_bar.mode):
            ff_ok, _ = get_ffmpeg_status()
            if not ff_ok:
                self.action_bar.show_missing_engine(
                    "FFmpeg not detected — required for video/audio conversion.",
                    "winget install --id Gyan.FFmpeg -e --accept-package-agreements --accept-source-agreements",
                )
                return
        has_img = any(f in RASTER_IMAGE_FORMATS or f in (FileFormat.HEIC, FileFormat.AVIF) for f in formats)
        if has_img and target in (FileFormat.MD, FileFormat.TXT, FileFormat.DOCX, FileFormat.HTML, FileFormat.RTF):
            ocr_ok, _ = get_ocr_status()
            if not ocr_ok:
                self.action_bar.show_missing_engine(
                    "Tesseract OCR not detected — required for image-to-text extraction.",
                    TESSERACT_INSTALL_CMD,
                )
                return
        self.action_bar.hide_missing_engine()

    def _open_preview(self, path: Path) -> None:
        cur_item = next((it for it in self.queue_panel.items if it.source_path == path.resolve()), None)
        dlg = QuickPreviewDialog(
            path,
            parent=self,
            initial_page_range=cur_item.page_range if cur_item else "",
            initial_rotations=cur_item.page_rotations if cur_item else None,
        )
        apply_windows_titlebar_theme(int(dlg.winId()), self._theme == ThemeMode.DARK)
        dlg.exec()
        if dlg.pdf_was_edited():
            self.queue_panel.set_item_page_edits(path, dlg.selected_page_range(), dlg.page_rotations())

    def _prompt_encrypted_pdf_passwords(self, paths: list[Path]) -> dict[str, str] | None:
        """Prompt in-memory for any password-protected PDFs; returns None if user cancels."""
        pdf_paths = [p for p in paths if FileFormat.from_path(p) == FileFormat.PDF]
        if not pdf_paths:
            return {}

        from app.core.converters.document import pdf_needs_password, verify_pdf_password

        passwords: dict[str, str] = {}
        for p in pdf_paths:
            if not pdf_needs_password(p):
                continue
            prompt_msg = f"'{p.name}' is password-protected.\nEnter password to decrypt in memory (never saved):"
            while True:
                dlg = QInputDialog(self)
                dlg.setWindowTitle("Unlock Encrypted PDF")
                dlg.setLabelText(prompt_msg)
                dlg.setTextEchoMode(QLineEdit.EchoMode.Password)
                dlg.setMinimumWidth(380)
                apply_windows_titlebar_theme(int(dlg.winId()), self._theme == ThemeMode.DARK)
                ok = dlg.exec() == QInputDialog.DialogCode.Accepted
                pw = dlg.textValue()
                if not ok:
                    return None
                if verify_pdf_password(p, pw):
                    passwords[str(p.resolve())] = pw
                    break
                prompt_msg = f"Incorrect password for '{p.name}'. Please try again:"
        return passwords

    def _on_convert_rows_requested(self, rows: list[int]) -> None:
        self.start_conversion(only_rows=rows)

    def start_conversion(self, only_rows: list[int] | None = None) -> None:
        if self._worker_thread is not None:
            return
        all_items = self.queue_panel.items
        target = self.action_bar.selected_target()
        if not all_items or target is None:
            return

        if only_rows is not None:
            target_rows = [r for r in dict.fromkeys(only_rows) if 0 <= r < len(all_items)]
            if not target_rows:
                return
            effective_mode = ExecutionMode.SEPARATE
            row_formats = [all_items[r].file_format for r in target_rows]
            valid_single = get_valid_single_targets(row_formats, include_same_format=True)
            if not valid_single:
                return
            if target not in valid_single:
                target = valid_single[0]
        elif self.action_bar.mode == ExecutionMode.MERGE:
            effective_mode = ExecutionMode.MERGE
            target_rows = list(range(len(all_items)))
        else:
            effective_mode = ExecutionMode.SEPARATE
            runnable = self.queue_panel.runnable_row_indices()
            target_rows = runnable if runnable else list(range(len(all_items)))

        selected_paths = [all_items[r].source_path for r in target_rows]
        selected_formats = [all_items[r].file_format for r in target_rows]

        if requires_ffmpeg(selected_formats, target, effective_mode):
            available, guidance = get_ffmpeg_status()
            if not available:
                QMessageBox.warning(self, "FFmpeg Required for Media Conversion", guidance)
                return

        passwords = self._prompt_encrypted_pdf_passwords(selected_paths)
        if passwords is None:
            return

        opts = self.options_popover.build_options(max_workers=self._settings.max_workers)
        opts.per_file_page_ranges = self.queue_panel.per_file_page_ranges()
        opts.pdf_page_rotations = self.queue_panel.per_file_page_rotations()
        opts.output_naming_pattern = self._settings.output_naming_pattern or "{name}"
        if not opts.page_range:
            opts.page_range = self.queue_panel.first_inline_page_range()
        opts.pdf_passwords = passwords

        out_dir = self.action_bar.output_dir or selected_paths[0].parent
        custom_merged = self.action_bar.merged_filename() if effective_mode == ExecutionMode.MERGE else ""
        merged_stem = custom_merged or (f"{selected_paths[0].stem}_merged" if len(selected_paths) > 1 else selected_paths[0].stem)
        job = ConversionJob(
            items=selected_paths,
            target_format=target,
            output_dir=out_dir,
            mode=effective_mode,
            merged_filename=merged_stem,
            options=opts,
        )

        self._active_row_map = list(target_rows)
        self.action_bar.hide_banner()
        self.queue_panel.reset_statuses(rows=target_rows)
        self.queue_panel.set_busy(True)
        self.action_bar.set_running(True)

        thread = QThread(self)
        worker = ConversionWorker(job)
        worker.moveToThread(thread)

        thread.started.connect(worker.run)
        worker.item_progress.connect(self._on_worker_item_progress)
        worker.item_finished.connect(self._on_item_finished)
        worker.batch_finished.connect(self._on_batch_finished)
        worker.batch_finished.connect(thread.quit)
        thread.finished.connect(worker.deleteLater)
        thread.finished.connect(thread.deleteLater)
        thread.finished.connect(self._cleanup_worker_refs)

        self._worker_thread = thread
        self._worker = worker
        thread.start()

    def cancel_conversion(self) -> None:
        if self._worker is not None:
            self._worker.cancel()

    def _on_worker_item_progress(self, worker_idx: int, percent: int, stage: str) -> None:
        queue_row = self._active_row_map[worker_idx] if 0 <= worker_idx < len(self._active_row_map) else worker_idx
        self.queue_panel.update_item_progress(queue_row, percent, stage)

    def _on_item_finished(self, worker_idx: int, result: ConversionResult) -> None:
        queue_row = self._active_row_map[worker_idx] if 0 <= worker_idx < len(self._active_row_map) else worker_idx
        self.queue_panel.mark_item_finished(
            queue_row,
            result.success,
            result.error_message,
            output_path=result.output_path,
            input_bytes=result.input_bytes,
            output_bytes=result.output_bytes,
        )
        self._sync_convert_button_label()

    def _retry_failed_items(self) -> None:
        """UX-01: Keep only failed queue items and re-run conversion immediately."""
        failed = self.queue_panel.failed_paths()
        if not failed:
            return
        self.queue_panel.keep_only_paths(failed)
        self.start_conversion()

    def _on_batch_finished(self, summary: BatchSummary) -> None:
        self.queue_panel.set_busy(False)
        self.action_bar.set_running(False)

        if summary.cancelled:
            self.queue_panel.mark_rows_cancelled(self._active_row_map)
            self._sync_convert_button_label()
            self.action_bar.show_banner("Operation cancelled.", state="warning", show_open_buttons=False)
            return

        self._sync_convert_button_label()

        if summary.outputs:
            self._last_output_path = summary.outputs[0]
            target_label = self._last_output_path.suffix.lstrip(".").upper()
            self._history.append(
                mode=summary.mode.value,
                input_count=summary.total_inputs,
                target_format=target_label,
                output_path=self._last_output_path,
                status="Done" if summary.failed == 0 else "Partial",
            )
            if self.history_drawer.isVisible():
                self._refresh_history_drawer()

            badge = summary.fidelity_badge or f"Completed in {summary.elapsed_seconds:.2f}s"
            fail_note = f"  |  {summary.failed} failed" if summary.failed > 0 else ""
            msg = f"{badge}  ({summary.elapsed_seconds:.2f}s){fail_note}"
            state = "success" if summary.failed == 0 else "warning"
            self.action_bar.show_banner(
                msg,
                state=state,
                show_open_buttons=True,
                show_retry=(summary.failed > 0 and summary.mode == ExecutionMode.SEPARATE),
            )
        else:
            err_detail = summary.errors[0][1] if summary.errors else "Conversion failed."
            self.action_bar.show_banner(
                f"Error: {err_detail}",
                state="error",
                show_open_buttons=False,
                show_retry=(summary.mode == ExecutionMode.SEPARATE and bool(self.queue_panel.failed_paths())),
            )

    def _cleanup_worker_refs(self) -> None:
        self._worker = None
        self._worker_thread = None
        self._active_row_map = []

    def _open_last_output_file(self) -> None:
        if self._last_output_path is not None:
            open_path_in_os(self._last_output_path)

    def _open_last_output_folder(self) -> None:
        if self._last_output_path is not None:
            reveal_in_explorer(self._last_output_path)

    # --- Watch Folder Background Automation ---
    def _on_watch_drawer_toggled(self, active: bool, in_dir: str, out_dir: str, target_fmt: FileFormat) -> None:
        self._settings.watch_folder_input = in_dir
        self._settings.watch_folder_output = out_dir
        self._settings.watch_folder_target = target_fmt.value
        if active:
            if not in_dir:
                self.watch_drawer.set_status(False, "Select an input folder first.")
                return
            started = self.watch_service.start(Path(in_dir))
            self._settings.watch_folder_enabled = started
        else:
            self.watch_service.stop()
            self._settings.watch_folder_enabled = False
        self._settings_store.save(self._settings)

    def _make_watch_dot_icon(self) -> QIcon:
        pix = QPixmap(16, 16)
        pix.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pix)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        dot_color = QColor("#4CC38A") if self._theme == ThemeMode.DARK else QColor("#2E9E66")
        painter.setBrush(dot_color)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.drawEllipse(4, 4, 8, 8)
        painter.end()
        pix.setDevicePixelRatio(2.0)
        return QIcon(pix)

    def _on_watch_status_changed(self, active: bool, text: str) -> None:
        self.watch_drawer.set_status(active, text)
        self._watch_btn.setProperty("watchActive", active)
        self._watch_btn.style().unpolish(self._watch_btn)
        self._watch_btn.style().polish(self._watch_btn)
        if active:
            self._watch_btn.setIcon(self._make_watch_dot_icon())
            self._watch_btn.setIconSize(QSize(8, 8))
        else:
            self._watch_btn.setIcon(QIcon())
        if self._tray_watch_action is not None:
            self._tray_watch_action.setText(f"Watch Folder: {'On' if active else 'Off'}")

    def _on_watch_file_ready(self, path: Path) -> None:
        target = self.watch_drawer.target_format
        out_dir = Path(self.watch_drawer.output_dir) if self.watch_drawer.output_dir else (path.parent / "converted")
        job = ConversionJob(
            items=[path],
            target_format=target,
            output_dir=out_dir,
            mode=ExecutionMode.SEPARATE,
            options=ConversionOptions(auto_ocr=True),
        )
        thread = QThread(self)
        worker = ConversionWorker(job)
        worker.moveToThread(thread)
        thread.started.connect(worker.run)

        def _done(summary: BatchSummary, src_name: str = path.name) -> None:
            if summary.outputs:
                # FIX-18: Mark watch-folder outputs as seen so same-folder output never re-triggers
                for out_p in summary.outputs:
                    self.watch_service.mark_seen(out_p)
                self.watch_drawer.append_activity(f"Converted: {src_name} → {summary.outputs[0].name}")
                self._history.append("watch", 1, target.label, summary.outputs[0], "Done")
            else:
                err = summary.errors[0][1] if summary.errors else "Failed"
                self.watch_drawer.append_activity(f"Failed: {src_name} ({err})")
            thread.quit()

        pair = (thread, worker)

        def _prune_watch_pair() -> None:
            if pair in self._watch_threads:
                self._watch_threads.remove(pair)

        worker.batch_finished.connect(_done)
        thread.finished.connect(_prune_watch_pair)
        thread.finished.connect(worker.deleteLater)
        thread.finished.connect(thread.deleteLater)
        self._watch_threads.append(pair)
        thread.start()

    # --- Settings, System Tray & Global Hotkey ---
    def _on_context_menu_toggled(self, enabled: bool) -> None:
        ok, msg = register_context_menu() if enabled else unregister_context_menu()
        self._settings.context_menu_registered = enabled and ok
        self._settings_store.save(self._settings)
        self.action_bar.show_banner(msg, state="success" if ok else "warning", show_open_buttons=False)

    def _on_tray_setting_changed(self, enabled: bool) -> None:
        self._settings.minimize_to_tray = enabled
        self._settings_store.save(self._settings)

    def _on_hotkey_setting_changed(self, enabled: bool) -> None:
        self._settings.global_hotkey_enabled = enabled
        self._settings_store.save(self._settings)
        self._enable_global_hotkey(enabled)

    def _on_max_workers_changed(self, val: int) -> None:
        self._settings.max_workers = max(1, min(4, val))
        self._settings_store.save(self._settings)

    def _on_naming_pattern_changed(self, pattern: str) -> None:
        self._settings.output_naming_pattern = pattern or "{name}"
        self._settings_store.save(self._settings)

    def _on_check_updates_clicked(self) -> None:
        """Manual opt-in Check for Updates (zero background calls)."""
        self.settings_drawer.set_update_checking()
        QThreadPool.globalInstance().start(_ManualUpdateCheckRunnable(self._update_bridge))

    def _on_update_check_finished(self, status: str, message: str, url: str) -> None:
        if shiboken6.isValid(self) and shiboken6.isValid(self.settings_drawer):
            self.settings_drawer.set_update_status(status, message, url)

    def _setup_system_tray(self) -> None:
        if not QSystemTrayIcon.isSystemTrayAvailable():
            return
        ico_path = get_asset_path("logo.ico")
        icon = QIcon(str(ico_path)) if ico_path.is_file() else self.windowIcon()
        tray = QSystemTrayIcon(icon, self)
        tray.setToolTip(f"{APP_NAME} (Ctrl+Shift+N)")

        menu = QMenu(self)
        open_act = menu.addAction(f"Open {APP_NAME}")
        open_act.triggered.connect(self.summon_window)

        self._tray_watch_action = menu.addAction("Watch Folder: Off")
        self._tray_watch_action.triggered.connect(self._toggle_watch_from_tray)

        menu.addSeparator()
        quit_act = menu.addAction("Quit")
        quit_act.triggered.connect(self.quit_application)

        tray.setContextMenu(menu)
        tray.activated.connect(self._on_tray_activated)
        tray.show()
        self._tray = tray

    def _on_tray_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        """Restore window immediately on single left-click or double-click with rapid-trigger guard."""
        if reason not in (
            QSystemTrayIcon.ActivationReason.Trigger,
            QSystemTrayIcon.ActivationReason.DoubleClick,
        ):
            return
        now = time.monotonic()
        if (now - self._last_tray_summon_ts) < 0.25:
            return
        self._last_tray_summon_ts = now
        self.summon_window()

    def _toggle_watch_from_tray(self) -> None:
        if self.watch_service.is_active:
            self.watch_service.stop()
        elif self._settings.watch_folder_input:
            self.watch_service.start(Path(self._settings.watch_folder_input))
        else:
            self.summon_window()
            self._watch_btn.setChecked(True)

    def _enable_global_hotkey(self, enable: bool) -> None:
        app = QApplication.instance()
        if not isinstance(app, QApplication):
            return
        if enable:
            if self._hotkey_filter is None:
                self._hotkey_filter = GlobalHotkeyFilter(self.summon_window)
                app.installNativeEventFilter(self._hotkey_filter)
            self._hotkey_filter.register()
        elif self._hotkey_filter is not None:
            self._hotkey_filter.unregister()
            app.removeNativeEventFilter(self._hotkey_filter)
            self._hotkey_filter = None

    def summon_window(self) -> None:
        """Instant window restore from tray/hotkey with zero blocking disk, registry, or QSS work."""
        state = self.windowState()
        if state & Qt.WindowState.WindowMinimized:
            self.setWindowState((state & ~Qt.WindowState.WindowMinimized) | Qt.WindowState.WindowActive)
            self.showNormal()
        elif not self.isVisible():
            self.show()
        self.raise_()
        self.activateWindow()

    def quit_application(self) -> None:
        self._force_quit = True
        self.close()
        app = QApplication.instance()
        if isinstance(app, QApplication):
            app.quit()

    def closeEvent(self, event: QCloseEvent) -> None:
        if (
            not self._force_quit
            and self._settings.minimize_to_tray
            and self._tray is not None
            and self._tray.isVisible()
        ):
            self.hide()
            event.ignore()
            return

        self.watch_service.stop()
        self._enable_global_hotkey(False)
        if self._tray is not None:
            self._tray.hide()
        if self._worker is not None:
            self._worker.cancel()
        if self._worker_thread is not None and self._worker_thread.isRunning():
            self._worker_thread.quit()
            self._worker_thread.wait(3000)
        for t, w in self._watch_threads:
            w.cancel()
            if t.isRunning():
                t.quit()
                t.wait(2000)
        # Ensure zero orphan FFmpeg/Tesseract subprocesses remain after exit
        ocr_mod = sys.modules.get("app.core.ocr_engine")
        if ocr_mod is not None and hasattr(ocr_mod, "terminate_active_subprocesses"):
            ocr_mod.terminate_active_subprocesses()
        media_mod = sys.modules.get("app.core.converters.media")
        if media_mod is not None and hasattr(media_mod, "terminate_active_subprocesses"):
            media_mod.terminate_active_subprocesses()
        super().closeEvent(event)
