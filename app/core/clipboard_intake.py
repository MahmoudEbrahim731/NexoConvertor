"""Clipboard intake (Ctrl+V) supporting copied file paths, screenshots (QImage), HTML & plain text."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
import time

from PySide6.QtGui import QImage
from PySide6.QtWidgets import QApplication

from app.config import get_clipboard_staging_dir
from app.core.models import FileFormat


def _expand_local_paths(paths: list[Path]) -> list[Path]:
    collected: list[Path] = []
    seen: set[Path] = set()
    for p in paths:
        try:
            if p.is_file():
                resolved = p.resolve()
                if FileFormat.from_path(resolved) is not None and resolved not in seen:
                    seen.add(resolved)
                    collected.append(resolved)
            elif p.is_dir():
                for child in sorted(p.rglob("*")):
                    if child.is_file():
                        resolved = child.resolve()
                        if FileFormat.from_path(resolved) is not None and resolved not in seen:
                            seen.add(resolved)
                            collected.append(resolved)
        except OSError:
            continue
    return collected


def _unique_staged_file(staging_dir: Path, prefix: str, suffix: str) -> Path:
    staging_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    return staging_dir / f"{prefix}_{stamp}{suffix}"


def ingest_clipboard_data(
    urls: list[Path] | None = None,
    qimage: QImage | None = None,
    text: str = "",
    html: str = "",
    staging_dir: Path | None = None,
) -> list[Path]:
    """Convert clipboard payloads into ready-to-queue file paths cleanly."""
    if urls:
        expanded = _expand_local_paths(urls)
        if expanded:
            return expanded

    if qimage is not None and not qimage.isNull():
        out = _unique_staged_file(staging_dir or get_clipboard_staging_dir(), "clipboard_image", ".png")
        if qimage.save(str(out), "PNG") and out.is_file():
            return [out]

    cleaned_text = (text or "").strip()
    if cleaned_text:
        # Check if clipboard text is a list of existing local file paths
        lines = [ln.strip().strip('"') for ln in cleaned_text.splitlines() if ln.strip()]
        candidate_paths = [Path(ln) for ln in lines if len(ln) <= 300]
        if candidate_paths and all(p.exists() for p in candidate_paths):
            expanded = _expand_local_paths(candidate_paths)
            if expanded:
                return expanded

    cleaned_html = (html or "").strip()
    if cleaned_html and ("<table" in cleaned_html.lower() or "<h1" in cleaned_html.lower() or "<p" in cleaned_html.lower()):
        out = _unique_staged_file(staging_dir or get_clipboard_staging_dir(), "clipboard_rich", ".html")
        out.write_text(cleaned_html, encoding="utf-8", newline="\n")
        return [out]

    if cleaned_text:
        out = _unique_staged_file(staging_dir or get_clipboard_staging_dir(), "clipboard_text", ".txt")
        out.write_text(cleaned_text, encoding="utf-8", newline="\n")
        return [out]

    return []


def prune_clipboard_staging(
    staging_dir: Path | None = None,
    max_age_hours: float = 24.0,
) -> int:
    """Delete staged clipboard files older than *max_age_hours* without failing on locked files (FIX-19)."""
    target_dir = staging_dir or get_clipboard_staging_dir()
    if not target_dir.is_dir():
        return 0
    cutoff = time.time() - max(0.0, max_age_hours) * 3600.0
    removed = 0
    for child in target_dir.iterdir():
        if not child.is_file():
            continue
        try:
            if max_age_hours <= 0.0 or child.stat().st_mtime <= cutoff:
                child.unlink()
                removed += 1
        except OSError:
            continue
    return removed


def ingest_from_qt_clipboard(staging_dir: Path | None = None) -> list[Path]:
    """Read the live Windows clipboard via QApplication.clipboard() and return queued file paths."""
    clipboard = QApplication.clipboard()
    if clipboard is None:
        return []
    mime = clipboard.mimeData()
    if mime is None:
        return []

    urls = [Path(u.toLocalFile()) for u in mime.urls() if u.isLocalFile()] if mime.hasUrls() else []
    qimg = clipboard.image() if mime.hasImage() else None
    html = mime.html() if mime.hasHtml() else ""
    text = mime.text() if mime.hasText() else ""
    return ingest_clipboard_data(urls=urls, qimage=qimg, text=text, html=html, staging_dir=staging_dir)
