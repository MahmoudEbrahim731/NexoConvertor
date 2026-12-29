"""Collision-safe Output Naming Pattern formatter for single-file conversions."""

from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path

from app.core.models import FileFormat

DEFAULT_NAMING_PATTERN = "{name}"

_ILLEGAL_WIN_CHARS_RE = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_RESERVED_WIN_NAMES = frozenset(
    {
        "CON",
        "PRN",
        "AUX",
        "NUL",
        *(f"COM{i}" for i in range(1, 10)),
        *(f"LPT{i}" for i in range(1, 10)),
    }
)


def sanitize_filename_stem(stem: str, fallback: str = "output") -> str:
    """Strip illegal Windows filename characters and avoid reserved device names."""
    cleaned = _ILLEGAL_WIN_CHARS_RE.sub("_", stem).strip().rstrip(". ")
    cleaned = re.sub(r"\s{2,}", " ", cleaned)
    if not cleaned:
        cleaned = _ILLEGAL_WIN_CHARS_RE.sub("_", fallback).strip().rstrip(". ") or "output"
    if cleaned.upper() in _RESERVED_WIN_NAMES:
        cleaned = f"{cleaned}_file"
    return cleaned[:180]


def format_output_stem(
    pattern: str,
    src: Path,
    target_fmt: FileFormat,
    index: int = 1,
    now: datetime | None = None,
) -> str:
    """Expand {name}, {ext}, {date}, {time}, {index} tokens into a sanitized Windows filename stem."""
    raw_pat = (pattern or "").strip() or DEFAULT_NAMING_PATTERN
    ts = now or datetime.now()
    tokens = {
        "{name}": src.stem,
        "{ext}": target_fmt.value,
        "{date}": ts.strftime("%Y-%m-%d"),
        "{time}": ts.strftime("%H-%M-%S"),
        "{index}": f"{max(1, int(index)):03d}",
    }
    rendered = raw_pat
    for token, value in tokens.items():
        rendered = rendered.replace(token, value)
    return sanitize_filename_stem(rendered, fallback=src.stem)
