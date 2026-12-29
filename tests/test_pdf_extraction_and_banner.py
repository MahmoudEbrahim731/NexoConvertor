"""Regression tests for PDF-to-Markdown table/Arabic/OCR/heading fixes and dismissible completion banner."""

from __future__ import annotations

import threading
from pathlib import Path

import pymupdf
from PIL import Image, ImageDraw

from app.core.converters import get_converter
from app.core.converters.document import _deduplicate_tables, _join_heading_fragments
from app.core.history import HistoryStore
from app.core.models import ConversionOptions, FileFormat
from app.core.ocr_engine import filter_ocr_output, is_garbage_ocr_line, page_needs_ocr
from app.core.settings import PresetStore, SettingsStore
from app.core.text_fidelity import fix_pdf_arabic_text, is_visually_reversed_arabic, restore_presentation_forms
from app.ui.main_window import MainWindow


def test_pdf_table_clean_cell_reconstruction_and_nested_dedup(tmp_path: Path) -> None:
    pdf_path = tmp_path / "financial_table.pdf"
    doc = pymupdf.open()
    page = doc.new_page()

    # Draw outer wrapper box around inner 2x2 table (reproduces PowerPoint nested border + 10,000 split)
    page.draw_rect(pymupdf.Rect(42, 42, 460, 128))
    for x in (50, 260, 450):
        page.draw_line((x, 50), (x, 120))
    for y in (50, 85, 120):
        page.draw_line((50, y), (450, y))

    page.insert_text((60, 72), "Fundamental analysis", fontsize=11)
    page.insert_text((270, 72), "Borrowed Funds", fontsize=11)
    page.insert_text((60, 107), "35,000", fontsize=11)
    page.insert_text((270, 107), "10,000", fontsize=11)
    doc.save(str(pdf_path))
    doc.close()

    md_out = tmp_path / "financial_table.md"
    get_converter(FileFormat.PDF, FileFormat.MD).convert(
        pdf_path, md_out, FileFormat.PDF, FileFormat.MD, ConversionOptions(), threading.Event()
    )
    md = md_out.read_text(encoding="utf-8")

    # Intact words and numbers — zero mid-word <br> or '10 000<br>,'
    assert "Fundamental analysis" in md
    assert "Borrowed Funds" in md
    assert "35,000" in md
    assert "10,000" in md
    assert "10 000<br>," not in md
    assert "<br>," not in md
    # Table must appear exactly once (no duplicate nested table or body duplication)
    assert md.count("Fundamental analysis") == 1
    assert md.count("Borrowed Funds") == 1

    # Direct unit test of >80% overlapping nested table deduplication
    outer = ((40.0, 40.0, 460.0, 130.0), [["Outer wrapper"]])
    inner = ((50.0, 50.0, 450.0, 120.0), [["A", "B"], ["1", "2"]])
    dup_inner = ((51.0, 51.0, 449.0, 119.0), [["A", "B"], ["1", "2"]])
    kept = _deduplicate_tables([outer, inner, dup_inner])
    assert len(kept) == 1
    assert kept[0][1] == [["A", "B"], ["1", "2"]]


def test_arabic_presentation_forms_and_reversed_cell_restoration() -> None:
    # 1. Definite-article lam-alef ligature inversion fix without breaking valid Arabic words or math
    assert restore_presentation_forms("األسبوع الماضي") == "الأسبوع الماضي"
    assert restore_presentation_forms("باإلضافة إلى االقتصاد") == "بالإضافة إلى الاقتصاد"
    assert restore_presentation_forms("ألف ألم ألوان x² + ½™") == "ألف ألم ألوان x² + ½™"

    # 2. Visually-reversed Arabic runs (base Arabic and Presentation Forms) + mixed English/digits
    assert is_visually_reversed_arabic("ةكرشلا ريرقت") is True
    assert is_visually_reversed_arabic("الأسبوع القادم") is False
    assert fix_pdf_arabic_text("ةكرشلا ريرقت") == "تقرير الشركة"

    # Reversed mixed Arabic + English + number preserves English/digits in LTR order
    mixed_fixed = fix_pdf_arabic_text("2026 USD ةكرشلا")
    assert "الشركة" in mixed_fixed
    assert "2026" in mixed_fixed
    assert "USD" in mixed_fixed

    # Fragmented reversed Arabic cell from candlestick slide table restores logical Arabic words
    frag_fixed = fix_pdf_arabic_text("ضيبلاأ ةثلثا لا د ون جلا")
    assert "الجنود" in frag_fixed or "جنود" in frag_fixed
    assert not frag_fixed.startswith("ضيب")


def test_chart_ocr_noise_skipped_on_digital_text_slide_and_garbage_filter(tmp_path: Path) -> None:
    # Create a text-rich digital slide PDF containing an embedded chart-like image
    chart_png = tmp_path / "chart.png"
    img = Image.new("RGB", (320, 180), "white")
    draw = ImageDraw.Draw(img)
    draw.rectangle((20, 20, 300, 160), outline="black", width=2)
    draw.line((30, 140, 120, 80, 210, 110, 290, 40), fill="black", width=3)
    img.save(chart_png)

    pdf_path = tmp_path / "digital_slide_with_chart.pdf"
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((50, 60), "Technical Analysis Overview", fontsize=18)
    page.insert_text(
        (50, 95),
        "Support and resistance levels define key market zones across trading sessions.",
        fontsize=11,
    )
    page.insert_image(pymupdf.Rect(50, 130, 370, 310), filename=str(chart_png))
    doc.save(str(pdf_path))
    doc.close()

    with pymupdf.open(pdf_path) as check_doc:
        assert page_needs_ocr(check_doc[0], auto_ocr=True, force_ocr=False) is False
        assert page_needs_ocr(check_doc[0], auto_ocr=True, force_ocr=True) is True

    # Garbage OCR line filter rejects chart noise & low-confidence blocks while preserving real text
    assert is_garbage_ocr_line("bra! Cortas") is True
    assert is_garbage_ocr_line("31.91!") is True
    assert is_garbage_ocr_line('ature 9 hy ill” 3') is True
    assert is_garbage_ocr_line("Valid sentence with low conf", mean_conf=52.0) is True
    assert is_garbage_ocr_line("Technical Analysis Overview 2026", mean_conf=88.0) is False
    assert is_garbage_ocr_line("تقرير التحليل الفني للأسواق", mean_conf=85.0) is False

    cleaned = filter_ocr_output("bra! Cortas\n31.91!\nTechnical Analysis Overview 2026\nature 9 hy ill” 3")
    assert cleaned == "Technical Analysis Overview 2026"


def test_merge_consecutive_split_headings_and_inline_bullet_split(tmp_path: Path) -> None:
    from app.core.converters.document import DocBlock, _split_inline_bullets

    # Direct join helper & inline slide-bullet splitter verification (including ❑ PowerPoint glyph)
    assert _join_heading_fragments(_join_heading_fragments("Lecture (", "9"), ")") == "Lecture (9)"
    split_blocks = _split_inline_bullets(
        DocBlock(kind="heading", text="Definition of Crowd Psychology: ❑A Group of investors", level=2)
    )
    assert len(split_blocks) == 2
    assert split_blocks[0].kind == "heading" and split_blocks[0].text == "Definition of Crowd Psychology:"
    assert split_blocks[1].kind == "list_item" and split_blocks[1].text == "A Group of investors"

    pdf_path = tmp_path / "split_headings_slide.pdf"
    doc = pymupdf.open()
    page = doc.new_page()
    # Body reference text at 11pt so 18pt triggers H1/H2 heading level
    page.insert_text((50, 360), "Body paragraph text establishing the normal 11pt font size baseline for this slide.", fontsize=11)
    page.insert_text((50, 380), "Additional body text line so median font size is 11pt across the document.", fontsize=11)
    page.insert_text((50, 400), "Third body text line confirming 11pt body size cleanly.", fontsize=11)

    # Split heading fragments on adjacent baselines (same 18pt size)
    page.insert_text((50, 70), "Lecture (", fontsize=18)
    page.insert_text((135, 70), "9", fontsize=18)
    page.insert_text((150, 70), ")", fontsize=18)

    # Stacked multi-line split heading (separated from first heading by body paragraph)
    page.insert_text((50, 110), "Introductory note separating the two headings.", fontsize=11)
    page.insert_text((50, 150), "Definition", fontsize=18)
    page.insert_text((50, 172), "of", fontsize=18)
    page.insert_text((50, 194), "Margin", fontsize=18)
    page.insert_text((50, 216), "Trading", fontsize=18)

    # Heading with fused inline bullet marker (using bullet glyph supported by Helvetica)
    page.insert_text((50, 255), "Separator body line.", fontsize=11)
    page.insert_text((50, 295), "Definition of Crowd Psychology: •A Group of investors acting together", fontsize=16)

    doc.save(str(pdf_path))
    doc.close()

    md_out = tmp_path / "split_headings_slide.md"
    get_converter(FileFormat.PDF, FileFormat.MD).convert(
        pdf_path, md_out, FileFormat.PDF, FileFormat.MD, ConversionOptions(), threading.Event()
    )
    md = md_out.read_text(encoding="utf-8")

    assert "Lecture (9)" in md
    assert "Definition of Margin Trading" in md
    assert "## Definition\n" not in md and "# Definition\n" not in md
    assert "Definition of Crowd Psychology:" in md
    assert "- A Group of investors acting together" in md


def test_completion_banner_dismiss_button_and_auto_hide_on_clear(qapp_session, tmp_path: Path) -> None:
    win = MainWindow(
        history_store=HistoryStore(tmp_path / "h.json"),
        settings_store=SettingsStore(tmp_path / "s.json"),
        preset_store=PresetStore(tmp_path / "p.json"),
        enable_tray=False,
        enable_hotkey=False,
    )

    sample = tmp_path / "note.txt"
    sample.write_text("hello", encoding="utf-8")
    win.add_files_to_queue([sample])

    # 1. Show completion banner and dismiss via × button
    win.action_bar.show_banner("1 file converted cleanly (0.12s)", state="success", show_open_buttons=True)
    assert not win.action_bar._banner.isHidden()
    assert win.action_bar._dismiss_banner_btn.toolTip() == "Dismiss"
    win.action_bar._dismiss_banner_btn.click()
    assert win.action_bar._banner.isHidden()

    # 2. Show completion banner again and verify Clear auto-hides it immediately
    win.action_bar.show_banner("1 file converted cleanly (0.12s)", state="success", show_open_buttons=True)
    assert not win.action_bar._banner.isHidden()
    win.queue_panel._clear_btn.click()
    assert len(win.queue_panel.items) == 0
    assert win.action_bar._banner.isHidden()

    win.quit_application()
