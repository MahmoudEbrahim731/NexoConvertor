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
_PDF_MATH_GLYPH_TRANS = str.maketrans({"\u0DCD": "∑", "\uF0E5": "∑"})
_LAM_ALEF_LIGATURES: dict[str, str] = {
    "\uFEF5": "لآ",
    "\uFEF6": "لآ",
    "\uFEF7": "لأ",
    "\uFEF8": "لأ",
    "\uFEF9": "لإ",
    "\uFEFA": "لإ",
    "\uFEFB": "لا",
    "\uFEFC": "لا",
}
_LAM_ALEF_FINAL_FORMS = frozenset("\uFEF6\uFEF8\uFEFA\uFEFC")
_DEF_ARTICLE_INVERSION_RE = re.compile(r"(^|[\s(\[«\"'\-])([وفبك]?)ا([أإآا])ل")
_HAMZA_BEFORE_AL_RE = re.compile(r"(^|[\s(\[«\"'\-])([وفبك]?)([أإآ])ال")
_STANDALONE_INVERTED_LA_RE = re.compile(r"(^|[\s(\[«\"'\-])ال(?=\s|$|[،؛.!؟)\]}»])")
_UNAMBIGUOUS_LAM_ALEF_INVERSIONS: tuple[tuple[str, str], ...] = (
    ("ابتالع", "ابتلاع"),
    ("إغالق", "إغلاق"),
    ("خالل", "خلال"),
    ("الجنود الثالثة", "الجنود الثلاثة"),
)
_BASE_LAM_ALEF_TO_PF: tuple[tuple[str, str], ...] = (
    ("لآ", "\uFEF5"),
    ("لأ", "\uFEF7"),
    ("لإ", "\uFEF9"),
    ("لا", "\uFEFB"),
)

# Arabic Presentation Form-B positional sets (for pre-NFKC visual-LTR reversal detection)
_ARABIC_FINAL_FORMS = frozenset(
    "\uFE82\uFE84\uFE86\uFE88\uFE8A\uFE8C\uFE8E\uFE90\uFE94\uFE96\uFE9A\uFE9E\uFEA2\uFEA6"
    "\uFEAA\uFEAC\uFEAE\uFEB0\uFEB2\uFEB6\uFEBA\uFEBE\uFEC2\uFEC6\uFECA\uFECE\uFED2\uFED6"
    "\uFEDA\uFEDE\uFEE2\uFEE6\uFEEA\uFEEE\uFEF0\uFEF2\uFEF6\uFEF8\uFEFA\uFEFC"
)
_ARABIC_INITIAL_FORMS = frozenset(
    "\uFE8B\uFE91\uFE97\uFE9B\uFE9F\uFEA3\uFEA7\uFEB3\uFEB7\uFEBB\uFEBF\uFEC3\uFEC7\uFECB"
    "\uFECF\uFED3\uFED7\uFEDB\uFEDF\uFEE3\uFEE7\uFEEB\uFEF3"
)
_MIRROR_BRACKETS = str.maketrans("()[]{}«»<>", ")(][}{»«><")
_STANDALONE_ARABIC_SHORT = frozenset({"و", "في", "من", "عن", "مع", "أو", "او", "لا", "ما", "قد", "هل", "أن", "إن", "ان", "إذ", "لو", "لم", "لن", "بل", "ثم", "يا"})


def _is_arabic_char(ch: str) -> bool:
    cp = ord(ch)
    return (
        0x0600 <= cp <= 0x06FF
        or 0x0750 <= cp <= 0x077F
        or 0x08A0 <= cp <= 0x08FF
        or 0xFB50 <= cp <= 0xFDFF
        or 0xFE70 <= cp <= 0xFEFE
    )


def restore_presentation_forms(text: str) -> str:
    """Normalize ONLY PDF glyph presentation forms & Windows OpenType Arabic CMap artifacts.

    Normalizes:
      - U+FB00..U+FB06 (Latin typographic ligatures such as fi/fl)
      - U+FB50..U+FDFF (Arabic Presentation Forms-A)
      - U+FE70..U+FEFE (Arabic Presentation Forms-B, excluding BOM U+FEFF)
      - Shared-glyph Windows PDF CMap substitutions (ی/ھ/ک -> ي/ه/ك) strictly in standard Arabic text
      - Reversed PDF definite-article lam-alef artifacts (e.g. األسبوع -> الأسبوع, باإلضافة -> بالإضافة)

    Leaves mathematical symbols, superscripts, and fractions (², ½, ™) completely untouched.
    """
    if not text:
        return text

    out: list[str] = []
    for ch in text:
        if ch in _LAM_ALEF_LIGATURES:
            out.append(_LAM_ALEF_LIGATURES[ch])
            continue
        cp = ord(ch)
        if (
            0xFB00 <= cp <= 0xFB06
            or 0xFB50 <= cp <= 0xFDFF
            or 0xFE70 <= cp <= 0xFEFE
        ):
            out.append(unicodedata.normalize("NFKC", ch))
        else:
            out.append(ch)
    restored = "".join(out).translate(_PDF_MATH_GLYPH_TRANS)

    has_arabic = any(0x0621 <= ord(c) <= 0x064A for c in restored)
    if has_arabic and not any(c in _PERSIAN_URDU_ONLY for c in restored):
        restored = restored.translate(_PDF_ARABIC_CMAP_TRANS)
        restored = _DEF_ARTICLE_INVERSION_RE.sub(r"\1\2ال\3", restored)
        restored = _HAMZA_BEFORE_AL_RE.sub(r"\1\2ال\3", restored)
        restored = _STANDALONE_INVERTED_LA_RE.sub(r"\1لا", restored)
        for broken, fixed in _UNAMBIGUOUS_LAM_ALEF_INVERSIONS:
            if broken in restored:
                restored = restored.replace(broken, fixed)
    return restored


def is_visually_reversed_arabic(raw_text: str) -> bool:
    """Detect whether an Arabic PDF line/cell was extracted in visual LTR (reversed) order."""
    if not raw_text or not any(_is_arabic_char(c) for c in raw_text):
        return False

    score = 0
    # Signal A: Pre-NFKC Presentation Form-B positional evidence (edges + interior)
    for tok in raw_text.split():
        ar_chars = [c for c in tok if _is_arabic_char(c)]
        if len(ar_chars) < 2:
            continue
        if ar_chars[0] in _ARABIC_FINAL_FORMS:
            score += 3
        if ar_chars[-1] in _ARABIC_INITIAL_FORMS:
            score += 3
        if ar_chars[0] in _ARABIC_INITIAL_FORMS:
            score -= 3
        if ar_chars[-1] in _ARABIC_FINAL_FORMS:
            score -= 3
        # Interior check: a final-form letter (including Lam-Alef final ﻼ) followed by
        # a connecting/initial Arabic letter inside the same token proves visual-LTR order.
        for idx in range(len(ar_chars) - 1):
            cur, nxt = ar_chars[idx], ar_chars[idx + 1]
            if cur in _ARABIC_FINAL_FORMS and (
                nxt in _ARABIC_INITIAL_FORMS
                or (cur in _LAM_ALEF_FINAL_FORMS and _is_arabic_char(nxt))
            ):
                score += 3
            elif cur in _ARABIC_INITIAL_FORMS and nxt in _ARABIC_FINAL_FORMS:
                score -= 2

    # Signal B: Base-Arabic structural heuristics after Presentation-Form decomposition
    norm = restore_presentation_forms(raw_text)
    for tok in re.findall(r"[\u0621-\u064A]+", norm):
        if len(tok) < 2:
            continue
        if tok[0] in ("ة", "ى"):
            score += 3
        if tok[-1] in ("ة", "ى"):
            score -= 2
        if tok.startswith("ال") and len(tok) >= 3:
            score -= 2
        elif len(tok) >= 3 and (tok.endswith("لا") or tok.endswith("لاأ") or tok.endswith("لاإ") or tok.endswith("لاآ")):
            score += 2

    return score > 0


def _rejoin_fragmented_arabic(text: str) -> str:
    """Rejoin stray single/two-char Arabic glyph splits left by reversed PDF table extraction."""
    # Standalone definite article 'ال' always attaches to the following Arabic word
    text = re.sub(r"(^|\s)ال\s+([\u0621-\u064A])", r"\1ال\2", text)
    tokens = text.split(" ")
    if len(tokens) < 3:
        return text
    ar_tokens = [t for t in tokens if t and all(0x0600 <= ord(c) <= 0x06FF for c in t)]
    if len(ar_tokens) < 3:
        return text
    short_ratio = sum(1 for t in ar_tokens if len(t) <= 3) / len(ar_tokens)
    if short_ratio < 0.45:
        return text

    merged: list[str] = []
    for tok in tokens:
        if not tok:
            continue
        is_ar = all(0x0600 <= ord(c) <= 0x06FF for c in tok)
        prev_is_ar = bool(merged) and all(0x0600 <= ord(c) <= 0x06FF for c in merged[-1])
        prev_is_al_stub = prev_is_ar and merged[-1].startswith("ال") and len(merged[-1]) == 3
        if (
            prev_is_ar
            and is_ar
            and (len(tok) == 1 or len(merged[-1]) == 1 or (prev_is_al_stub and len(tok) <= 3))
            and tok not in _STANDALONE_ARABIC_SHORT
            and merged[-1] not in _STANDALONE_ARABIC_SHORT
        ):
            merged[-1] = merged[-1] + tok
        else:
            merged.append(tok)
    return " ".join(merged)


def fix_pdf_arabic_text(raw_text: str) -> str:
    """Restore Presentation Forms, fix lam-alef inversions, and reorder visually-reversed Arabic runs."""
    if not raw_text:
        return raw_text
    if not is_visually_reversed_arabic(raw_text):
        return restore_presentation_forms(raw_text)

    # Split into typed runs: RTL (Arabic), LTR (Latin/digits), NEUTRAL (spaces/punct)
    runs: list[tuple[str, str]] = []
    i = 0
    n = len(raw_text)
    while i < n:
        ch = raw_text[i]
        if _is_arabic_char(ch):
            j = i + 1
            while j < n and (_is_arabic_char(raw_text[j]) or unicodedata.category(raw_text[j]) == "Mn"):
                j += 1
            runs.append(("RTL", raw_text[i:j]))
            i = j
        elif ch.isascii() and (ch.isalnum() or ch in "$€£"):
            j = i + 1
            while j < n and (
                (raw_text[j].isascii() and raw_text[j].isalnum())
                or (
                    raw_text[j] in ".,:%/-_+"
                    and j + 1 < n
                    and raw_text[j + 1].isascii()
                    and raw_text[j + 1].isalnum()
                )
            ):
                j += 1
            runs.append(("LTR", raw_text[i:j]))
            i = j
        else:
            j = i + 1
            while j < n and not _is_arabic_char(raw_text[j]) and not (raw_text[j].isascii() and raw_text[j].isalnum()):
                j += 1
            runs.append(("NEU", raw_text[i:j]))
            i = j

    # Reverse run sequence (visual LTR -> logical RTL), reverse RTL chars BEFORE NFKC, keep LTR intact
    rebuilt_parts: list[str] = []
    for kind, chunk in reversed(runs):
        if kind == "RTL":
            # If this visually-reversed RTL token mixes Presentation Forms with an already-logical
            # base Lam-Alef expansion (e.g. 'لا'), shield it as a single PF codepoint before reversing.
            if any(0xFB50 <= ord(c) <= 0xFDFF or 0xFE70 <= ord(c) <= 0xFEFE for c in chunk):
                protected = chunk
                for pair, pf_ch in _BASE_LAM_ALEF_TO_PF:
                    if pair in protected:
                        protected = protected.replace(pair, pf_ch)
                rebuilt_parts.append(protected[::-1])
            else:
                rebuilt_parts.append(chunk[::-1])
        elif kind == "LTR":
            rebuilt_parts.append(chunk)
        else:
            rebuilt_parts.append(chunk[::-1].translate(_MIRROR_BRACKETS))

    reordered = "".join(rebuilt_parts)
    restored = restore_presentation_forms(reordered)
    restored = re.sub(r"\s{2,}", " ", restored).strip()
    return _rejoin_fragmented_arabic(restored)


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


def encode_rtf_text(text: str) -> str:
    """Encode arbitrary Unicode text into RTF 16-bit signed \\uN? escapes."""
    return _encode_rtf_text(text)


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
