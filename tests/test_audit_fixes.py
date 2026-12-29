"""Regression tests covering all 20 quality & pipeline audit fixes (FIX-01 through FIX-20)."""

from __future__ import annotations

import json
import os
import threading
import time
from pathlib import Path
from unittest.mock import patch

import docx
import pymupdf
import pytest
from PIL import Image
from PySide6.QtCore import QEventLoop, QThread

from app.core.clipboard_intake import prune_clipboard_staging
from app.core.converters import get_converter
from app.core.converters.base import ConversionCancelledError, ConversionError
from app.core.converters.data import datasets_to_html, load_datasets, write_datasets
from app.core.converters.document import (
    DocBlock,
    blocks_to_html,
    blocks_to_rtf,
    extract_document_blocks,
    render_html_to_pdf,
)
from app.core.converters.image import (
    ICO_STANDARD_SIZES,
    _webp_save_kwargs,
    save_images_to_pdf,
)
from app.core.converters.media import build_ffmpeg_args
from app.core.matrix import get_valid_merge_targets
from app.core.models import (
    BatchSummary,
    ConversionJob,
    ConversionOptions,
    ConversionResult,
    ExecutionMode,
    FileFormat,
    QualityPreset,
)
from app.core.ocr_engine import _parse_tsv_line_confidences, find_tesseract, ocr_image
from app.core.watch_folder import WatchFolderService
from app.core.worker import ConversionWorker


def _make_multipage_pdf(path: Path, count: int = 4) -> Path:
    doc = pymupdf.open()
    for i in range(1, count + 1):
        p = doc.new_page(width=595, height=842)
        p.insert_text((72, 100), f"Sample Page {i} Content", fontsize=14)
    doc.save(str(path))
    doc.close()
    return path


def test_fix01_ocr_env_isolation_cancel_and_tsv_parse() -> None:
    # Verify TSV parser groups words by line and computes mean confidence
    tsv = (
        "level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\twidth\theight\tconf\ttext\n"
        "5\t1\t1\t1\t1\t1\t0\t0\t10\t10\t92\tHello\n"
        "5\t1\t1\t1\t1\t2\t15\t0\t10\t10\t88\tWorld\n"
        "5\t1\t1\t1\t2\t1\t0\t20\t10\t10\t25\tbra!\n"
    )
    parsed = _parse_tsv_line_confidences(tsv)
    assert parsed == [("Hello World", 90.0), ("bra!", 25.0)]

    # Verify pre-cancelled ocr_image raises ConversionCancelledError without mutating TESSDATA_PREFIX
    prev_env = os.environ.get("TESSDATA_PREFIX")
    cancel = threading.Event()
    cancel.set()
    im = Image.new("RGB", (64, 64), (255, 255, 255))
    try:
        with pytest.raises(ConversionCancelledError):
            ocr_image(im, lang="eng", cancel_event=cancel)
        assert os.environ.get("TESSDATA_PREFIX") == prev_env
    finally:
        im.close()


def test_fix02_docx_merged_cells_inline_style_and_images(tmp_path: Path) -> None:
    src = tmp_path / "merged_style.docx"
    img_path = tmp_path / "inline.png"
    Image.new("RGB", (40, 40), (30, 120, 200)).save(img_path, format="PNG")

    d = docx.Document()
    p = d.add_paragraph()
    r1 = p.add_run("BoldWord")
    r1.bold = True
    p.add_run(" and ")
    r2 = p.add_run("ItalicWord")
    r2.italic = True
    d.add_picture(str(img_path))

    tbl = d.add_table(rows=2, cols=3)
    tbl.cell(0, 0).merge(tbl.cell(0, 1))
    tbl.cell(0, 0).text = "MergedHeader"
    tbl.cell(0, 2).text = "RightHeader"
    tbl.cell(1, 0).text = "A"
    tbl.cell(1, 1).text = "B"
    tbl.cell(1, 2).text = "C"
    d.save(str(src))

    blocks = extract_document_blocks(src, FileFormat.DOCX)
    table_blocks = [b for b in blocks if b.kind == "table"]
    assert len(table_blocks) == 1
    # Merged header must appear once, not duplicated across merged columns
    assert table_blocks[0].rows[0] == ["MergedHeader", "RightHeader"]
    assert any(b.kind == "image" and b.image_bytes for b in blocks)

    out_md = tmp_path / "out.md"
    get_converter(FileFormat.DOCX, FileFormat.MD).convert(
        src, out_md, FileFormat.DOCX, FileFormat.MD, ConversionOptions(), threading.Event()
    )
    md_text = out_md.read_text(encoding="utf-8")
    assert "**BoldWord**" in md_text
    assert "*ItalicWord*" in md_text

    out_html = tmp_path / "out.html"
    get_converter(FileFormat.DOCX, FileFormat.HTML).convert(
        src, out_html, FileFormat.DOCX, FileFormat.HTML, ConversionOptions(), threading.Event()
    )
    assert "data:image/" in out_html.read_text(encoding="utf-8")


def test_fix03_render_html_to_pdf_from_worker_qthread(qapp_session, tmp_path: Path) -> None:
    out_pdf = tmp_path / "threaded.pdf"
    err_holder: list[BaseException] = []
    loop = QEventLoop()

    class _Runner(QThread):
        def run(self) -> None:
            try:
                render_html_to_pdf("<html><body><h1>Worker Render OK</h1></body></html>", out_pdf)
            except BaseException as exc:
                err_holder.append(exc)

    t = _Runner()
    t.finished.connect(loop.quit)
    t.start()
    loop.exec()
    t.wait(5000)

    assert not err_holder
    assert out_pdf.is_file() and out_pdf.stat().st_size > 200


def test_fix04_rtl_table_css_alignment() -> None:
    html_doc = blocks_to_html([DocBlock(kind="table", rows=[["الاسم", "القيمة"]], direction="rtl")])
    assert "text-align: start;" in html_doc
    assert 'table[dir="rtl"] th, table[dir="rtl"] td { text-align: right; }' in html_doc

    import pandas as pd

    html_data = datasets_to_html({"s": pd.DataFrame([{"الاسم": "أحمد"}])})
    assert "text-align: start;" in html_data
    assert 'table[dir="rtl"] th, table[dir="rtl"] td { text-align: right; }' in html_data


def test_fix05_pdf_optimize_preserves_rgba_smask(tmp_path: Path) -> None:
    src_pdf = tmp_path / "rgba.pdf"
    dst_pdf = tmp_path / "rgba_opt.pdf"

    rgba_im = Image.new("RGBA", (300, 300), (20, 120, 220, 128))
    buf_path = tmp_path / "alpha.png"
    rgba_im.save(buf_path, format="PNG")
    rgba_im.close()

    doc = pymupdf.open()
    page = doc.new_page(width=400, height=400)
    page.insert_image(pymupdf.Rect(50, 50, 350, 350), filename=str(buf_path))
    doc.save(str(src_pdf))
    doc.close()

    opts = ConversionOptions(quality_preset=QualityPreset.COMPACT)
    get_converter(FileFormat.PDF, FileFormat.PDF).convert(
        src_pdf, dst_pdf, FileFormat.PDF, FileFormat.PDF, opts, threading.Event()
    )
    with pymupdf.open(dst_pdf) as out_doc:
        imgs = out_doc[0].get_images(full=True)
        assert imgs, "Expected embedded image in optimized PDF"
        # Soft mask (smask_xref != 0) must still be intact
        assert any(int(info[1]) != 0 for info in imgs)


def test_fix06_empty_script_only_html_to_md_raises(tmp_path: Path) -> None:
    src = tmp_path / "scripts.html"
    src.write_text("<html><body><script>var x = 1;</script><style>body{}</style></body></html>", encoding="utf-8")
    with pytest.raises(ConversionError, match="no readable text"):
        get_converter(FileFormat.HTML, FileFormat.MD).convert(
            src, tmp_path / "out.md", FileFormat.HTML, FileFormat.MD, ConversionOptions(), threading.Event()
        )


def test_fix07_rtf_headings_and_tables() -> None:
    rtf = blocks_to_rtf(
        [
            DocBlock(kind="heading", text="Report Title", level=1, direction="ltr"),
            DocBlock(kind="table", rows=[["Col1", "Col2"], ["Val1", "Val2"]], direction="ltr"),
        ]
    )
    assert r"\b\fs32 " in rtf
    assert r"\trowd" in rtf
    assert r"\cellx" in rtf
    assert r"\cell" in rtf
    assert r"\row" in rtf


def test_fix08_and_fix09_csv_bom_default_and_delimiter_sniff(tmp_path: Path) -> None:
    semi_csv = tmp_path / "eu.csv"
    semi_csv.write_text("الاسم;المدينة;الدرجة\nأحمد;القاهرة;98\n", encoding="utf-8")
    datasets = load_datasets(semi_csv, FileFormat.CSV)
    df = next(iter(datasets.values()))
    assert list(df.columns) == ["الاسم", "المدينة", "الدرجة"]
    assert df.iloc[0]["الاسم"] == "أحمد"

    out_csv = tmp_path / "excel_ready.csv"
    write_datasets(datasets, out_csv, FileFormat.CSV, ConversionOptions())
    raw = out_csv.read_bytes()
    assert raw.startswith(b"\xef\xbb\xbf")


def test_fix10_nested_xml_flattening(tmp_path: Path) -> None:
    xml_path = tmp_path / "nested.xml"
    xml_path.write_text(
        '<?xml version="1.0" encoding="utf-8"?>'
        '<orders>'
        '  <order id="101">'
        '    <customer><name>Ali</name><city>Cairo</city></customer>'
        '    <tag>urgent</tag><tag>vip</tag>'
        '  </order>'
        '</orders>',
        encoding="utf-8",
    )
    datasets = load_datasets(xml_path, FileFormat.XML)
    df = next(iter(datasets.values()))
    assert df.iloc[0]["@id"] == "101"
    assert df.iloc[0]["customer.name"] == "Ali"
    assert df.iloc[0]["customer.city"] == "Cairo"
    assert json.loads(df.iloc[0]["tag"]) == ["urgent", "vip"]


def test_fix11_xlsx_write_sampled_and_large_streaming(tmp_path: Path) -> None:
    import pandas as pd

    df = pd.DataFrame({"id": [str(i) for i in range(1500)], "val": ["test"] * 1500})
    out_xlsx = tmp_path / "sampled.xlsx"
    write_datasets({"Sheet1": df}, out_xlsx, FileFormat.XLSX, ConversionOptions())
    assert out_xlsx.is_file() and out_xlsx.stat().st_size > 1000


def test_fix12_rgba_bmp_white_16bit_cmyk_and_animated_webp(tmp_path: Path) -> None:
    # 1. RGBA -> BMP composites transparent pixels to white (255, 255, 255)
    rgba_src = tmp_path / "alpha.png"
    im = Image.new("RGBA", (32, 32), (0, 0, 0, 0))
    im.save(rgba_src, format="PNG")
    im.close()
    bmp_dst = tmp_path / "out.bmp"
    get_converter(FileFormat.PNG, FileFormat.BMP).convert(
        rgba_src, bmp_dst, FileFormat.PNG, FileFormat.BMP, ConversionOptions(), threading.Event()
    )
    with Image.open(bmp_dst) as check_bmp:
        assert check_bmp.convert("RGB").getpixel((0, 0)) == (255, 255, 255)

    # 2. 16-bit grayscale I;16 -> PNG does not clip mid-gray to 255
    g16_src = tmp_path / "gray16.png"
    g16 = Image.new("I;16", (16, 16), 32768)
    g16.save(g16_src, format="PNG")
    g16.close()
    g8_dst = tmp_path / "gray8.png"
    get_converter(FileFormat.PNG, FileFormat.PNG).convert(
        g16_src, g8_dst, FileFormat.PNG, FileFormat.PNG, ConversionOptions(quality_preset=QualityPreset.BALANCED), threading.Event()
    )
    with Image.open(g8_dst) as check_g8:
        px = check_g8.getpixel((0, 0))
        assert 120 <= (px if isinstance(px, int) else px[0]) <= 136

    # 3. Animated GIF -> Animated WEBP preserves frame count
    gif_src = tmp_path / "anim.gif"
    f1 = Image.new("RGBA", (32, 32), (255, 0, 0, 255))
    f2 = Image.new("RGBA", (32, 32), (0, 255, 0, 255))
    f1.save(gif_src, format="GIF", save_all=True, append_images=[f2], duration=100, loop=0)
    f1.close()
    f2.close()
    webp_dst = tmp_path / "anim.webp"
    get_converter(FileFormat.GIF, FileFormat.WEBP).convert(
        gif_src, webp_dst, FileFormat.GIF, FileFormat.WEBP, ConversionOptions(), threading.Event()
    )
    with Image.open(webp_dst) as check_webp:
        assert getattr(check_webp, "n_frames", 1) == 2


def test_fix13_fix14_fix15_image_pdf_ico_webp(tmp_path: Path) -> None:
    # FIX-13: Oversized image fits A4 bounds in points
    big = Image.new("RGB", (3000, 2000), (80, 100, 120))
    pdf_out = tmp_path / "fit.pdf"
    try:
        save_images_to_pdf([big], pdf_out, options=ConversionOptions(quality_preset=QualityPreset.COMPACT))
    finally:
        big.close()
    with pymupdf.open(pdf_out) as doc:
        rect = doc[0].rect
        assert rect.width <= 843.0 and rect.height <= 596.0

    # FIX-14: ICO includes 24x24 and is excluded from multi-image merge targets
    assert (24, 24) in ICO_STANDARD_SIZES
    assert FileFormat.ICO not in get_valid_merge_targets([FileFormat.PNG, FileFormat.JPG])

    # FIX-15: _webp_save_kwargs respects webp_lossless & source format
    kw_jpg = _webp_save_kwargs(ConversionOptions(webp_lossless=False), None, src_fmt=FileFormat.JPG)
    assert kw_jpg["lossless"] is False and kw_jpg["quality"] == 92
    kw_lossless = _webp_save_kwargs(ConversionOptions(webp_lossless=True), None, src_fmt=FileFormat.JPG)
    assert kw_lossless["lossless"] is True


def test_fix16_and_fix17_media_args_and_silent_audio_guard(tmp_path: Path) -> None:
    args = build_ffmpeg_args(
        tmp_path / "in.mkv",
        tmp_path / "out.mp4",
        FileFormat.MKV,
        FileFormat.MP4,
        ConversionOptions(),
        stream_copy=False,
    )
    assert any("pad=ceil(iw/2)*2:ceil(ih/2)*2" in a for a in args)
    assert "-map" in args and "0:a?" in args and "0:s?" in args
    assert "+faststart" in args

    # Silent video -> MP3 raises clear error
    dummy_mp4 = tmp_path / "silent.mp4"
    dummy_mp4.write_bytes(b"0000")
    with (
        patch("app.core.converters.media.find_ffmpeg", return_value=Path("ffmpeg.exe")),
        patch("app.core.converters.media.find_ffprobe", return_value=Path("ffprobe.exe")),
        patch("app.core.converters.media.probe_media_streams", return_value={"has_audio": False, "has_video": True, "has_subtitle": False, "width": 640, "height": 480, "fps": 30.0}),
    ):
        with pytest.raises(ConversionError, match="no audio track"):
            get_converter(FileFormat.MP4, FileFormat.MP3).convert(
                dummy_mp4, tmp_path / "out.mp3", FileFormat.MP4, FileFormat.MP3, ConversionOptions(), threading.Event()
            )


def test_fix18_watch_folder_partial_download_and_mark_seen(qapp_session, tmp_path: Path) -> None:
    svc = WatchFolderService(debounce_seconds=0.1)
    assert svc.start(tmp_path)

    partial = tmp_path / "download.pdf.crdownload"
    partial.write_bytes(b"partial")
    assert svc.scan_now(now=10.0) == []
    assert svc.scan_now(now=15.0) == []

    # mark_seen prevents output files from re-triggering
    output_file = tmp_path / "converted.md"
    output_file.write_text("# Done\n", encoding="utf-8")
    svc.mark_seen(output_file)
    assert svc.scan_now(now=20.0) == []
    assert svc.scan_now(now=25.0) == []
    svc.stop()


def test_fix19_prune_clipboard_staging(tmp_path: Path) -> None:
    old_file = tmp_path / "old.png"
    new_file = tmp_path / "new.png"
    old_file.write_bytes(b"old")
    new_file.write_bytes(b"new")
    stale_ts = time.time() - 48 * 3600
    os.utime(old_file, (stale_ts, stale_ts))

    removed = prune_clipboard_staging(staging_dir=tmp_path, max_age_hours=24.0)
    assert removed == 1
    assert not old_file.exists()
    assert new_file.exists()


def test_fix20_per_file_page_ranges_and_streaming_worker_results(qapp_session, tmp_path: Path) -> None:
    pdf_a = _make_multipage_pdf(tmp_path / "a.pdf", count=4)
    pdf_b = _make_multipage_pdf(tmp_path / "b.pdf", count=4)
    out_dir = tmp_path / "out"

    opts = ConversionOptions(
        per_file_page_ranges={
            str(pdf_a.resolve()): "1",
            str(pdf_b.resolve()): "3-4",
        }
    )
    job = ConversionJob(
        items=[pdf_a, pdf_b],
        target_format=FileFormat.MD,
        output_dir=out_dir,
        mode=ExecutionMode.SEPARATE,
        options=opts,
    )

    finished_items: list[tuple[int, ConversionResult]] = []
    summaries: list[BatchSummary] = []
    loop = QEventLoop()
    thread = QThread()
    worker = ConversionWorker(job)
    worker.moveToThread(thread)
    thread.started.connect(worker.run)
    worker.item_finished.connect(lambda idx, res: finished_items.append((idx, res)))

    def _done(summary: BatchSummary) -> None:
        summaries.append(summary)
        thread.quit()
        loop.quit()

    worker.batch_finished.connect(_done)
    thread.start()
    loop.exec()
    thread.wait(8000)

    assert len(finished_items) == 2
    assert all(res.input_bytes > 0 and res.output_bytes > 0 for _, res in finished_items)
    assert summaries[0].succeeded == 2

    a_md = (out_dir / "a.md").read_text(encoding="utf-8")
    b_md = (out_dir / "b.md").read_text(encoding="utf-8")
    assert "Sample Page 1" in a_md and "Sample Page 2" not in a_md
    assert "Sample Page 3" in b_md and "Sample Page 4" in b_md and "Sample Page 1" not in b_md
