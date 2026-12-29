"""Offline bilingual Tesseract OCR engine (Arabic + English) with lazy imports & smart page detection."""

from __future__ import annotations

import os
import shutil
import subprocess
import threading
from functools import lru_cache
from pathlib import Path
from typing import TYPE_CHECKING

from app.config import get_asset_path, get_base_dir, get_exe_dir

if TYPE_CHECKING:
    import pymupdf
    from PIL import Image

SCANNED_PAGE_MIN_CHARS = 25
TESSERACT_INSTALL_CMD = (
    "winget install --id UB-Mannheim.TesseractOCR -e "
    "--accept-package-agreements --accept-source-agreements"
)
TESSERACT_INSTALL_GUIDANCE = (
    "Tesseract OCR was not found on this system. Offline OCR for scanned PDFs and images "
    "requires Tesseract OCR.\n\n"
    "Install via PowerShell (as Administrator):\n"
    f"  {TESSERACT_INSTALL_CMD}\n\n"
    "Or place tesseract.exe in ./bin/ and language models (ara.traineddata, eng.traineddata) "
    "in ./app/assets/tessdata/."
)


def _creation_flags() -> int:
    return getattr(subprocess, "CREATE_NO_WINDOW", 0)


def find_tesseract() -> Path | None:
    """Locate tesseract.exe across bundled dirs, PATH, and standard Windows install paths."""
    exe_dir = get_exe_dir()
    base = get_base_dir()
    candidates = [
        exe_dir / "bin" / "tesseract.exe",
        exe_dir / "Tesseract-OCR" / "tesseract.exe",
        base / "bin" / "tesseract.exe",
        base / "Tesseract-OCR" / "tesseract.exe",
    ]
    found_path = shutil.which("tesseract")
    if found_path:
        candidates.append(Path(found_path))

    candidates.extend(
        [
            Path(r"C:\Program Files\Tesseract-OCR\tesseract.exe"),
            Path(r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe"),
            Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Tesseract-OCR" / "tesseract.exe",
        ]
    )

    for candidate in candidates:
        if candidate and candidate.is_file():
            return candidate
    return None


def find_tessdata_dir(lang_spec: str = "ara+eng") -> tuple[Path | None, list[str]]:
    """Find a tessdata directory containing all requested *.traineddata files."""
    langs = [part.strip() for part in lang_spec.split("+") if part.strip()]
    if not langs:
        langs = ["eng"]
    required_files = [f"{lang}.traineddata" for lang in langs]

    candidates: list[Path] = [get_asset_path("tessdata")]
    env_prefix = os.environ.get("TESSDATA_PREFIX")
    if env_prefix:
        p = Path(env_prefix)
        candidates.append(p / "tessdata" if (p / "tessdata").is_dir() else p)

    tesseract = find_tesseract()
    if tesseract is not None:
        candidates.append(tesseract.parent / "tessdata")

    best_dir: Path | None = None
    best_missing = list(required_files)
    seen: set[Path] = set()

    for directory in candidates:
        try:
            resolved = directory.resolve()
        except OSError:
            continue
        if resolved in seen or not resolved.is_dir():
            continue
        seen.add(resolved)

        missing = [fname for fname in required_files if not (resolved / fname).is_file()]
        if not missing:
            return resolved, []
        if len(missing) < len(best_missing):
            best_dir = resolved
            best_missing = missing

    return best_dir, best_missing


@lru_cache(maxsize=1)
def get_ocr_status() -> tuple[bool, str]:
    """Return (is_ready, version_and_langs_or_guidance)."""
    tesseract = find_tesseract()
    if tesseract is None:
        return False, TESSERACT_INSTALL_GUIDANCE

    tessdata_dir, missing = find_tessdata_dir("ara+eng")
    if missing:
        return (
            False,
            f"Tesseract found at {tesseract}, but missing OCR language data: {', '.join(missing)}.\n"
            f"Place them in {get_asset_path('tessdata')}.",
        )

    try:
        proc = subprocess.run(
            [str(tesseract), "--version"],
            capture_output=True,
            text=True,
            timeout=5,
            creationflags=_creation_flags(),
        )
        ver = (proc.stdout or proc.stderr or "").splitlines()
        ver_line = ver[0].strip() if ver else "Tesseract OCR"
        return True, f"{ver_line} (ara+eng ready at {tessdata_dir})"
    except (OSError, subprocess.SubprocessError):
        return False, TESSERACT_INSTALL_GUIDANCE


def clear_ocr_cache() -> None:
    get_ocr_status.cache_clear()


def page_needs_ocr(page: pymupdf.Page, auto_ocr: bool, force_ocr: bool) -> bool:
    """Return True if a PDF page should be OCR'd; skips normal text-based PDFs cleanly."""
    if force_ocr:
        return True
    if not auto_ocr:
        return False
    selectable = "".join(page.get_text("text").split())
    if len(selectable) == 0:
        return True
    return len(selectable) < SCANNED_PAGE_MIN_CHARS and len(page.get_images(full=False)) > 0


def preprocess_for_ocr(img: Image.Image) -> Image.Image:
    """Lightweight Pillow preprocessing: upscale low-DPI scans, grayscale, autocontrast & border."""
    from PIL import Image as PilImage
    from PIL import ImageEnhance, ImageOps

    work = img
    if work.mode in ("RGBA", "LA") or (work.mode == "P" and "transparency" in work.info):
        rgba = work.convert("RGBA")
        bg = PilImage.new("RGBA", rgba.size, (255, 255, 255, 255))
        bg.alpha_composite(rgba)
        work = bg.convert("RGB")

    if max(work.size) < 1000:
        work = work.resize((work.width * 2, work.height * 2), PilImage.Resampling.LANCZOS)

    gray = ImageOps.grayscale(work)
    gray = ImageOps.autocontrast(gray, cutoff=1)
    gray = ImageEnhance.Contrast(gray).enhance(1.35)
    gray = ImageOps.expand(gray, border=32, fill=255)
    return gray


def ocr_image(
    img: Image.Image,
    lang: str = "ara+eng",
    cancel_event: threading.Event | None = None,
) -> str:
    """Run offline Tesseract OCR on a Pillow image using verified binary & TESSDATA_PREFIX."""
    import pytesseract
    from PIL import Image as PilImage

    from app.core.converters.base import ConversionError, check_cancelled

    check_cancelled(cancel_event)

    tesseract = find_tesseract()
    if tesseract is None:
        raise ConversionError(TESSERACT_INSTALL_GUIDANCE)

    tessdata_dir, missing = find_tessdata_dir(lang)
    if missing or tessdata_dir is None:
        raise ConversionError(
            f"Missing OCR language data: {', '.join(missing)}. "
            f"Ensure they exist inside {get_asset_path('tessdata')}."
        )

    processed = preprocess_for_ocr(img)
    check_cancelled(cancel_event)

    pytesseract.pytesseract.tesseract_cmd = str(tesseract)
    prev_prefix = os.environ.get("TESSDATA_PREFIX")
    os.environ["TESSDATA_PREFIX"] = str(tessdata_dir)
    try:
        text = pytesseract.image_to_string(processed, lang=lang, config="--oem 3 --psm 3")
        if not text.strip():
            check_cancelled(cancel_event)
            text = pytesseract.image_to_string(processed, lang=lang, config="--oem 3 --psm 6")
        if not text.strip():
            check_cancelled(cancel_event)
            bw = processed.point(lambda v: 0 if v < 180 else 255, mode="1")
            text = pytesseract.image_to_string(bw, lang=lang, config="--oem 3 --psm 6")
        if not text.strip() and max(processed.size) > 2000:
            check_cancelled(cancel_event)
            smaller = processed.resize(
                (max(1, processed.width // 2), max(1, processed.height // 2)),
                PilImage.Resampling.LANCZOS,
            )
            smaller_bw = smaller.point(lambda v: 0 if v < 180 else 255, mode="1")
            text = pytesseract.image_to_string(smaller_bw, lang=lang, config="--oem 3 --psm 6")
    except pytesseract.TesseractNotFoundError as exc:
        raise ConversionError(TESSERACT_INSTALL_GUIDANCE) from exc
    except (pytesseract.TesseractError, OSError) as exc:
        raise ConversionError(f"Tesseract OCR failed: {exc}") from exc
    finally:
        processed.close()
        if prev_prefix is None:
            os.environ.pop("TESSDATA_PREFIX", None)
        else:
            os.environ["TESSDATA_PREFIX"] = prev_prefix

    check_cancelled(cancel_event)
    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    return "\n".join(line.rstrip() for line in normalized.splitlines()).strip()


def ocr_pdf_page(
    page: pymupdf.Page,
    lang: str = "ara+eng",
    dpi: int = 300,
    cancel_event: threading.Event | None = None,
) -> str:
    """Render a PDF page at >=300 DPI via PyMuPDF (zero Poppler), release pixmap immediately & OCR."""
    import pymupdf
    from PIL import Image as PilImage

    from app.core.converters.base import check_cancelled

    check_cancelled(cancel_event)
    render_dpi = max(dpi, 300)
    scale = render_dpi / 72.0
    max_edge_pt = max(float(page.rect.width), float(page.rect.height), 1.0)
    if max_edge_pt * scale > 2600.0:
        scale = 2600.0 / max_edge_pt
    pix = page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), alpha=False)
    try:
        img = PilImage.frombytes("RGB", (pix.width, pix.height), pix.samples)
    finally:
        del pix
    try:
        return ocr_image(img, lang=lang, cancel_event=cancel_event)
    finally:
        img.close()
