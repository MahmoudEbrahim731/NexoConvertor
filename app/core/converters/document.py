"""Lossless Document converter (PDF, DOCX, MD, TXT, HTML, RTF + PDF->Image + PDF Optimize) with lazy imports."""

from __future__ import annotations

import gc
import html as html_lib
import io
import re
import shutil
import statistics
import sys
import threading
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

from app.core.converters.base import (
    BaseConverter,
    ConversionError,
    ProgressCallback,
    atomic_output_path,
    check_cancelled,
    resolve_safe_output_path,
    validate_readable_file,
)
from app.core.matrix import RASTER_IMAGE_FORMATS
from app.core.models import ConversionOptions, FileFormat, QualityPreset
from app.core.ocr_engine import ocr_image, ocr_pdf_page, page_needs_ocr
from app.core.page_range import parse_page_range
from app.core.text_fidelity import (
    detect_direction,
    escape_md_cell,
    read_text_lossless,
    restore_presentation_forms,
    text_to_rtf_unicode,
    unescape_md_cell,
)

if TYPE_CHECKING:
    import pymupdf

_ATX_HEADING_RE = re.compile(r"^(#{1,6})\s+(.*)$")
_LIST_ITEM_RE = re.compile(r"^(?:[-*•●▪▸]|(\d+[.)]))\s+(.*)$")
_TABLE_SEP_RE = re.compile(r"^\|?\s*:?-{3,}:?\s*(\|\s*:?-{3,}:?\s*)+\|?$")
_QT_PDF_LOCK = threading.Lock()


@dataclass(slots=True)
class DocBlock:
    kind: Literal["heading", "paragraph", "list_item", "code", "table", "divider"]
    text: str = ""
    level: int = 1
    rows: list[list[str]] = field(default_factory=list)
    direction: Literal["rtl", "ltr"] = "ltr"


def _ensure_qt_gui_app() -> None:
    from PySide6.QtGui import QGuiApplication

    if QGuiApplication.instance() is None:
        QGuiApplication(sys.argv[:1])


def _bbox_overlap_ratio(inner: tuple[float, float, float, float], outer: tuple[float, float, float, float]) -> float:
    ix0, iy0, ix1, iy1 = inner
    ox0, oy0, ox1, oy1 = outer
    inter_w = max(0.0, min(ix1, ox1) - max(ix0, ox0))
    inter_h = max(0.0, min(iy1, oy1) - max(iy0, oy0))
    inner_area = max(1e-6, (ix1 - ix0) * (iy1 - iy0))
    return (inter_w * inter_h) / inner_area


def pdf_needs_password(src: Path) -> bool:
    """Return True if src is a password-protected PDF (in-memory probe, zero persistence)."""
    import pymupdf

    if not src.is_file() or src.stat().st_size == 0:
        return False
    try:
        with pymupdf.open(src) as doc:
            return bool(doc.needs_pass)
    except Exception:
        return False


def verify_pdf_password(src: Path, password: str) -> bool:
    """Verify a password against an encrypted PDF in memory without logging or persisting."""
    import pymupdf

    try:
        with pymupdf.open(src) as doc:
            if not doc.needs_pass:
                return True
            return bool(doc.authenticate(password))
    except Exception:
        return False


def open_pdf_checked(src: Path, password: str | None = None) -> pymupdf.Document:
    """Open a PDF with strict checks for missing, locked, empty, corrupt, or encrypted files."""
    import pymupdf

    validate_readable_file(src)
    try:
        doc = pymupdf.open(src)
    except Exception as exc:
        raise ConversionError(f"'{src.name}' is corrupted or not a valid PDF file.") from exc

    if doc.needs_pass:
        if password is not None:
            if not doc.authenticate(password):
                doc.close()
                raise ConversionError(f"Incorrect password for '{src.name}'.")
        else:
            doc.close()
            raise ConversionError(
                f"'{src.name}' is password-protected. Unlock the PDF before converting or merging."
            )
    if len(doc) == 0:
        doc.close()
        raise ConversionError(f"'{src.name}' contains no pages.")
    return doc


def _extract_pdf_blocks(
    src: Path,
    cancel_event: threading.Event | None = None,
    options: ConversionOptions | None = None,
    progress_cb: ProgressCallback | None = None,
) -> list[DocBlock]:
    opts = options or ConversionOptions()
    password = opts.pdf_passwords.get(str(src.resolve()))
    blocks: list[DocBlock] = []

    with open_pdf_checked(src, password=password) as doc:
        total_pages = len(doc)
        selected_indices = parse_page_range(opts.page_range, total_pages)
        selected_count = len(selected_indices)

        font_sizes: list[float] = []
        if not opts.force_ocr:
            for page_idx in selected_indices:
                check_cancelled(cancel_event)
                pdict = doc[page_idx].get_text("dict")
                for b in pdict.get("blocks", []):
                    if b.get("type") != 0:
                        continue
                    for line in b.get("lines", []):
                        for span in line.get("spans", []):
                            if span.get("text", "").strip():
                                font_sizes.append(float(span.get("size", 11.0)))

        body_size = statistics.median(font_sizes) if font_sizes else 11.0

        for pos, page_idx in enumerate(selected_indices):
            check_cancelled(cancel_event)
            page = doc[page_idx]

            if page_needs_ocr(page, opts.auto_ocr, opts.force_ocr):
                if progress_cb:
                    pct = 10 + int(((pos + 1) / max(1, selected_count)) * 75)
                    progress_cb(min(pct, 88), f"OCR Page {pos + 1}/{selected_count}...")
                ocr_text = ocr_pdf_page(
                    page,
                    lang=opts.ocr_language,
                    dpi=opts.pdf_render_dpi,
                    cancel_event=cancel_event,
                )
                if ocr_text.strip():
                    blocks.extend(_extract_txt_blocks(ocr_text))
                continue

            page_items: list[tuple[float, float, DocBlock]] = []
            table_bboxes: list[tuple[float, float, float, float]] = []

            try:
                found_tables = page.find_tables()
                for tbl in found_tables.tables:
                    extracted = tbl.extract()
                    if not extracted:
                        continue
                    cleaned_rows = [
                        [restore_presentation_forms((cell or "").strip()) for cell in row]
                        for row in extracted
                    ]
                    if any(any(c for c in r) for r in cleaned_rows):
                        bbox = tuple(float(v) for v in tbl.bbox)
                        table_bboxes.append(bbox)
                        joined = " ".join(c for r in cleaned_rows for c in r)
                        page_items.append(
                            (
                                bbox[1],
                                bbox[0],
                                DocBlock(kind="table", rows=cleaned_rows, direction=detect_direction(joined)),
                            )
                        )
            except Exception:
                pass

            pdict = page.get_text("dict")
            for b in pdict.get("blocks", []):
                if b.get("type") != 0:
                    continue
                bbox = tuple(float(v) for v in b["bbox"])
                if any(_bbox_overlap_ratio(bbox, tb) > 0.5 for tb in table_bboxes):
                    continue

                lines_text: list[str] = []
                span_sizes: list[float] = []
                for line in b.get("lines", []):
                    line_str = "".join(s.get("text", "") for s in line.get("spans", []))
                    line_str = restore_presentation_forms(line_str).strip()
                    if line_str:
                        lines_text.append(line_str)
                    for s in line.get("spans", []):
                        if s.get("text", "").strip():
                            span_sizes.append(float(s.get("size", body_size)))

                if not lines_text:
                    continue

                max_sz = max(span_sizes) if span_sizes else body_size
                full_text = "\n".join(lines_text)
                direction = detect_direction(full_text)

                if len(lines_text) <= 2 and len(full_text) <= 180 and max_sz >= body_size * 1.18:
                    if max_sz >= body_size * 1.55:
                        lvl = 1
                    elif max_sz >= body_size * 1.30:
                        lvl = 2
                    else:
                        lvl = 3
                    page_items.append(
                        (
                            bbox[1],
                            bbox[0],
                            DocBlock(kind="heading", text=" ".join(lines_text), level=lvl, direction=direction),
                        )
                    )
                else:
                    if all(_LIST_ITEM_RE.match(ln) for ln in lines_text):
                        for l_idx, ln in enumerate(lines_text):
                            m = _LIST_ITEM_RE.match(ln)
                            item_text = m.group(2).strip() if m else ln
                            page_items.append(
                                (
                                    bbox[1] + l_idx * 0.01,
                                    bbox[0],
                                    DocBlock(kind="list_item", text=item_text, direction=detect_direction(item_text)),
                                )
                            )
                    else:
                        page_items.append(
                            (
                                bbox[1],
                                bbox[0],
                                DocBlock(kind="paragraph", text=full_text, direction=direction),
                            )
                        )

            page_items.sort(key=lambda item: (item[0], item[1]))
            blocks.extend(item[2] for item in page_items)

    if total_pages > 10 or src.stat().st_size > 5 * 1024 * 1024:
        gc.collect()

    if not blocks:
        raise ConversionError(
            f"'{src.name}' contains no extractable text (it may be a scanned image-only PDF)."
        )
    return blocks


def _extract_docx_blocks(src: Path, cancel_event: threading.Event | None = None) -> list[DocBlock]:
    import docx
    from docx.opc.exceptions import PackageNotFoundError
    from docx.table import Table
    from docx.text.paragraph import Paragraph

    validate_readable_file(src)
    try:
        document = docx.Document(str(src))
    except (zipfile.BadZipFile, PackageNotFoundError, KeyError, ValueError, OSError) as exc:
        raise ConversionError(f"'{src.name}' is corrupted or not a valid DOCX file.") from exc
    blocks: list[DocBlock] = []

    for element in document.iter_inner_content():
        check_cancelled(cancel_event)
        if isinstance(element, Paragraph):
            text = element.text.strip()
            if not text:
                continue
            style_name = (element.style.name or "") if element.style else ""
            direction = detect_direction(text)
            if style_name.startswith("Heading"):
                parts = style_name.split()
                lvl = int(parts[-1]) if parts[-1].isdigit() else 1
                blocks.append(DocBlock(kind="heading", text=text, level=max(1, min(6, lvl)), direction=direction))
            elif "List" in style_name:
                blocks.append(DocBlock(kind="list_item", text=text, direction=direction))
            else:
                blocks.append(DocBlock(kind="paragraph", text=text, direction=direction))
        elif isinstance(element, Table):
            rows: list[list[str]] = []
            for row in element.rows:
                rows.append([cell.text.strip() for cell in row.cells])
            if rows:
                joined = " ".join(c for r in rows for c in r)
                blocks.append(DocBlock(kind="table", rows=rows, direction=detect_direction(joined)))

    return blocks


def _split_md_table_row(line: str) -> list[str]:
    stripped = line.strip()
    if stripped.startswith("|"):
        stripped = stripped[1:]
    if stripped.endswith("|"):
        stripped = stripped[:-1]
    cells = re.split(r"(?<!\\)\|", stripped)
    return [unescape_md_cell(c) for c in cells]


def _extract_md_blocks(text: str) -> list[DocBlock]:
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    blocks: list[DocBlock] = []
    i = 0
    n = len(lines)

    while i < n:
        line = lines[i]
        stripped = line.strip()
        if not stripped:
            i += 1
            continue

        if stripped.startswith("```"):
            code_lines: list[str] = []
            i += 1
            while i < n and not lines[i].strip().startswith("```"):
                code_lines.append(lines[i])
                i += 1
            if i < n:
                i += 1
            blocks.append(DocBlock(kind="code", text="\n".join(code_lines), direction="ltr"))
            continue

        hm = _ATX_HEADING_RE.match(stripped)
        if hm:
            h_text = hm.group(2).strip()
            blocks.append(
                DocBlock(kind="heading", text=h_text, level=len(hm.group(1)), direction=detect_direction(h_text))
            )
            i += 1
            continue

        if "|" in stripped and i + 1 < n and _TABLE_SEP_RE.match(lines[i + 1].strip()):
            header_cells = _split_md_table_row(stripped)
            table_rows = [header_cells]
            i += 2
            while i < n and lines[i].strip() and "|" in lines[i]:
                row_cells = _split_md_table_row(lines[i])
                while len(row_cells) < len(header_cells):
                    row_cells.append("")
                table_rows.append(row_cells[: len(header_cells)])
                i += 1
            joined = " ".join(c for r in table_rows for c in r)
            blocks.append(DocBlock(kind="table", rows=table_rows, direction=detect_direction(joined)))
            continue

        lm = _LIST_ITEM_RE.match(stripped)
        if lm:
            item_text = lm.group(2).strip()
            blocks.append(DocBlock(kind="list_item", text=item_text, direction=detect_direction(item_text)))
            i += 1
            continue

        para_lines = [line.rstrip()]
        i += 1
        while i < n:
            nxt = lines[i].strip()
            if (
                not nxt
                or nxt.startswith("```")
                or _ATX_HEADING_RE.match(nxt)
                or _LIST_ITEM_RE.match(nxt)
                or ("|" in nxt and i + 1 < n and _TABLE_SEP_RE.match(lines[i + 1].strip()))
            ):
                break
            para_lines.append(lines[i].rstrip())
            i += 1
        para_text = "\n".join(para_lines).strip()
        if para_text:
            blocks.append(DocBlock(kind="paragraph", text=para_text, direction=detect_direction(para_text)))

    return blocks


def _extract_html_blocks(html_text: str) -> list[DocBlock]:
    from bs4 import BeautifulSoup, NavigableString, Tag

    soup = BeautifulSoup(html_text, "html.parser")
    for tag in soup(["script", "style", "noscript"]):
        tag.decompose()

    root = soup.body if soup.body is not None else soup
    blocks: list[DocBlock] = []

    def _walk(node: Tag) -> None:
        for child in node.children:
            if isinstance(child, NavigableString):
                text = str(child).strip()
                if text:
                    blocks.append(DocBlock(kind="paragraph", text=text, direction=detect_direction(text)))
                continue
            if not isinstance(child, Tag):
                continue

            name = child.name.lower()
            if name in ("h1", "h2", "h3", "h4", "h5", "h6"):
                text = child.get_text(" ", strip=True)
                if text:
                    blocks.append(
                        DocBlock(kind="heading", text=text, level=int(name[1]), direction=detect_direction(text))
                    )
            elif name == "pre":
                code = child.get_text()
                blocks.append(DocBlock(kind="code", text=code.strip("\n"), direction="ltr"))
            elif name == "table":
                rows: list[list[str]] = []
                for tr in child.find_all("tr"):
                    cells = [c.get_text(" ", strip=True) for c in tr.find_all(["th", "td"])]
                    if cells:
                        rows.append(cells)
                if rows:
                    joined = " ".join(c for r in rows for c in r)
                    blocks.append(DocBlock(kind="table", rows=rows, direction=detect_direction(joined)))
            elif name in ("ul", "ol"):
                for li in child.find_all("li", recursive=False):
                    text = li.get_text(" ", strip=True)
                    if text:
                        blocks.append(DocBlock(kind="list_item", text=text, direction=detect_direction(text)))
            elif name in ("p", "blockquote"):
                text = child.get_text("\n", strip=True)
                if text:
                    blocks.append(DocBlock(kind="paragraph", text=text, direction=detect_direction(text)))
            elif name in ("div", "section", "article", "main", "header", "footer"):
                if child.find(["h1", "h2", "h3", "h4", "h5", "h6", "p", "ul", "ol", "table", "pre", "div", "section"]):
                    _walk(child)
                else:
                    text = child.get_text("\n", strip=True)
                    if text:
                        blocks.append(DocBlock(kind="paragraph", text=text, direction=detect_direction(text)))
            else:
                text = child.get_text(" ", strip=True)
                if text:
                    blocks.append(DocBlock(kind="paragraph", text=text, direction=detect_direction(text)))

    _walk(root)
    return blocks


def _extract_txt_blocks(text: str) -> list[DocBlock]:
    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    raw_paras = re.split(r"\n\s*\n", normalized)
    blocks: list[DocBlock] = []
    for para in raw_paras:
        cleaned = para.strip("\n")
        if cleaned.strip():
            blocks.append(DocBlock(kind="paragraph", text=cleaned, direction=detect_direction(cleaned)))
    return blocks


def extract_document_blocks(
    src: Path,
    src_fmt: FileFormat,
    cancel_event: threading.Event | None = None,
    options: ConversionOptions | None = None,
    progress_cb: ProgressCallback | None = None,
) -> list[DocBlock]:
    """Extract ordered, faithful DocBlocks from any supported document or scanned image."""
    check_cancelled(cancel_event)
    validate_readable_file(src)
    opts = options or ConversionOptions()

    if src_fmt == FileFormat.PDF:
        return _extract_pdf_blocks(src, cancel_event=cancel_event, options=opts, progress_cb=progress_cb)
    if src_fmt in RASTER_IMAGE_FORMATS:
        from app.core.converters.image import load_oriented_image

        if progress_cb:
            progress_cb(30, f"OCR {src.name}...")
        img, _ = load_oriented_image(src)
        try:
            ocr_text = ocr_image(img, lang=opts.ocr_language, cancel_event=cancel_event)
        finally:
            img.close()
        blocks = _extract_txt_blocks(ocr_text)
        if not blocks:
            raise ConversionError(f"No readable text was detected in '{src.name}'.")
        return blocks
    if src_fmt == FileFormat.DOCX:
        return _extract_docx_blocks(src, cancel_event)
    if src_fmt == FileFormat.MD:
        blocks = _extract_md_blocks(read_text_lossless(src))
    elif src_fmt == FileFormat.HTML:
        blocks = _extract_html_blocks(read_text_lossless(src))
    elif src_fmt == FileFormat.TXT:
        blocks = _extract_txt_blocks(read_text_lossless(src))
    elif src_fmt == FileFormat.RTF:
        from striprtf.striprtf import rtf_to_text

        plain = rtf_to_text(read_text_lossless(src))
        blocks = _extract_txt_blocks(plain)
    else:
        raise ConversionError(f"Unsupported document source format: {src_fmt.label}")

    if not blocks:
        raise ConversionError(f"'{src.name}' contains no text content to convert.")
    return blocks


def blocks_to_markdown(blocks: list[DocBlock]) -> str:
    parts: list[str] = []
    i = 0
    n = len(blocks)
    while i < n:
        b = blocks[i]
        if b.kind == "divider":
            parts.append(f"---\n\n## {b.text}")
        elif b.kind == "heading":
            lvl = max(1, min(6, b.level))
            parts.append(f"{'#' * lvl} {b.text}")
        elif b.kind == "code":
            parts.append(f"```\n{b.text}\n```")
        elif b.kind == "table" and b.rows:
            col_count = max(len(r) for r in b.rows)
            header = [escape_md_cell(c) for c in (b.rows[0] + [""] * (col_count - len(b.rows[0])))]
            sep = ["---"] * col_count
            lines = [
                "| " + " | ".join(header) + " |",
                "| " + " | ".join(sep) + " |",
            ]
            for row in b.rows[1:]:
                padded = [escape_md_cell(c) for c in (row + [""] * (col_count - len(row)))]
                lines.append("| " + " | ".join(padded) + " |")
            parts.append("\n".join(lines))
        elif b.kind == "list_item":
            list_lines = [f"- {b.text}"]
            while i + 1 < n and blocks[i + 1].kind == "list_item":
                i += 1
                list_lines.append(f"- {blocks[i].text}")
            parts.append("\n".join(list_lines))
        else:
            parts.append(b.text)
        i += 1
    return "\n\n".join(parts) + ("\n" if parts else "")


def blocks_to_text(blocks: list[DocBlock]) -> str:
    parts: list[str] = []
    for b in blocks:
        if b.kind == "divider":
            parts.append(f"=== {b.text} ===")
        elif b.kind == "table":
            parts.append("\n".join("\t".join(row) for row in b.rows))
        elif b.kind == "list_item":
            parts.append(f"- {b.text}")
        else:
            parts.append(b.text)
    return "\n\n".join(parts) + ("\n" if parts else "")


def blocks_to_html(blocks: list[DocBlock], title: str = "") -> str:
    body_parts: list[str] = []
    i = 0
    n = len(blocks)
    while i < n:
        b = blocks[i]
        d = b.direction
        rtl_style = ' style="font-family: Tahoma, Arial, sans-serif;"' if d == "rtl" else ""
        if b.kind == "divider":
            body_parts.append(f'<hr/><h2 dir="auto">{html_lib.escape(b.text)}</h2>')
        elif b.kind == "heading":
            lvl = max(1, min(6, b.level))
            body_parts.append(f'<h{lvl} dir="{d}"{rtl_style}>{html_lib.escape(b.text)}</h{lvl}>')
        elif b.kind == "code":
            body_parts.append(f"<pre><code>{html_lib.escape(b.text)}</code></pre>")
        elif b.kind == "table" and b.rows:
            rows_html = []
            for r_idx, row in enumerate(b.rows):
                tag = "th" if r_idx == 0 else "td"
                cells = "".join(f"<{tag}>{html_lib.escape(c)}</{tag}>" for c in row)
                rows_html.append(f"<tr>{cells}</tr>")
            body_parts.append(f'<table dir="{d}"{rtl_style}>' + "".join(rows_html) + "</table>")
        elif b.kind == "list_item":
            li_style = ' style="font-family: Tahoma, Arial, sans-serif;"' if b.direction == "rtl" else ""
            li_items = [f'<li dir="{b.direction}"{li_style}>{html_lib.escape(b.text)}</li>']
            while i + 1 < n and blocks[i + 1].kind == "list_item":
                i += 1
                nxt_style = ' style="font-family: Tahoma, Arial, sans-serif;"' if blocks[i].direction == "rtl" else ""
                li_items.append(f'<li dir="{blocks[i].direction}"{nxt_style}>{html_lib.escape(blocks[i].text)}</li>')
            body_parts.append("<ul>" + "".join(li_items) + "</ul>")
        else:
            escaped = html_lib.escape(b.text).replace("\n", "<br/>")
            body_parts.append(f'<p dir="{d}"{rtl_style}>{escaped}</p>')
        i += 1

    safe_title = html_lib.escape(title)
    return (
        "<!DOCTYPE html>\n"
        '<html lang="en">\n'
        "<head>\n"
        '  <meta charset="utf-8"/>\n'
        f"  <title>{safe_title}</title>\n"
        "  <style>\n"
        "    body { font-family: 'Segoe UI', Tahoma, Arial, sans-serif; font-size: 11pt; line-height: 1.55; color: #111318; margin: 24px; }\n"
        "    h1, h2, h3, h4, h5, h6 { font-family: 'Segoe UI', Tahoma, Arial, sans-serif; color: #111318; margin: 14px 0 6px 0; }\n"
        "    [dir=\"rtl\"] { font-family: Tahoma, Arial, sans-serif; }\n"
        "    p { margin: 0 0 10px 0; }\n"
        "    ul { margin: 0 0 10px 0; padding-left: 22px; }\n"
        "    pre { background: #F5F6F8; border: 1px solid #DCDEE5; padding: 10px; font-family: Consolas, monospace; font-size: 9.5pt; white-space: pre-wrap; }\n"
        "    table { border-collapse: collapse; width: 100%; margin: 10px 0; }\n"
        "    th, td { border: 1px solid #8A8F99; padding: 6px 8px; text-align: left; }\n"
        "    th { background: #ECEEF2; font-weight: bold; }\n"
        "    hr { border: none; border-top: 1px solid #DCDEE5; margin: 16px 0; }\n"
        "  </style>\n"
        "</head>\n"
        "<body>\n"
        + "\n".join(body_parts)
        + "\n</body>\n</html>\n"
    )


def render_html_to_pdf(html_content: str, dst_path: Path) -> None:
    """Thread-safe Qt6 DirectWrite/HarfBuzz HTML->PDF renderer with zero injected page numbers."""
    from PySide6.QtCore import QMarginsF, QRectF, QSizeF
    from PySide6.QtGui import QPageLayout, QPageSize, QPainter, QPdfWriter, QTextDocument

    with _QT_PDF_LOCK:
        _ensure_qt_gui_app()
        writer = QPdfWriter(str(dst_path))
        layout = QPageLayout(
            QPageSize(QPageSize.PageSizeId.A4),
            QPageLayout.Orientation.Portrait,
            QMarginsF(14.0, 14.0, 14.0, 14.0),
            QPageLayout.Unit.Millimeter,
        )
        writer.setPageLayout(layout)
        writer.setResolution(96)

        doc = QTextDocument()
        doc.setHtml(html_content)
        page_w = float(writer.width())
        page_h = float(writer.height())
        doc.setPageSize(QSizeF(page_w, page_h))

        painter = QPainter(writer)
        try:
            total_pages = max(1, doc.pageCount())
            for page_idx in range(total_pages):
                if page_idx > 0:
                    writer.newPage()
                painter.save()
                clip = QRectF(0.0, page_idx * page_h, page_w, page_h)
                painter.translate(0.0, -page_idx * page_h)
                doc.drawContents(painter, clip)
                painter.restore()
        finally:
            painter.end()


def _apply_docx_rtl(paragraph: Any) -> None:
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn

    pPr = paragraph._p.get_or_add_pPr()
    bidi = OxmlElement("w:bidi")
    bidi.set(qn("w:val"), "1")
    pPr.append(bidi)
    for run in paragraph.runs:
        rPr = run._r.get_or_add_rPr()
        rtl = OxmlElement("w:rtl")
        rtl.set(qn("w:val"), "1")
        rPr.append(rtl)
        rFonts = rPr.find(qn("w:rFonts"))
        if rFonts is None:
            rFonts = OxmlElement("w:rFonts")
            rPr.append(rFonts)
        rFonts.set(qn("w:cs"), "Tahoma")


def blocks_to_docx(blocks: list[DocBlock], dst_path: Path) -> None:
    import docx

    document = docx.Document()
    for b in blocks:
        if b.kind == "divider":
            p = document.add_heading(b.text, level=2)
            if detect_direction(b.text) == "rtl":
                _apply_docx_rtl(p)
        elif b.kind == "heading":
            p = document.add_heading(b.text, level=max(1, min(6, b.level)))
            if b.direction == "rtl":
                _apply_docx_rtl(p)
        elif b.kind == "list_item":
            p = document.add_paragraph(b.text, style="List Bullet")
            if b.direction == "rtl":
                _apply_docx_rtl(p)
        elif b.kind == "code":
            p = document.add_paragraph()
            run = p.add_run(b.text)
            run.font.name = "Consolas"
        elif b.kind == "table" and b.rows:
            col_count = max(len(r) for r in b.rows)
            tbl = document.add_table(rows=len(b.rows), cols=col_count)
            tbl.style = "Table Grid"
            for r_idx, row in enumerate(b.rows):
                for c_idx in range(col_count):
                    val = row[c_idx] if c_idx < len(row) else ""
                    cell = tbl.cell(r_idx, c_idx)
                    cell.text = val
                    if cell.paragraphs and detect_direction(val) == "rtl":
                        _apply_docx_rtl(cell.paragraphs[0])
        else:
            p = document.add_paragraph(b.text)
            if b.direction == "rtl":
                _apply_docx_rtl(p)

    document.save(str(dst_path))


def blocks_to_rtf(blocks: list[DocBlock]) -> str:
    paras: list[tuple[str, str]] = []
    for b in blocks:
        if b.kind == "divider":
            paras.append((f"=== {b.text} ===", detect_direction(b.text)))
        elif b.kind == "table":
            for row in b.rows:
                line = "\t".join(row)
                paras.append((line, detect_direction(line)))
        elif b.kind == "list_item":
            paras.append((f"- {b.text}", b.direction))
        else:
            paras.append((b.text, b.direction))
    return text_to_rtf_unicode(paras)


def write_blocks(blocks: list[DocBlock], dst: Path, dst_fmt: FileFormat, title: str = "") -> Path:
    with atomic_output_path(dst) as tmp:
        if dst_fmt == FileFormat.MD:
            tmp.write_text(blocks_to_markdown(blocks), encoding="utf-8", newline="\n")
        elif dst_fmt == FileFormat.TXT:
            tmp.write_text(blocks_to_text(blocks), encoding="utf-8", newline="\n")
        elif dst_fmt == FileFormat.HTML:
            tmp.write_text(blocks_to_html(blocks, title=title), encoding="utf-8", newline="\n")
        elif dst_fmt == FileFormat.PDF:
            render_html_to_pdf(blocks_to_html(blocks, title=title), tmp)
        elif dst_fmt == FileFormat.DOCX:
            blocks_to_docx(blocks, tmp)
        elif dst_fmt == FileFormat.RTF:
            tmp.write_text(blocks_to_rtf(blocks), encoding="utf-8", newline="\n")
        else:
            raise ConversionError(f"Unsupported document target format: {dst_fmt.label}")
    return dst


class DocumentConverter(BaseConverter):
    """Handles document conversions, PDF->Image rasterization, and Smart PDF size optimization."""

    def convert(
        self,
        src: Path,
        dst: Path,
        src_fmt: FileFormat,
        dst_fmt: FileFormat,
        options: ConversionOptions,
        cancel_event: threading.Event,
        progress_cb: ProgressCallback | None = None,
    ) -> list[Path]:
        check_cancelled(cancel_event)
        validate_readable_file(src)
        if progress_cb:
            progress_cb(10, f"Reading {src.name}...")

        # Same-format PDF -> PDF: apply page range, decryption, and smart object/image optimization
        if src_fmt == FileFormat.PDF and dst_fmt == FileFormat.PDF:
            return self._optimize_pdf(src, dst, options, cancel_event, progress_cb)

        if src_fmt == dst_fmt:
            with atomic_output_path(dst) as tmp:
                shutil.copy2(src, tmp)
            if progress_cb:
                progress_cb(100, "Done")
            return [dst]

        if src_fmt == FileFormat.PDF and dst_fmt in RASTER_IMAGE_FORMATS:
            return self._pdf_to_images(src, dst, dst_fmt, options, cancel_event, progress_cb)

        if src_fmt == FileFormat.HTML and dst_fmt == FileFormat.PDF:
            raw_html = read_text_lossless(src)
            check_cancelled(cancel_event)
            if progress_cb:
                progress_cb(55, "Rendering PDF...")
            with atomic_output_path(dst) as tmp:
                render_html_to_pdf(raw_html, tmp)
            if progress_cb:
                progress_cb(100, "Done")
            return [dst]

        if src_fmt == FileFormat.HTML and dst_fmt == FileFormat.MD:
            from bs4 import BeautifulSoup
            from markdownify import markdownify as html_to_markdown

            raw_html = read_text_lossless(src)
            soup = BeautifulSoup(raw_html, "html.parser")
            for tag in soup(["script", "style", "noscript"]):
                tag.decompose()
            md_text = html_to_markdown(str(soup), heading_style="ATX").strip() + "\n"
            with atomic_output_path(dst) as tmp:
                tmp.write_text(md_text, encoding="utf-8", newline="\n")
            if progress_cb:
                progress_cb(100, "Done")
            return [dst]

        if src_fmt == FileFormat.MD and dst_fmt in (FileFormat.HTML, FileFormat.PDF):
            import markdown
            from bs4 import BeautifulSoup

            raw_md = read_text_lossless(src)
            body_html = markdown.markdown(
                raw_md,
                extensions=["tables", "fenced_code", "sane_lists", "nl2br"],
            )
            soup = BeautifulSoup(body_html, "html.parser")
            for el in soup.find_all(["p", "h1", "h2", "h3", "h4", "h5", "h6", "li", "td", "th"]):
                if detect_direction(el.get_text()) == "rtl":
                    el["dir"] = "rtl"
                    el["style"] = "font-family: Tahoma, Arial, sans-serif;"
            full_html = (
                "<!DOCTYPE html>\n<html><head><meta charset=\"utf-8\"/>"
                "<style>"
                "body { font-family: 'Segoe UI', Tahoma, Arial, sans-serif; font-size: 11pt; line-height: 1.55; color: #111318; margin: 24px; }"
                "h1,h2,h3,h4,h5,h6 { font-family: 'Segoe UI', Tahoma, Arial, sans-serif; color: #111318; }"
                "pre, code { font-family: Consolas, monospace; background: #F5F6F8; }"
                "pre { padding: 10px; border: 1px solid #DCDEE5; white-space: pre-wrap; }"
                "table { border-collapse: collapse; width: 100%; margin: 10px 0; }"
                "th, td { border: 1px solid #8A8F99; padding: 6px 8px; }"
                "th { background: #ECEEF2; }"
                "</style></head><body>\n"
                + str(soup)
                + "\n</body></html>\n"
            )
            with atomic_output_path(dst) as tmp:
                if dst_fmt == FileFormat.HTML:
                    tmp.write_text(full_html, encoding="utf-8", newline="\n")
                else:
                    render_html_to_pdf(full_html, tmp)
            if progress_cb:
                progress_cb(100, "Done")
            return [dst]

        blocks = extract_document_blocks(
            src,
            src_fmt,
            cancel_event=cancel_event,
            options=options,
            progress_cb=progress_cb,
        )
        check_cancelled(cancel_event)
        if progress_cb:
            progress_cb(90, f"Writing {dst_fmt.label}...")

        write_blocks(blocks, dst, dst_fmt, title=src.stem)
        if progress_cb:
            progress_cb(100, "Done")
        return [dst]

    def _optimize_pdf(
        self,
        src: Path,
        dst: Path,
        options: ConversionOptions,
        cancel_event: threading.Event,
        progress_cb: ProgressCallback | None,
    ) -> list[Path]:
        import pymupdf
        from PIL import Image as PilImage

        password = options.pdf_passwords.get(str(src.resolve()))
        with open_pdf_checked(src, password=password) as src_doc:
            selected = parse_page_range(options.page_range, len(src_doc))
            out_doc = pymupdf.open()
            try:
                for idx, p_idx in enumerate(selected):
                    check_cancelled(cancel_event)
                    out_doc.insert_pdf(src_doc, from_page=p_idx, to_page=p_idx)
                    if progress_cb:
                        progress_cb(10 + int(((idx + 1) / len(selected)) * 40), f"Preparing page {idx + 1}/{len(selected)}...")

                # Downsample embedded raster images ONLY when Balanced or Compact is selected
                if options.quality_preset in (QualityPreset.BALANCED, QualityPreset.COMPACT):
                    max_px = 1400 if options.quality_preset == QualityPreset.BALANCED else 900
                    jpeg_q = 82 if options.quality_preset == QualityPreset.BALANCED else 65
                    processed_xrefs: set[int] = set()
                    for p_num, page in enumerate(out_doc):
                        check_cancelled(cancel_event)
                        for img_info in page.get_images(full=True):
                            xref = int(img_info[0])
                            if xref in processed_xrefs:
                                continue
                            processed_xrefs.add(xref)
                            try:
                                base_img = out_doc.extract_image(xref)
                                raw_bytes = base_img.get("image")
                                if not raw_bytes:
                                    continue
                                with PilImage.open(io.BytesIO(raw_bytes)) as im:
                                    if im.mode in ("RGBA", "LA", "P"):
                                        bg = PilImage.new("RGBA", im.size, (255, 255, 255, 255))
                                        bg.alpha_composite(im.convert("RGBA"))
                                        rgb = bg.convert("RGB")
                                    else:
                                        rgb = im.convert("RGB")
                                    if max(rgb.size) > max_px:
                                        ratio = max_px / max(rgb.size)
                                        rgb = rgb.resize(
                                            (max(1, round(rgb.width * ratio)), max(1, round(rgb.height * ratio))),
                                            PilImage.Resampling.LANCZOS,
                                        )
                                    out_buf = io.BytesIO()
                                    rgb.save(out_buf, format="JPEG", quality=jpeg_q, optimize=True)
                                    reencoded = out_buf.getvalue()
                                    if len(reencoded) < len(raw_bytes):
                                        page.replace_image(xref, stream=reencoded)
                            except Exception:
                                continue
                        if progress_cb:
                            progress_cb(55 + int(((p_num + 1) / max(1, len(out_doc))) * 35), "Optimizing PDF...")

                with atomic_output_path(dst) as tmp:
                    out_doc.save(str(tmp), garbage=4, deflate=True, clean=True)
            finally:
                out_doc.close()

        gc.collect()
        if progress_cb:
            progress_cb(100, "Done")
        return [dst]

    def _pdf_to_images(
        self,
        src: Path,
        dst: Path,
        dst_fmt: FileFormat,
        options: ConversionOptions,
        cancel_event: threading.Event,
        progress_cb: ProgressCallback | None,
    ) -> list[Path]:
        from PIL import Image as PilImage

        from app.core.converters.image import resize_image_smart

        outputs: list[Path] = []
        pil_format = "JPEG" if dst_fmt in (FileFormat.JPG, FileFormat.JPEG) else dst_fmt.label
        password = options.pdf_passwords.get(str(src.resolve()))

        with open_pdf_checked(src, password=password) as doc:
            selected = parse_page_range(options.page_range, len(doc))
            total = len(selected)

            for pos, page_idx in enumerate(selected):
                check_cancelled(cancel_event)
                pix = doc[page_idx].get_pixmap(
                    dpi=options.pdf_render_dpi,
                    alpha=(dst_fmt in (FileFormat.PNG, FileFormat.WEBP)),
                )
                try:
                    mode = "RGBA" if pix.alpha else "RGB"
                    im = PilImage.frombytes(mode, (pix.width, pix.height), pix.samples)
                finally:
                    del pix

                resized = resize_image_smart(im, options)
                if resized is not im:
                    im.close()
                    im = resized

                try:
                    if dst_fmt in (FileFormat.JPG, FileFormat.JPEG) and im.mode != "RGB":
                        im = im.convert("RGB")

                    if total == 1:
                        target = dst
                    else:
                        target = resolve_safe_output_path(
                            dst.parent,
                            f"{dst.stem}_page_{page_idx + 1:03d}",
                            dst_fmt.extension,
                            protected_paths=[src],
                        )

                    with atomic_output_path(target) as tmp:
                        save_kwargs: dict[str, object] = {}
                        if pil_format == "JPEG":
                            save_kwargs["quality"] = (
                                70 if options.quality_preset == QualityPreset.COMPACT else options.jpg_quality
                            )
                        elif pil_format == "WEBP":
                            save_kwargs["lossless"] = options.webp_lossless
                            save_kwargs["quality"] = 84 if options.quality_preset == QualityPreset.BALANCED else 95
                        im.save(tmp, format=pil_format, **save_kwargs)
                    outputs.append(target)
                finally:
                    im.close()

                if progress_cb:
                    pct = int(((pos + 1) / total) * 100)
                    progress_cb(pct, f"Rendered page {pos + 1}/{total}")

        if total > 10:
            gc.collect()
        return outputs
