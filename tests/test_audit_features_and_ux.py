"""Regression tests covering approved features (FEAT-01..07, 09, 10) and UX improvements (UX-01..08)."""

from __future__ import annotations

import json
import threading
import zipfile
from pathlib import Path

import pymupdf
import pytest
from PIL import Image
from PySide6.QtCore import QtMsgType, QThreadPool, qInstallMessageHandler
from PySide6.QtWidgets import QApplication

from app.config import APP_VERSION
from app.core.converters import get_converter
from app.core.converters.data import write_datasets
from app.core.history import HistoryStore
from app.core.models import ConversionOptions, ExecutionMode, FileFormat
from app.core.ocr_engine import find_tesseract
from app.core.settings import AppSettings, PresetStore, SettingsStore
from app.ui.main_window import MainWindow
from app.ui.theme import ThemeMode
from app.ui.widgets.preview_dialog import QuickPreviewDialog


def _make_pdf(path: Path, pages: int = 4) -> Path:
    doc = pymupdf.open()
    doc.set_metadata({"author": "SecretAuthor", "title": "SecretTitle"})
    for i in range(1, pages + 1):
        page = doc.new_page(width=595, height=842)
        page.insert_text((72, 100), f"Document Page {i}", fontsize=14)
    doc.save(str(path))
    doc.close()
    return path


def test_app_version_unchanged_and_feat08_excluded() -> None:
    assert APP_VERSION == "1.1.0"
    opts = ConversionOptions()
    # Explicitly verify FEAT-08 fields were NOT added
    for forbidden in ("trim_start", "trim_end", "mute_audio", "extract_thumbnail"):
        assert not hasattr(opts, forbidden)


def test_feat01_pdf_split_modes(tmp_path: Path) -> None:
    src = _make_pdf(tmp_path / "four.pdf", pages=4)
    conv = get_converter(FileFormat.PDF, FileFormat.PDF)

    # Burst every page -> 4 PDFs
    out_burst = conv.convert(
        src,
        tmp_path / "burst" / "four.pdf",
        FileFormat.PDF,
        FileFormat.PDF,
        ConversionOptions(pdf_split_mode="every_page"),
        threading.Event(),
    )
    assert len(out_burst) == 4
    assert all(p.is_file() for p in out_burst)

    # Every N=2 pages -> 2 PDFs of 2 pages each
    out_n = conv.convert(
        src,
        tmp_path / "every2" / "four.pdf",
        FileFormat.PDF,
        FileFormat.PDF,
        ConversionOptions(pdf_split_mode="every_n", pdf_split_every_n=2),
        threading.Event(),
    )
    assert len(out_n) == 2
    with pymupdf.open(out_n[0]) as d0:
        assert len(d0) == 2

    # Custom semicolon ranges
    out_r = conv.convert(
        src,
        tmp_path / "ranges" / "four.pdf",
        FileFormat.PDF,
        FileFormat.PDF,
        ConversionOptions(pdf_split_mode="ranges", pdf_split_ranges="1; 2-4"),
        threading.Event(),
    )
    assert len(out_r) == 2
    with pymupdf.open(out_r[1]) as d1:
        assert len(d1) == 3


def test_feat02_pdf_encrypt_and_permanent_unlock(tmp_path: Path) -> None:
    src = _make_pdf(tmp_path / "plain.pdf", pages=2)
    locked = tmp_path / "locked.pdf"
    unlocked = tmp_path / "unlocked.pdf"
    conv = get_converter(FileFormat.PDF, FileFormat.PDF)

    conv.convert(
        src,
        locked,
        FileFormat.PDF,
        FileFormat.PDF,
        ConversionOptions(pdf_encrypt_password="NexoSecret2026"),
        threading.Event(),
    )
    with pymupdf.open(locked) as d:
        assert d.needs_pass
        assert d.authenticate("NexoSecret2026")

    conv.convert(
        locked,
        unlocked,
        FileFormat.PDF,
        FileFormat.PDF,
        ConversionOptions(pdf_passwords={str(locked.resolve()): "NexoSecret2026"}, pdf_remove_password=True),
        threading.Event(),
    )
    with pymupdf.open(unlocked) as d:
        assert not d.needs_pass
        assert len(d) == 2


def test_feat03_feat05_feat06_pdf_rotate_strip_meta_watermark_page_numbers(tmp_path: Path) -> None:
    src = _make_pdf(tmp_path / "src.pdf", pages=2)
    dst = tmp_path / "styled.pdf"
    opts = ConversionOptions(
        pdf_rotate_degrees=90,
        pdf_page_rotations={str(src.resolve()): {2: 90}},
        pdf_strip_metadata=True,
        pdf_watermark_text="CONFIDENTIAL",
        pdf_add_page_numbers=True,
    )
    get_converter(FileFormat.PDF, FileFormat.PDF).convert(
        src, dst, FileFormat.PDF, FileFormat.PDF, opts, threading.Event()
    )
    with pymupdf.open(dst) as doc:
        assert doc[0].rotation == 90
        assert doc[1].rotation == 180
        assert not (doc.metadata.get("author") or "").strip()
        p1_text = doc[0].get_text("text")
        assert "CONFIDENTIAL" in p1_text
        assert "Page 1 of 2" in p1_text


def test_feat04_searchable_pdf_ocr_layer(tmp_path: Path) -> None:
    if find_tesseract() is None:
        pytest.skip("Tesseract OCR binary not installed on host")
    from PIL import ImageDraw, ImageFont

    img = Image.new("RGB", (900, 260), (255, 255, 255))
    draw = ImageDraw.Draw(img)
    try:
        font = ImageFont.truetype("arial.ttf", 48)
    except OSError:
        font = ImageFont.load_default()
    draw.text((40, 80), "NexoConvertor Searchable PDF", fill=(0, 0, 0), font=font)
    img_path = tmp_path / "scan.png"
    img.save(img_path, format="PNG")
    img.close()

    scanned_pdf = tmp_path / "scanned.pdf"
    doc = pymupdf.open()
    page = doc.new_page(width=600, height=200)
    page.insert_image(pymupdf.Rect(0, 0, 600, 200), filename=str(img_path))
    doc.save(str(scanned_pdf))
    doc.close()

    searchable_pdf = tmp_path / "searchable.pdf"
    opts = ConversionOptions(pdf_searchable_ocr=True, ocr_language="eng")
    get_converter(FileFormat.PDF, FileFormat.PDF).convert(
        scanned_pdf, searchable_pdf, FileFormat.PDF, FileFormat.PDF, opts, threading.Event()
    )
    with pymupdf.open(searchable_pdf) as out_doc:
        extracted = out_doc[0].get_text("text")
        assert "Searchable" in extracted or "NexoConvertor" in extracted


def test_feat07_image_privacy_quality_and_png8(tmp_path: Path) -> None:
    src = tmp_path / "photo.png"
    im = Image.new("RGB", (128, 128), (40, 90, 180))
    im.save(src, format="PNG")
    im.close()

    dst_png8 = tmp_path / "quant.png"
    get_converter(FileFormat.PNG, FileFormat.PNG).convert(
        src,
        dst_png8,
        FileFormat.PNG,
        FileFormat.PNG,
        ConversionOptions(png_quantize_8bit=True, image_strip_exif=True),
        threading.Event(),
    )
    with Image.open(dst_png8) as check:
        assert check.mode == "P"

    dst_jpg = tmp_path / "q60.jpg"
    get_converter(FileFormat.PNG, FileFormat.JPG).convert(
        src,
        dst_jpg,
        FileFormat.PNG,
        FileFormat.JPG,
        ConversionOptions(image_quality_override=60, image_strip_exif=True),
        threading.Event(),
    )
    assert dst_jpg.is_file() and dst_jpg.stat().st_size > 100


def test_feat09_data_export_controls(tmp_path: Path) -> None:
    import pandas as pd

    df = pd.DataFrame([{"name": "Nexo", "score": "100"}, {"name": "Convert", "score": "99"}])

    out_semi = tmp_path / "semi.csv"
    write_datasets({"s": df}, out_semi, FileFormat.CSV, ConversionOptions(csv_delimiter=";", csv_utf8_bom=False))
    raw_bytes = out_semi.read_bytes()
    assert not raw_bytes.startswith(b"\xef\xbb\xbf")
    assert "name;score" in raw_bytes.decode("utf-8")

    out_min = tmp_path / "min.json"
    write_datasets({"s": df}, out_min, FileFormat.JSON, ConversionOptions(json_format="minified"))
    assert "\n  " not in out_min.read_text(encoding="utf-8")

    out_jsonl = tmp_path / "lines.json"
    write_datasets({"s": df}, out_jsonl, FileFormat.JSON, ConversionOptions(json_format="jsonl"))
    lines = [ln for ln in out_jsonl.read_text(encoding="utf-8").splitlines() if ln.strip()]
    assert len(lines) == 2
    assert json.loads(lines[0])["name"] == "Nexo"


def test_feat10_svg_and_epub_and_avif(qapp_session, tmp_path: Path) -> None:
    # 1. SVG -> PNG & PDF
    svg = tmp_path / "icon.svg"
    svg.write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" width="120" height="120">'
        '<rect width="120" height="120" fill="#14171F"/>'
        '<circle cx="60" cy="60" r="40" fill="#F4F5F7"/></svg>',
        encoding="utf-8",
    )
    png_out = tmp_path / "icon.png"
    get_converter(FileFormat.SVG, FileFormat.PNG).convert(
        svg, png_out, FileFormat.SVG, FileFormat.PNG, ConversionOptions(), threading.Event()
    )
    with Image.open(png_out) as im:
        assert im.width == 240 and im.height == 240

    pdf_out = tmp_path / "icon.pdf"
    get_converter(FileFormat.SVG, FileFormat.PDF).convert(
        svg, pdf_out, FileFormat.SVG, FileFormat.PDF, ConversionOptions(), threading.Event()
    )
    assert pdf_out.is_file() and pdf_out.stat().st_size > 200

    # 2. EPUB -> MD
    epub = tmp_path / "book.epub"
    with zipfile.ZipFile(epub, "w") as zf:
        zf.writestr(
            "META-INF/container.xml",
            '<?xml version="1.0"?><container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">'
            '<rootfiles><rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/></rootfiles>'
            "</container>",
        )
        zf.writestr(
            "OEBPS/content.opf",
            '<?xml version="1.0"?><package xmlns="http://www.idpf.org/2007/opf">'
            '<manifest><item id="ch1" href="ch1.xhtml" media-type="application/xhtml+xml"/></manifest>'
            '<spine><itemref idref="ch1"/></spine></package>',
        )
        zf.writestr("OEBPS/ch1.xhtml", "<html><body><h1>Chapter One</h1><p>Offline EPUB works.</p></body></html>")
    md_out = tmp_path / "book.md"
    get_converter(FileFormat.EPUB, FileFormat.MD).convert(
        epub, md_out, FileFormat.EPUB, FileFormat.MD, ConversionOptions(), threading.Event()
    )
    md_text = md_out.read_text(encoding="utf-8")
    assert "# Chapter One" in md_text and "Offline EPUB works." in md_text


def test_ux01_through_ux08_ui_behaviors_and_clean_qss(qapp_session, tmp_path: Path) -> None:
    qt_warnings: list[str] = []

    def _msg_handler(msg_type, _ctx, message) -> None:
        if msg_type in (QtMsgType.QtWarningMsg, QtMsgType.QtCriticalMsg):
            if "Could not parse stylesheet" in message or "Unknown property" in message:
                qt_warnings.append(message)

    prev = qInstallMessageHandler(_msg_handler)
    try:
        settings_store = SettingsStore(tmp_path / "settings.json")
        win = MainWindow(
            history_store=HistoryStore(tmp_path / "history.json"),
            settings_store=settings_store,
            preset_store=PresetStore(tmp_path / "presets.json"),
            enable_tray=False,
            enable_hotkey=False,
        )
        win.apply_theme(ThemeMode.LIGHT, persist=False)
        win.apply_theme(ThemeMode.DARK, persist=False)
        assert qt_warnings == [], f"Invalid QSS warnings: {qt_warnings}"

        pdf_path = _make_pdf(tmp_path / "sample.pdf", pages=3)
        win.add_files_to_queue([pdf_path])
        QThreadPool.globalInstance().waitForDone(3000)
        QApplication.processEvents()

        # UX-05: Page count probed off GUI thread & live range validation flags out-of-bounds input
        assert win.queue_panel.items[0].page_count == 3
        ref = win.queue_panel._row_refs[0]
        assert ref.pages_edit is not None
        ref.pages_edit.setText("1-99")
        assert ref.pages_edit.property("invalid") is True
        ref.pages_edit.setText("1-2")
        assert ref.pages_edit.property("invalid") is False

        # UX-01 & UX-06: Per-row size delta pill + Reveal Output button
        out_mock = tmp_path / "sample.md"
        out_mock.write_text("# Done", encoding="utf-8")
        win.queue_panel.mark_item_finished(0, True, output_path=out_mock, input_bytes=10000, output_bytes=2500)
        assert "-75%" in ref.size_delta_lbl.text()
        assert not ref.reveal_btn.isHidden()

        # UX-03: Merged output filename visible ONLY in Merge mode
        assert win.action_bar._merged_name_edit.isHidden()
        win.action_bar.set_mode(ExecutionMode.MERGE)
        assert not win.action_bar._merged_name_edit.isHidden()
        win.action_bar.set_merged_filename("final_report")
        assert win.action_bar.merged_filename() == "final_report"

        # UX-04: Full-window frosted drop overlay exists
        assert hasattr(win, "_drop_overlay")

        # UX-07: Proactive missing-engine pill
        win.action_bar.show_missing_engine("FFmpeg missing", "winget install --id Gyan.FFmpeg")
        assert not win.action_bar._engine_pill.isHidden()
        win.action_bar.hide_missing_engine()
        assert win.action_bar._engine_pill.isHidden()

        # UX-08: Remember last output folder persistence
        win._on_remember_output_changed(True)
        loaded = settings_store.load()
        assert loaded.remember_output_dir is True

        # UX-02: QuickPreviewDialog PDF thumbnail grid toggle & rotate
        dlg = QuickPreviewDialog(pdf_path, parent=win)
        assert dlg._pdf_total_pages == 3
        dlg._toggle_pdf_page(2)
        dlg._rotate_pdf_page(1)
        assert dlg.selected_page_range() == "1, 3"
        assert dlg.page_rotations() == {1: 90}
        dlg.close()

        win.close()
    finally:
        qInstallMessageHandler(prev)
