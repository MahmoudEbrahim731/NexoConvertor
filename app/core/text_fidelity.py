"""Strict UTF-8 decoding, targeted PDF Presentation-Form restoration, RTL/LTR detection & escaping."""

from __future__ import annotations

import re
import unicodedata
from pathlib import Path
from typing import Literal

_XML_NCNAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_.-]*$")
_EXCEL_FORBIDDEN_RE = re.compile(r"[:\\/?*\[\]]")


def read_text_lossless(path: Path) -> str:
    """Decode text preserving exact characters, handling UTF-8 BOM, UTF-16, Arabic cp1256 & Latin."""
    raw = path.read_bytes()
    if raw.startswith(b"\xff\xfe") or raw.startswith(b"\xfe\xff"):
        return raw.decode("utf-16")
    for encoding in ("utf-8-sig", "utf-8", "cp1256", "cp1252", "latin-1"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


_PERSIAN_URDU_ONLY = frozenset("پچژگٹڈڑںے")
_PDF_ARABIC_CMAP_TRANS = str.maketrans({"\u06cc": "\u064a", "\u06be": "\u0647", "\u06a9": "\u0643"})


def restore_presentation_forms(text: str) -> str:
    """Normalize ONLY PDF glyph presentation forms & Windows OpenType Arabic CMap artifacts.

    Normalizes:
      - U+FB00..U+FB06 (Latin typographic ligatures such as fi/fl)
      - U+FB50..U+FDFF (Arabic Presentation Forms-A)
      - U+FE70..U+FEFE (Arabic Presentation Forms-B, excluding BOM U+FEFF)
      - Shared-glyph Windows PDF CMap substitutions (ی/ھ/ک -> ي/ه/ك) strictly in standard Arabic text

    Leaves mathematical symbols, superscripts, and fractions (², ½, ™) completely untouched.
    """
    if not text:
        return text

    out: list[str] = []
    for ch in text:
        cp = ord(ch)
        if (
            0xFB00 <= cp <= 0xFB06
            or 0xFB50 <= cp <= 0xFDFF
            or 0xFE70 <= cp <= 0xFEFE
        ):
            out.append(unicodedata.normalize("NFKC", ch))
        else:
            out.append(ch)
    restored = "".join(out)

    has_arabic = any(0x0621 <= ord(c) <= 0x064A for c in restored)
    if has_arabic and not any(c in _PERSIAN_URDU_ONLY for c in restored):
        restored = restored.translate(_PDF_ARABIC_CMAP_TRANS)
    return restored


def detect_direction(text: str) -> Literal["rtl", "ltr"]:
    """Detect dominant paragraph writing direction using Unicode bidirectional categories."""
    rtl_count = 0
    ltr_count = 0
    for ch in text:
        bidi = unicodedata.bidirectional(ch)
        if bidi in ("R", "AL"):
            rtl_count += 1
        elif bidi == "L":
            ltr_count += 1
    if rtl_count > ltr_count:
        return "rtl"
    return "ltr"


def escape_md_cell(value: str) -> str:
    """Escape a table cell string for GitHub-Flavored Markdown pipe tables."""
    s = str(value).replace("\r\n", "\n").replace("\r", "\n")
    s = s.replace("|", r"\|")
    s = s.replace("\n", "<br>")
    return s


def unescape_md_cell(value: str) -> str:
    """Reverse GFM pipe-table cell escaping back to raw text."""
    s = value.replace("<br>", "\n").replace("<br/>", "\n").replace("<br />", "\n")
    s = s.replace(r"\|", "|")
    return s.strip()


def _encode_rtf_text(text: str) -> str:
    """Encode arbitrary Unicode text into RTF 16-bit signed \\uN? escapes."""
    parts: list[str] = []
    for ch in text:
        if ch == "\\":
            parts.append(r"\\")
        elif ch == "{":
            parts.append(r"\{")
        elif ch == "}":
            parts.append(r"\}")
        elif ch == "\t":
            parts.append(r"\tab ")
        elif ch == "\n":
            parts.append(r"\line ")
        elif ch == "\r":
            continue
        else:
            cp = ord(ch)
            if 32 <= cp < 127:
                parts.append(ch)
            elif cp <= 0xFFFF:
                signed = cp if cp <= 32767 else cp - 65536
                parts.append(f"\\u{signed}?")
            else:
                # Surrogate pair for supplementary plane (emoji, etc.)
                adj = cp - 0x10000
                high = 0xD800 + (adj >> 10)
                low = 0xDC00 + (adj & 0x3FF)
                parts.append(f"\\u{high - 65536}?\\u{low - 65536}?")
    return "".join(parts)


def text_to_rtf_unicode(paragraphs: list[tuple[str, str]]) -> str:
    """Serialize a sequence of (text, direction) paragraphs into valid UTF-8/RTL Unicode RTF."""
    header = (
        r"{\rtf1\ansi\ansicpg1252\uc1\deff0"
        r"{\fonttbl{\f0\fnil\fcharset0 Segoe UI;}{\f1\fnil\fcharset178 Tahoma;}}"
        "\n"
    )
    body_lines: list[str] = []
    for text, direction in paragraphs:
        if direction == "rtl":
            prefix = r"\pard\rtlpar\qr\f1\fs22 "
        else:
            prefix = r"\pard\ltrpar\ql\f0\fs22 "
        body_lines.append(f"{prefix}{_encode_rtf_text(text)}\\par")
    return header + "\n".join(body_lines) + "\n}"


def sanitize_excel_sheet_name(name: str, used_names: set[str]) -> str:
    """Return a valid, unique <=31-character Excel worksheet title."""
    cleaned = _EXCEL_FORBIDDEN_RE.sub("_", (name or "Sheet").strip()).strip("'")
    if not cleaned:
        cleaned = "Sheet"
    base = cleaned[:31]

    candidate = base
    counter = 2
    lower_used = {u.lower() for u in used_names}
    while candidate.lower() in lower_used:
        suffix = f"_{counter}"
        candidate = f"{base[: 31 - len(suffix)]}{suffix}"
        counter += 1

    used_names.add(candidate)
    return candidate


def is_valid_xml_tag(name: str) -> bool:
    """Return True if name is a safe ASCII XML element tag (no spaces, Arabic, or punctuation)."""
    return bool(_XML_NCNAME_RE.match(name)) and not name.lower().startswith("xml")
