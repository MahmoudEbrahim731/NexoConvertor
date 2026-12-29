"""Comprehensive unit tests for Document, Data, Image, and Media converters."""

from __future__ import annotations

import json
import math
import struct
import threading
import wave
from pathlib import Path

import openpyxl
import pymupdf
import pytest
from PIL import Image

from app.core.converters import get_converter
from app.core.converters.base import ConversionError
from app.core.converters.document import render_html_to_pdf
from app.core.converters.media import build_ffmpeg_args
from app.core.ffmpeg_locator import find_ffmpeg
from app.core.models import ConversionOptions, FileFormat
from app.core.text_fidelity import restore_presentation_forms


def test_targeted_presentation_form_normalization_preserves_math() -> None:
    # Arabic Presentation Form-B + Latin fi ligature should normalize; ² and ½ must stay untouched
    sample = "\ufb01le \ufe97\ufea4\ufeee\ufef3\ufede 10² ½"
    restored = restore_presentation_forms(sample)
    assert "file" in restored
    assert "تحويل" in restored
    assert "10²" in restored
    assert "½" in restored


def test_document_arabic_rtl_and_english_roundtrip(qapp_session, tmp_path: Path) -> None:
    md_src = tmp_path / "bilingual.md"
    md_src.write_text(
        "# NexoConvertor Report\n\n"
        "Exact English paragraph with zero omissions.\n\n"
        "مرحباً بكم في تحويل الملفات بدقة عالية.\n\n"
        "| Key | Value |\n"
        "| --- | --- |\n"
        "| Alpha | 100 |\n",
        encoding="utf-8",
    )
    opts = ConversionOptions()
    cancel = threading.Event()

    # MD -> DOCX -> MD -> PDF -> TXT -> RTF
    docx_dst = tmp_path / "bilingual.docx"
    get_converter(FileFormat.MD, FileFormat.DOCX).convert(md_src, docx_dst, FileFormat.MD, FileFormat.DOCX, opts, cancel)
    assert docx_dst.is_file() and docx_dst.stat().st_size > 0

    md_back = tmp_path / "back.md"
    get_converter(FileFormat.DOCX, FileFormat.MD).convert(docx_dst, md_back, FileFormat.DOCX, FileFormat.MD, opts, cancel)
    back_text = md_back.read_text(encoding="utf-8")
    assert "NexoConvertor Report" in back_text
    assert "Exact English paragraph with zero omissions." in back_text
    assert "مرحباً بكم في تحويل الملفات بدقة عالية." in back_text
    assert "Alpha" in back_text and "100" in back_text

    pdf_dst = tmp_path / "bilingual.pdf"
    get_converter(FileFormat.DOCX, FileFormat.PDF).convert(docx_dst, pdf_dst, FileFormat.DOCX, FileFormat.PDF, opts, cancel)
    assert pdf_dst.is_file()
    with pymupdf.open(pdf_dst) as pdf_doc:
        assert len(pdf_doc) >= 1
        extracted = restore_presentation_forms(pdf_doc[0].get_text("text"))
        assert "NexoConvertor Report" in extracted
        assert "تحويل" in extracted

    rtf_dst = tmp_path / "bilingual.rtf"
    get_converter(FileFormat.DOCX, FileFormat.RTF).convert(docx_dst, rtf_dst, FileFormat.DOCX, FileFormat.RTF, opts, cancel)
    txt_from_rtf = tmp_path / "from_rtf.txt"
    get_converter(FileFormat.RTF, FileFormat.TXT).convert(rtf_dst, txt_from_rtf, FileFormat.RTF, FileFormat.TXT, opts, cancel)
    rtf_round = txt_from_rtf.read_text(encoding="utf-8")
    assert "Exact English paragraph" in rtf_round
    assert "مرحباً بكم" in rtf_round


def test_data_preserves_leading_zeros_arabic_xml_and_multisheet_xlsx(tmp_path: Path) -> None:
    csv_src = tmp_path / "records.csv"
    csv_src.write_text("ID,اسم العميل,Code\n00123,أحمد علي,NA\n00456,سارة محمد,007\n", encoding="utf-8")
    opts = ConversionOptions()
    cancel = threading.Event()

    # CSV -> XLSX -> JSON -> XML -> MD -> CSV
    xlsx_dst = tmp_path / "records.xlsx"
    get_converter(FileFormat.CSV, FileFormat.XLSX).convert(csv_src, xlsx_dst, FileFormat.CSV, FileFormat.XLSX, opts, cancel)

    json_dst = tmp_path / "records.json"
    get_converter(FileFormat.XLSX, FileFormat.JSON).convert(xlsx_dst, json_dst, FileFormat.XLSX, FileFormat.JSON, opts, cancel)
    parsed_json = json.loads(json_dst.read_text(encoding="utf-8"))
    assert parsed_json[0]["ID"] == "00123"
    assert parsed_json[0]["Code"] == "NA"
    assert parsed_json[0]["اسم العميل"] == "أحمد علي"

    xml_dst = tmp_path / "records.xml"
    get_converter(FileFormat.JSON, FileFormat.XML).convert(json_dst, xml_dst, FileFormat.JSON, FileFormat.XML, opts, cancel)
    xml_text = xml_dst.read_text(encoding="utf-8")
    assert 'name="اسم العميل"' in xml_text
    assert "00123" in xml_text

    md_dst = tmp_path / "records.md"
    get_converter(FileFormat.XML, FileFormat.MD).convert(xml_dst, md_dst, FileFormat.XML, FileFormat.MD, opts, cancel)
    md_text = md_dst.read_text(encoding="utf-8")
    assert "| ID | اسم العميل | Code |" in md_text
    assert "| 00123 | أحمد علي | NA |" in md_text

    # Multi-sheet XLSX -> JSON preserves all sheets
    wb = openpyxl.Workbook()
    ws1 = wb.active
    ws1.title = "Sales"
    ws1.append(["Item", "Qty"])
    ws1.append(["Pen", "005"])
    ws2 = wb.create_sheet("Regions")
    ws2.append(["City"])
    ws2.append(["Cairo"])
    multi_xlsx = tmp_path / "multi.xlsx"
    wb.save(multi_xlsx)

    multi_json = tmp_path / "multi.json"
    get_converter(FileFormat.XLSX, FileFormat.JSON).convert(multi_xlsx, multi_json, FileFormat.XLSX, FileFormat.JSON, opts, cancel)
    multi_data = json.loads(multi_json.read_text(encoding="utf-8"))
    assert set(multi_data.keys()) == {"Sales", "Regions"}
    assert multi_data["Sales"][0]["Qty"] == "005"


def test_image_rgba_to_jpeg_square_ico_and_pdf(tmp_path: Path) -> None:
    png_src = tmp_path / "banner.png"
    img = Image.new("RGBA", (120, 60), (28, 34, 45, 0))
    for x in range(20, 100):
        for y in range(10, 50):
            img.putpixel((x, y), (181, 148, 91, 255))
    img.save(png_src)

    opts = ConversionOptions()
    cancel = threading.Event()

    jpg_dst = tmp_path / "banner.jpg"
    get_converter(FileFormat.PNG, FileFormat.JPG).convert(png_src, jpg_dst, FileFormat.PNG, FileFormat.JPG, opts, cancel)
    with Image.open(jpg_dst) as j:
        assert j.mode == "RGB"
        # Transparent corner composited onto white #FFFFFF
        r, g, b = j.getpixel((0, 0))
        assert r > 245 and g > 245 and b > 245

    ico_dst = tmp_path / "banner.ico"
    get_converter(FileFormat.PNG, FileFormat.ICO).convert(png_src, ico_dst, FileFormat.PNG, FileFormat.ICO, opts, cancel)
    with Image.open(ico_dst) as ic:
        assert (256, 256) in ic.ico.sizes()
        assert (16, 16) in ic.ico.sizes()

    pdf_dst = tmp_path / "banner.pdf"
    get_converter(FileFormat.PNG, FileFormat.PDF).convert(png_src, pdf_dst, FileFormat.PNG, FileFormat.PDF, opts, cancel)
    with pymupdf.open(pdf_dst) as doc:
        assert len(doc) == 1
        assert round(doc[0].rect.width) == 120
        assert round(doc[0].rect.height) == 60


def test_media_ffmpeg_arg_builder_and_live_audio_conversion(tmp_path: Path) -> None:
    opts = ConversionOptions()
    args = build_ffmpeg_args(tmp_path / "in.gif", tmp_path / "out.mp4", FileFormat.GIF, FileFormat.MP4, opts)
    assert "pad=ceil(iw/2)*2:ceil(ih/2)*2" in args

    if find_ffmpeg() is None:
        pytest.skip("FFmpeg binary not installed on host")

    # Synthesize a 0.3s 440Hz sine WAV offline
    wav_src = tmp_path / "tone.wav"
    sample_rate = 16000
    n_samples = int(sample_rate * 0.3)
    with wave.open(str(wav_src), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        frames = b"".join(
            struct.pack("<h", int(16000 * math.sin(2 * math.pi * 440 * i / sample_rate)))
            for i in range(n_samples)
        )
        wf.writeframes(frames)

    cancel = threading.Event()
    for fmt in (FileFormat.MP3, FileFormat.FLAC, FileFormat.OGG):
        dst = tmp_path / f"tone{fmt.extension}"
        get_converter(FileFormat.WAV, fmt).convert(wav_src, dst, FileFormat.WAV, fmt, opts, cancel)
        assert dst.is_file() and dst.stat().st_size > 0


def test_password_protected_pdf_raises_clear_error(qapp_session, tmp_path: Path) -> None:
    plain_pdf = tmp_path / "plain.pdf"
    render_html_to_pdf("<p>Secret content</p>", plain_pdf)
    enc_pdf = tmp_path / "locked_secret.pdf"
    with pymupdf.open(plain_pdf) as doc:
        doc.save(
            str(enc_pdf),
            encryption=pymupdf.PDF_ENCRYPT_AES_256,
            user_pw="secret123",
            owner_pw="owner123",
        )

    with pytest.raises(ConversionError, match="password-protected"):
        get_converter(FileFormat.PDF, FileFormat.MD).convert(
            enc_pdf, tmp_path / "out.md", FileFormat.PDF, FileFormat.MD, ConversionOptions(), threading.Event()
        )


def test_empty_and_corrupt_files_raise_human_readable_errors(tmp_path: Path) -> None:
    opts = ConversionOptions()
    cancel = threading.Event()

    # 0-byte empty files
    empty_txt = tmp_path / "empty.txt"
    empty_txt.write_bytes(b"")
    with pytest.raises(ConversionError, match="empty"):
        get_converter(FileFormat.TXT, FileFormat.MD).convert(
            empty_txt, tmp_path / "empty.md", FileFormat.TXT, FileFormat.MD, opts, cancel
        )

    empty_csv = tmp_path / "empty.csv"
    empty_csv.write_bytes(b"")
    with pytest.raises(ConversionError, match="empty"):
        get_converter(FileFormat.CSV, FileFormat.XLSX).convert(
            empty_csv, tmp_path / "empty.xlsx", FileFormat.CSV, FileFormat.XLSX, opts, cancel
        )

    # Corrupt PDF
    bad_pdf = tmp_path / "broken.pdf"
    bad_pdf.write_bytes(b"%PDF-1.7\nnot_a_real_pdf_payload_corrupt")
    with pytest.raises(ConversionError, match="corrupted"):
        get_converter(FileFormat.PDF, FileFormat.MD).convert(
            bad_pdf, tmp_path / "broken.md", FileFormat.PDF, FileFormat.MD, opts, cancel
        )

    # Corrupt DOCX
    bad_docx = tmp_path / "broken.docx"
    bad_docx.write_bytes(b"not a zip archive")
    with pytest.raises(ConversionError, match="corrupted"):
        get_converter(FileFormat.DOCX, FileFormat.MD).convert(
            bad_docx, tmp_path / "broken_docx.md", FileFormat.DOCX, FileFormat.MD, opts, cancel
        )

    # Corrupt PNG
    bad_png = tmp_path / "broken.png"
    bad_png.write_bytes(b"\x89PNG\r\n\x1a\ncorrupt_bytes")
    with pytest.raises(ConversionError, match="corrupted"):
        get_converter(FileFormat.PNG, FileFormat.JPG).convert(
            bad_png, tmp_path / "broken.jpg", FileFormat.PNG, FileFormat.JPG, opts, cancel
        )

    # Corrupt JSON
    bad_json = tmp_path / "broken.json"
    bad_json.write_text('{"key": [1, 2,', encoding="utf-8")
    with pytest.raises(ConversionError, match="invalid JSON"):
        get_converter(FileFormat.JSON, FileFormat.CSV).convert(
            bad_json, tmp_path / "broken.csv", FileFormat.JSON, FileFormat.CSV, opts, cancel
        )

    # Corrupt XML
    bad_xml = tmp_path / "broken.xml"
    bad_xml.write_text("<dataset><row><unclosed></dataset>", encoding="utf-8")
    with pytest.raises(ConversionError, match="invalid XML"):
        get_converter(FileFormat.XML, FileFormat.CSV).convert(
            bad_xml, tmp_path / "broken_xml.csv", FileFormat.XML, FileFormat.CSV, opts, cancel
        )

    # XXE entity payload must NOT expand external files
    secret_file = tmp_path / "secret.txt"
    secret_file.write_text("TOP_SECRET_VALUE", encoding="utf-8")
    xxe_xml = tmp_path / "xxe.xml"
    xxe_xml.write_text(
        f'<?xml version="1.0"?><!DOCTYPE foo [<!ENTITY xxe SYSTEM "{secret_file.as_uri()}">]>'
        "<dataset><row><col>&xxe;</col></row></dataset>",
        encoding="utf-8",
    )
    xxe_csv = tmp_path / "xxe.csv"
    get_converter(FileFormat.XML, FileFormat.CSV).convert(
        xxe_xml, xxe_csv, FileFormat.XML, FileFormat.CSV, opts, cancel
    )
    assert "TOP_SECRET_VALUE" not in xxe_csv.read_text(encoding="utf-8")


def test_locked_file_raises_clear_error(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    locked = tmp_path / "in_use.txt"
    locked.write_text("Locked content", encoding="utf-8")

    real_open = Path.open

    def _deny_locked(self: Path, *args, **kwargs):
        if self == locked:
            raise PermissionError(13, "Sharing violation", str(self))
        return real_open(self, *args, **kwargs)

    monkeypatch.setattr(Path, "open", _deny_locked)
    with pytest.raises(ConversionError, match="locked"):
        get_converter(FileFormat.TXT, FileFormat.MD).convert(
            locked, tmp_path / "out.md", FileFormat.TXT, FileFormat.MD, ConversionOptions(), threading.Event()
        )


def test_arabic_folder_and_filename_with_spaces_end_to_end(qapp_session, tmp_path: Path) -> None:
    arabic_dir = tmp_path / "مجلد التقارير 2026"
    arabic_dir.mkdir()
    src_md = arabic_dir / "تقرير المبيعات العربي.md"
    src_md.write_text(
        "# التقرير الشهري\n\n"
        "بيانات الربع الأول متكاملة دون أي حذف أو إضافة.\n\n"
        "English verification sentence 100%.\n",
        encoding="utf-8",
    )
    opts = ConversionOptions()
    cancel = threading.Event()

    docx_path = arabic_dir / "تقرير المبيعات العربي.docx"
    pdf_path = arabic_dir / "تقرير المبيعات العربي.pdf"
    md_out = arabic_dir / "نسخة مستخرجة.md"

    get_converter(FileFormat.MD, FileFormat.DOCX).convert(src_md, docx_path, FileFormat.MD, FileFormat.DOCX, opts, cancel)
    get_converter(FileFormat.DOCX, FileFormat.PDF).convert(docx_path, pdf_path, FileFormat.DOCX, FileFormat.PDF, opts, cancel)
    get_converter(FileFormat.PDF, FileFormat.MD).convert(pdf_path, md_out, FileFormat.PDF, FileFormat.MD, opts, cancel)

    extracted = md_out.read_text(encoding="utf-8")
    assert "التقرير الشهري" in extracted
    assert "دون أي حذف أو إضافة" in extracted
    assert "English verification sentence 100%." in extracted
    assert src_md.name not in extracted

