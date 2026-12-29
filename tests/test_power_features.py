"""Comprehensive tests for Phase 5 power features, %APPDATA% persistence, resize/compress & lazy startup."""

from __future__ import annotations

import io
import json
import subprocess
import sys
import threading
import uuid
from pathlib import Path

import pymupdf
import pytest
from PIL import Image
from PySide6.QtCore import QEventLoop
from PySide6.QtGui import QColor, QImage

from app.config import get_appdata_dir
from app.core.clipboard_intake import ingest_clipboard_data
from app.core.converters import get_converter
from app.core.converters.base import ConversionError
from app.core.converters.document import open_pdf_checked, render_html_to_pdf, verify_pdf_password
from app.core.ipc import SingleInstanceServer, try_send_to_existing_instance
from app.core.merger import FileMerger
from app.core.models import (
    BatchSummary,
    ConversionOptions,
    ExecutionMode,
    FileFormat,
    QualityPreset,
    ResizeUnit,
    format_fidelity_badge,
)
from app.core.page_range import parse_page_range
from app.core.settings import AppSettings, Preset, PresetStore, SettingsStore
from app.core.watch_folder import WatchFolderService


def test_appdata_config_and_custom_presets(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("APPDATA", str(tmp_path))
    app_dir = get_appdata_dir()
    assert app_dir == tmp_path / "NexoConvertor"
    assert app_dir.is_dir()

    s_store = SettingsStore(app_dir / "settings.json")
    s_store.save(AppSettings(theme="dark", minimize_to_tray=False, max_workers=4))
    reloaded = s_store.load()
    assert reloaded.theme == "dark"
    assert reloaded.minimize_to_tray is False
    assert reloaded.max_workers == 4

    p_store = PresetStore(app_dir / "presets.json")
    assert len(p_store.all_presets()) == 3
    p_store.save_custom(Preset(name="WebP Compact 1280", target_format="webp", quality_preset="compact", resize_enabled=True, resize_width=1280))
    assert any(p.name == "WebP Compact 1280" for p in p_store.all_presets())
    assert p_store.delete_custom("WebP Compact 1280") is True
    assert len(p_store.all_presets()) == 3


def test_page_range_parsing_and_live_pdf_conversion_and_merge(qapp_session, tmp_path: Path) -> None:
    assert parse_page_range("", 5) == [0, 1, 2, 3, 4]
    assert parse_page_range("All", 4) == [0, 1, 2, 3]
    assert parse_page_range("1-2, 4", 5) == [0, 1, 3]
    assert parse_page_range("3-", 5) == [2, 3, 4]
    assert parse_page_range("-2", 5) == [0, 1]

    with pytest.raises(ConversionError, match="out of bounds"):
        parse_page_range("1-8", 4)
    with pytest.raises(ConversionError, match="Reversed"):
        parse_page_range("4-2", 5)

    # Create a 4-page PDF
    four_page_pdf = tmp_path / "four_pages.pdf"
    doc = pymupdf.open()
    for i in range(1, 5):
        page = doc.new_page()
        page.insert_text((72, 72), f"UNIQUE_PAGE_MARKER_{i}")
    doc.save(str(four_page_pdf))
    doc.close()

    # Convert only pages 2 and 4 to Markdown
    md_out = tmp_path / "pages_2_4.md"
    opts = ConversionOptions(page_range="2, 4")
    get_converter(FileFormat.PDF, FileFormat.MD).convert(
        four_page_pdf, md_out, FileFormat.PDF, FileFormat.MD, opts, threading.Event()
    )
    md_text = md_out.read_text(encoding="utf-8")
    assert "UNIQUE_PAGE_MARKER_2" in md_text
    assert "UNIQUE_PAGE_MARKER_4" in md_text
    assert "UNIQUE_PAGE_MARKER_1" not in md_text
    assert "UNIQUE_PAGE_MARKER_3" not in md_text

    # Merge with page range "1, 4" -> output PDF has exactly 2 pages
    merged_pdf = tmp_path / "merged_range.pdf"
    FileMerger().merge([four_page_pdf], FileFormat.PDF, merged_pdf, ConversionOptions(page_range="1, 4"), threading.Event())
    with pymupdf.open(merged_pdf) as mdoc:
        assert len(mdoc) == 2


def test_smart_image_resize_aspect_lock_and_same_format_compression(tmp_path: Path) -> None:
    # Create a detailed 1600x800 gradient image so JPEG/WEBP compression has real measurable savings
    src_jpg = tmp_path / "photo.jpg"
    im = Image.new("RGB", (1600, 800))
    px = im.load()
    for x in range(0, 1600, 4):
        for y in range(0, 800, 4):
            val = ((x * 7 + y * 13) % 256, (x * 3) % 256, (y * 5) % 256)
            for dx in range(4):
                for dy in range(4):
                    px[x + dx, y + dy] = val
    im.save(src_jpg, format="JPEG", quality=98, subsampling=0)

    # Same-format JPG -> JPG resize by max width 800px (Lock Aspect Ratio -> 800x400) + Compact quality
    out_jpg = tmp_path / "photo_compact.jpg"
    opts_px = ConversionOptions(
        quality_preset=QualityPreset.COMPACT,
        resize_enabled=True,
        resize_unit=ResizeUnit.PIXELS,
        resize_width=800,
        resize_height=0,
        lock_aspect_ratio=True,
    )
    get_converter(FileFormat.JPG, FileFormat.JPG).convert(
        src_jpg, out_jpg, FileFormat.JPG, FileFormat.JPG, opts_px, threading.Event()
    )
    with Image.open(out_jpg) as res:
        assert res.size == (800, 400)
    assert out_jpg.stat().st_size < src_jpg.stat().st_size

    # Percent resize (50% -> 800x400) -> WebP Balanced
    out_webp = tmp_path / "photo_half.webp"
    opts_pct = ConversionOptions(
        quality_preset=QualityPreset.BALANCED,
        resize_enabled=True,
        resize_unit=ResizeUnit.PERCENT,
        resize_percent=50,
    )
    get_converter(FileFormat.JPG, FileFormat.WEBP).convert(
        src_jpg, out_webp, FileFormat.JPG, FileFormat.WEBP, opts_pct, threading.Event()
    )
    with Image.open(out_webp) as wres:
        assert wres.size == (800, 400)


def test_smart_pdf_same_format_optimization_preserves_text(tmp_path: Path) -> None:
    # Build a PDF with crisp vector text + a large uncompressed PNG image embedded
    src_pdf = tmp_path / "heavy.pdf"
    big_im = Image.new("RGB", (1800, 1200))
    px = big_im.load()
    for x in range(0, 1800, 6):
        for y in range(0, 1200, 6):
            c = ((x * 5) % 256, (y * 7) % 256, ((x + y) * 3) % 256)
            for dx in range(6):
                for dy in range(6):
                    px[x + dx, y + dy] = c
    buf = io.BytesIO()
    big_im.save(buf, format="PNG")

    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    page.insert_text((72, 72), "Vector Text Must Remain Crisp 100%")
    page.insert_image(pymupdf.Rect(72, 120, 520, 420), stream=buf.getvalue())
    doc.save(str(src_pdf))
    doc.close()

    opt_pdf = tmp_path / "optimized.pdf"
    get_converter(FileFormat.PDF, FileFormat.PDF).convert(
        src_pdf,
        opt_pdf,
        FileFormat.PDF,
        FileFormat.PDF,
        ConversionOptions(quality_preset=QualityPreset.COMPACT),
        threading.Event(),
    )
    assert opt_pdf.stat().st_size < src_pdf.stat().st_size
    with pymupdf.open(opt_pdf) as check_doc:
        assert "Vector Text Must Remain Crisp 100%" in check_doc[0].get_text("text")


def test_encrypted_pdf_in_memory_decryption_and_wrong_password(qapp_session, tmp_path: Path) -> None:
    plain_pdf = tmp_path / "plain.pdf"
    render_html_to_pdf("<h1>Confidential</h1><p>Decrypted in memory cleanly.</p>", plain_pdf)

    enc_pdf = tmp_path / "encrypted.pdf"
    with pymupdf.open(plain_pdf) as doc:
        doc.save(str(enc_pdf), encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw="NexoSecret!99", owner_pw="Owner!99")

    assert verify_pdf_password(enc_pdf, "wrong") is False
    assert verify_pdf_password(enc_pdf, "NexoSecret!99") is True

    with pytest.raises(ConversionError, match="Incorrect password"):
        open_pdf_checked(enc_pdf, password="wrong")

    md_out = tmp_path / "decrypted.md"
    opts = ConversionOptions(pdf_passwords={str(enc_pdf.resolve()): "NexoSecret!99"})
    get_converter(FileFormat.PDF, FileFormat.MD).convert(
        enc_pdf, md_out, FileFormat.PDF, FileFormat.MD, opts, threading.Event()
    )
    out_text = md_out.read_text(encoding="utf-8")
    assert "Decrypted in memory cleanly." in out_text
    assert "NexoSecret!99" not in out_text


def test_clipboard_ingestion_files_image_and_text(qapp_session, tmp_path: Path) -> None:
    staging = tmp_path / "clip"

    # 1. File URLs
    f1 = tmp_path / "copied.txt"
    f1.write_text("hello", encoding="utf-8")
    assert ingest_clipboard_data(urls=[f1], staging_dir=staging) == [f1.resolve()]

    # 2. QImage screenshot
    qimg = QImage(100, 60, QImage.Format.Format_RGB888)
    qimg.fill(QColor(28, 34, 45))
    img_paths = ingest_clipboard_data(qimage=qimg, staging_dir=staging)
    assert len(img_paths) == 1 and img_paths[0].suffix == ".png" and img_paths[0].is_file()

    # 3. Plain text
    txt_paths = ingest_clipboard_data(text="مرحباً من الحافظة", staging_dir=staging)
    assert len(txt_paths) == 1 and txt_paths[0].read_text(encoding="utf-8").strip() == "مرحباً من الحافظة"

    # 4. Rich HTML
    html_paths = ingest_clipboard_data(html="<h1>Heading</h1><p>Body</p>", staging_dir=staging)
    assert len(html_paths) == 1 and html_paths[0].suffix == ".html"


def test_single_instance_ipc_roundtrip_with_arabic_paths(qapp_session, tmp_path: Path) -> None:
    server_name = f"NexoTestIPC_{uuid.uuid4().hex}"
    server = SingleInstanceServer(server_name=server_name)
    assert server.start()

    received: list[Path] = []
    loop = QEventLoop()

    def _on_files(paths: list[Path]) -> None:
        received.extend(paths)
        loop.quit()

    server.files_received.connect(_on_files)

    target = tmp_path / "تقرير عربي 2026.pdf"
    target.write_bytes(b"%PDF-1.4")

    # Send from a real child subprocess (matching production 2nd-instance Windows Named Pipe IPC)
    import subprocess
    import sys

    from PySide6.QtCore import QTimer

    project_root = Path(__file__).resolve().parent.parent
    code = (
        "from pathlib import Path; "
        "from app.core.ipc import try_send_to_existing_instance; "
        f"ok = try_send_to_existing_instance([Path({str(target)!r})], server_name={server_name!r}); "
        "raise SystemExit(0 if ok else 2)"
    )
    proc_holder: list[subprocess.Popen] = []

    def _launch_sender() -> None:
        proc_holder.append(subprocess.Popen([sys.executable, "-c", code], cwd=str(project_root)))

    QTimer.singleShot(20, _launch_sender)
    QTimer.singleShot(5000, loop.quit)
    loop.exec()
    assert len(proc_holder) == 1
    assert proc_holder[0].wait(timeout=5) == 0
    server.close()

    assert received == [target]


def test_watch_folder_debounce_and_fidelity_badge(qapp_session, tmp_path: Path) -> None:
    watch_dir = tmp_path / "watch_in"
    watch_dir.mkdir()

    svc = WatchFolderService(debounce_seconds=1.5)
    assert svc.start(watch_dir) is True

    dropped = watch_dir / "incoming.txt"
    dropped.write_text("Auto watch payload", encoding="utf-8")

    # First scan at t=10.0 registers pending; not ready yet
    assert svc.scan_now(now=10.0) == []
    # At t=11.0 (only 1.0s elapsed) -> still debouncing
    assert svc.scan_now(now=11.0) == []
    # At t=11.6 (>= 1.5s stable) -> emitted once!
    ready = svc.scan_now(now=11.6)
    assert ready == [dropped.resolve()]
    # Subsequent scan does not re-emit already processed file
    assert svc.scan_now(now=15.0) == []
    svc.stop()

    # Fidelity Report Badge formatting
    summary = BatchSummary(
        mode=ExecutionMode.MERGE,
        total_inputs=3,
        succeeded=3,
        failed=0,
        cancelled=False,
        outputs=[tmp_path / "out.md"],
        input_bytes=4_800_000,
        output_bytes=1_400_000,
        total_pages=24,
        processed_pages=24,
        skipped_pages=0,
    )
    badge = format_fidelity_badge(summary, FileFormat.MD, [FileFormat.PDF, FileFormat.PDF, FileFormat.PDF])
    assert "3 PDFs (24 pages) → 1 MD (24 pages, 0 skipped)" in badge


def test_lazy_imports_keep_startup_lightweight() -> None:
    code = (
        "import json, sys, psutil, os; "
        "import main; "
        "heavy = ['pandas', 'openpyxl', 'pymupdf', 'pytesseract', 'PIL', 'docx', 'lxml', 'bs4']; "
        "loaded = [m for m in heavy if m in sys.modules]; "
        "rss_mb = psutil.Process(os.getpid()).memory_info().rss / (1024 * 1024); "
        "print(json.dumps({'loaded': loaded, 'rss_mb': round(rss_mb, 2)}))"
    )
    proc = subprocess.run(
        [sys.executable, "-c", code],
        cwd=str(Path(__file__).resolve().parent.parent),
        capture_output=True,
        text=True,
        timeout=20,
    )
    assert proc.returncode == 0, proc.stderr
    data = json.loads(proc.stdout.strip())
    assert data["loaded"] == [], f"Heavy libraries eagerly imported at startup: {data['loaded']}"
    assert data["rss_mb"] < 140.0
