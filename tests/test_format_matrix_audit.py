"""Cross-format Stress Matrix & Invariant Audit + Part A v1.1.0 Defect Regression Suite."""

from __future__ import annotations

import csv
import json
import subprocess
import threading
import time
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

import docx
import openpyxl
import pymupdf
import pytest
from PIL import Image, ImageDraw
from PySide6.QtWidgets import QSystemTrayIcon

from app.core.converters import get_converter
from app.core.converters.document import _join_visual_spans
from app.core.converters.media import find_ffmpeg, find_ffprobe
from app.core.history import HistoryStore
from app.core.merger import FileMerger
from app.core.models import ConversionOptions, FileFormat
from app.core.ocr_engine import filter_ocr_output, is_garbage_ocr_line
from app.core.settings import PresetStore, SettingsStore
from app.core.text_fidelity import fix_pdf_arabic_text, is_visually_reversed_arabic, restore_presentation_forms
from app.ui.main_window import MainWindow


def _has_presentation_forms(text: str) -> bool:
    return any(0xFB50 <= ord(c) <= 0xFDFF or 0xFE70 <= ord(c) <= 0xFEFF for c in text)


def _ffprobe_json(path: Path) -> dict:
    ffprobe = find_ffprobe()
    assert ffprobe is not None
    proc = subprocess.run(
        [
            str(ffprobe),
            "-v",
            "quiet",
            "-print_format",
            "json",
            "-show_format",
            "-show_streams",
            str(path),
        ],
        capture_output=True,
        text=True,
        check=True,
        timeout=20,
    )
    return json.loads(proc.stdout)


# =============================================================================
# PART A — 5 CONFIRMED v1.1.0 DEFECT REGRESSIONS
# =============================================================================


def test_part_a1_arabic_lam_alef_and_rtl_span_ordering() -> None:
    # 1. All Lam-Alef presentation forms (\uFEF5-\uFEFC) normalize strictly in logical order
    assert restore_presentation_forms("\uFEF5\uFEF6\uFEF7\uFEF8\uFEF9\uFEFA\uFEFB\uFEFC") == "لآلآلألألإلإلالا"
    assert restore_presentation_forms("\u0627\u0628\u062A\uFEFC\u0639") == "ابتلاع"

    # 2. Visually reversed Arabic containing Lam-Alef final form (\uFEFC) restores cleanly (never ابتالع)
    rev_ibtlaa = "\u0639\uFEFC\u062A\u0628\u0627"
    assert is_visually_reversed_arabic(rev_ibtlaa) is True
    assert fix_pdf_arabic_text(rev_ibtlaa) == "ابتلاع"

    # 3. Logical multi-span RTL PDF line: leftmost trailing letter 'ض' must attach at END of 'الأبيض', not front
    spans = [
        (190.0, 200.0, 12.0, 100.0, 0, "ض"),
        (200.0, 320.0, 12.0, 100.0, 0, "الجنود الثلاثة الأبي"),
    ]
    joined = _join_visual_spans(spans)
    assert joined == "الجنود الثلاثة الأبيض"
    assert not joined.startswith("ض")


def test_part_a2_chart_ocr_and_vector_axis_noise_filtered(tmp_path: Path) -> None:
    # OCR chart noise rejection
    for noise in ("bra! Cortas", "7a?", "s1ias) | 5 i |", "31.91!", 'ature 9 hy ill” 3'):
        assert is_garbage_ocr_line(noise) is True, f"Expected garbage rejection for {noise!r}"
    assert is_garbage_ocr_line("Portfolio Expected Return 2026", mean_conf=88.0) is False
    assert is_garbage_ocr_line("التحليل المالي للأسهم", mean_conf=55.0) is False

    cleaned = filter_ocr_output("bra! Cortas\n7a?\ns1ias) | 5 i |\nPortfolio Expected Return 2026")
    assert cleaned == "Portfolio Expected Return 2026"

    # Scattered vertical stack of 1-2 char vector axis labels in PDF dropped while keeping real prose
    pdf_path = tmp_path / "vector_axis_slide.pdf"
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((50, 60), "Capital Market Line Overview", fontsize=18)
    page.insert_text((50, 95), "The expected return increases linearly with systematic risk across portfolios.", fontsize=11)
    # Vertical stack of 6 isolated 1-2 char axis fragments
    for idx, frag in enumerate(("E(", "r", ")", "M", "R", "=")):
        page.insert_text((400, 150 + idx * 24), frag, fontsize=10)
    page.insert_text((50, 340), "Conclusion: Diversification eliminates unsystematic risk effectively.", fontsize=11)
    doc.save(str(pdf_path))
    doc.close()

    md_out = tmp_path / "vector_axis_slide.md"
    get_converter(FileFormat.PDF, FileFormat.MD).convert(
        pdf_path, md_out, FileFormat.PDF, FileFormat.MD, ConversionOptions(), threading.Event()
    )
    md = md_out.read_text(encoding="utf-8")
    assert "Capital Market Line Overview" in md
    assert "Diversification eliminates unsystematic risk" in md
    assert "\nE(\n" not in md and "\nM\n" not in md


def test_part_a3_heading_guards_bullet_wrapping_and_split_parens(tmp_path: Path) -> None:
    pdf_path = tmp_path / "slides_guards.pdf"
    doc = pymupdf.open()
    page = doc.new_page()
    # Body reference text at 11pt
    page.insert_text((50, 420), "Reference body line one at eleven points for baseline median sizing.", fontsize=11)
    page.insert_text((50, 440), "Reference body line two at eleven points for baseline median sizing.", fontsize=11)
    page.insert_text((50, 460), "Reference body line three at eleven points for baseline median sizing.", fontsize=11)

    # Split parenthesized heading
    page.insert_text((50, 60), "Lecture (1 1)", fontsize=18)
    # Large bullet that MUST NOT become a heading
    page.insert_text((50, 110), "• He sells the stock at the end of", fontsize=15)
    page.insert_text((62, 128), "the year for a clean profit.", fontsize=15)
    # Large math equation that MUST NOT become a heading
    page.insert_text((50, 175), "4.23 - 3 × 100 = 41%", fontsize=16)

    doc.save(str(pdf_path))
    doc.close()

    md_out = tmp_path / "slides_guards.md"
    get_converter(FileFormat.PDF, FileFormat.MD).convert(
        pdf_path, md_out, FileFormat.PDF, FileFormat.MD, ConversionOptions(), threading.Event()
    )
    md = md_out.read_text(encoding="utf-8")

    assert "# Lecture (11)" in md
    assert "## •" not in md and "### •" not in md and "# •" not in md
    assert "- He sells the stock at the end of the year for a clean profit." in md
    for line in md.splitlines():
        if "41%" in line:
            assert not line.lstrip().startswith("#"), f"Equation falsely promoted to heading: {line!r}"


def test_part_a4_math_summation_superscripts_and_stacked_fractions(tmp_path: Path) -> None:
    # 1. Garbled summation glyph mapping
    assert restore_presentation_forms("\u0DCD x_i = 10") == "∑ x_i = 10"
    assert restore_presentation_forms("\uF0E5 p_i") == "∑ p_i"

    # 2. Superscript detection via baseline shift + smaller font size
    sup_line = _join_visual_spans(
        [
            (50.0, 74.0, 12.0, 100.0, 0, "0.25"),
            (74.5, 79.0, 7.5, 95.0, 0, "2"),
            (84.0, 92.0, 12.0, 100.0, 0, "×"),
            (96.0, 120.0, 12.0, 100.0, 0, "0.40"),
            (120.5, 125.0, 7.5, 95.0, 0, "2"),
        ]
    )
    assert "0.25²" in sup_line and "0.40²" in sup_line
    assert "0.252" not in sup_line and "0.402" not in sup_line

    # 3. Stacked numeric/formula fraction with horizontal vector rule
    pdf_path = tmp_path / "stacked_fraction.pdf"
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((50, 60), "Return Calculation", fontsize=16)
    page.insert_text((50, 100), "Body line establishing baseline font size for this formula page.", fontsize=11)
    page.insert_text((100, 145), "4.23 - 3", fontsize=11)
    page.draw_line((95, 152), (155, 152), width=1.0)
    page.insert_text((120, 166), "3", fontsize=11)
    doc.save(str(pdf_path))
    doc.close()

    md_out = tmp_path / "stacked_fraction.md"
    get_converter(FileFormat.PDF, FileFormat.MD).convert(
        pdf_path, md_out, FileFormat.PDF, FileFormat.MD, ConversionOptions(), threading.Event()
    )
    md = md_out.read_text(encoding="utf-8")
    assert "(4.23 - 3) / 3" in md


def test_part_a5_instant_system_tray_single_click_restore_and_debounce(
    qapp_session, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    win = MainWindow(
        history_store=HistoryStore(tmp_path / "h.json"),
        settings_store=SettingsStore(tmp_path / "s.json"),
        preset_store=PresetStore(tmp_path / "p.json"),
        enable_tray=False,
        enable_hotkey=False,
    )
    win.hide()
    assert not win.isVisible()

    # Spy on summon_window to verify single-click restore + rapid-trigger debounce + <100ms latency
    calls = 0
    orig_summon = win.summon_window

    def _spy_summon() -> None:
        nonlocal calls
        calls += 1
        orig_summon()

    monkeypatch.setattr(win, "summon_window", _spy_summon)

    t0 = time.perf_counter()
    win._on_tray_activated(QSystemTrayIcon.ActivationReason.Trigger)
    elapsed_ms = (time.perf_counter() - t0) * 1000.0

    assert win.isVisible()
    assert calls == 1
    assert elapsed_ms < 100.0, f"Tray restore took {elapsed_ms:.1f}ms (expected < 100ms)"

    # Immediate DoubleClick within 250ms must be debounced (not double-invoked)
    win._on_tray_activated(QSystemTrayIcon.ActivationReason.DoubleClick)
    assert calls == 1

    # Context menu click must NOT trigger summon_window
    win._last_tray_summon_ts = 0.0
    win._on_tray_activated(QSystemTrayIcon.ActivationReason.Context)
    assert calls == 1

    win.quit_application()


# =============================================================================
# PART B — CROSS-FORMAT STRESS MATRIX & INVARIANT AUDIT
# =============================================================================


def test_audit_family_1_documents_matrix(qapp_session, tmp_path: Path) -> None:
    cancel = threading.Event()
    opts = ConversionOptions()

    # 1. Adversarial DOCX: Arabic Lam-Alef + English + merged table cell + inline styles
    docx_path = tmp_path / "adversarial.docx"
    d = docx.Document()
    d.add_heading("تقرير الثلاثة والابتلاع — Financial Audit", level=1)
    p = d.add_paragraph()
    p.add_run("Key insight: ").bold = True
    p.add_run("ابتلاع الثلاثة الأسبوع 2026 ∑ 0.25²")
    tbl = d.add_table(rows=2, cols=2)
    tbl.cell(0, 0).merge(tbl.cell(0, 1))
    tbl.cell(0, 0).text = "Merged Banner Header"
    tbl.cell(1, 0).text = "Metric"
    tbl.cell(1, 1).text = "35,000"
    d.save(str(docx_path))

    for target in (FileFormat.MD, FileFormat.HTML, FileFormat.TXT, FileFormat.RTF, FileFormat.PDF):
        out = tmp_path / f"from_docx.{target.value}"
        get_converter(FileFormat.DOCX, target).convert(docx_path, out, FileFormat.DOCX, target, opts, cancel)
        assert out.is_file() and out.stat().st_size > 0
        if target in (FileFormat.MD, FileFormat.HTML, FileFormat.TXT):
            txt = out.read_text(encoding="utf-8")
            assert "\ufffd" not in txt
            assert not _has_presentation_forms(txt)
            assert "ابتلاع" in txt and "الثلاثة" in txt and "35,000" in txt
            assert txt.count("Merged Banner Header") == 1

    # 2. PDF -> MD/TXT/DOCX round-trip from generated PDF
    pdf_src = tmp_path / "from_docx.pdf"
    md_from_pdf = tmp_path / "from_pdf.md"
    get_converter(FileFormat.PDF, FileFormat.MD).convert(pdf_src, md_from_pdf, FileFormat.PDF, FileFormat.MD, opts, cancel)
    pdf_md = md_from_pdf.read_text(encoding="utf-8")
    assert "\ufffd" not in pdf_md
    assert not _has_presentation_forms(pdf_md)
    assert "Financial Audit" in pdf_md and "35,000" in pdf_md

    # 3. Minimal valid EPUB -> MD
    epub_path = tmp_path / "sample.epub"
    with zipfile.ZipFile(epub_path, "w") as zf:
        zf.writestr("mimetype", "application/epub+zip")
        zf.writestr(
            "META-INF/container.xml",
            '<?xml version="1.0"?><container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">'
            '<rootfiles><rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/></rootfiles></container>',
        )
        zf.writestr(
            "OEBPS/content.opf",
            '<?xml version="1.0"?><package xmlns="http://www.idpf.org/2007/opf" version="3.0">'
            '<manifest><item id="c1" href="ch1.xhtml" media-type="application/xhtml+xml"/></manifest>'
            '<spine><itemref idref="c1"/></spine></package>',
        )
        zf.writestr(
            "OEBPS/ch1.xhtml",
            '<html xmlns="http://www.w3.org/1999/xhtml"><body><h1>EPUB Chapter</h1><p>تقرير الابتلاع الثلاثة 2026</p></body></html>',
        )
    epub_md = tmp_path / "from_epub.md"
    get_converter(FileFormat.EPUB, FileFormat.MD).convert(epub_path, epub_md, FileFormat.EPUB, FileFormat.MD, opts, cancel)
    epub_txt = epub_md.read_text(encoding="utf-8")
    assert "EPUB Chapter" in epub_txt and "الثلاثة" in epub_txt and "\ufffd" not in epub_txt

    # 4. Multi-file Document Merge (DOCX + TXT -> MD) preserves exact order
    txt_extra = tmp_path / "extra.txt"
    txt_extra.write_text("TAIL_MARKER_OMEGA\n", encoding="utf-8")
    merged_md = tmp_path / "merged_docs.md"
    FileMerger().merge([docx_path, txt_extra], FileFormat.MD, merged_md, opts, cancel)
    merged_txt = merged_md.read_text(encoding="utf-8")
    assert merged_txt.index("Financial Audit") < merged_txt.index("TAIL_MARKER_OMEGA")


def test_audit_family_2_data_matrix(tmp_path: Path) -> None:
    cancel = threading.Event()
    opts = ConversionOptions(csv_utf8_bom=True)

    # Adversarial CSV: quoted commas, embedded newline, Arabic, 15-digit ID, leading-zero code
    csv_path = tmp_path / "adversarial.csv"
    with csv_path.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["AccountID", "ZipCode", "City", "Notes"])
        w.writerow(["240224803712345", "00412", "Cairo, Egypt", "تقرير الثلاثة\nسطر ثاني"])
        w.writerow(["987654321098765", "00999", "Alexandria, EG", "Plain ASCII note"])

    # CSV -> XLSX -> CSV
    xlsx_out = tmp_path / "out.xlsx"
    get_converter(FileFormat.CSV, FileFormat.XLSX).convert(csv_path, xlsx_out, FileFormat.CSV, FileFormat.XLSX, opts, cancel)
    wb = openpyxl.load_workbook(xlsx_out, data_only=True)
    ws = wb.active
    assert ws is not None
    rows_xlsx = list(ws.iter_rows(values_only=True))
    wb.close()
    assert len(rows_xlsx) == 3
    assert str(rows_xlsx[1][0]) == "240224803712345"
    assert str(rows_xlsx[1][1]) == "00412"
    assert rows_xlsx[1][2] == "Cairo, Egypt"
    assert "تقرير الثلاثة" in str(rows_xlsx[1][3])

    csv_roundtrip = tmp_path / "roundtrip.csv"
    get_converter(FileFormat.XLSX, FileFormat.CSV).convert(xlsx_out, csv_roundtrip, FileFormat.XLSX, FileFormat.CSV, opts, cancel)
    raw_bytes = csv_roundtrip.read_bytes()
    assert raw_bytes.startswith(b"\xef\xbb\xbf"), "UTF-8 BOM missing for Excel Arabic compatibility"
    rt_text = raw_bytes.decode("utf-8-sig")
    assert "240224803712345" in rt_text and "00412" in rt_text and "تقرير الثلاثة" in rt_text

    # CSV -> JSON -> XML -> MD
    json_out = tmp_path / "out.json"
    get_converter(FileFormat.CSV, FileFormat.JSON).convert(csv_path, json_out, FileFormat.CSV, FileFormat.JSON, opts, cancel)
    parsed_json = json.loads(json_out.read_text(encoding="utf-8"))
    assert len(parsed_json) == 2
    assert str(parsed_json[0]["AccountID"]) == "240224803712345"
    assert str(parsed_json[0]["ZipCode"]) == "00412"

    xml_out = tmp_path / "out.xml"
    get_converter(FileFormat.JSON, FileFormat.XML).convert(json_out, xml_out, FileFormat.JSON, FileFormat.XML, opts, cancel)
    root = ET.fromstring(xml_out.read_text(encoding="utf-8"))
    assert len(list(root)) == 2

    md_out = tmp_path / "out.md"
    get_converter(FileFormat.CSV, FileFormat.MD).convert(csv_path, md_out, FileFormat.CSV, FileFormat.MD, opts, cancel)
    md_tbl = md_out.read_text(encoding="utf-8")
    assert "240224803712345" in md_tbl and "Cairo, Egypt" in md_tbl and "<br>" in md_tbl

    # Multi-CSV -> multi-sheet XLSX merge
    csv2 = tmp_path / "second.csv"
    csv2.write_text("Key,Val\nAlpha,100\n", encoding="utf-8")
    merged_xlsx = tmp_path / "merged_sheets.xlsx"
    FileMerger().merge([csv_path, csv2], FileFormat.XLSX, merged_xlsx, opts, cancel)
    wb_m = openpyxl.load_workbook(merged_xlsx)
    assert len(wb_m.sheetnames) == 2
    wb_m.close()


def test_audit_family_3_images_matrix(qapp_session, tmp_path: Path) -> None:
    cancel = threading.Event()
    opts = ConversionOptions()

    # 1. Transparent RGBA PNG -> JPG & BMP must composite onto WHITE (not black!)
    rgba_path = tmp_path / "alpha.png"
    rgba = Image.new("RGBA", (80, 60), (0, 0, 0, 0))
    draw = ImageDraw.Draw(rgba)
    draw.rectangle((20, 15, 60, 45), fill=(30, 90, 200, 255))
    rgba.save(rgba_path, format="PNG")

    for target in (FileFormat.JPG, FileFormat.BMP, FileFormat.WEBP, FileFormat.TIFF):
        out = tmp_path / f"from_rgba.{target.value}"
        get_converter(FileFormat.PNG, target).convert(rgba_path, out, FileFormat.PNG, target, opts, cancel)
        with Image.open(out) as im:
            assert im.size == (80, 60)
            if target in (FileFormat.JPG, FileFormat.BMP):
                px = im.convert("RGB").getpixel((2, 2))
                assert all(c >= 248 for c in px), f"{target} transparent corner composited to {px} instead of white"

    # 2. CMYK JPEG -> PNG must convert cleanly to RGB without inverting/crashing
    cmyk_path = tmp_path / "cmyk.jpg"
    Image.new("CMYK", (64, 48), (0, 255, 255, 0)).save(cmyk_path, format="JPEG")
    png_from_cmyk = tmp_path / "from_cmyk.png"
    get_converter(FileFormat.JPG, FileFormat.PNG).convert(cmyk_path, png_from_cmyk, FileFormat.JPG, FileFormat.PNG, opts, cancel)
    with Image.open(png_from_cmyk) as im:
        assert im.mode in ("RGB", "RGBA") and im.size == (64, 48)

    # 3. EXIF Orientation=6 (90° CW) JPEG -> PNG must be transposed upright (height/width swapped)
    exif_path = tmp_path / "rotated.jpg"
    raw_im = Image.new("RGB", (100, 60), (40, 120, 220))
    exif = raw_im.getexif()
    exif[274] = 6  # Orientation = Rotate 90 CW
    raw_im.save(exif_path, format="JPEG", exif=exif.tobytes())
    upright_png = tmp_path / "upright.png"
    get_converter(FileFormat.JPG, FileFormat.PNG).convert(exif_path, upright_png, FileFormat.JPG, FileFormat.PNG, opts, cancel)
    with Image.open(upright_png) as im:
        assert im.size == (60, 100), f"EXIF orientation not applied: got {im.size}"

    # 4. Animated 3-frame GIF -> animated WebP preserves all frames
    gif_path = tmp_path / "anim.gif"
    frames = [
        Image.new("RGB", (48, 48), (220, 40, 40)),
        Image.new("RGB", (48, 48), (40, 200, 40)),
        Image.new("RGB", (48, 48), (40, 40, 220)),
    ]
    frames[0].save(gif_path, format="GIF", save_all=True, append_images=frames[1:], duration=100, loop=0)
    webp_anim = tmp_path / "anim.webp"
    get_converter(FileFormat.GIF, FileFormat.WEBP).convert(gif_path, webp_anim, FileFormat.GIF, FileFormat.WEBP, opts, cancel)
    with Image.open(webp_anim) as im:
        assert getattr(im, "n_frames", 1) == 3

    # 5. Multi-size ICO from PNG
    ico_out = tmp_path / "icon.ico"
    get_converter(FileFormat.PNG, FileFormat.ICO).convert(rgba_path, ico_out, FileFormat.PNG, FileFormat.ICO, opts, cancel)
    with Image.open(ico_out) as im:
        assert len(im.info.get("sizes", set())) >= 2

    # 6. SVG -> PNG
    svg_path = tmp_path / "shape.svg"
    svg_path.write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" width="120" height="80">'
        '<rect width="120" height="80" fill="#14171F"/><circle cx="60" cy="40" r="24" fill="#F4F5F7"/></svg>',
        encoding="utf-8",
    )
    svg_png = tmp_path / "shape.png"
    get_converter(FileFormat.SVG, FileFormat.PNG).convert(svg_path, svg_png, FileFormat.SVG, FileFormat.PNG, opts, cancel)
    with Image.open(svg_png) as im:
        assert im.width >= 100 and im.height >= 60
        assert im.convert("RGB").getpixel((im.width // 2, im.height // 2))[0] > 200

    # 7. Multi-Image -> single PDF merge
    merged_pdf = tmp_path / "images_merged.pdf"
    FileMerger().merge([rgba_path, png_from_cmyk], FileFormat.PDF, merged_pdf, opts, cancel)
    with pymupdf.open(merged_pdf) as pdf_doc:
        assert len(pdf_doc) == 2


def test_audit_family_4_media_matrix(tmp_path: Path) -> None:
    ffmpeg = find_ffmpeg()
    ffprobe = find_ffprobe()
    if ffmpeg is None or ffprobe is None:
        pytest.skip("FFmpeg/ffprobe not available on host")

    cancel = threading.Event()
    opts = ConversionOptions()

    # 1. Generate adversarial odd-dimension (321x241) synthetic video with audio (1.5s)
    odd_mkv = tmp_path / "odd_321x241.mkv"
    subprocess.run(
        [
            str(ffmpeg),
            "-y",
            "-f",
            "lavfi",
            "-i",
            "testsrc=duration=1.5:size=321x241:rate=15",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=440:duration=1.5:sample_rate=44100",
            "-c:v",
            "mpeg4",
            "-c:a",
            "pcm_s16le",
            str(odd_mkv),
        ],
        check=True,
        capture_output=True,
        timeout=30,
    )

    # Convert odd-dimension MKV -> MP4 (must enforce even dims + yuv420p + audio stream)
    mp4_out = tmp_path / "even.mp4"
    get_converter(FileFormat.MKV, FileFormat.MP4).convert(odd_mkv, mp4_out, FileFormat.MKV, FileFormat.MP4, opts, cancel)
    info_mp4 = _ffprobe_json(mp4_out)
    v_streams = [s for s in info_mp4["streams"] if s["codec_type"] == "video"]
    a_streams = [s for s in info_mp4["streams"] if s["codec_type"] == "audio"]
    assert len(v_streams) == 1 and len(a_streams) == 1
    assert int(v_streams[0]["width"]) % 2 == 0 and int(v_streams[0]["height"]) % 2 == 0
    assert v_streams[0].get("pix_fmt") == "yuv420p"
    assert abs(float(info_mp4["format"]["duration"]) - 1.5) <= 0.5

    # Video -> GIF (2-pass palettegen/paletteuse, animated n_frames > 1)
    gif_out = tmp_path / "clip.gif"
    get_converter(FileFormat.MP4, FileFormat.GIF).convert(mp4_out, gif_out, FileFormat.MP4, FileFormat.GIF, opts, cancel)
    with Image.open(gif_out) as gim:
        assert getattr(gim, "n_frames", 1) > 1

    # Video -> MP3, WAV -> FLAC & OGG
    mp3_out = tmp_path / "audio.mp3"
    get_converter(FileFormat.MP4, FileFormat.MP3).convert(mp4_out, mp3_out, FileFormat.MP4, FileFormat.MP3, opts, cancel)
    info_mp3 = _ffprobe_json(mp3_out)
    assert any(s["codec_type"] == "audio" for s in info_mp3["streams"])
    assert abs(float(info_mp3["format"]["duration"]) - 1.5) <= 0.5

    wav_src = tmp_path / "tone.wav"
    get_converter(FileFormat.MP3, FileFormat.WAV).convert(mp3_out, wav_src, FileFormat.MP3, FileFormat.WAV, opts, cancel)
    for target in (FileFormat.FLAC, FileFormat.OGG):
        a_out = tmp_path / f"tone.{target.value}"
        get_converter(FileFormat.WAV, target).convert(wav_src, a_out, FileFormat.WAV, target, opts, cancel)
        info_a = _ffprobe_json(a_out)
        assert any(s["codec_type"] == "audio" for s in info_a["streams"])
        assert int(info_a["streams"][0].get("sample_rate", 0)) > 0

    # Mixed-resolution + silent video merge (mp4_out with audio + silent 240x180 clip -> MP4)
    silent_mp4 = tmp_path / "silent_240x180.mp4"
    subprocess.run(
        [
            str(ffmpeg),
            "-y",
            "-f",
            "lavfi",
            "-i",
            "testsrc=duration=1.0:size=240x180:rate=15",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            str(silent_mp4),
        ],
        check=True,
        capture_output=True,
        timeout=30,
    )
    merged_mp4 = tmp_path / "merged_video.mp4"
    FileMerger().merge([mp4_out, silent_mp4], FileFormat.MP4, merged_mp4, opts, cancel)
    info_m = _ffprobe_json(merged_mp4)
    mv = [s for s in info_m["streams"] if s["codec_type"] == "video"]
    ma = [s for s in info_m["streams"] if s["codec_type"] == "audio"]
    assert len(mv) == 1 and len(ma) == 1
    assert int(mv[0]["width"]) % 2 == 0 and int(mv[0]["height"]) % 2 == 0
    assert abs(float(info_m["format"]["duration"]) - 2.5) <= 0.6


# =============================================================================
# PART C — TARGETED REGRESSIONS FOR LEC 9 PDF-TO-MARKDOWN DEFECTS
# =============================================================================


def test_lec9_regression_1_lecture_headings_and_parenthesized_numbers_preserved(tmp_path: Path) -> None:
    """Split lecture headings with (10), (1 1), and vertically split (9) must never lose digits or dashes."""
    pdf_path = tmp_path / "lec_headings.pdf"
    doc = pymupdf.open()
    page = doc.new_page()
    # Body reference lines at 11pt
    page.insert_text((50, 500), "Reference body line one establishing eleven point median body size.", fontsize=11)
    page.insert_text((50, 520), "Reference body line two establishing eleven point median body size.", fontsize=11)
    page.insert_text((50, 540), "Reference body line three establishing eleven point median body size.", fontsize=11)

    # Case 1: Horizontally split 'Lecture (10) - English Section' across 6 micro-blocks
    page.insert_text((50, 70), "Lecture", fontsize=16)
    page.insert_text((112, 70), "(", fontsize=16)
    page.insert_text((119, 70), "10", fontsize=16)
    page.insert_text((138, 70), ")", fontsize=16)
    page.insert_text((148, 70), "-", fontsize=16)
    page.insert_text((160, 70), "English Section", fontsize=16)

    page.insert_text((50, 110), "Body separator between heading examples.", fontsize=11)

    # Case 2: Horizontally split 'Lecture (1 1) - English Section'
    page.insert_text((50, 150), "Lecture (", fontsize=16)
    page.insert_text((120, 150), "1", fontsize=16)
    page.insert_text((131, 150), "1", fontsize=16)
    page.insert_text((142, 150), ")", fontsize=16)
    page.insert_text((152, 150), "-", fontsize=16)
    page.insert_text((164, 150), "English Section", fontsize=16)

    page.insert_text((50, 190), "Second body separator.", fontsize=11)

    # Case 3: Vertically split 'Lecture (\n9\n)'
    page.insert_text((50, 230), "Lecture (", fontsize=16)
    page.insert_text((50, 252), "9", fontsize=16)
    page.insert_text((50, 274), ")", fontsize=16)

    # Vertical 6-item chart axis stack must STILL be dropped
    for idx, frag in enumerate(("E(", "r", ")", "M", "R", "=")):
        page.insert_text((420, 300 + idx * 24), frag, fontsize=10)

    doc.save(str(pdf_path))
    doc.close()

    md_out = tmp_path / "lec_headings.md"
    get_converter(FileFormat.PDF, FileFormat.MD).convert(
        pdf_path, md_out, FileFormat.PDF, FileFormat.MD, ConversionOptions(), threading.Event()
    )
    md = md_out.read_text(encoding="utf-8")

    assert "Lecture (10) - English Section" in md
    assert "Lecture (11) - English Section" in md
    assert "Lecture (9)" in md
    assert "Lecture English Section" not in md
    assert "Lecture (English Section" not in md
    assert "Lecture (\n\n9" not in md
    assert "\nE(\n" not in md


def test_lec9_regression_2_numbered_list_prefixes_preserved(tmp_path: Path) -> None:
    """Numbered MCQs (1., 2., 3.) and hyphenated numbered items (1-) must NOT be converted to '- ' bullets."""
    pdf_path = tmp_path / "numbered_mcqs.pdf"
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((50, 60), "Practice Questions", fontsize=16)
    page.insert_text((50, 100), "1. Consider the CAPM model with a risk-free rate", fontsize=11)
    page.insert_text((64, 116), "and expected market return of twelve percent.", fontsize=11)
    page.insert_text((50, 140), "2. Evaluate portfolio beta across sectors.", fontsize=11)
    page.insert_text((50, 164), "3. Calculate margin call price for the account.", fontsize=11)
    page.insert_text((50, 200), "1- First hyphenated requirement item.", fontsize=11)
    doc.save(str(pdf_path))
    doc.close()

    md_out = tmp_path / "numbered_mcqs.md"
    get_converter(FileFormat.PDF, FileFormat.MD).convert(
        pdf_path, md_out, FileFormat.PDF, FileFormat.MD, ConversionOptions(), threading.Event()
    )
    md = md_out.read_text(encoding="utf-8")

    assert "1. Consider the CAPM model with a risk-free rate and expected market return of twelve percent." in md
    assert "2. Evaluate portfolio beta across sectors." in md
    assert "3. Calculate margin call price for the account." in md
    assert "1- First hyphenated requirement item." in md
    assert "- Consider the CAPM" not in md
    assert "- Calculate margin call price" not in md


def test_lec9_regression_3_two_column_slide_headings_not_dropped_or_fused(tmp_path: Path) -> None:
    """Two-column slide headings ('What is Fundamental\\nAnalysis ?' + 'What is Technical\\nAnalysis ?') stay distinct."""
    pdf_path = tmp_path / "two_col_headings.pdf"
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((50, 420), "Reference body line one establishing eleven point median body size.", fontsize=11)
    page.insert_text((50, 440), "Reference body line two establishing eleven point median body size.", fontsize=11)

    # Left column heading
    page.insert_text((50, 90), "What is Fundamental", fontsize=16)
    page.insert_text((50, 114), "Analysis ?", fontsize=16)
    # Right column heading on same y-coordinates
    page.insert_text((340, 90), "What is Technical", fontsize=16)
    page.insert_text((340, 114), "Analysis ?", fontsize=16)

    doc.save(str(pdf_path))
    doc.close()

    md_out = tmp_path / "two_col_headings.md"
    get_converter(FileFormat.PDF, FileFormat.MD).convert(
        pdf_path, md_out, FileFormat.PDF, FileFormat.MD, ConversionOptions(), threading.Event()
    )
    md = md_out.read_text(encoding="utf-8")

    assert "What is Fundamental Analysis ?" in md
    assert "What is Technical Analysis ?" in md
    assert "What is Fundamental What is Technical" not in md
    assert "\n## Analysis ?\n" not in md and "\n# Analysis ?\n" not in md


def test_lec9_regression_4_split_glyph_arabic_lam_alef_vs_valid_al() -> None:
    """Both zero-width/visual-RTL split-glyph Lam-Alef and Office CMap inversions restore لا without breaking ال."""
    from app.core.converters.document import _reconstruct_arabic_span_from_rawdict

    # 1. Zero-width second char in rawdict (inverted CMap ligature emitting 'ا' + zero-width 'ل') -> 'ابتلاع'
    span_zero_width = {
        "chars": [
            {"c": "ا", "bbox": (524.0, 10.0, 528.0, 22.0)},
            {"c": "ب", "bbox": (519.0, 10.0, 524.0, 22.0)},
            {"c": "ت", "bbox": (513.0, 10.0, 519.0, 22.0)},
            {"c": "ا", "bbox": (502.0, 10.0, 513.0, 22.0)},
            {"c": "ل", "bbox": (513.0, 10.0, 513.0, 22.0)},  # zero-width ligature partner
            {"c": "ع", "bbox": (492.0, 10.0, 502.0, 22.0)},
        ]
    }
    assert restore_presentation_forms(_reconstruct_arabic_span_from_rawdict(span_zero_width)) == "ابتلاع"

    # 2. Two separate glyphs in RTL span where 'ا' is visually to the LEFT of 'ل' (spells لا) -> 'الثلاثة'
    span_visual_la = {
        "chars": [
            {"c": "ا", "bbox": (484.0, 10.0, 488.0, 22.0)},
            {"c": "ل", "bbox": (479.0, 10.0, 484.0, 22.0)},
            {"c": "ث", "bbox": (473.0, 10.0, 479.0, 22.0)},
            {"c": "ا", "bbox": (463.0, 10.0, 467.0, 22.0)},  # left of ل
            {"c": "ل", "bbox": (468.0, 10.0, 473.0, 22.0)},  # right of ا -> visually لا!
            {"c": "ث", "bbox": (457.0, 10.0, 463.0, 22.0)},
            {"c": "ة", "bbox": (449.0, 10.0, 457.0, 22.0)},
        ]
    }
    assert restore_presentation_forms(_reconstruct_arabic_span_from_rawdict(span_visual_la)) == "الثلاثة"

    # 3. Genuine 'ال' words (positive-width glyphs with 'ا' to the RIGHT of 'ل') remain untouched
    span_valid_al = {
        "chars": [
            {"c": "ا", "bbox": (440.7, 10.0, 444.6, 22.0)},
            {"c": "ل", "bbox": (436.2, 10.0, 440.7, 22.0)},
            {"c": "م", "bbox": (426.5, 10.0, 436.2, 22.0)},
            {"c": "ط", "bbox": (415.2, 10.0, 426.5, 22.0)},
            {"c": "ر", "bbox": (408.5, 10.0, 415.2, 22.0)},
            {"c": "ق", "bbox": (401.9, 10.0, 408.5, 22.0)},
            {"c": "ة", "bbox": (392.8, 10.0, 401.9, 22.0)},
        ]
    }
    assert restore_presentation_forms(_reconstruct_arabic_span_from_rawdict(span_valid_al)) == "المطرقة"

    # 4. Text-level restoration: Office CMap inversions + Presentation-Form mixed reversed runs
    assert restore_presentation_forms("نموذج ابتالع الشرائي و الجنود الثالثة الأبيض") == "نموذج ابتلاع الشرائي و الجنود الثلاثة الأبيض"
    assert restore_presentation_forms("المطرقة الشهاب الجنود المحاضرة الثالثة") == "المطرقة الشهاب الجنود المحاضرة الثالثة"
    assert restore_presentation_forms("ال يوجد خطر") == "لا يوجد خطر"

    # Mixed Presentation Forms + already-logical base 'لا' inside a visually-reversed RTL run
    rev_mixed_pf = "\uFECA\u0644\u0627\uFE98\uFE91\uFE8D"  # ع(final) + لا + ت(medial) + ب(initial) + ا(isolated)
    assert fix_pdf_arabic_text(rev_mixed_pf) == "ابتلاع"
