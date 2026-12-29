"""Integration tests for ConversionWorker on QThread, safe filename auto-increment & PySide6 UI."""

from __future__ import annotations

from pathlib import Path

import pymupdf
from PySide6.QtCore import QEventLoop, QThread

from app.core.converters.document import render_html_to_pdf
from app.core.history import HistoryStore
from app.core.models import BatchSummary, ConversionJob, ConversionOptions, ExecutionMode, FileFormat
from app.core.settings import PresetStore, SettingsStore
from app.core.worker import ConversionWorker
from app.ui.main_window import MainWindow
from app.ui.theme import ThemeMode
from app.ui.widgets.preview_dialog import QuickPreviewDialog


def test_worker_on_qthread_merge_and_auto_increment(qapp_session, tmp_path: Path) -> None:
    pdfs = []
    for i in range(1, 4):
        p = tmp_path / f"doc_{i}.pdf"
        render_html_to_pdf(f"<h1>Part {i}</h1><p>Content number {i}</p>", p)
        pdfs.append(p)

    out_dir = tmp_path / "out"
    out_dir.mkdir()
    # Pre-create target file to verify safe auto-increment (never overwrite existing file)
    existing = out_dir / "merged_docs.md"
    existing.write_text("DO NOT OVERWRITE", encoding="utf-8")

    job = ConversionJob(
        items=pdfs,
        target_format=FileFormat.MD,
        output_dir=out_dir,
        mode=ExecutionMode.MERGE,
        merged_filename="merged_docs",
        options=ConversionOptions(include_source_headers=False),
    )

    captured: list[BatchSummary] = []
    loop = QEventLoop()
    thread = QThread()
    worker = ConversionWorker(job)
    worker.moveToThread(thread)
    thread.started.connect(worker.run)

    def _on_done(summary: BatchSummary) -> None:
        captured.append(summary)
        thread.quit()
        loop.quit()

    worker.batch_finished.connect(_on_done)
    thread.start()
    loop.exec()
    thread.wait(5000)

    assert len(captured) == 1
    summary = captured[0]
    assert not summary.cancelled and summary.failed == 0
    assert len(summary.outputs) == 1
    assert summary.outputs[0].name == "merged_docs_1.md"
    assert existing.read_text(encoding="utf-8") == "DO NOT OVERWRITE"

    merged_text = summary.outputs[0].read_text(encoding="utf-8")
    assert merged_text.index("Content number 1") < merged_text.index("Content number 2") < merged_text.index("Content number 3")


def test_main_window_themes_queue_preview_and_history(qapp_session, tmp_path: Path) -> None:
    store = HistoryStore(tmp_path / "history.json")
    s_store = SettingsStore(tmp_path / "settings.json")
    p_store = PresetStore(tmp_path / "presets.json")
    win = MainWindow(
        history_store=store,
        settings_store=s_store,
        preset_store=p_store,
        enable_tray=False,
        enable_hotkey=False,
    )

    # Toggle Light -> Dark -> Light cleanly
    win.apply_theme(ThemeMode.DARK)
    win.apply_theme(ThemeMode.LIGHT)

    # Verify top-bar buttons are borderless with NoFocus/NoDefault (zero stuck focus box on Watch)
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QFont, QFontMetrics

    from app.ui.theme import build_stylesheet

    for top_btn in (win._watch_btn, win._history_btn, win._settings_btn, win._theme_btn):
        assert top_btn.focusPolicy() == Qt.FocusPolicy.NoFocus
        assert top_btn.autoDefault() is False
        assert top_btn.isDefault() is False
    assert not bool(win._watch_btn.property("watchActive"))

    for mode in (ThemeMode.LIGHT, ThemeMode.DARK):
        qss = build_stylesheet(mode)
        assert "QPushButton#ghostPillButton" in qss
        assert "border: none;" in qss
    light_qss = build_stylesheet(ThemeMode.LIGHT)
    hover_block = light_qss.split("QPushButton:hover {", 1)[1].split("}", 1)[0]
    assert "#181B22" not in hover_block and "#000" not in hover_block

    bold_font = QFont("Segoe UI Variable Text", 10)
    bold_font.setPixelSize(13)
    bold_font.setWeight(QFont.Weight.DemiBold)
    bold_fm = QFontMetrics(bold_font)
    for seg_btn in (win.action_bar._separate_btn, win.action_bar._merge_btn):
        assert seg_btn.focusPolicy() == Qt.FocusPolicy.NoFocus
        assert seg_btn.minimumWidth() >= bold_fm.horizontalAdvance(seg_btn.text()) + 28

    # Add sample files and verify UI switches from DropZone (0) to QueuePanel (1)
    f1 = tmp_path / "sample.md"
    f1.write_text("# Hello\nWorld\n", encoding="utf-8")
    f2 = tmp_path / "notes.txt"
    f2.write_text("Line 1\n", encoding="utf-8")

    win.add_files_to_queue([f1, f2])
    assert win._center_stack.currentIndex() == 1
    assert len(win.queue_panel.items) == 2

    # Switch to Merge mode and confirm merge header checkbox inside Options popover is unchecked by default
    win.action_bar.set_mode(ExecutionMode.MERGE)
    assert win.options_popover.build_options().include_source_headers is False

    # Open QuickPreviewDialog headlessly
    dlg = QuickPreviewDialog(f1, parent=win)
    assert "sample.md" in dlg.windowTitle()
    dlg.close()

    # Toggle History drawer
    win._history_btn.setChecked(True)
    assert not win.history_drawer.isHidden()
    win._history_btn.setChecked(False)
    assert win.history_drawer.isHidden()
    win.quit_application()


def test_worker_separate_batch_survives_corrupt_and_encrypted_files(qapp_session, tmp_path: Path) -> None:
    bad_pdf = tmp_path / "corrupt.pdf"
    bad_pdf.write_bytes(b"corrupt_pdf_bytes")

    good_txt = tmp_path / "valid_bilingual.txt"
    good_txt.write_text("مرحباً NexoConvertor — exact line preserved.", encoding="utf-8")

    plain_pdf = tmp_path / "tmp_plain.pdf"
    render_html_to_pdf("<p>Protected</p>", plain_pdf)
    enc_pdf = tmp_path / "protected.pdf"
    with pymupdf.open(plain_pdf) as doc:
        doc.save(str(enc_pdf), encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw="pw", owner_pw="opw")

    out_dir = tmp_path / "batch_out"
    job = ConversionJob(
        items=[bad_pdf, good_txt, enc_pdf],
        target_format=FileFormat.MD,
        output_dir=out_dir,
        mode=ExecutionMode.SEPARATE,
    )

    captured: list[BatchSummary] = []
    loop = QEventLoop()
    thread = QThread()
    worker = ConversionWorker(job)
    worker.moveToThread(thread)
    thread.started.connect(worker.run)

    def _on_done(summary: BatchSummary) -> None:
        captured.append(summary)
        thread.quit()
        loop.quit()

    worker.batch_finished.connect(_on_done)
    thread.start()
    loop.exec()
    thread.wait(5000)

    assert len(captured) == 1
    summary = captured[0]
    assert summary.succeeded == 1
    assert summary.failed == 2
    assert not summary.cancelled
    assert len(summary.outputs) == 1
    assert "مرحباً NexoConvertor — exact line preserved." in summary.outputs[0].read_text(encoding="utf-8")
    error_msgs = " ".join(msg for _, msg in summary.errors).lower()
    assert "corrupted" in error_msgs
    assert "password-protected" in error_msgs

    # QuickPreviewDialog handles encrypted PDF & corrupt image without crashing
    dlg_pdf = QuickPreviewDialog(enc_pdf)
    dlg_pdf.close()

    bad_png = tmp_path / "bad_preview.png"
    bad_png.write_bytes(b"not_an_image")
    dlg_img = QuickPreviewDialog(bad_png)
    dlg_img.close()

