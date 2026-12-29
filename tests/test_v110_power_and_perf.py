"""v1.1.0 tests: lazy-import hygiene, async PDF preview/page-count, naming patterns, presets, updater."""

from __future__ import annotations

import io
import json
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

import pymupdf
from PySide6.QtCore import QEventLoop, QThread, QThreadPool
from PySide6.QtWidgets import QApplication

from app.core.models import BatchSummary, ConversionJob, ConversionOptions, ExecutionMode, FileFormat
from app.core.naming import format_output_stem
from app.core.settings import Preset, PresetStore
from app.core.updater import check_latest_release, parse_version_tuple
from app.core.worker import ConversionWorker
from app.ui.widgets.preview_dialog import QuickPreviewDialog
from app.ui.widgets.queue_table import QueuePanelWidget

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def _make_multipage_pdf(path: Path, pages: int = 8) -> Path:
    doc = pymupdf.open()
    for i in range(1, pages + 1):
        doc.new_page(width=595, height=842).insert_text((72, 100), f"Async Page {i}")
    doc.save(str(path))
    doc.close()
    return path


def test_lazy_import_hygiene_on_main_window_import() -> None:
    """Importing app.ui.main_window must NOT eagerly load heavy conversion libraries."""
    code = (
        "import sys; "
        "import app.ui.main_window; "
        "heavy = ['pandas', 'openpyxl', 'docx', 'pillow_heif', 'pymupdf', 'fitz', 'PIL', 'PySide6.QtSvg']; "
        "loaded = [m for m in heavy if m in sys.modules]; "
        "print(','.join(loaded))"
    )
    proc = subprocess.run(
        [sys.executable, "-c", code],
        cwd=str(PROJECT_ROOT),
        capture_output=True,
        text=True,
        timeout=20,
        check=True,
    )
    loaded = [m for m in proc.stdout.strip().split(",") if m]
    assert loaded == [], f"Heavy modules eagerly loaded on app.ui.main_window import: {loaded}"


def test_async_pdf_thumbnail_preview_cancels_cleanly_with_zero_handle_leak(qapp_session, tmp_path: Path) -> None:
    """QuickPreviewDialog renders PDF thumbnails asynchronously and releases all file handles on close."""
    pdf_path = _make_multipage_pdf(tmp_path / "async_thumb.pdf", pages=10)
    dlg = QuickPreviewDialog(pdf_path)
    assert dlg._pdf_total_pages == 10

    # Wait briefly for async thumbnails to start/finish, then close and delete the PDF on Windows
    QThreadPool.globalInstance().waitForDone(3000)
    QApplication.processEvents()
    dlg.close()
    QApplication.processEvents()

    # On Windows, unlinking the PDF immediately fails with PermissionError if any fitz handle leaked
    pdf_path.unlink()
    assert not pdf_path.exists()


def test_async_pdf_page_count_probing_in_queue_panel(qapp_session, tmp_path: Path) -> None:
    """QueuePanelWidget probes PDF page counts on QThreadPool without blocking add_paths."""
    pdf_path = _make_multipage_pdf(tmp_path / "queued_async.pdf", pages=6)
    panel = QueuePanelWidget()
    panel.add_paths([pdf_path])
    QThreadPool.globalInstance().waitForDone(3000)
    QApplication.processEvents()

    assert panel.items[0].page_count == 6
    ref = panel._row_refs[0]
    assert ref.page_count_pill is not None
    assert ref.page_count_pill.text() == "6 pp"
    panel.close()


def test_output_naming_pattern_tokens_sanitization_and_worker(qapp_session, tmp_path: Path) -> None:
    """Output Naming Pattern expands {name},{ext},{date},{time},{index} and sanitizes illegal chars."""
    fixed_dt = datetime(2026, 12, 29, 14, 30, 5)
    src = tmp_path / "report.txt"
    src.write_text("Hello naming pattern!", encoding="utf-8")

    stem = format_output_stem("{name}_{ext}_{date}_{time}_{index}", src, FileFormat.MD, index=7, now=fixed_dt)
    assert stem == "report_md_2026-12-29_14-30-05_007"

    # Illegal Windows characters & reserved names sanitized cleanly
    assert format_output_stem("bad<>:name|?* ", src, FileFormat.MD, index=1, now=fixed_dt) == "bad___name___"
    assert format_output_stem("CON", src, FileFormat.MD, index=1, now=fixed_dt) == "CON_file"

    # End-to-end single conversion using ConversionWorker
    out_dir = tmp_path / "out"
    job = ConversionJob(
        items=[src],
        target_format=FileFormat.MD,
        output_dir=out_dir,
        mode=ExecutionMode.SEPARATE,
        options=ConversionOptions(output_naming_pattern="{name}_clean_{index}"),
    )
    summaries: list[BatchSummary] = []
    loop = QEventLoop()
    thread = QThread()
    worker = ConversionWorker(job)
    worker.moveToThread(thread)
    thread.started.connect(worker.run)

    def _done(summary: BatchSummary) -> None:
        summaries.append(summary)
        thread.quit()
        loop.quit()

    worker.batch_finished.connect(_done)
    thread.start()
    loop.exec()
    thread.wait(5000)

    assert summaries[0].succeeded == 1
    assert summaries[0].outputs[0].name == "report_clean_001.md"


def test_expanded_presets_roundtrip_and_v100_backward_compat(tmp_path: Path) -> None:
    """PresetStore saves/loads all v1.1.0 fields and cleanly loads legacy v1.0.0 JSON."""
    preset_file = tmp_path / "presets.json"
    # Legacy v1.0.0 JSON missing all new v1.1.0 keys
    legacy = [{"name": "Old Preset", "mode": "separate", "target_format": "pdf", "quality_preset": "balanced"}]
    preset_file.write_text(json.dumps(legacy), encoding="utf-8")

    store = PresetStore(preset_file)
    loaded = store.load_custom()
    assert len(loaded) == 1
    assert loaded[0].name == "Old Preset"
    assert loaded[0].csv_utf8_bom is True
    assert loaded[0].output_naming_pattern == "{name}"

    # Save an expanded v1.1.0 preset and reload
    store.save_custom(
        Preset(
            name="PDF Archive Pro",
            mode="separate",
            target_format="pdf",
            pdf_target_dpi=150,
            pdf_grayscale=True,
            pdf_strip_metadata=True,
            pdf_watermark_text="DRAFT",
            pdf_add_page_numbers=True,
            csv_delimiter=";",
            json_format="jsonl",
            output_naming_pattern="{name}_{date}",
        )
    )
    reloaded = {p.name: p for p in store.load_custom()}
    pro = reloaded["PDF Archive Pro"]
    assert pro.pdf_target_dpi == 150
    assert pro.pdf_grayscale is True
    assert pro.pdf_watermark_text == "DRAFT"
    assert pro.json_format == "jsonl"
    assert pro.output_naming_pattern == "{name}_{date}"


def test_manual_update_checker_states_without_live_network() -> None:
    """check_latest_release handles up_to_date, update_available, and offline cleanly."""
    assert parse_version_tuple("v1.2.0") > parse_version_tuple("1.1.0")

    class _FakeResp(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *_a):
            return False

    # 1. Up to date
    payload_same = json.dumps({"tag_name": "v1.1.0", "html_url": "https://example.com/v1.1.0"}).encode("utf-8")
    with patch("urllib.request.urlopen", return_value=_FakeResp(payload_same)):
        res = check_latest_release(current_version="1.1.0")
        assert res.status == "up_to_date"

    # 2. Update available
    payload_new = json.dumps({"tag_name": "v1.2.0", "html_url": "https://example.com/v1.2.0"}).encode("utf-8")
    with patch("urllib.request.urlopen", return_value=_FakeResp(payload_new)):
        res = check_latest_release(current_version="1.1.0")
        assert res.status == "update_available"
        assert res.latest_version == "1.2.0"
        assert res.release_url == "https://example.com/v1.2.0"

    # 3. Offline / network error
    with patch("urllib.request.urlopen", side_effect=OSError("No network")):
        res = check_latest_release(current_version="1.1.0")
        assert res.status == "offline"
