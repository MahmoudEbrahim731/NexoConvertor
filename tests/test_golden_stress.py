"""Golden Stress-Test Suite covering all 6 real-world end-to-end conversion & merge scenarios."""

from __future__ import annotations

import subprocess
import threading
from pathlib import Path
from unittest.mock import patch

import docx
import pymupdf
import pytest
from PIL import Image, ImageDraw, ImageFont

from app.core.converters import get_converter
from app.core.converters.document import render_html_to_pdf
from app.core.ffmpeg_locator import find_ffmpeg
from app.core.merger import FileMerger
from app.core.models import ConversionOptions, FileFormat, QualityPreset
from app.core.ocr_engine import find_tesseract


def test_golden_01_mixed_arabic_english_pdf_with_table_to_md_html_docx(qapp_session, tmp_path: Path) -> None:
    """Scenario 1: Mixed Arabic + English PDF with tables -> MD, HTML, DOCX (RTL alignment & clean cells)."""
    html_src = (
        "<!DOCTYPE html><html><head><meta charset='utf-8'/>"
        "<style>"
        "body { font-family: 'Segoe UI', Tahoma, Arial, sans-serif; font-size: 11pt; margin: 24px; }"
        "table { border-collapse: collapse; width: 100%; }"
        "th, td { border: 1px solid #444; padding: 6px; }"
        "</style></head><body>"
        "<h1>Quarterly Bilingual Report</h1>"
        "<p dir='rtl'>تقرير مالي شامل للربع الأول مع جدول البيانات.</p>"
        "<table dir='rtl'>"
        "<tr><th>البند</th><th>المبلغ</th><th>Status</th></tr>"
        "<tr><td>الإيرادات</td><td>10,000</td><td>Approved</td></tr>"
        "<tr><td>المصروفات</td><td>4,500</td><td>Verified</td></tr>"
        "</table></body></html>"
    )
    pdf_path = tmp_path / "bilingual_table.pdf"
    render_html_to_pdf(html_src, pdf_path)

    cancel = threading.Event()
    opts = ConversionOptions(auto_ocr=False)

    # PDF -> MD
    md_out = tmp_path / "bilingual.md"
    get_converter(FileFormat.PDF, FileFormat.MD).convert(
        pdf_path, md_out, FileFormat.PDF, FileFormat.MD, opts, cancel
    )
    md_text = md_out.read_text(encoding="utf-8")
    assert "Quarterly Bilingual Report" in md_text
    assert "10,000" in md_text
    assert "Approved" in md_text
    assert "الإيرادات" in md_text or "تقرير" in md_text

    # PDF -> HTML (verify RTL table alignment rule present)
    html_out = tmp_path / "bilingual.html"
    get_converter(FileFormat.PDF, FileFormat.HTML).convert(
        pdf_path, html_out, FileFormat.PDF, FileFormat.HTML, opts, cancel
    )
    html_text = html_out.read_text(encoding="utf-8")
    assert 'table[dir="rtl"] th, table[dir="rtl"] td { text-align: right; }' in html_text
    assert "Quarterly Bilingual Report" in html_text

    # PDF -> DOCX
    docx_out = tmp_path / "bilingual.docx"
    get_converter(FileFormat.PDF, FileFormat.DOCX).convert(
        pdf_path, docx_out, FileFormat.PDF, FileFormat.DOCX, opts, cancel
    )
    doc = docx.Document(str(docx_out))
    full_docx = "\n".join(p.text for p in doc.paragraphs) + "\n" + "\n".join(
        c.text for t in doc.tables for r in t.rows for c in r.cells
    )
    assert "Quarterly Bilingual Report" in full_docx
    assert "Approved" in full_docx


def test_golden_02_scanned_image_only_pdf_to_ocr_and_searchable_pdf(tmp_path: Path) -> None:
    """Scenario 2: Image-only scanned PDF -> OCR Markdown & Searchable PDF (live Tesseract or clean mock)."""
    img = Image.new("RGB", (960, 260), (255, 255, 255))
    draw = ImageDraw.Draw(img)
    try:
        font = ImageFont.truetype("arial.ttf", 48)
    except OSError:
        font = ImageFont.load_default()
    draw.text((40, 90), "Golden OCR Stress Check 2026", fill=(0, 0, 0), font=font)
    img_path = tmp_path / "scan_page.png"
    img.save(img_path, format="PNG")
    img.close()

    scanned_pdf = tmp_path / "scanned_only.pdf"
    doc = pymupdf.open()
    page = doc.new_page(width=600, height=200)
    page.insert_image(pymupdf.Rect(0, 0, 600, 200), filename=str(img_path))
    doc.save(str(scanned_pdf))
    doc.close()

    if find_tesseract() is not None:
        md_out = tmp_path / "scanned.md"
        get_converter(FileFormat.PDF, FileFormat.MD).convert(
            scanned_pdf,
            md_out,
            FileFormat.PDF,
            FileFormat.MD,
            ConversionOptions(auto_ocr=True, ocr_language="eng"),
            threading.Event(),
        )
        assert "Golden" in md_out.read_text(encoding="utf-8")

        searchable_out = tmp_path / "searchable.pdf"
        get_converter(FileFormat.PDF, FileFormat.PDF).convert(
            scanned_pdf,
            searchable_out,
            FileFormat.PDF,
            FileFormat.PDF,
            ConversionOptions(pdf_searchable_ocr=True, ocr_language="eng"),
            threading.Event(),
        )
        with pymupdf.open(searchable_out) as out_doc:
            assert "Golden" in out_doc[0].get_text("text")
    else:
        # Clean offline fallback mock if Tesseract is absent on CI host
        fake_pdf = pymupdf.open()
        fake_pdf.new_page(width=600, height=200).insert_text((40, 100), "Golden OCR Stress Check 2026")
        fake_bytes = fake_pdf.tobytes()
        fake_pdf.close()
        with patch("app.core.converters.document.ocr_image_to_pdf_bytes", return_value=fake_bytes):
            searchable_out = tmp_path / "searchable_mock.pdf"
            get_converter(FileFormat.PDF, FileFormat.PDF).convert(
                scanned_pdf,
                searchable_out,
                FileFormat.PDF,
                FileFormat.PDF,
                ConversionOptions(pdf_searchable_ocr=True, ocr_language="eng"),
                threading.Event(),
            )
            with pymupdf.open(searchable_out) as out_doc:
                assert "Golden OCR Stress Check 2026" in out_doc[0].get_text("text")


def test_golden_03_semicolon_arabic_csv_to_xlsx_and_bom_csv_roundtrip(tmp_path: Path) -> None:
    """Scenario 3: Semicolon-delimited (;) Arabic CSV -> XLSX -> UTF-8 BOM CSV (Excel-safe, zero mojibake)."""
    src_csv = tmp_path / "arabic_semi.csv"
    src_csv.write_text(
        "الرمز;الاسم;المدينة\n0042;أحمد محمود;القاهرة\n0099;سارة علي;الإسكندرية\n",
        encoding="utf-8",
    )

    xlsx_out = tmp_path / "arabic.xlsx"
    get_converter(FileFormat.CSV, FileFormat.XLSX).convert(
        src_csv, xlsx_out, FileFormat.CSV, FileFormat.XLSX, ConversionOptions(), threading.Event()
    )

    csv_back = tmp_path / "arabic_excel.csv"
    get_converter(FileFormat.XLSX, FileFormat.CSV).convert(
        xlsx_out, csv_back, FileFormat.XLSX, FileFormat.CSV, ConversionOptions(), threading.Event()
    )

    raw_bytes = csv_back.read_bytes()
    assert raw_bytes.startswith(b"\xef\xbb\xbf"), "UTF-8 BOM required for Excel Arabic compatibility"
    decoded = raw_bytes.decode("utf-8-sig")
    assert "0042" in decoded
    assert "أحمد محمود" in decoded
    assert "الإسكندرية" in decoded


def test_golden_04_transparent_rgba_png_to_bmp_jpg_and_pdf(tmp_path: Path) -> None:
    """Scenario 4: Transparent RGBA PNG -> BMP, JPG, PDF (white composite, zero black artifacts, A4/DPI fit)."""
    src_png = tmp_path / "transparent_big.png"
    im = Image.new("RGBA", (2400, 1600), (0, 0, 0, 0))
    draw = ImageDraw.Draw(im)
    draw.rectangle((400, 400, 2000, 1200), fill=(25, 110, 210, 255))
    im.save(src_png, format="PNG")
    im.close()

    bmp_out = tmp_path / "out.bmp"
    get_converter(FileFormat.PNG, FileFormat.BMP).convert(
        src_png, bmp_out, FileFormat.PNG, FileFormat.BMP, ConversionOptions(), threading.Event()
    )
    with Image.open(bmp_out) as check_bmp:
        assert check_bmp.convert("RGB").getpixel((5, 5)) == (255, 255, 255)

    jpg_out = tmp_path / "out.jpg"
    get_converter(FileFormat.PNG, FileFormat.JPG).convert(
        src_png, jpg_out, FileFormat.PNG, FileFormat.JPG, ConversionOptions(), threading.Event()
    )
    with Image.open(jpg_out) as check_jpg:
        r, g, b = check_jpg.convert("RGB").getpixel((5, 5))
        assert r >= 250 and g >= 250 and b >= 250

    pdf_out = tmp_path / "out.pdf"
    get_converter(FileFormat.PNG, FileFormat.PDF).convert(
        src_png, pdf_out, FileFormat.PNG, FileFormat.PDF, ConversionOptions(quality_preset=QualityPreset.BALANCED), threading.Event()
    )
    with pymupdf.open(pdf_out) as doc:
        assert doc[0].rect.width <= 843.0 and doc[0].rect.height <= 596.0


def test_golden_05_animated_gif_to_animated_webp_preserves_frames(tmp_path: Path) -> None:
    """Scenario 5: Multi-frame animated GIF -> animated WEBP preserves frame count > 1."""
    gif_path = tmp_path / "spinner.gif"
    frames = [
        Image.new("RGBA", (64, 64), (200, 40, 40, 255)),
        Image.new("RGBA", (64, 64), (40, 200, 40, 255)),
        Image.new("RGBA", (64, 64), (40, 40, 200, 255)),
    ]
    frames[0].save(gif_path, format="GIF", save_all=True, append_images=frames[1:], duration=120, loop=0)
    for f in frames:
        f.close()

    webp_out = tmp_path / "spinner.webp"
    get_converter(FileFormat.GIF, FileFormat.WEBP).convert(
        gif_path, webp_out, FileFormat.GIF, FileFormat.WEBP, ConversionOptions(), threading.Event()
    )
    with Image.open(webp_out) as check:
        assert getattr(check, "n_frames", 1) == 3


def test_golden_06_mixed_resolution_and_silent_clip_video_merge(tmp_path: Path) -> None:
    """Scenario 6: Mixed-resolution + silent-clip video merge normalizes SAR/FPS/silence + faststart."""
    ffmpeg = find_ffmpeg()
    clip1 = tmp_path / "clip_audio_320x240.mp4"
    clip2 = tmp_path / "clip_silent_480x360.mp4"
    merged_mp4 = tmp_path / "merged_mixed.mp4"

    if ffmpeg is not None:
        # Generate two tiny synthetic clips (0.4s each): one 320x240 with tone audio, one 480x360 silent
        r1 = subprocess.run(
            [
                str(ffmpeg), "-y", "-f", "lavfi", "-i", "color=c=blue:s=320x240:d=0.4",
                "-f", "lavfi", "-i", "sine=frequency=440:duration=0.4",
                "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", str(clip1),
            ],
            capture_output=True,
            timeout=20,
        )
        r2 = subprocess.run(
            [
                str(ffmpeg), "-y", "-f", "lavfi", "-i", "color=c=red:s=480x360:d=0.4",
                "-c:v", "libx264", "-pix_fmt", "yuv420p", "-an", str(clip2),
            ],
            capture_output=True,
            timeout=20,
        )
        if r1.returncode == 0 and r2.returncode == 0:
            FileMerger().merge(
                [clip1, clip2],
                FileFormat.MP4,
                merged_mp4,
                ConversionOptions(),
                threading.Event(),
            )
            assert merged_mp4.is_file() and merged_mp4.stat().st_size > 1000
            return

    # Fallback deterministic filtergraph validation if FFmpeg isn't available
    clip1.write_bytes(b"mp4a")
    clip2.write_bytes(b"mp4b")
    captured_args: list[list[str]] = []

    def _fake_run(args, _dur, _cancel, _cb=None):
        captured_args.append(list(args))
        Path(args[-1]).write_bytes(b"merged")

    fake_infos = [
        {"has_video": True, "has_audio": True, "has_subtitle": False, "width": 320, "height": 240, "fps": 30.0},
        {"has_video": True, "has_audio": False, "has_subtitle": False, "width": 480, "height": 360, "fps": 24.0},
    ]
    with (
        patch("app.core.merger.find_ffmpeg", return_value=Path("ffmpeg.exe")),
        patch("app.core.converters.media.probe_duration_seconds", return_value=0.5),
        patch("app.core.converters.media.probe_media_streams", side_effect=fake_infos),
        patch("app.core.converters.media.run_ffmpeg_with_progress", side_effect=_fake_run),
    ):
        FileMerger().merge([clip1, clip2], FileFormat.MP4, merged_mp4, ConversionOptions(), threading.Event())
    assert captured_args
    joined = " ".join(captured_args[0])
    assert "setsar=1" in joined
    assert "anullsrc=" in joined
    assert "+faststart" in joined
