"""Lossless Document converter (PDF, DOCX, MD, TXT, HTML, RTF + PDF->Image + PDF Optimize) with lazy imports."""

from __future__ import annotations

import base64
import gc
import html as html_lib
import io
import posixpath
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
from app.core.ocr_engine import ocr_image, ocr_image_to_pdf_bytes, ocr_pdf_page, page_needs_ocr
from app.core.page_range import parse_page_range
from app.core.text_fidelity import (
    detect_direction,
    encode_rtf_text,
    escape_md_cell,
    fix_pdf_arabic_text,
    is_visually_reversed_arabic,
    read_text_lossless,
    restore_presentation_forms,
    text_to_rtf_unicode,
    unescape_md_cell,
)

if TYPE_CHECKING:
    import pymupdf

_ATX_HEADING_RE = re.compile(r"^(#{1,6})\s+(.*)$")
_UNICODE_BULLET_CHARS = "❑❏❐❒❖➢➤➔▪▫●○•■□◆◇▸►✓✔"
_LIST_ITEM_RE = re.compile(
    rf"^(?:(?:[-*·]|(\d+[.)\-]))\s+|[{re.escape(_UNICODE_BULLET_CHARS)}]\s*)(.*)$"
)
_INLINE_BULLET_SPLIT_RE = re.compile(
    rf"(?:\s*[{re.escape(_UNICODE_BULLET_CHARS)}]\s*|\s*·(?=[A-Z\u0600-\u06FF]))"
)
_NUM_PUNCT_SPACE_RE = re.compile(r"(\d)\s+([.,])(?=\d|\s|$)")
_SPLIT_PAREN_DIGITS_RE = re.compile(r"\(\s*(\d(?:\s+\d)+)\s*\)")
_HEADING_KEYWORD_PROTECT_RE = re.compile(r"\b(?:Lecture|Chapter|Section|Example|Part|Unit)\b|\(\s*\d", re.IGNORECASE)
_HEADING_NUM_CONT_RE = re.compile(r"^[\d\s()–—\-]+$")
_EQUATION_OP_CHARS = frozenset("=×÷±∑√≤≥≈≠")
_SUPERSCRIPT_MAP = str.maketrans("0123456789+-", "⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻")
_SUPERSCRIPT_CANDIDATE_RE = re.compile(r"^[0-9+\-()a-zA-Z.,]{1,6}$")
_ATTACH_LEFT_CHARS = frozenset(",.;:)]}%?!،؛؟")
_ATTACH_RIGHT_CHARS = frozenset("([{«")
_TABLE_SEP_RE = re.compile(r"^\|?\s*:?-{3,}:?\s*(\|\s*:?-{3,}:?\s*)+\|?$")
_ARABIC_LAM_CHARS = frozenset("\u0644\uFEDD\uFEDE\uFEDF\uFEE0")
_ARABIC_ALEF_BASE_MAP: dict[str, str] = {
    "\u0622": "آ", "\uFE81": "آ", "\uFE82": "آ",
    "\u0623": "أ", "\uFE83": "أ", "\uFE84": "أ",
    "\u0625": "إ", "\uFE87": "إ", "\uFE88": "إ",
    "\u0627": "ا", "\uFE8D": "ا", "\uFE8E": "ا",
}
_ALEF_TO_LAM_ALEF_PF: dict[str, str] = {
    "آ": "\uFEF5",
    "أ": "\uFEF7",
    "إ": "\uFEF9",
    "ا": "\uFEFB",
}
_QT_PDF_LOCK = threading.Lock()


@dataclass(slots=True)
class DocBlock:
    kind: Literal["heading", "paragraph", "list_item", "code", "table", "divider", "image"]
    text: str = ""
    level: int = 1
    rows: list[list[str]] = field(default_factory=list)
    direction: Literal["rtl", "ltr"] = "ltr"
    md_text: str = ""
    list_marker: str = ""
    image_bytes: bytes | None = None
    image_mime: str = ""


_MONO_FONTS = frozenset({"consolas", "courier new", "courier", "dejavu sans mono", "lucida console", "fira code", "jetbrains mono"})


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


def _normalize_split_parens(text: str) -> str:
    """Collapse stray spaces inside parenthesized pure-digit groups (e.g. 'Lecture (1 1)' -> 'Lecture (11)')."""
    return _SPLIT_PAREN_DIGITS_RE.sub(lambda m: "(" + re.sub(r"\s+", "", m.group(1)) + ")", text)


def _format_superscript_token(raw: str) -> str:
    stripped = raw.strip()
    if stripped and all(ch in "0123456789+-" for ch in stripped):
        return stripped.translate(_SUPERSCRIPT_MAP)
    return f"^{stripped}"


def _is_arabic_span(text: str) -> bool:
    return any(
        0x0600 <= ord(c) <= 0x06FF or 0xFB50 <= ord(c) <= 0xFDFF or 0xFE70 <= ord(c) <= 0xFEFE
        for c in text
    )


def _reconstruct_arabic_span_from_rawdict(span: dict[str, Any]) -> str:
    """Reconstruct a rawdict span preserving Lam-Alef ligatures from shared/zero-width or visual-RTL glyph geometry."""
    chars = span.get("chars")
    if not chars:
        return str(span.get("text", ""))

    # Determine whether non-space characters advance right-to-left (logical RTL span in PDF)
    non_space = [c for c in chars if str(c.get("c", "")).strip()]
    is_rtl_span = (
        len(non_space) >= 2
        and float(non_space[0]["bbox"][0]) > float(non_space[-1]["bbox"][0]) + 0.5
    )

    out: list[str] = []
    i = 0
    n = len(chars)
    while i < n:
        c1 = chars[i]
        ch1 = str(c1.get("c", ""))
        if i + 1 < n:
            c2 = chars[i + 1]
            ch2 = str(c2.get("c", ""))
            c1_is_lam = ch1 in _ARABIC_LAM_CHARS
            c2_is_lam = ch2 in _ARABIC_LAM_CHARS
            c1_alef = _ARABIC_ALEF_BASE_MAP.get(ch1)
            c2_alef = _ARABIC_ALEF_BASE_MAP.get(ch2)

            if (c1_is_lam and c2_alef) or (c1_alef and c2_is_lam):
                b1 = c1.get("bbox", (0.0, 0.0, 0.0, 0.0))
                b2 = c2.get("bbox", (0.0, 0.0, 0.0, 0.0))
                x0_1, x1_1 = float(b1[0]), float(b1[2])
                x0_2, x1_2 = float(b2[0]), float(b2[2])
                w1 = x1_1 - x0_1
                w2 = x1_2 - x0_2
                same_glyph = (
                    w2 <= 0.15
                    or w1 <= 0.15
                    or (abs(x0_1 - x0_2) <= 0.5 and abs(x1_1 - x1_2) <= 0.5)
                )
                cx1 = (x0_1 + x1_1) / 2.0
                cx2 = (x0_2 + x1_2) / 2.0
                visual_la_in_rtl = is_rtl_span and bool(c1_alef) and c2_is_lam and (cx1 < cx2 - 0.5)
                if same_glyph or visual_la_in_rtl:
                    alef_base = c1_alef or c2_alef or "ا"
                    out.append(_ALEF_TO_LAM_ALEF_PF[alef_base])
                    i += 2
                    continue
        out.append(ch1)
        i += 1
    return "".join(out)


def _join_visual_spans(
    spans: list[tuple[float, float, float, str]] | list[tuple[float, float, float, float, int, str]]
) -> str:
    """Join horizontally sorted spans on one baseline with RTL ordering & superscript preservation."""
    if not spans:
        return ""

    # Normalize to 6-tuples: (x0, x1, size, baseline_y, flags, text)
    norm_spans: list[tuple[float, float, float, float | None, int, str]] = []
    for item in spans:
        if len(item) == 6:
            x0, x1, size, by, flags, txt = item  # type: ignore[misc]
            norm_spans.append((float(x0), float(x1), float(size), float(by), int(flags), str(txt)))
        else:
            x0, x1, size, txt = item  # type: ignore[misc]
            norm_spans.append((float(x0), float(x1), float(size), None, 0, str(txt)))

    # Detect logical-order RTL Arabic line with multiple spans placed right-to-left on the page
    raw_combined = " ".join(s[5] for s in norm_spans if s[5].strip())
    is_logical_rtl = (
        len(norm_spans) > 1
        and detect_direction(raw_combined) == "rtl"
        and not is_visually_reversed_arabic(raw_combined)
    )

    if is_logical_rtl:
        # Sort spans right-to-left by x1, keeping contiguous LTR-only sub-runs left-to-right
        rtl_sorted = sorted(norm_spans, key=lambda s: -s[1])
        ordered: list[tuple[float, float, float, float | None, int, str]] = []
        i = 0
        while i < len(rtl_sorted):
            if not _is_arabic_span(rtl_sorted[i][5]):
                j = i + 1
                while j < len(rtl_sorted) and not _is_arabic_span(rtl_sorted[j][5]):
                    j += 1
                ordered.extend(sorted(rtl_sorted[i:j], key=lambda s: s[0]))
                i = j
            else:
                ordered.append(rtl_sorted[i])
                i += 1
    else:
        ordered = sorted(norm_spans, key=lambda s: s[0])

    parts: list[str] = []
    prev_x0: float | None = None
    prev_x1: float | None = None
    prev_size: float = 10.0
    prev_by: float | None = None
    prev_text: str = ""

    for x0, x1, size, by, flags, raw_text in ordered:
        text = raw_text
        if not text:
            continue

        # Detect superscript span (PyMuPDF superscript flag OR upward baseline shift + smaller size)
        stripped_tok = text.strip()
        is_sup = False
        if (
            not is_logical_rtl
            and prev_x1 is not None
            and stripped_tok
            and _SUPERSCRIPT_CANDIDATE_RE.match(stripped_tok)
            and prev_text
            and (prev_text[-1].isdigit() or prev_text[-1] in ")]" or prev_text[-1].isalpha())
            and (x0 - prev_x1) <= max(4.0, 0.45 * prev_size)
        ):
            by_shifted = (
                by is not None
                and prev_by is not None
                and size <= prev_size * 0.82
                and by < (prev_by - prev_size * 0.16)
            )
            if (flags & 1) or by_shifted:
                is_sup = True

        if is_sup:
            sup_str = _format_superscript_token(stripped_tok)
            parts.append(sup_str)
            prev_x0 = x0
            prev_x1 = x1
            prev_text = sup_str
            # Keep prev_size and prev_by at the base token's metrics
            continue

        if prev_x1 is not None and prev_x0 is not None:
            gap = (prev_x0 - x1) if is_logical_rtl else (x0 - prev_x1)
            min_sz = max(4.0, min(prev_size, size))
            needs_space = (
                not prev_text[-1].isspace()
                and not text[0].isspace()
                and text[0] not in _ATTACH_LEFT_CHARS
                and prev_text[-1] not in _ATTACH_RIGHT_CHARS
                and gap > max(1.5, 0.22 * min_sz)
            )
            if needs_space:
                parts.append(" ")
        parts.append(text)
        prev_x0 = x0
        prev_x1 = x1
        prev_size = size
        prev_by = by
        prev_text = text

    joined = "".join(parts)
    joined = re.sub(r"[ \t]{2,}", " ", joined).strip()
    joined = re.sub(r"([(\[{«])\s+", r"\1", joined)
    joined = re.sub(r"\s+([)\]}»])", r"\1", joined)
    joined = _NUM_PUNCT_SPACE_RE.sub(r"\1\2", joined)
    joined = _normalize_split_parens(joined)
    return fix_pdf_arabic_text(joined)


def _extract_cell_text_clean(page: pymupdf.Page, cell_bbox: tuple[float, float, float, float] | None) -> str:
    """Reconstruct a PDF table cell cleanly from clipped spans grouped by visual baseline."""
    if cell_bbox is None:
        return ""
    import pymupdf

    cx0, cy0, cx1, cy1 = (float(v) for v in cell_bbox)
    if (cx1 - cx0) < 1.0 or (cy1 - cy0) < 1.0:
        return ""

    clip_rect = pymupdf.Rect(cx0, cy0, cx1, cy1)
    clip_plain = page.get_text("text", clip=clip_rect)
    use_raw = _is_arabic_span(clip_plain)
    cdict = page.get_text("rawdict" if use_raw else "dict", clip=clip_rect)
    raw_spans: list[tuple[float, float, float, float, int, str]] = []
    sizes: list[float] = []

    for b in cdict.get("blocks", []):
        if b.get("type") != 0:
            continue
        for line in b.get("lines", []):
            for span in line.get("spans", []):
                txt = _reconstruct_arabic_span_from_rawdict(span) if use_raw else span.get("text", "")
                if not txt or not txt.strip():
                    continue
                sx0, sy0, sx1, sy1 = (float(v) for v in span.get("bbox", (cx0, cy0, cx1, cy1)))
                origin = span.get("origin")
                baseline_y = float(origin[1]) if origin and len(origin) >= 2 else (sy0 + sy1) / 2.0
                sz = float(span.get("size", 10.0))
                fl = int(span.get("flags", 0))
                raw_spans.append((baseline_y, sx0, sx1, sz, fl, txt))
                sizes.append(sz)

    if not raw_spans:
        return ""

    med_size = statistics.median(sizes) if sizes else 10.0
    y_tol = max(3.5, 0.35 * med_size)

    raw_spans.sort(key=lambda s: (s[0], s[1]))
    line_groups: list[tuple[float, list[tuple[float, float, float, float, int, str]]]] = []
    for by, sx0, sx1, sz, fl, txt in raw_spans:
        if line_groups and abs(by - line_groups[-1][0]) <= y_tol:
            line_groups[-1][1].append((sx0, sx1, sz, by, fl, txt))
        else:
            line_groups.append((by, [(sx0, sx1, sz, by, fl, txt)]))

    lines_out: list[str] = []
    for _by, group in line_groups:
        reconstructed = _join_visual_spans(group)
        if reconstructed:
            lines_out.append(reconstructed)
    return "\n".join(lines_out)


def _extract_table_rows_clean(page: pymupdf.Page, tbl: Any) -> list[list[str]]:
    """Extract all cells of a PyMuPDF Table using clipped span reconstruction and prune empty columns."""
    rows: list[list[str]] = []
    tbl_rows = getattr(tbl, "rows", None)
    if tbl_rows:
        for row in tbl_rows:
            cells = getattr(row, "cells", None) or []
            rows.append([_extract_cell_text_clean(page, c) for c in cells])
    else:
        extracted = tbl.extract() or []
        rows = [[fix_pdf_arabic_text((c or "").strip()) for c in r] for r in extracted]

    # Normalize column count and strip phantom all-empty divider columns & all-empty rows
    rows = [r for r in rows if any(c.strip() for c in r)]
    if not rows:
        return []
    max_cols = max(len(r) for r in rows)
    padded = [r + [""] * (max_cols - len(r)) for r in rows]
    non_empty_cols = [j for j in range(max_cols) if any(r[j].strip() for r in padded)]
    if not non_empty_cols:
        return []
    return [[r[j] for j in non_empty_cols] for r in padded]


def _deduplicate_tables(
    candidates: list[tuple[tuple[float, float, float, float], list[list[str]]]]
) -> list[tuple[tuple[float, float, float, float], list[list[str]]]]:
    """Remove degenerate 1x1 wrapper boxes and overlapping/nested (>80%) duplicate tables."""
    # Filter out 1x1 single-cell boxes (slide title/quote frames belong to body extraction)
    valid = [
        (bbox, rows)
        for bbox, rows in candidates
        if len(rows) >= 2 or (len(rows) == 1 and len(rows[0]) >= 2)
    ]
    if len(valid) <= 1:
        return valid

    def _table_score(item: tuple[tuple[float, float, float, float], list[list[str]]]) -> tuple[int, int, float]:
        bbox, rows = item
        n_rows = len(rows)
        n_cols = len(rows[0]) if rows else 0
        is_grid = 1 if (n_rows >= 2 and n_cols >= 2) else 0
        non_empty = sum(1 for r in rows for c in r if c.strip())
        area = max(1e-6, (bbox[2] - bbox[0]) * (bbox[3] - bbox[1]))
        # Prefer multi-row x multi-col grids, more non-empty cells, and tighter inner bboxes
        return (is_grid, non_empty, -area)

    ranked = sorted(valid, key=_table_score, reverse=True)
    kept: list[tuple[tuple[float, float, float, float], list[list[str]]]] = []
    for bbox, rows in ranked:
        duplicate = any(
            _bbox_overlap_ratio(bbox, kb) > 0.80 or _bbox_overlap_ratio(kb, bbox) > 0.80
            for kb, _ in kept
        )
        if not duplicate:
            kept.append((bbox, rows))
    return kept


def _split_inline_bullets(block: DocBlock) -> list[DocBlock]:
    """Split inline slide bullets accidentally fused onto a heading or paragraph."""
    if block.kind not in ("heading", "paragraph") or not block.text:
        return [block]
    if not _INLINE_BULLET_SPLIT_RE.search(block.text):
        return [block]

    parts = [p.strip() for p in _INLINE_BULLET_SPLIT_RE.split(block.text) if p.strip()]
    if len(parts) <= 1:
        return [block]

    stripped_lead = block.text.lstrip()
    starts_with_bullet = bool(stripped_lead) and (
        stripped_lead[0] in _UNICODE_BULLET_CHARS
        or (stripped_lead[0] == "·" and len(stripped_lead) > 1 and (stripped_lead[1].isupper() or "\u0600" <= stripped_lead[1] <= "\u06FF"))
    )
    out: list[DocBlock] = []
    start_idx = 0
    if not starts_with_bullet:
        lead = parts[0]
        out.append(DocBlock(kind=block.kind, text=lead, level=block.level, direction=detect_direction(lead)))
        start_idx = 1
    for item_txt in parts[start_idx:]:
        out.append(DocBlock(kind="list_item", text=item_txt, direction=detect_direction(item_txt)))
    return out


def _join_heading_fragments(first: str, second: str) -> str:
    """Join consecutive same-level heading fragments cleanly (e.g. 'Lecture (' + '9' + ')' -> 'Lecture (9)')."""
    a = first.rstrip()
    b = second.lstrip()
    if not a:
        return _normalize_split_parens(b)
    if not b:
        return _normalize_split_parens(a)
    if a[-1] in _ATTACH_RIGHT_CHARS or b[0] in _ATTACH_LEFT_CHARS:
        return _normalize_split_parens(f"{a}{b}")
    return _normalize_split_parens(f"{a} {b}")


def _is_valid_heading_candidate(lines_text: list[str], full_text: str) -> bool:
    """Guard against promoting bullet items, equations, or predominantly numeric lines to headings."""
    if not lines_text or not full_text.strip():
        return False
    first_ln = lines_text[0].lstrip()
    if _LIST_ITEM_RE.match(first_ln):
        return False
    if first_ln and first_ln[0] in _UNICODE_BULLET_CHARS:
        return False
    if any(ch in _EQUATION_OP_CHARS for ch in full_text):
        return False
    non_space = [ch for ch in full_text if not ch.isspace()]
    if not non_space:
        return False
    num_math = sum(1 for ch in non_space if ch.isdigit() or ch in "%+-−*/^.,()[]")
    alpha_words = re.findall(r"[A-Za-z\u0600-\u06FF]{3,}", full_text)
    if (num_math / len(non_space)) >= 0.45 and len(alpha_words) < 2:
        return False
    return True


def _is_short_axis_fragment(blk: DocBlock, fsize: float = 10.0, body_size: float = 11.0) -> bool:
    """Return True if a standalone non-heading, body-sized block looks like a 1–2 char chart axis label."""
    if blk.kind != "paragraph":
        return False
    if fsize >= body_size * 1.15:
        return False
    txt = blk.text.strip()
    if not txt or "\n" in txt:
        return False
    if _HEADING_KEYWORD_PROTECT_RE.search(txt):
        return False
    if any(0x0600 <= ord(c) <= 0x06FF for c in txt):
        return False
    if len(txt) <= 2:
        return True
    # Also allow 3-char axis/formula tick fragments without real 3-letter words (e.g. 'E(r', '0.5', '10%')
    if len(txt) <= 3 and not re.search(r"[A-Za-z]{3}", txt):
        return True
    return False


def _filter_vector_axis_noise(
    items: list[tuple[float, float, float, float, float, DocBlock]],
    body_size: float = 11.0,
) -> list[tuple[float, float, float, float, float, DocBlock]]:
    """Drop vertically distributed runs (>=4) of 1–2 char vector chart axis labels outside headings/tables."""
    if len(items) < 4:
        return items
    out: list[tuple[float, float, float, float, float, DocBlock]] = []
    i = 0
    n = len(items)
    while i < n:
        if _is_short_axis_fragment(items[i][5], items[i][4], body_size):
            j = i + 1
            while j < n and _is_short_axis_fragment(items[j][5], items[j][4], body_size):
                j += 1
            run = items[i:j]
            y_span = max(r[0] for r in run) - min(r[0] for r in run)
            prev_is_same_row_heading = (
                bool(out)
                and out[-1][5].kind == "heading"
                and abs(run[0][0] - out[-1][0]) <= max(8.0, out[-1][4] * 0.9)
            )
            next_is_same_row_heading = (
                j < n
                and items[j][5].kind == "heading"
                and abs(items[j][0] - run[-1][0]) <= max(8.0, items[j][4] * 0.9)
            )
            # Drop only vertically scattered chart axis runs (>=4 items spanning >20pt vertically, never title rows)
            if len(run) >= 4 and y_span > 20.0 and not (prev_is_same_row_heading or next_is_same_row_heading):
                i = j
                continue
            out.extend(run)
            i = j
        else:
            out.append(items[i])
            i += 1
    return out


def _extract_horizontal_rules(
    page: pymupdf.Page,
    table_bboxes: list[tuple[float, float, float, float]],
) -> list[tuple[float, float, float, float]]:
    """Extract thin horizontal vector fraction rules outside tables from page drawings."""
    rules: list[tuple[float, float, float, float]] = []
    try:
        drawings = page.get_drawings()
    except Exception:
        return rules
    for d in drawings:
        rect = d.get("rect")
        if rect is None:
            continue
        x0, y0, x1, y1 = float(rect.x0), float(rect.y0), float(rect.x1), float(rect.y1)
        w = x1 - x0
        h = y1 - y0
        if 8.0 <= w <= 260.0 and h <= 2.5:
            rb = (x0, y0, x1, y1)
            if not any(_bbox_overlap_ratio(rb, tb) > 0.5 for tb in table_bboxes):
                rules.append(rb)
    return rules


def _is_math_fraction_term(txt: str) -> bool:
    s = txt.strip()
    if not s or len(s) > 45 or "\n" in s:
        return False
    # Must contain at least one digit or math variable/operator, and not look like a full prose sentence
    words = re.findall(r"[A-Za-z]{4,}", s)
    if len(words) >= 3:
        return False
    return bool(re.search(r"[0-9+\-−×÷()^²³]", s))


def _wrap_fraction_term(s: str) -> str:
    s = s.strip()
    if any(op in s for op in ("+", "-", "−")) and not (s.startswith("(") and s.endswith(")")):
        return f"({s})"
    return s


def _merge_stacked_fractions(
    items: list[tuple[float, float, float, float, float, DocBlock]],
    horiz_rules: list[tuple[float, float, float, float]],
) -> list[tuple[float, float, float, float, float, DocBlock]]:
    """Format tight stacked numeric/formula fractions separated by a vector rule inline with '/'."""
    if not horiz_rules or len(items) < 2:
        return items

    consumed: set[int] = set()
    replacements: dict[int, tuple[float, float, float, float, float, DocBlock]] = {}

    for rx0, ry0, rx1, ry1 in horiz_rules:
        rw = max(1.0, rx1 - rx0)
        best_num: int | None = None
        best_den: int | None = None
        best_num_dist = 16.0
        best_den_dist = 16.0

        for idx, (y0, x0, y1, x1, _fs, blk) in enumerate(items):
            if idx in consumed or blk.kind not in ("paragraph", "heading"):
                continue
            if not _is_math_fraction_term(blk.text):
                continue
            overlap = max(0.0, min(x1, rx1) - max(x0, rx0))
            min_w = max(1.0, min(x1 - x0, rw))
            if (overlap / min_w) < 0.40:
                continue
            if y1 <= ry1 + 2.0 and (ry0 - y1) >= -4.0 and (ry0 - y1) < best_num_dist:
                best_num_dist = ry0 - y1
                best_num = idx
            elif y0 >= ry0 - 2.0 and (y0 - ry1) >= -4.0 and (y0 - ry1) < best_den_dist:
                best_den_dist = y0 - ry1
                best_den = idx

        if best_num is not None and best_den is not None and best_num != best_den:
            ny0, nx0, ny1, nx1, nfs, nblk = items[best_num]
            dy0, dx0, dy1, dx1, dfs, dblk = items[best_den]
            frac_txt = f"{_wrap_fraction_term(nblk.text)} / {_wrap_fraction_term(dblk.text)}"
            new_blk = DocBlock(kind="paragraph", text=frac_txt, direction=detect_direction(frac_txt))
            replacements[best_num] = (min(ny0, dy0), min(nx0, dx0), max(ny1, dy1), max(nx1, dx1), max(nfs, dfs), new_blk)
            consumed.add(best_num)
            consumed.add(best_den)

    if not replacements:
        return items
    result: list[tuple[float, float, float, float, float, DocBlock]] = []
    for idx, rec in enumerate(items):
        if idx in replacements:
            result.append(replacements[idx])
        elif idx not in consumed:
            result.append(rec)
    return result


def _merge_soft_wrapped_bullets(
    items: list[tuple[float, float, float, float, float, DocBlock]]
) -> list[tuple[float, float, float, float, float, DocBlock]]:
    """Join a plain paragraph continuation block onto an immediately preceding unfinished bullet item."""
    merged: list[tuple[float, float, float, float, float, DocBlock]] = []
    for y0, x0, y1, x1, fsize, blk in items:
        if (
            merged
            and blk.kind == "paragraph"
            and merged[-1][5].kind == "list_item"
            and not _LIST_ITEM_RE.match(blk.text.lstrip())
            and not merged[-1][5].text.rstrip().endswith((".", "!", "?", ":", ";", "؟"))
        ):
            py0, px0, py1, px1, psz, pblk = merged[-1]
            v_gap = y0 - py1
            if -2.0 <= v_gap <= max(18.0, psz * 1.6) and abs(fsize - psz) <= 1.5:
                cont = " ".join(ln.strip() for ln in blk.text.splitlines() if ln.strip())
                joined = f"{pblk.text.rstrip()} {cont}".strip()
                new_blk = DocBlock(
                    kind="list_item",
                    text=joined,
                    direction=detect_direction(joined),
                    list_marker=pblk.list_marker,
                )
                merged[-1] = (py0, min(px0, x0), max(py1, y1), max(px1, x1), psz, new_blk)
                continue
        merged.append((y0, x0, y1, x1, fsize, blk))
    return merged


def _merge_split_headings(
    page_items: list[tuple[float, float, float, float, float, DocBlock]]
) -> list[DocBlock]:
    """Merge column-aligned split headings & short numeric/paren continuations without crossing slide columns."""
    merged_records: list[tuple[float, float, float, float, float, DocBlock]] = []
    for y0, x0, y1, x1, fsize, blk in page_items:
        stripped_txt = blk.text.strip()
        is_short_num_cont = (
            blk.kind == "paragraph"
            and bool(stripped_txt)
            and len(stripped_txt) <= 10
            and bool(_HEADING_NUM_CONT_RE.match(stripped_txt))
        )

        if merged_records and (blk.kind == "heading" or is_short_num_cont):
            matched_idx: int | None = None
            # Check up to 3 most recent records backwards so 2-column side-by-side slide headings merge per column
            search_start = max(0, len(merged_records) - 3)
            for idx in range(len(merged_records) - 1, search_start - 1, -1):
                prev_y0, prev_x0, prev_y1, prev_x1, prev_sz, prev_blk = merged_records[idx]
                if prev_blk.kind != "heading":
                    # Don't skip over non-heading body blocks when looking for a vertical heading match
                    if idx == len(merged_records) - 1:
                        break
                    continue
                if prev_blk.text.rstrip().endswith((".", "!", "?")):
                    continue

                if blk.kind == "heading":
                    if prev_blk.level != blk.level:
                        continue
                else:
                    # Short numeric/paren/dash continuation fragment (e.g. '9', '12', ')', '–')
                    if fsize < prev_sz * 0.85:
                        continue

                same_row = abs(y0 - prev_y0) <= max(6.0, prev_sz * 0.8)
                h_gap = x0 - prev_x1
                horiz_adjacent = same_row and (-6.0 <= h_gap <= max(40.0, prev_sz * 2.5))

                v_gap = y0 - prev_y1
                vert_close = (not same_row) and (-prev_sz <= v_gap <= max(28.0, prev_sz * 1.8))
                h_overlap = min(x1, prev_x1) - max(x0, prev_x0)
                col_aligned = (
                    h_overlap > 0.0
                    or abs(x0 - prev_x0) <= max(50.0, prev_sz * 3.0)
                    or abs(((x0 + x1) / 2.0) - ((prev_x0 + prev_x1) / 2.0)) <= max(60.0, prev_sz * 3.5)
                )
                vert_adjacent = vert_close and col_aligned

                if horiz_adjacent or vert_adjacent:
                    combined = _join_heading_fragments(prev_blk.text, blk.text)
                    if len(combined) <= 220:
                        matched_idx = idx
                        new_blk = DocBlock(
                            kind="heading",
                            text=combined,
                            level=prev_blk.level,
                            direction=detect_direction(combined),
                        )
                        merged_records[idx] = (
                            min(prev_y0, y0),
                            min(prev_x0, x0),
                            max(prev_y1, y1),
                            max(prev_x1, x1),
                            max(prev_sz, fsize),
                            new_blk,
                        )
                        break
            if matched_idx is not None:
                continue

        merged_records.append((y0, x0, y1, x1, fsize, blk))

    return [rec[5] for rec in merged_records]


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
        selected_indices = parse_page_range(opts.page_range_for(src), total_pages)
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
                            stripped_span = span.get("text", "").strip()
                            if stripped_span:
                                # Weight by character count so split headings don't outweigh body text
                                sz = round(float(span.get("size", 11.0)), 1)
                                font_sizes.extend([sz] * min(len(stripped_span), 40))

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
                    filter_garbage=True,
                )
                if ocr_text.strip():
                    blocks.extend(_extract_txt_blocks(ocr_text))
                continue

            page_items: list[tuple[float, float, float, float, float, DocBlock]] = []
            table_bboxes: list[tuple[float, float, float, float]] = []

            try:
                found_tables = page.find_tables()
                raw_candidates: list[tuple[tuple[float, float, float, float], list[list[str]]]] = []
                for tbl in found_tables.tables:
                    cleaned_rows = _extract_table_rows_clean(page, tbl)
                    if cleaned_rows:
                        bbox = tuple(float(v) for v in tbl.bbox)
                        raw_candidates.append((bbox, cleaned_rows))

                for bbox, cleaned_rows in _deduplicate_tables(raw_candidates):
                    table_bboxes.append(bbox)
                    joined = " ".join(c for r in cleaned_rows for c in r)
                    page_items.append(
                        (
                            bbox[1],
                            bbox[0],
                            bbox[3],
                            bbox[2],
                            body_size,
                            DocBlock(kind="table", rows=cleaned_rows, direction=detect_direction(joined)),
                        )
                    )
            except Exception:
                pass

            page_has_arabic = _is_arabic_span(page.get_text("text"))
            pdict = page.get_text("rawdict" if page_has_arabic else "dict")
            for b in pdict.get("blocks", []):
                if b.get("type") != 0:
                    continue
                bbox = tuple(float(v) for v in b["bbox"])
                if any(_bbox_overlap_ratio(bbox, tb) > 0.5 for tb in table_bboxes):
                    continue

                lines_text: list[str] = []
                span_sizes: list[float] = []
                for line in b.get("lines", []):
                    lbbox = tuple(float(v) for v in line.get("bbox", bbox))
                    if any(_bbox_overlap_ratio(lbbox, tb) > 0.5 for tb in table_bboxes):
                        continue
                    line_spans = []
                    for s in line.get("spans", []):
                        stxt = _reconstruct_arabic_span_from_rawdict(s) if page_has_arabic else s.get("text", "")
                        if not stxt:
                            continue
                        sb = s["bbox"]
                        orig = s.get("origin")
                        sby = float(orig[1]) if orig and len(orig) >= 2 else (float(sb[1]) + float(sb[3])) / 2.0
                        line_spans.append(
                            (
                                float(sb[0]),
                                float(sb[2]),
                                float(s.get("size", body_size)),
                                sby,
                                int(s.get("flags", 0)),
                                stxt,
                            )
                        )
                    line_str = _join_visual_spans(line_spans).strip()
                    if line_str:
                        lines_text.append(line_str)
                    for s in line.get("spans", []):
                        stxt_check = _reconstruct_arabic_span_from_rawdict(s) if page_has_arabic else s.get("text", "")
                        if stxt_check.strip():
                            span_sizes.append(float(s.get("size", body_size)))

                if not lines_text:
                    continue

                max_sz = max(span_sizes) if span_sizes else body_size
                full_text = "\n".join(lines_text)
                direction = detect_direction(full_text)

                if (
                    len(lines_text) <= 5
                    and len(full_text) <= 180
                    and max_sz >= body_size * 1.18
                    and _is_valid_heading_candidate(lines_text, full_text)
                ):
                    if max_sz >= body_size * 1.55:
                        lvl = 1
                    elif max_sz >= body_size * 1.30:
                        lvl = 2
                    else:
                        lvl = 3
                    joined_heading = lines_text[0]
                    for frag in lines_text[1:]:
                        joined_heading = _join_heading_fragments(joined_heading, frag)
                    raw_heading = DocBlock(kind="heading", text=joined_heading, level=lvl, direction=direction)
                    for sub_idx, sub_blk in enumerate(_split_inline_bullets(raw_heading)):
                        page_items.append((bbox[1] + sub_idx * 0.01, bbox[0], bbox[3], bbox[2], max_sz, sub_blk))
                else:
                    if _LIST_ITEM_RE.match(lines_text[0]):
                        # Group each bullet/numbered line with soft-wrapped continuation lines, preserving numbered markers
                        grouped_items: list[tuple[str, str]] = []
                        for ln in lines_text:
                            m = _LIST_ITEM_RE.match(ln)
                            if m:
                                marker = (m.group(1) or "").strip()
                                grouped_items.append((marker, m.group(2).strip()))
                            elif grouped_items:
                                prev_marker, prev_txt = grouped_items[-1]
                                grouped_items[-1] = (prev_marker, f"{prev_txt} {ln.strip()}".strip())
                            else:
                                grouped_items.append(("", ln.strip()))
                        for l_idx, (marker, item_text) in enumerate(grouped_items):
                            if item_text:
                                page_items.append(
                                    (
                                        bbox[1] + l_idx * 0.01,
                                        bbox[0],
                                        bbox[3],
                                        bbox[2],
                                        max_sz,
                                        DocBlock(
                                            kind="list_item",
                                            text=item_text,
                                            direction=detect_direction(item_text),
                                            list_marker=marker,
                                        ),
                                    )
                                )
                    else:
                        raw_para = DocBlock(kind="paragraph", text=full_text, direction=direction)
                        for sub_idx, sub_blk in enumerate(_split_inline_bullets(raw_para)):
                            page_items.append((bbox[1] + sub_idx * 0.01, bbox[0], bbox[3], bbox[2], max_sz, sub_blk))

            page_items.sort(key=lambda item: (item[0], item[1]))
            page_items = _filter_vector_axis_noise(page_items, body_size=body_size)
            horiz_rules = _extract_horizontal_rules(page, table_bboxes)
            page_items = _merge_stacked_fractions(page_items, horiz_rules)
            page_items = _merge_soft_wrapped_bullets(page_items)
            blocks.extend(_merge_split_headings(page_items))

    if total_pages > 10 or src.stat().st_size > 5 * 1024 * 1024:
        gc.collect()

    if not blocks:
        raise ConversionError(
            f"'{src.name}' contains no extractable text (it may be a scanned image-only PDF)."
        )
    return blocks


def _format_docx_paragraph_md(paragraph: Any) -> str:
    """Format DOCX paragraph runs into Markdown preserving bold/italic/monospace inline styling."""
    parts: list[str] = []
    has_style = False
    for run in paragraph.runs:
        rtxt = run.text
        if not rtxt:
            continue
        stripped = rtxt.strip()
        if not stripped:
            parts.append(rtxt)
            continue
        lead = rtxt[: len(rtxt) - len(rtxt.lstrip())]
        trail = rtxt[len(rtxt.rstrip()) :]
        font_name = ((run.font.name if run.font else "") or "").strip().lower()
        if font_name in _MONO_FONTS:
            has_style = True
            parts.append(f"{lead}`{stripped}`{trail}")
        elif run.bold is True and run.italic is True:
            has_style = True
            parts.append(f"{lead}***{stripped}***{trail}")
        elif run.bold is True:
            has_style = True
            parts.append(f"{lead}**{stripped}**{trail}")
        elif run.italic is True:
            has_style = True
            parts.append(f"{lead}*{stripped}*{trail}")
        else:
            parts.append(rtxt)
    if not has_style:
        return ""
    return "".join(parts).strip()


def _extract_docx_inline_images(paragraph: Any, document: Any) -> list[DocBlock]:
    """Extract inline DrawingML images (a:blip r:embed) from a DOCX paragraph."""
    from docx.oxml.ns import qn

    imgs: list[DocBlock] = []
    blips = paragraph._p.findall(".//" + qn("a:blip"))
    for blip in blips:
        rid = blip.get(qn("r:embed"))
        if not rid:
            continue
        part = document.part.related_parts.get(rid)
        if part is None:
            continue
        blob = getattr(part, "blob", None)
        ctype = getattr(part, "content_type", "image/png") or "image/png"
        if blob and ctype.startswith("image/"):
            imgs.append(DocBlock(kind="image", image_bytes=bytes(blob), image_mime=ctype))
    return imgs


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
            inline_imgs = _extract_docx_inline_images(element, document)
            text = element.text.strip()
            if text:
                style_name = (element.style.name or "") if element.style else ""
                direction = detect_direction(text)
                if style_name.startswith("Heading"):
                    parts = style_name.split()
                    lvl = int(parts[-1]) if parts[-1].isdigit() else 1
                    blocks.append(DocBlock(kind="heading", text=text, level=max(1, min(6, lvl)), direction=direction))
                elif "List" in style_name:
                    blocks.append(
                        DocBlock(
                            kind="list_item",
                            text=text,
                            md_text=_format_docx_paragraph_md(element),
                            direction=direction,
                        )
                    )
                else:
                    blocks.append(
                        DocBlock(
                            kind="paragraph",
                            text=text,
                            md_text=_format_docx_paragraph_md(element),
                            direction=direction,
                        )
                    )
            blocks.extend(inline_imgs)
        elif isinstance(element, Table):
            rows: list[list[str]] = []
            for row in element.rows:
                # FIX-02: Deduplicate horizontally/vertically merged cells by underlying _tc XML element
                seen_tcs: set[int] = set()
                row_vals: list[str] = []
                for cell in row.cells:
                    tc_id = id(cell._tc)
                    if tc_id in seen_tcs:
                        continue
                    seen_tcs.add(tc_id)
                    row_vals.append(cell.text.strip())
                if row_vals:
                    rows.append(row_vals)
            if rows:
                joined = " ".join(c for r in rows for c in r)
                blocks.append(DocBlock(kind="table", rows=rows, direction=detect_direction(joined)))

    return blocks


def _extract_epub_blocks(src: Path, cancel_event: threading.Event | None = None) -> list[DocBlock]:
    """Extract ordered DocBlocks from an EPUB archive via stdlib zipfile + OPF spine (FEAT-10)."""
    from lxml import etree

    validate_readable_file(src)
    blocks: list[DocBlock] = []
    try:
        zf = zipfile.ZipFile(src, "r")
    except (zipfile.BadZipFile, OSError) as exc:
        raise ConversionError(f"'{src.name}' is corrupted or not a valid EPUB archive.") from exc

    with zf:
        names = set(zf.namelist())
        opf_path = ""
        if "META-INF/container.xml" in names:
            try:
                container_root = etree.fromstring(zf.read("META-INF/container.xml"))
                rf = container_root.xpath(".//*[local-name()='rootfile']/@full-path")
                if rf:
                    opf_path = str(rf[0])
            except Exception:
                opf_path = ""

        spine_files: list[str] = []
        if opf_path and opf_path in names:
            opf_dir = posixpath.dirname(opf_path)
            try:
                opf_root = etree.fromstring(zf.read(opf_path))
                manifest: dict[str, str] = {}
                for item in opf_root.xpath(".//*[local-name()='manifest']/*[local-name()='item']"):
                    item_id = item.get("id")
                    href = item.get("href")
                    if item_id and href:
                        manifest[item_id] = posixpath.normpath(posixpath.join(opf_dir, href)) if opf_dir else href
                for ref in opf_root.xpath(".//*[local-name()='spine']/*[local-name()='itemref']"):
                    idref = ref.get("idref")
                    if idref and idref in manifest and manifest[idref] in names:
                        spine_files.append(manifest[idref])
            except Exception:
                spine_files = []

        if not spine_files:
            spine_files = sorted(
                n for n in names if n.lower().endswith((".xhtml", ".html", ".htm")) and not n.startswith("META-INF/")
            )

        for member in spine_files:
            check_cancelled(cancel_event)
            try:
                raw_html = zf.read(member).decode("utf-8", errors="replace")
            except KeyError:
                continue
            chapter_blocks = _extract_html_blocks(raw_html)
            blocks.extend(chapter_blocks)

    if not blocks:
        raise ConversionError(f"'{src.name}' contains no readable chapters.")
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
            marker = (lm.group(1) or "").strip()
            item_text = lm.group(2).strip()
            blocks.append(
                DocBlock(kind="list_item", text=item_text, direction=detect_direction(item_text), list_marker=marker)
            )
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
                for li_idx, li in enumerate(child.find_all("li", recursive=False), start=1):
                    text = li.get_text(" ", strip=True)
                    if text:
                        blocks.append(
                            DocBlock(
                                kind="list_item",
                                text=text,
                                direction=detect_direction(text),
                                list_marker=f"{li_idx}." if name == "ol" else "",
                            )
                        )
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
    if src_fmt == FileFormat.EPUB:
        return _extract_epub_blocks(src, cancel_event=cancel_event)
    if src_fmt in RASTER_IMAGE_FORMATS or src_fmt in (FileFormat.HEIC, FileFormat.AVIF):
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
        elif b.kind == "image":
            # Inline images are embedded in HTML/PDF; skip raw binary in Markdown
            pass
        elif b.kind == "list_item":
            prefix = f"{b.list_marker} " if b.list_marker else "- "
            list_lines = [f"{prefix}{b.md_text or b.text}"]
            while i + 1 < n and blocks[i + 1].kind == "list_item":
                i += 1
                nxt_b = blocks[i]
                nxt_prefix = f"{nxt_b.list_marker} " if nxt_b.list_marker else "- "
                list_lines.append(f"{nxt_prefix}{nxt_b.md_text or nxt_b.text}")
            parts.append("\n".join(list_lines))
        else:
            parts.append(b.md_text or b.text)
        i += 1
    return "\n\n".join(parts) + ("\n" if parts else "")


def blocks_to_text(blocks: list[DocBlock]) -> str:
    parts: list[str] = []
    for b in blocks:
        if b.kind == "image":
            continue
        if b.kind == "divider":
            parts.append(f"=== {b.text} ===")
        elif b.kind == "table":
            parts.append("\n".join("\t".join(row) for row in b.rows))
        elif b.kind == "list_item":
            prefix = f"{b.list_marker} " if b.list_marker else "- "
            parts.append(f"{prefix}{b.text}")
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
        if b.kind == "image" and b.image_bytes:
            b64 = base64.b64encode(b.image_bytes).decode("ascii")
            mime = b.image_mime or "image/png"
            body_parts.append(f'<p><img src="data:{mime};base64,{b64}" style="max-width: 100%; height: auto;"/></p>')
        elif b.kind == "divider":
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
            is_ordered = bool(b.list_marker)
            tag = "ol" if is_ordered else "ul"
            li_style = ' style="font-family: Tahoma, Arial, sans-serif;"' if b.direction == "rtl" else ""
            li_items = [f'<li dir="{b.direction}"{li_style}>{html_lib.escape(b.text)}</li>']
            while i + 1 < n and blocks[i + 1].kind == "list_item" and bool(blocks[i + 1].list_marker) == is_ordered:
                i += 1
                nxt_style = ' style="font-family: Tahoma, Arial, sans-serif;"' if blocks[i].direction == "rtl" else ""
                li_items.append(f'<li dir="{blocks[i].direction}"{nxt_style}>{html_lib.escape(blocks[i].text)}</li>')
            body_parts.append(f"<{tag}>" + "".join(li_items) + f"</{tag}>")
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
        "    table { border-collapse: collapse; width: 100%; margin: 10px 0; table-layout: fixed; word-wrap: break-word; }\n"
        "    th, td { border: 1px solid #8A8F99; padding: 6px 8px; text-align: start; }\n"
        "    table[dir=\"rtl\"] th, table[dir=\"rtl\"] td { text-align: right; }\n"
        "    th { background: #ECEEF2; font-weight: bold; }\n"
        "    hr { border: none; border-top: 1px solid #DCDEE5; margin: 16px 0; }\n"
        "  </style>\n"
        "</head>\n"
        "<body>\n"
        + "\n".join(body_parts)
        + "\n</body>\n</html>\n"
    )


def _render_html_to_pdf_impl(html_content: str, dst_path: Path) -> None:
    """Core Qt6 DirectWrite/HarfBuzz HTML->PDF render implementation."""
    from PySide6.QtCore import QMarginsF, QRectF, QSizeF
    from PySide6.QtGui import QPageLayout, QPageSize, QPainter, QPdfWriter, QTextDocument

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


def render_html_to_pdf(html_content: str, dst_path: Path) -> None:
    """Thread-safe Qt6 HTML->PDF renderer marshaled to the Qt GUI thread when an event loop is running (FIX-03)."""
    from PySide6.QtCore import QMetaObject, QObject, Qt, QThread, Slot
    from PySide6.QtGui import QGuiApplication

    with _QT_PDF_LOCK:
        app = QGuiApplication.instance()
        if (
            app is not None
            and QThread.currentThread() != app.thread()
            and app.thread().loopLevel() > 0
        ):
            error_holder: list[BaseException] = []

            class _PdfRenderProxy(QObject):
                @Slot()
                def run_render(self) -> None:
                    try:
                        _render_html_to_pdf_impl(html_content, dst_path)
                    except BaseException as exc:
                        error_holder.append(exc)

            proxy = _PdfRenderProxy()
            proxy.moveToThread(app.thread())
            QMetaObject.invokeMethod(proxy, "run_render", Qt.ConnectionType.BlockingQueuedConnection)
            proxy.deleteLater()
            if error_holder:
                raise error_holder[0]
            return

        _render_html_to_pdf_impl(html_content, dst_path)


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


_XML_ILLEGAL_CTRL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]")


def _xml_safe(text: str) -> str:
    """Strip XML 1.0 illegal C0 control characters (e.g. PDF ToUnicode CMap artifacts) before DOCX/XML write."""
    return _XML_ILLEGAL_CTRL_RE.sub("", text) if text else ""


def blocks_to_docx(blocks: list[DocBlock], dst_path: Path) -> None:
    import docx

    document = docx.Document()
    for b in blocks:
        if b.kind == "image":
            continue
        if b.kind == "divider":
            safe_txt = _xml_safe(b.text)
            p = document.add_heading(safe_txt, level=2)
            if detect_direction(safe_txt) == "rtl":
                _apply_docx_rtl(p)
        elif b.kind == "heading":
            safe_txt = _xml_safe(b.text)
            p = document.add_heading(safe_txt, level=max(1, min(6, b.level)))
            if b.direction == "rtl":
                _apply_docx_rtl(p)
        elif b.kind == "list_item":
            safe_txt = _xml_safe(b.text)
            p = document.add_paragraph(safe_txt, style="List Number" if b.list_marker else "List Bullet")
            if b.direction == "rtl":
                _apply_docx_rtl(p)
        elif b.kind == "code":
            p = document.add_paragraph()
            run = p.add_run(_xml_safe(b.text))
            run.font.name = "Consolas"
        elif b.kind == "table" and b.rows:
            col_count = max(len(r) for r in b.rows)
            tbl = document.add_table(rows=len(b.rows), cols=col_count)
            tbl.style = "Table Grid"
            for r_idx, row in enumerate(b.rows):
                for c_idx in range(col_count):
                    val = _xml_safe(row[c_idx] if c_idx < len(row) else "")
                    cell = tbl.cell(r_idx, c_idx)
                    cell.text = val
                    if cell.paragraphs and detect_direction(val) == "rtl":
                        _apply_docx_rtl(cell.paragraphs[0])
        else:
            p = document.add_paragraph(_xml_safe(b.text))
            if b.direction == "rtl":
                _apply_docx_rtl(p)

    document.save(str(dst_path))


def blocks_to_rtf(blocks: list[DocBlock]) -> str:
    """Serialize DocBlocks into valid UTF-8/RTL RTF with heading sizes and native RTF tables (FIX-07)."""
    header = (
        r"{\rtf1\ansi\ansicpg1252\uc1\deff0"
        r"{\fonttbl{\f0\fnil\fcharset0 Segoe UI;}{\f1\fnil\fcharset178 Tahoma;}}"
        "\n"
    )
    body_lines: list[str] = []
    heading_sizes = {1: 32, 2: 28, 3: 24, 4: 22, 5: 22, 6: 22}

    for b in blocks:
        if b.kind == "image":
            continue
        if b.kind == "divider":
            d = detect_direction(b.text)
            par_dir = r"\rtlpar\qr\f1" if d == "rtl" else r"\ltrpar\ql\f0"
            body_lines.append(f"\\pard{par_dir}\\b\\fs28 {encode_rtf_text(f'=== {b.text} ===')}\\b0\\par")
        elif b.kind == "heading":
            fs = heading_sizes.get(max(1, min(6, b.level)), 24)
            par_dir = r"\rtlpar\qr\f1" if b.direction == "rtl" else r"\ltrpar\ql\f0"
            body_lines.append(f"\\pard{par_dir}\\b\\fs{fs} {encode_rtf_text(b.text)}\\b0\\par")
        elif b.kind == "table" and b.rows:
            col_count = max(len(r) for r in b.rows)
            col_width = max(1440, int(9360 / max(1, col_count)))
            for r_idx, row in enumerate(b.rows):
                row_def = r"\trowd\trgaph108"
                for c_idx in range(col_count):
                    row_def += f"\\cellx{(c_idx + 1) * col_width}"
                cell_parts: list[str] = []
                for c_idx in range(col_count):
                    val = row[c_idx] if c_idx < len(row) else ""
                    d = detect_direction(val)
                    par_dir = r"\rtlpar\qr\f1" if d == "rtl" else r"\ltrpar\ql\f0"
                    bold_on = r"\b " if r_idx == 0 else ""
                    bold_off = r"\b0" if r_idx == 0 else ""
                    cell_parts.append(f"\\pard\\intbl{par_dir}\\fs20 {bold_on}{encode_rtf_text(val)}{bold_off}\\cell")
                body_lines.append(row_def + " " + " ".join(cell_parts) + r" \row")
        elif b.kind == "list_item":
            par_dir = r"\rtlpar\qr\f1" if b.direction == "rtl" else r"\ltrpar\ql\f0"
            body_lines.append(f"\\pard{par_dir}\\fs22 {encode_rtf_text(f'- {b.text}')}\\par")
        else:
            par_dir = r"\rtlpar\qr\f1" if b.direction == "rtl" else r"\ltrpar\ql\f0"
            body_lines.append(f"\\pard{par_dir}\\fs22 {encode_rtf_text(b.text)}\\par")

    return header + "\n".join(body_lines) + "\n}"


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
            md_body = html_to_markdown(str(soup), heading_style="ATX").strip()
            if not md_body:
                raise ConversionError(f"'{src.name}' contains no readable text content to convert.")
            md_text = md_body + "\n"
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
            for el in soup.find_all(["p", "h1", "h2", "h3", "h4", "h5", "h6", "li", "td", "th", "table"]):
                if detect_direction(el.get_text()) == "rtl":
                    el["dir"] = "rtl"
                    if el.name != "table":
                        el["style"] = "font-family: Tahoma, Arial, sans-serif;"
            full_html = (
                "<!DOCTYPE html>\n<html><head><meta charset=\"utf-8\"/>"
                "<style>"
                "body { font-family: 'Segoe UI', Tahoma, Arial, sans-serif; font-size: 11pt; line-height: 1.55; color: #111318; margin: 24px; }"
                "h1,h2,h3,h4,h5,h6 { font-family: 'Segoe UI', Tahoma, Arial, sans-serif; color: #111318; }"
                "pre, code { font-family: Consolas, monospace; background: #F5F6F8; }"
                "pre { padding: 10px; border: 1px solid #DCDEE5; white-space: pre-wrap; }"
                "table { border-collapse: collapse; width: 100%; margin: 10px 0; table-layout: fixed; word-wrap: break-word; }"
                "th, td { border: 1px solid #8A8F99; padding: 6px 8px; text-align: start; }"
                "table[dir=\"rtl\"] th, table[dir=\"rtl\"] td { text-align: right; }"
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
        per_page_rotations = options.page_rotations_for(src)
        global_rot = int(options.pdf_rotate_degrees or 0) % 360

        with open_pdf_checked(src, password=password) as src_doc:
            selected = parse_page_range(options.page_range_for(src), len(src_doc))
            out_doc = pymupdf.open()
            try:
                for idx, p_idx in enumerate(selected):
                    check_cancelled(cancel_event)
                    src_page = src_doc[p_idx]

                    # FEAT-04: Searchable PDF OCR layer for scanned pages
                    if options.pdf_searchable_ocr and page_needs_ocr(
                        src_page, auto_ocr=True, force_ocr=options.force_ocr
                    ):
                        if progress_cb:
                            progress_cb(
                                10 + int(((idx + 1) / len(selected)) * 45),
                                f"Searchable OCR page {idx + 1}/{len(selected)}...",
                            )
                        render_dpi = max(options.pdf_render_dpi, 300)
                        scale = render_dpi / 72.0
                        max_edge_pt = max(float(src_page.rect.width), float(src_page.rect.height), 1.0)
                        if max_edge_pt * scale > 2600.0:
                            scale = 2600.0 / max_edge_pt
                        pix = src_page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), alpha=False)
                        try:
                            im = PilImage.frombytes("RGB", (pix.width, pix.height), pix.samples)
                        finally:
                            del pix
                        try:
                            ocr_pdf_bytes = ocr_image_to_pdf_bytes(
                                im, lang=options.ocr_language, cancel_event=cancel_event
                            )
                        finally:
                            im.close()
                        with pymupdf.open("pdf", ocr_pdf_bytes) as ocr_doc:
                            out_doc.insert_pdf(ocr_doc)
                    else:
                        out_doc.insert_pdf(src_doc, from_page=p_idx, to_page=p_idx)
                        if progress_cb:
                            progress_cb(
                                10 + int(((idx + 1) / len(selected)) * 35),
                                f"Preparing page {idx + 1}/{len(selected)}...",
                            )

                    # FEAT-03 / UX-02: Apply global + per-page rotation
                    added_page = out_doc[-1]
                    page_rot = (global_rot + int(per_page_rotations.get(p_idx + 1, 0))) % 360
                    if page_rot:
                        added_page.set_rotation((added_page.rotation + page_rot) % 360)

                # FEAT-05 & FIX-05: 3-tier DPI downsampling, Grayscale, preserving transparency/SMask
                should_optimize_images = (
                    options.quality_preset in (QualityPreset.BALANCED, QualityPreset.COMPACT)
                    or options.pdf_target_dpi > 0
                    or options.pdf_grayscale
                )
                if should_optimize_images:
                    if options.pdf_target_dpi > 0:
                        dpi_map = {72: (720, 62), 150: (1400, 80), 300: (2400, 90)}
                        max_px, jpeg_q = dpi_map.get(options.pdf_target_dpi, (int(options.pdf_target_dpi * 10), 80))
                    elif options.quality_preset == QualityPreset.COMPACT:
                        max_px, jpeg_q = 900, 65
                    elif options.quality_preset == QualityPreset.BALANCED:
                        max_px, jpeg_q = 1400, 82
                    else:
                        max_px, jpeg_q = 2400, 88

                    processed_xrefs: set[int] = set()
                    for p_num, page in enumerate(out_doc):
                        check_cancelled(cancel_event)
                        for img_info in page.get_images(full=True):
                            xref = int(img_info[0])
                            smask_xref = int(img_info[1]) if len(img_info) > 1 else 0
                            if xref in processed_xrefs:
                                continue
                            processed_xrefs.add(xref)
                            # FIX-05: Never flatten soft-masked / transparent images to opaque JPEG
                            if smask_xref != 0:
                                continue
                            try:
                                base_img = out_doc.extract_image(xref)
                                if base_img.get("smask", 0):
                                    continue
                                raw_bytes = base_img.get("image")
                                if not raw_bytes:
                                    continue
                                with PilImage.open(io.BytesIO(raw_bytes)) as im:
                                    if im.mode in ("RGBA", "LA") or (im.mode == "P" and "transparency" in im.info):
                                        continue
                                    work = im.convert("L") if options.pdf_grayscale else im.convert("RGB")
                                    if max(work.size) > max_px:
                                        ratio = max_px / max(work.size)
                                        work = work.resize(
                                            (max(1, round(work.width * ratio)), max(1, round(work.height * ratio))),
                                            PilImage.Resampling.LANCZOS,
                                        )
                                    out_buf = io.BytesIO()
                                    work.save(out_buf, format="JPEG", quality=jpeg_q, optimize=True)
                                    reencoded = out_buf.getvalue()
                                    if options.pdf_grayscale or len(reencoded) < len(raw_bytes):
                                        page.replace_image(xref, stream=reencoded)
                            except Exception:
                                continue
                        if progress_cb:
                            progress_cb(
                                55 + int(((p_num + 1) / max(1, len(out_doc))) * 30),
                                "Optimizing PDF...",
                            )

                # FEAT-06: Diagonal vector watermark & Page X of Y footers
                wm_text = options.pdf_watermark_text.strip()
                total_out_pages = len(out_doc)
                if wm_text or options.pdf_add_page_numbers:
                    for p_num, page in enumerate(out_doc):
                        rect = page.rect
                        if wm_text:
                            center = pymupdf.Point(rect.width / 2.0, rect.height / 2.0)
                            font_size = max(18.0, min(56.0, rect.width / max(8.0, len(wm_text) * 0.65)))
                            tw = pymupdf.TextWriter(rect)
                            font = pymupdf.Font("helv")
                            text_len = font.text_length(wm_text, fontsize=font_size)
                            origin = pymupdf.Point(center.x - text_len / 2.0, center.y)
                            tw.append(origin, wm_text, font=font, fontsize=font_size)
                            tw.write_text(
                                page,
                                color=(0.55, 0.57, 0.62),
                                opacity=0.22,
                                morph=(center, pymupdf.Matrix(45)),
                            )
                        if options.pdf_add_page_numbers:
                            label = f"Page {p_num + 1} of {total_out_pages}"
                            footer_rect = pymupdf.Rect(0, max(0.0, rect.height - 28.0), rect.width, rect.height - 6.0)
                            page.insert_textbox(
                                footer_rect,
                                label,
                                fontsize=9.5,
                                fontname="helv",
                                color=(0.35, 0.37, 0.42),
                                align=pymupdf.TEXT_ALIGN_CENTER,
                            )

                # FEAT-05: Strip metadata
                if options.pdf_strip_metadata:
                    out_doc.set_metadata({})
                    try:
                        out_doc.del_xml_metadata()
                    except Exception:
                        pass

                # FEAT-02: AES-256 Encryption (or permanent unlock when encrypt_password is empty)
                save_kwargs: dict[str, Any] = {"garbage": 4, "deflate": True, "clean": True}
                if options.pdf_encrypt_password:
                    save_kwargs["encryption"] = pymupdf.PDF_ENCRYPT_AES_256
                    save_kwargs["user_pw"] = options.pdf_encrypt_password
                    save_kwargs["owner_pw"] = options.pdf_encrypt_password

                # FEAT-01: Split / Burst modes
                split_mode = (options.pdf_split_mode or "none").lower()
                if split_mode in ("every_page", "every_n", "ranges") and total_out_pages >= 1:
                    outputs: list[Path] = []
                    groups: list[tuple[str, list[int]]] = []
                    if split_mode == "every_page":
                        for i in range(total_out_pages):
                            groups.append((f"{dst.stem}_page_{i + 1:03d}", [i]))
                    elif split_mode == "every_n":
                        step = max(1, int(options.pdf_split_every_n or 1))
                        part_num = 1
                        for start in range(0, total_out_pages, step):
                            groups.append(
                                (f"{dst.stem}_part_{part_num:03d}", list(range(start, min(start + step, total_out_pages))))
                            )
                            part_num += 1
                    else:  # ranges (semicolon-separated e.g. "1-3; 4-6")
                        raw_groups = [g.strip() for g in options.pdf_split_ranges.split(";") if g.strip()]
                        if not raw_groups:
                            raise ConversionError("Split ranges cannot be empty (example: 1-3; 4-6).")
                        for part_num, spec in enumerate(raw_groups, start=1):
                            idxs = parse_page_range(spec, total_out_pages)
                            groups.append((f"{dst.stem}_part_{part_num:03d}", idxs))

                    for stem_name, page_idxs in groups:
                        check_cancelled(cancel_event)
                        target = resolve_safe_output_path(
                            dst.parent, stem_name, ".pdf", protected_paths=[src, *outputs]
                        )
                        part_doc = pymupdf.open()
                        try:
                            for idx in page_idxs:
                                part_doc.insert_pdf(out_doc, from_page=idx, to_page=idx)
                            if options.pdf_strip_metadata:
                                part_doc.set_metadata({})
                            with atomic_output_path(target) as tmp:
                                part_doc.save(str(tmp), **save_kwargs)
                        finally:
                            part_doc.close()
                        outputs.append(target)

                    gc.collect()
                    if progress_cb:
                        progress_cb(100, "Done")
                    return outputs

                with atomic_output_path(dst) as tmp:
                    out_doc.save(str(tmp), **save_kwargs)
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
            selected = parse_page_range(options.page_range_for(src), len(doc))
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
