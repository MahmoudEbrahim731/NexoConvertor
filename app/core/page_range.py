"""Strict PDF page-range parser (e.g. '1-5, 8, 12-15', '3-', '-4', or 'All')."""

from __future__ import annotations

from app.core.converters.base import ConversionError


def parse_page_range(spec: str, total_pages: int) -> list[int]:
    """Parse a 1-based user page-range spec into ordered, deduplicated 0-based page indices."""
    if total_pages <= 0:
        raise ConversionError("Document has no pages.")

    cleaned = (spec or "").strip()
    if not cleaned or cleaned.lower() == "all":
        return list(range(total_pages))

    indices: list[int] = []
    seen: set[int] = set()

    for raw_part in cleaned.split(","):
        part = raw_part.strip()
        if not part:
            continue

        if "-" in part:
            pieces = part.split("-")
            if len(pieces) != 2:
                raise ConversionError(f"Invalid page range segment: '{part}'.")
            start_s, end_s = pieces[0].strip(), pieces[1].strip()
            if not start_s and not end_s:
                raise ConversionError(f"Invalid page range segment: '{part}'.")

            try:
                start = int(start_s) if start_s else 1
                end = int(end_s) if end_s else total_pages
            except ValueError as exc:
                raise ConversionError(f"Invalid page number in range: '{part}'.") from exc

            if start < 1 or end < 1 or start > total_pages or end > total_pages:
                raise ConversionError(
                    f"Page range '{part}' is out of bounds (document has {total_pages} page(s))."
                )
            if start > end:
                raise ConversionError(f"Reversed page range '{part}' is not valid.")

            for page_num in range(start, end + 1):
                idx = page_num - 1
                if idx not in seen:
                    seen.add(idx)
                    indices.append(idx)
        else:
            try:
                page_num = int(part)
            except ValueError as exc:
                raise ConversionError(f"Invalid page number: '{part}'.") from exc
            if page_num < 1 or page_num > total_pages:
                raise ConversionError(
                    f"Page {page_num} is out of bounds (document has {total_pages} page(s))."
                )
            idx = page_num - 1
            if idx not in seen:
                seen.add(idx)
                indices.append(idx)

    if not indices:
        raise ConversionError(f"No valid pages specified in '{spec}'.")
    return indices
