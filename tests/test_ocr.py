"""End-to-end tests for offline bilingual Tesseract OCR (Arabic + English) & scanned PDF merging."""

from __future__ import annotations

import threading
from pathlib import Path

import docx
import pymupdf
import pytest
from PIL import Image
from PySide6.QtCore import QEventLoop, QRect, Qt, QThread
from PySide6.QtGui import QColor, QFont, QImage, QPainter

from app.config import get_asset_path
from app.core.converters import get_converter
from app.core.converters.base import ConversionError
from app.core.converters.document import render_html_to_pdf
from app.core.converters.image import save_images_to_pdf
from app.core.models import BatchSummary, ConversionJob, ConversionOptions, ExecutionMode, FileFormat
from app.core.ocr_engine import find_tessdata_dir, find_tesseract, get_ocr_status
from app.core.worker import ConversionWorker


def _render_scanned_image(path: Path, text: str, rtl: bool = False, width: int = 1200, height: int = 260) -> Path:
    """Render crisp high-resolution text onto a raster PNG via Qt6 DirectWrite (simulating a scan)."""
    qimg = QImage(width, height, QImage.Format.Format_RGB888)
    qimg.fill(QColor(255, 255, 255))
    painter = QPainter(qimg)
    painter.setPen(QColor(15, 15, 15))
    font = QFont("Arial", 24)
    painter.setFont(font)
    flags = (
        (Qt.AlignmentFlag.AlignRight if rtl else Qt.AlignmentFlag.AlignLeft)
        | Qt.AlignmentFlag.AlignVCenter
        | Qt.TextFlag.TextWordWrap
    )
    painter.drawText(QRect(48, 20, width - 96, height - 40), flags, text)
    painter.end()
    qimg.save(str(path), "PNG")
    return path


def _make_scanned_pdf(path: Path, pages_spec: list[tuple[str, bool]]) -> Path:
    """Build an image-only PDF (zero selectable text) from rendered raster scan pages."""
    images: list[Image.Image] = []
    for idx, (text, rtl) in enumerate(pages_spec):
        png_tmp = path.parent / f"_{path.stem}_p{idx}.png"
        _render_scanned_image(png_tmp, text, rtl=rtl)
        with Image.open(png_tmp) as im:
            images.append(im.copy())
        png_tmp.unlink(missing_ok=True)
    save_images_to_pdf(images, path)
    # Confirm zero selectable text exists in the generated scanned PDF
    with pymupdf.open(path) as doc:
        assert all(not p.get_text("text").strip() for p in doc)
    return path


def test_tessdata_models_and_tesseract_status() -> None:
    tessdata_dir = get_asset_path("tessdata")
    assert (tessdata_dir / "ara.traineddata").is_file()
    assert (tessdata_dir / "eng.traineddata").is_file()
    assert (tessdata_dir / "ara.traineddata").stat().st_size > 500_000
    assert (tessdata_dir / "eng.traineddata").stat().st_size > 500_000

    found_dir, missing = find_tessdata_dir("ara+eng")
    assert found_dir is not None and missing == []

    if find_tesseract() is not None:
        ready, info = get_ocr_status()
        assert ready is True
        assert "ara+eng" in info


def test_missing_tesseract_and_missing_language_hardening(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    img = Image.new("RGB", (300, 120), (255, 255, 255))
    png_path = tmp_path / "scan.png"
    img.save(png_path)

    import app.core.ocr_engine as ocr_mod

    monkeypatch.setattr(ocr_mod, "find_tesseract", lambda: None)
    with pytest.raises(ConversionError, match="Tesseract OCR was not found"):
        get_converter(FileFormat.PNG, FileFormat.MD).convert(
            png_path, tmp_path / "out.md", FileFormat.PNG, FileFormat.MD, ConversionOptions(), threading.Event()
        )

    monkeypatch.setattr(ocr_mod, "find_tesseract", lambda: Path("C:/fake/tesseract.exe"))
    monkeypatch.setattr(ocr_mod, "find_tessdata_dir", lambda _lang="ara+eng": (None, ["ara.traineddata"]))
    with pytest.raises(ConversionError, match="ara.traineddata"):
        get_converter(FileFormat.PNG, FileFormat.MD).convert(
            png_path, tmp_path / "out2.md", FileFormat.PNG, FileFormat.MD, ConversionOptions(), threading.Event()
        )


def test_smart_scanned_pdf_detection_skips_text_pdfs_unless_forced(
    qapp_session, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    text_pdf = tmp_path / "selectable.pdf"
    render_html_to_pdf(
        "<h1>Normal Text PDF</h1><p>This PDF already has plenty of selectable text so OCR must be skipped.</p>",
        text_pdf,
    )

    calls = 0

    def _spy_ocr_page(*_args, **_kwargs) -> str:
        nonlocal calls
        calls += 1
        return "Forced OCR Output"

    import app.core.converters.document as doc_mod

    monkeypatch.setattr(doc_mod, "ocr_pdf_page", _spy_ocr_page)

    # Auto OCR ON, Force OCR OFF -> must skip OCR completely (0 calls)
    out_auto = tmp_path / "auto.md"
    get_converter(FileFormat.PDF, FileFormat.MD).convert(
        text_pdf,
        out_auto,
        FileFormat.PDF,
        FileFormat.MD,
        ConversionOptions(auto_ocr=True, force_ocr=False),
        threading.Event(),
    )
    assert calls == 0
    assert "Normal Text PDF" in out_auto.read_text(encoding="utf-8")

    # Force OCR ON -> must invoke OCR (1 call)
    out_forced = tmp_path / "forced.md"
    get_converter(FileFormat.PDF, FileFormat.MD).convert(
        text_pdf,
        out_forced,
        FileFormat.PDF,
        FileFormat.MD,
        ConversionOptions(auto_ocr=True, force_ocr=True),
        threading.Event(),
    )
    assert calls == 1
    assert "Forced OCR Output" in out_forced.read_text(encoding="utf-8")


def test_live_english_and_arabic_image_and_scanned_pdf_ocr(qapp_session, tmp_path: Path) -> None:
    if find_tesseract() is None:
        pytest.skip("Tesseract OCR binary not installed on host")

    cancel = threading.Event()

    # 1. English scanned image -> MD
    eng_png = _render_scanned_image(tmp_path / "eng_scan.png", "NexoConvertor Offline OCR Engine", rtl=False)
    eng_md = tmp_path / "eng_scan.md"
    get_converter(FileFormat.PNG, FileFormat.MD).convert(
        eng_png, eng_md, FileFormat.PNG, FileFormat.MD, ConversionOptions(ocr_language="eng"), cancel
    )
    eng_text = eng_md.read_text(encoding="utf-8")
    assert "Offline" in eng_text and "Engine" in eng_text

    # 2. Arabic scanned image -> DOCX
    ara_png = _render_scanned_image(tmp_path / "ara_scan.png", "مرحبا بكم في تحويل الملفات", rtl=True)
    ara_docx = tmp_path / "ara_scan.docx"
    get_converter(FileFormat.PNG, FileFormat.DOCX).convert(
        ara_png, ara_docx, FileFormat.PNG, FileFormat.DOCX, ConversionOptions(ocr_language="ara"), cancel
    )
    loaded_docx = docx.Document(ara_docx)
    ara_extracted = "\n".join(p.text for p in loaded_docx.paragraphs)
    assert "تحويل" in ara_extracted or "الملفات" in ara_extracted

    # 3. Scanned bilingual PDF (zero selectable text) -> MD with Auto OCR
    scanned_pdf = _make_scanned_pdf(
        tmp_path / "scanned_bilingual.pdf",
        [
            ("Invoice Summary 2026", False),
            ("تقرير المبيعات الشهري", True),
        ],
    )
    stages: list[str] = []
    scanned_md = tmp_path / "scanned_bilingual.md"
    get_converter(FileFormat.PDF, FileFormat.MD).convert(
        scanned_pdf,
        scanned_md,
        FileFormat.PDF,
        FileFormat.MD,
        ConversionOptions(auto_ocr=True, ocr_language="ara+eng"),
        cancel,
        progress_cb=lambda _pct, st: stages.append(st),
    )
    md_text = scanned_md.read_text(encoding="utf-8")
    assert "Invoice" in md_text and "2026" in md_text
    assert "تقرير" in md_text or "المبيعات" in md_text
    assert any("OCR Page 1/2" in s for s in stages)
    assert any("OCR Page 2/2" in s for s in stages)


def test_merge_scanned_pdfs_and_image_on_qthread_preserves_order(qapp_session, tmp_path: Path) -> None:
    if find_tesseract() is None:
        pytest.skip("Tesseract OCR binary not installed on host")

    pdf1 = _make_scanned_pdf(tmp_path / "scan_one.pdf", [("ALPHA FIRST DOCUMENT", False)])
    img2 = _render_scanned_image(tmp_path / "scan_two.png", "تقرير عربي ثاني للمراجعة", rtl=True)
    pdf3 = _make_scanned_pdf(tmp_path / "scan_three.pdf", [("OMEGA FINAL DOCUMENT", False)])

    out_dir = tmp_path / "merged_ocr"
    job = ConversionJob(
        items=[pdf1, img2, pdf3],
        target_format=FileFormat.MD,
        output_dir=out_dir,
        mode=ExecutionMode.MERGE,
        merged_filename="ocr_merged",
        options=ConversionOptions(auto_ocr=True, ocr_language="ara+eng", include_source_headers=False),
    )

    progress_stages: list[str] = []
    captured: list[BatchSummary] = []
    loop = QEventLoop()
    thread = QThread()
    worker = ConversionWorker(job)
    worker.moveToThread(thread)
    thread.started.connect(worker.run)
    worker.item_progress.connect(lambda _r, _p, st: progress_stages.append(st))

    def _done(summary: BatchSummary) -> None:
        captured.append(summary)
        thread.quit()
        loop.quit()

    worker.batch_finished.connect(_done)
    thread.start()
    loop.exec()
    thread.wait(10000)

    assert len(captured) == 1
    summary = captured[0]
    assert summary.failed == 0 and not summary.cancelled
    merged_text = summary.outputs[0].read_text(encoding="utf-8")
    pos1 = merged_text.index("ALPHA")
    pos3 = merged_text.index("OMEGA")
    assert pos1 < pos3
    assert any("OCR Page 1/1" in s for s in progress_stages)
