"""Targeted pytest suite for smart queue-state conversion, Convert (N) feedback & context menu actions."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QEventLoop, QTimer
from PySide6.QtWidgets import QApplication

from app.core.history import HistoryStore
from app.core.models import ExecutionMode, FileFormat, ItemStatus
from app.core.settings import PresetStore, SettingsStore
from app.ui.main_window import MainWindow


def _make_window(tmp_path: Path) -> MainWindow:
    return MainWindow(
        history_store=HistoryStore(tmp_path / "history.json"),
        settings_store=SettingsStore(tmp_path / "settings.json"),
        preset_store=PresetStore(tmp_path / "presets.json"),
        enable_tray=False,
        enable_hotkey=False,
    )


def _run_conversion_and_wait(win: MainWindow, trigger_fn, timeout_ms: int = 10000) -> None:
    """Invoke a conversion trigger on MainWindow and wait cleanly for the QThread worker to finish."""
    loop = QEventLoop()
    QTimer.singleShot(timeout_ms, loop.quit)
    trigger_fn()
    thread = win._worker_thread
    if thread is not None and thread.isRunning():
        thread.finished.connect(loop.quit)
        loop.exec()
    QApplication.processEvents()
    assert win._worker_thread is None


def test_separate_mode_mixed_done_and_pending_only_converts_new_items(qapp_session, tmp_path: Path) -> None:
    """Adding new files after a Separate-mode run shows 'Convert (N)' and converts ONLY the pending items."""
    out_dir = tmp_path / "out"
    out_dir.mkdir()
    a_txt = tmp_path / "alpha.txt"
    b_txt = tmp_path / "beta.txt"
    a_txt.write_text("Alpha content line\n", encoding="utf-8")
    b_txt.write_text("Beta content line\n", encoding="utf-8")

    win = _make_window(tmp_path)
    win.action_bar.set_output_dir(out_dir)
    win.add_files_to_queue([a_txt])
    assert win.action_bar.select_target(FileFormat.MD)
    assert win.action_bar._convert_btn.text() == "Convert"

    # First conversion: converts alpha.txt -> alpha.md
    _run_conversion_and_wait(win, win.start_conversion)
    assert win.queue_panel.items[0].status == ItemStatus.DONE
    alpha_out = win.queue_panel.items[0].output_path
    assert alpha_out is not None and alpha_out.is_file()
    assert win.action_bar._convert_btn.text() == "Convert"

    # Add beta.txt without clicking Clear -> button updates to 'Convert (1)'
    win.add_files_to_queue([b_txt])
    assert win.queue_panel.items[0].status == ItemStatus.DONE
    assert win.queue_panel.items[1].status == ItemStatus.PENDING
    assert win.action_bar._convert_btn.text() == "Convert (1)"

    # Click Convert -> ONLY beta.txt runs; alpha.txt stays Done with original output untouched (no alpha (1).md!)
    _run_conversion_and_wait(win, win.start_conversion)
    assert win.queue_panel.items[0].status == ItemStatus.DONE
    assert win.queue_panel.items[0].output_path == alpha_out
    assert win.queue_panel.items[1].status == ItemStatus.DONE
    beta_out = win.queue_panel.items[1].output_path
    assert beta_out is not None and beta_out.name == "beta.md"
    assert not (out_dir / "alpha (1).md").exists()
    assert win.action_bar._convert_btn.text() == "Convert"

    win.quit_application()


def test_changing_format_or_options_resets_done_items_to_pending(qapp_session, tmp_path: Path) -> None:
    """Changing Target Format, Output folder, or Conversion Options resets Done items back to Pending."""
    out_dir = tmp_path / "out"
    out_dir.mkdir()
    a_txt = tmp_path / "doc.txt"
    a_txt.write_text("Hello world\n", encoding="utf-8")

    win = _make_window(tmp_path)
    win.action_bar.set_output_dir(out_dir)
    win.add_files_to_queue([a_txt])
    assert win.action_bar.select_target(FileFormat.MD)

    _run_conversion_and_wait(win, win.start_conversion)
    assert win.queue_panel.items[0].status == ItemStatus.DONE

    # 1. Change target Format -> resets Done item to Pending
    assert win.action_bar.select_target(FileFormat.HTML)
    win._on_user_format_changed()
    assert win.queue_panel.items[0].status == ItemStatus.PENDING
    assert win.action_bar._convert_btn.text() == "Convert"

    # Re-convert to HTML -> Done again
    _run_conversion_and_wait(win, win.start_conversion)
    assert win.queue_panel.items[0].status == ItemStatus.DONE

    # 2. Change Conversion Options -> resets Done item to Pending
    win.options_popover._headers_cb.setChecked(True)
    assert win.queue_panel.items[0].status == ItemStatus.PENDING

    win.quit_application()


def test_all_done_queue_re_converts_all_items_on_convert(qapp_session, tmp_path: Path) -> None:
    """When ALL items are already Done, clicking Convert resets and re-converts all of them cleanly."""
    out_dir = tmp_path / "out"
    out_dir.mkdir()
    a_txt = tmp_path / "one.txt"
    b_txt = tmp_path / "two.txt"
    a_txt.write_text("One\n", encoding="utf-8")
    b_txt.write_text("Two\n", encoding="utf-8")

    win = _make_window(tmp_path)
    win.action_bar.set_output_dir(out_dir)
    win.add_files_to_queue([a_txt, b_txt])
    assert win.action_bar.select_target(FileFormat.MD)

    _run_conversion_and_wait(win, win.start_conversion)
    assert all(it.status == ItemStatus.DONE for it in win.queue_panel.items)
    first_outs = [it.output_path for it in win.queue_panel.items]
    assert all(p is not None and p.is_file() for p in first_outs)
    assert win.action_bar._convert_btn.text() == "Convert"

    # Second Convert on all-Done queue re-runs BOTH items (safe auto-increment creates new output files)
    _run_conversion_and_wait(win, win.start_conversion)
    assert all(it.status == ItemStatus.DONE for it in win.queue_panel.items)
    second_outs = [it.output_path for it in win.queue_panel.items]
    assert all(p is not None and p.is_file() for p in second_outs)
    assert second_outs[0] != first_outs[0] and second_outs[1] != first_outs[1]
    assert len(list(out_dir.glob("one*.md"))) == 2
    assert len(list(out_dir.glob("two*.md"))) == 2

    win.quit_application()


def test_merge_mode_always_merges_all_queued_items_in_order(qapp_session, tmp_path: Path) -> None:
    """In Merge into Single File mode, even if item 0 is Done, all queued items merge in exact order."""
    out_dir = tmp_path / "out"
    out_dir.mkdir()
    a_txt = tmp_path / "first.txt"
    b_txt = tmp_path / "second.txt"
    a_txt.write_text("FIRST_MARKER_ALPHA\n", encoding="utf-8")
    b_txt.write_text("SECOND_MARKER_OMEGA\n", encoding="utf-8")

    win = _make_window(tmp_path)
    win.action_bar.set_output_dir(out_dir)
    win.add_files_to_queue([a_txt])
    assert win.action_bar.select_target(FileFormat.MD)

    # Convert first.txt separately so it is Done
    _run_conversion_and_wait(win, win.start_conversion)
    assert win.queue_panel.items[0].status == ItemStatus.DONE

    # Add second.txt and switch to Merge mode
    win.add_files_to_queue([b_txt])
    win.action_bar.set_mode(ExecutionMode.MERGE)
    win._on_user_mode_changed(ExecutionMode.MERGE)
    assert win.action_bar._convert_btn.text() == "Merge & Convert"
    assert win.action_bar.select_target(FileFormat.MD)

    _run_conversion_and_wait(win, win.start_conversion)
    merged_md = out_dir / "first_merged.md"
    assert merged_md.is_file()
    text = merged_md.read_text(encoding="utf-8")
    assert "FIRST_MARKER_ALPHA" in text and "SECOND_MARKER_OMEGA" in text
    assert text.index("FIRST_MARKER_ALPHA") < text.index("SECOND_MARKER_OMEGA")

    win.quit_application()


def test_queue_context_menu_convert_single_item_and_clear_completed(qapp_session, tmp_path: Path) -> None:
    """Context menu provides Convert/Re-convert This File and Clear Completed with proper enabled state."""
    out_dir = tmp_path / "out"
    out_dir.mkdir()
    a_txt = tmp_path / "a.txt"
    b_txt = tmp_path / "b.txt"
    c_txt = tmp_path / "c.txt"
    a_txt.write_text("File A\n", encoding="utf-8")
    b_txt.write_text("File B\n", encoding="utf-8")
    c_txt.write_text("File C\n", encoding="utf-8")

    win = _make_window(tmp_path)
    win.action_bar.set_output_dir(out_dir)
    win.add_files_to_queue([a_txt, b_txt, c_txt])
    assert win.action_bar.select_target(FileFormat.MD)

    # On Pending row 1 with 0 completed: 'Convert This File' enabled, 'Clear Completed' disabled
    menu_pending = win.queue_panel.build_context_menu(1)
    actions_p = {a.text(): a for a in menu_pending.actions() if not a.isSeparator()}
    assert "Convert This File" in actions_p and actions_p["Convert This File"].isEnabled()
    assert "Clear Completed" in actions_p and not actions_p["Clear Completed"].isEnabled()

    # Trigger 'Convert This File' on row 1 (b.txt) ONLY -> a.txt and c.txt must remain Pending!
    _run_conversion_and_wait(win, actions_p["Convert This File"].trigger)
    assert win.queue_panel.items[0].status == ItemStatus.PENDING
    assert win.queue_panel.items[1].status == ItemStatus.DONE
    assert win.queue_panel.items[2].status == ItemStatus.PENDING
    assert (out_dir / "b.md").is_file()
    assert not (out_dir / "a.md").exists() and not (out_dir / "c.md").exists()
    assert win.action_bar._convert_btn.text() == "Convert (2)"

    # On Done row 1: label switches to 'Re-convert This File' and 'Clear Completed' is now enabled
    menu_done = win.queue_panel.build_context_menu(1)
    actions_d = {a.text(): a for a in menu_done.actions() if not a.isSeparator()}
    assert "Re-convert This File" in actions_d and actions_d["Re-convert This File"].isEnabled()
    assert "Clear Completed" in actions_d and actions_d["Clear Completed"].isEnabled()

    # Trigger 'Clear Completed' -> removes only b.txt, keeps a.txt and c.txt intact
    actions_d["Clear Completed"].trigger()
    remaining_names = [it.source_path.name for it in win.queue_panel.items]
    assert remaining_names == ["a.txt", "c.txt"]
    assert win.action_bar._convert_btn.text() == "Convert"

    win.quit_application()
