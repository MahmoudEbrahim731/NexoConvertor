"""End-to-end tests for FileMerger preserving exact queue order and strict content fidelity."""

from __future__ import annotations

import threading
from pathlib import Path

import docx
import openpyxl
import pymupdf
import pytest
from PIL import Image

from app.core.converters.base import ConversionError
from app.core.converters.document import render_html_to_pdf
from app.core.merger import FileMerger
from app.core.models import ConversionOptions, FileFormat


def _make_pdf(path: Path, title: str, body: str, rtl: bool = False) -> Path:
    d = "rtl" if rtl else "ltr"
    font = "Tahoma, Arial, sans-serif" if rtl else "'Segoe UI', Tahoma, Arial, sans-serif"
    html = (
        "<!DOCTYPE html><html><head><meta charset='utf-8'/>"
        f"<style>body{{font-family:{font};font-size:11pt;}}"
        "h1{font-size:18pt;}</style></head>"
        f"<body><h1 dir='{d}'>{title}</h1><p dir='{d}'>{body}</p></body></html>"
    )
    render_html_to_pdf(html, path)
    return path


def test_merge_three_pdfs_to_single_markdown_exact_order_and_header_toggle(qapp_session, tmp_path: Path) -> None:
    p1 = _make_pdf(tmp_path / "alpha.pdf", "Chapter One", "First document exact payload.")
    p2 = _make_pdf(tmp_path / "beta.pdf", "الفصل الثاني", "النص العربي الثاني بدقة كاملة.", rtl=True)
    p3 = _make_pdf(tmp_path / "gamma.pdf", "Chapter Three", "Third document closing payload.")

    merger = FileMerger()
    cancel = threading.Event()

    # Default: include_source_headers=False -> zero filename injection, exact order p1 -> p2 -> p3
    out_raw = tmp_path / "merged_raw.md"
    merger.merge([p1, p2, p3], FileFormat.MD, out_raw, ConversionOptions(include_source_headers=False), cancel)
    raw_text = out_raw.read_text(encoding="utf-8")

    assert "alpha.pdf" not in raw_text
    assert "beta.pdf" not in raw_text
    assert "gamma.pdf" not in raw_text
    pos1 = raw_text.index("First document exact payload.")
    pos2 = raw_text.index("النص العربي")
    pos3 = raw_text.index("Third document closing payload.")
    assert pos1 < pos2 < pos3

    # Opt-in: include_source_headers=True -> includes clean filename dividers in exact order
    out_hdr = tmp_path / "merged_with_headers.md"
    merger.merge([p1, p2, p3], FileFormat.MD, out_hdr, ConversionOptions(include_source_headers=True), cancel)
    hdr_text = out_hdr.read_text(encoding="utf-8")
    assert "## alpha.pdf" in hdr_text
    assert "## beta.pdf" in hdr_text
    assert "## gamma.pdf" in hdr_text
    assert hdr_text.index("## alpha.pdf") < hdr_text.index("## beta.pdf") < hdr_text.index("## gamma.pdf")


def test_merge_mixed_docx_and_txt_to_pdf_and_docx(qapp_session, tmp_path: Path) -> None:
    d_path = tmp_path / "intro.docx"
    d = docx.Document()
    d.add_heading("Executive Summary", level=1)
    d.add_paragraph("DOCX body line.")
    d.save(d_path)

    t_path = tmp_path / "notes.txt"
    t_path.write_text("ملحوظة عربية من ملف نصي.\nSecond TXT line.", encoding="utf-8")

    merger = FileMerger()
    cancel = threading.Event()
    opts = ConversionOptions(include_source_headers=False)

    merged_pdf = tmp_path / "mixed.pdf"
    merger.merge([d_path, t_path], FileFormat.PDF, merged_pdf, opts, cancel)
    with pymupdf.open(merged_pdf) as pdf:
        assert len(pdf) == 2

    merged_docx = tmp_path / "mixed.docx"
    merger.merge([d_path, t_path], FileFormat.DOCX, merged_docx, opts, cancel)
    loaded = docx.Document(merged_docx)
    all_text = "\n".join(p.text for p in loaded.paragraphs)
    assert "Executive Summary" in all_text
    assert "ملحوظة عربية" in all_text
    assert all_text.index("DOCX body line.") < all_text.index("ملحوظة عربية")


def test_merge_multiple_csvs_to_multisheet_xlsx(tmp_path: Path) -> None:
    c1 = tmp_path / "Q1_Sales.csv"
    c1.write_text("Code,Amount\n001,150\n", encoding="utf-8")
    c2 = tmp_path / "Q2_Sales.csv"
    c2.write_text("Code,Amount\n002,250\n", encoding="utf-8")
    c3 = tmp_path / "Q3_Sales.csv"
    c3.write_text("Code,Amount\n003,350\n", encoding="utf-8")

    out_xlsx = tmp_path / "annual.xlsx"
    FileMerger().merge([c1, c2, c3], FileFormat.XLSX, out_xlsx, ConversionOptions(), threading.Event())

    wb = openpyxl.load_workbook(out_xlsx)
    assert wb.sheetnames == ["Q1_Sales", "Q2_Sales", "Q3_Sales"]
    assert wb["Q1_Sales"]["A2"].value == "001"
    assert wb["Q3_Sales"]["B2"].value == "350"


def test_merge_multiple_images_to_pdf_and_tiff(tmp_path: Path) -> None:
    imgs = []
    for idx, color in enumerate(((28, 34, 45), (181, 148, 91), (246, 244, 239))):
        p = tmp_path / f"img_{idx}.png"
        Image.new("RGB", (80, 60), color).save(p)
        imgs.append(p)

    merger = FileMerger()
    cancel = threading.Event()
    opts = ConversionOptions()

    pdf_out = tmp_path / "album.pdf"
    merger.merge(imgs, FileFormat.PDF, pdf_out, opts, cancel)
    with pymupdf.open(pdf_out) as doc:
        assert len(doc) == 3

    tiff_out = tmp_path / "album.tiff"
    merger.merge(imgs, FileFormat.TIFF, tiff_out, opts, cancel)
    with Image.open(tiff_out) as tif:
        assert getattr(tif, "n_frames", 1) == 3


def test_merge_three_arabic_pdfs_custom_order_and_special_header_chars(qapp_session, tmp_path: Path) -> None:
    arabic_dir = tmp_path / "ملفات الدمج 2026"
    arabic_dir.mkdir()
    p1 = _make_pdf(arabic_dir / "ملف الأول.pdf", "الجزء الأول", "محتوى الملف الأول بدقة.", rtl=True)
    p2 = _make_pdf(arabic_dir / "ملف الثاني.pdf", "Part Two", "Second English & Arabic مرحباً.")
    p3 = _make_pdf(arabic_dir / "Q1 & Q2 (Final).pdf", "الجزء الثالث", "محتوى الملف الثالث الأخير.", rtl=True)

    merger = FileMerger()
    cancel = threading.Event()

    # Custom reversed queue order: [p3, p1, p2] -> 1 MD (headers OFF -> zero filename additions)
    out_md = arabic_dir / "النتيجة المدمجة.md"
    merger.merge([p3, p1, p2], FileFormat.MD, out_md, ConversionOptions(include_source_headers=False), cancel)
    text = out_md.read_text(encoding="utf-8")
    assert "ملف الأول.pdf" not in text
    assert "Q1 & Q2" not in text
    pos3 = text.index("محتوى الملف الثالث")
    pos1 = text.index("محتوى الملف الأول")
    pos2 = text.index("Second English")
    assert pos3 < pos1 < pos2

    # Special chars (& and <) in filename when merging to PDF with headers ON must escape cleanly
    out_pdf = arabic_dir / "merged_headers.pdf"
    merger.merge([p3, p1], FileFormat.PDF, out_pdf, ConversionOptions(include_source_headers=True), cancel)
    with pymupdf.open(out_pdf) as doc:
        assert len(doc) == 4


def test_merge_with_password_protected_pdf_fails_cleanly_without_temp_leak(qapp_session, tmp_path: Path) -> None:
    good_pdf = _make_pdf(tmp_path / "good.pdf", "Good", "Valid text.")
    enc_pdf = tmp_path / "encrypted.pdf"
    with pymupdf.open(good_pdf) as doc:
        doc.save(str(enc_pdf), encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw="pw", owner_pw="opw")

    out_md = tmp_path / "should_not_exist.md"
    with pytest.raises(ConversionError, match="password-protected"):
        FileMerger().merge([good_pdf, enc_pdf], FileFormat.MD, out_md, ConversionOptions(), threading.Event())

    assert not out_md.exists()
    assert list(tmp_path.glob(".nexo_tmp_*")) == []

