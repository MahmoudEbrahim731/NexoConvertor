"""Targeted UI regression tests for v1.1.0 layout, Quick Presets reset, drawers, and History cards."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, QtMsgType, qInstallMessageHandler
from PySide6.QtWidgets import QApplication, QLabel, QLineEdit, QPushButton, QScrollArea, QSpinBox

from app.core.history import HistoryStore
from app.core.models import ExecutionMode, HistoryEntry, QualityPreset
from app.core.settings import BUILTIN_PRESETS, PresetStore, SettingsStore
from app.ui.main_window import MainWindow
from app.ui.theme import ThemeMode
from app.ui.widgets.action_bar import _PRESET_PLACEHOLDER, _PRESET_RESET_LABEL


def _make_window(tmp_path: Path) -> MainWindow:
    return MainWindow(
        history_store=HistoryStore(tmp_path / "history.json"),
        settings_store=SettingsStore(tmp_path / "settings.json"),
        preset_store=PresetStore(tmp_path / "presets.json"),
        enable_tray=False,
        enable_hotkey=False,
    )


def test_quick_presets_deselect_reset_and_silent_manual_override(qapp_session, tmp_path: Path) -> None:
    """Selecting index 0 resets active preset; manual edits silently clear combo without wiping edits."""
    win = _make_window(tmp_path)
    combo = win.action_bar._preset_combo

    # 1. Select built-in preset #1 ("Merge PDFs -> Single Markdown")
    assert combo.count() >= 4
    combo.setCurrentIndex(1)
    win.action_bar._on_preset_activated(1)
    assert win.action_bar.mode == ExecutionMode.MERGE
    assert combo.currentIndex() == 1
    assert win.action_bar._active_preset is not None

    # Opening popup when preset active updates index 0 to "None — Reset to Defaults"
    combo.showPopup()
    assert combo.itemText(0) == _PRESET_RESET_LABEL
    combo.hidePopup()

    # 2. Selecting index 0 clears preset and resets mode & options to clean defaults
    combo.setCurrentIndex(0)
    win.action_bar._on_preset_activated(0)
    assert win.action_bar.mode == ExecutionMode.SEPARATE
    assert win.action_bar._active_preset is None
    assert combo.itemText(0) == _PRESET_PLACEHOLDER

    # 3. Select built-in preset #2 ("Resize & Compress Images -> WebP"), then manually edit an option
    combo.setCurrentIndex(2)
    win.action_bar._on_preset_activated(2)
    assert win.options_popover.build_options().quality_preset == QualityPreset.BALANCED
    assert combo.currentIndex() == 2

    # User manually toggles Include Source File Headers -> combo resets silently, manual edit preserved!
    win.options_popover._headers_cb.setChecked(True)
    assert combo.currentIndex() == 0
    assert win.action_bar._active_preset is None
    assert win.options_popover.build_options().include_source_headers is True
    assert win.options_popover.build_options().quality_preset == QualityPreset.BALANCED

    win.close()


def test_quick_presets_popup_width_and_segmented_button_padding(qapp_session, tmp_path: Path) -> None:
    """Quick Presets popup uses ElideNone and fits widest label; Merge button has comfortable width."""
    win = _make_window(tmp_path)
    combo = win.action_bar._preset_combo
    assert combo.view().textElideMode() == Qt.TextElideMode.ElideNone

    fm = combo.fontMetrics()
    widest = max(fm.horizontalAdvance(p.name) for p in BUILTIN_PRESETS)
    assert combo.view().minimumWidth() >= widest + 40

    # Segmented control buttons & container have ample bold-font horizontal margin in Light & Dark modes
    from PySide6.QtGui import QFont, QFontMetrics

    win.show()
    for mode in (ThemeMode.LIGHT, ThemeMode.DARK):
        win.apply_theme(mode, persist=False)
        win.action_bar.set_mode(ExecutionMode.MERGE)
        QApplication.processEvents()
        for btn in (win.action_bar._separate_btn, win.action_bar._merge_btn):
            bf = QFont(btn.font())
            bf.setWeight(QFont.Weight.Bold)
            bold_w = max(
                QFontMetrics(bf).horizontalAdvance(btn.text()),
                QFontMetrics(bf).boundingRect(btn.text()).width(),
            )
            assert btn.minimumWidth() >= bold_w + 56
            assert btn.width() >= bold_w + 56
        assert win.action_bar._seg_frame.minimumWidth() >= (
            win.action_bar._separate_btn.minimumWidth() + win.action_bar._merge_btn.minimumWidth() + 10
        )

    # Format combo uses ClickFocus so it doesn't grab harsh startup focus outline
    assert win.action_bar._format_combo.focusPolicy() == Qt.FocusPolicy.ClickFocus

    win.close()


def test_settings_drawer_scrollable_and_no_squished_controls_at_min_size(qapp_session, tmp_path: Path) -> None:
    """At minimum window size (860x560), SettingsDrawer scrolls cleanly with all inputs >= 34px tall."""
    win = _make_window(tmp_path)
    win.resize(860, 560)
    win.show()
    win._settings_btn.setChecked(True)
    QApplication.processEvents()

    drawer = win.settings_drawer
    assert drawer.isVisible()
    scroll_areas = drawer.findChildren(QScrollArea)
    assert len(scroll_areas) >= 1
    assert scroll_areas[0].widgetResizable() is True

    for cls in (QLineEdit, QSpinBox, QPushButton):
        for widget in drawer.findChildren(cls):
            if widget.isVisible() and widget.objectName() not in ("rowIconButton", "qt_spinbox_lineedit"):
                assert widget.height() >= 34, f"Control '{widget.text() if hasattr(widget, 'text') else widget}' squished to {widget.height()}px"

    win.close()


def test_history_drawer_long_filename_unclipped_and_drop_zone_v110_formats(qapp_session, tmp_path: Path) -> None:
    """History cards elide long filenames cleanly without clipping and DropZone lists v1.1.0 formats."""
    qt_warnings: list[str] = []

    def _msg_handler(msg_type, _ctx, message) -> None:
        if msg_type in (QtMsgType.QtWarningMsg, QtMsgType.QtCriticalMsg):
            if "Could not parse stylesheet" in message or "Unknown property" in message:
                qt_warnings.append(message)

    prev = qInstallMessageHandler(_msg_handler)
    try:
        win = _make_window(tmp_path)
        win.apply_theme(ThemeMode.LIGHT, persist=False)
        win.apply_theme(ThemeMode.DARK, persist=False)
        assert qt_warnings == [], f"QSS warnings: {qt_warnings}"

        # DropZone legend includes all v1.1.0 formats
        legend_texts = " ".join(lbl.text() for lbl in win.drop_zone.findChildren(QLabel))
        for fmt_token in ("EPUB", "HEIC", "AVIF", "SVG"):
            assert fmt_token in legend_texts

        # History drawer handles long filename without clipping
        long_path = str(tmp_path / "Lec 9 - Quantitive Analysis - FCD_merged.md")
        win._history_btn.setChecked(True)
        win.history_drawer.set_entries(
            [
                HistoryEntry(
                    timestamp="2026-12-29 22:00:00",
                    mode="merge",
                    input_count=3,
                    target_format="MD",
                    output_path=long_path,
                    status="Done",
                )
            ]
        )
        win.show()
        QApplication.processEvents()

        item = win.history_drawer._list.item(0)
        assert item is not None
        assert item.sizeHint().height() >= 82
        card = win.history_drawer._list.itemWidget(item)
        assert card is not None
        name_lbl = card.findChild(QLabel, "queueFileName")
        assert name_lbl is not None
        assert "Lec 9 - Quantitive Analysis - FCD_merged.md" in name_lbl.toolTip()

        win.close()
    finally:
        qInstallMessageHandler(prev)


def test_default_output_folder_persistence_override_and_clear_fallback(qapp_session, tmp_path: Path) -> None:
    """DEFAULT OUTPUT FOLDER persists, pre-fills startup Output, allows per-batch override, and falls back on Clear."""
    import json

    settings_file = tmp_path / "settings.json"
    # Backward compatibility: legacy JSON without default_output_folder key
    settings_file.write_text(json.dumps({"theme": "dark"}), encoding="utf-8")
    store = SettingsStore(settings_file)
    assert store.load().default_output_folder == ""

    default_dir = tmp_path / "default_out"
    default_dir.mkdir()
    override_dir = tmp_path / "temp_override"
    override_dir.mkdir()

    win = MainWindow(
        history_store=HistoryStore(tmp_path / "history.json"),
        settings_store=store,
        preset_store=PresetStore(tmp_path / "presets.json"),
        enable_tray=False,
        enable_hotkey=False,
    )
    assert win.action_bar.output_dir is None

    # Setting default_output_folder persists and updates Action Bar immediately
    win._on_default_output_folder_changed(str(default_dir))
    assert store.load().default_output_folder == str(default_dir)
    assert win.action_bar.output_dir == default_dir

    # Temporary per-batch override via bottom Action Bar does NOT overwrite saved default_output_folder
    win.action_bar.set_output_dir(override_dir)
    assert win.action_bar.output_dir == override_dir
    assert store.load().default_output_folder == str(default_dir)
    win.close()

    # Next launch restores default_output_folder into Action Bar automatically
    win2 = MainWindow(
        history_store=HistoryStore(tmp_path / "history.json"),
        settings_store=store,
        preset_store=PresetStore(tmp_path / "presets.json"),
        enable_tray=False,
        enable_hotkey=False,
    )
    assert win2.action_bar.output_dir == default_dir
    assert win2.settings_drawer._default_out_edit.text() == str(default_dir)

    # Clicking Clear resets to "" and falls back to None ("Same folder as source file(s)")
    win2.settings_drawer._on_clear_default_output()
    assert store.load().default_output_folder == ""
    assert win2.action_bar.output_dir is None
    win2.close()


def test_spinbox_arrows_qss_and_hkcu_context_menu_payload(monkeypatch, tmp_path: Path) -> None:
    """QSpinBox arrows reference existing Light/Dark SVGs and HKCU entries match NexoConvertor.iss."""
    import sys

    from app.config import get_asset_path
    from app.core.win_integration import _build_context_menu_entries
    from app.ui.theme import build_stylesheet

    for mode, suffix in ((ThemeMode.LIGHT, "light"), (ThemeMode.DARK, "dark")):
        up_svg = get_asset_path(f"icons/chevron_up_{suffix}.svg")
        down_svg = get_asset_path(f"icons/chevron_down_{suffix}.svg")
        assert up_svg.is_file() and down_svg.is_file()
        qss = build_stylesheet(mode)
        assert "QSpinBox::up-arrow" in qss
        assert "QSpinBox::down-arrow" in qss
        assert up_svg.as_posix() in qss
        assert down_svg.as_posix() in qss

    fake_exe = tmp_path / "NexoConvertor.exe"
    fake_exe.write_bytes(b"MZ")
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(fake_exe))

    entries = _build_context_menu_entries()
    file_entry = next(e for e in entries if e[0] == r"Software\Classes\*\shell\NexoConvertor")
    shell_key, values, cmd_key, launch_cmd = file_entry
    assert values[""] == "Convert with NexoConvertor"
    assert values["MultiSelectModel"] == "Player"
    assert values["Icon"] == f'"{fake_exe.resolve()}",0'
    assert cmd_key == r"Software\Classes\*\shell\NexoConvertor\command"
    assert launch_cmd == f'"{fake_exe.resolve()}" "%1"'

