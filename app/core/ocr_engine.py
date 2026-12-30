"""Offline bilingual Tesseract OCR engine (Arabic + English) with lazy imports & smart page detection."""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import threading
import time
from functools import lru_cache
from pathlib import Path
from typing import TYPE_CHECKING

from app.config import get_asset_path, get_base_dir, get_exe_dir

if TYPE_CHECKING:
    import pymupdf
    from PIL import Image

SCANNED_PAGE_MIN_CHARS = 30
OCR_MIN_CONFIDENCE = 65.0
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


_ACTIVE_PROCS: set[subprocess.Popen[bytes]] = set()
_PROC_LOCK = threading.Lock()


def terminate_active_subprocesses() -> None:
    """Terminate any running Tesseract subprocesses cleanly on cancel or app exit."""
    with _PROC_LOCK:
        procs = list(_ACTIVE_PROCS)
    for proc in procs:
        try:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=1.5)
                except subprocess.TimeoutExpired:
                    proc.kill()
        except OSError:
            pass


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
    """Return True if a PDF page should be OCR'd; skips text-rich digital pages & chart slides."""
    if force_ocr:
        return True
    if not auto_ocr:
        return False
    selectable = "".join(page.get_text("text").split())
    if len(selectable) == 0:
        return True
    if len(selectable) >= SCANNED_PAGE_MIN_CHARS:
        return False
    return len(page.get_images(full=False)) > 0


def is_garbage_ocr_line(
    line: str,
    mean_conf: float | None = None,
    min_confidence: float = OCR_MIN_CONFIDENCE,
) -> bool:
    """Return True if an OCR line is low-confidence or chart/diagram noise (e.g. 'bra! Cortas', '7a?', 's1ias) | 5 i |')."""
    stripped = line.strip()
    if not stripped:
        return True

    # Never falsely discard genuine multi-character Arabic text unless confidence is extremely poor
    arabic_chars = sum(1 for c in stripped if 0x0600 <= ord(c) <= 0x06FF)
    if arabic_chars >= 3:
        if mean_conf is not None and mean_conf < min(35.0, min_confidence):
            return True
        return False

    if mean_conf is not None and mean_conf < min_confidence:
        return True

    non_space = [c for c in stripped if not c.isspace()]
    if not non_space:
        return True
    alnum = sum(1 for c in non_space if c.isalnum())
    punct = len(non_space) - alnum
    punct_ratio = punct / len(non_space)
    if punct_ratio > 0.35 and len(non_space) <= 30:
        return True

    tokens = stripped.split()
    if len(tokens) == 1:
        tok = tokens[0]
        # Single noisy numeric/chart tick with trailing bang/quote/symbol (e.g. '31.91!', '7a?')
        if any(c in "!|\"`~^" for c in tok) and len(tok) <= 12:
            return True
        if len(tok) <= 4 and any(c.isdigit() for c in tok) and any(c.isalpha() for c in tok) and any(not c.isalnum() for c in tok):
            return True
        if len(tok) <= 2 and not tok.isdigit():
            return True

    if len(tokens) >= 2:
        # Reject fragmented short-token chart gibberish (e.g. 'ature 9 hy ill" 3', 'bra! Cortas', 's1ias) | 5 i |')
        bang_or_quote = sum(1 for c in stripped if c in "!|\"`~^”’")
        if bang_or_quote >= 1 and len(tokens) <= 6 and sum(len(t) for t in tokens) / len(tokens) <= 6.0:
            return True
        if "|" in stripped and len(tokens) >= 3:
            short_or_pipe = sum(1 for t in tokens if t == "|" or len("".join(ch for ch in t if ch.isalnum())) <= 2)
            if (short_or_pipe / len(tokens)) >= 0.45:
                return True
        short_frags = sum(1 for t in tokens if len("".join(ch for ch in t if ch.isalnum())) <= 2)
        if len(tokens) >= 3 and (short_frags / len(tokens)) >= 0.60:
            return True

    return False


def filter_ocr_output(
    text: str,
    line_confidences: list[tuple[str, float]] | None = None,
    min_confidence: float = OCR_MIN_CONFIDENCE,
) -> str:
    """Filter low-confidence or chart/diagram garbage lines from OCR output."""
    if line_confidences is not None:
        kept = [
            ln.rstrip()
            for ln, conf in line_confidences
            if not is_garbage_ocr_line(ln, mean_conf=conf, min_confidence=min_confidence)
        ]
        return "\n".join(kept).strip()
    kept = [
        ln.rstrip()
        for ln in text.replace("\r\n", "\n").replace("\r", "\n").splitlines()
        if not is_garbage_ocr_line(ln, mean_conf=None, min_confidence=min_confidence)
    ]
    return "\n".join(kept).strip()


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


def _run_tesseract_file(
    tesseract: Path,
    img: Image.Image,
    lang: str,
    tessdata_dir: Path,
    extra_args: list[str],
    output_ext: str,
    cancel_event: threading.Event | None = None,
) -> bytes:
    """Run tesseract.exe in an isolated subprocess with per-process TESSDATA_PREFIX and responsive cancellation."""
    from app.core.converters.base import ConversionCancelledError, ConversionError, check_cancelled

    check_cancelled(cancel_event)
    env = os.environ.copy()
    env["TESSDATA_PREFIX"] = str(tessdata_dir)

    with tempfile.TemporaryDirectory(prefix="nexo_ocr_") as tmp_dir:
        tmp_path = Path(tmp_dir)
        in_png = tmp_path / "input.png"
        out_base = tmp_path / "output"
        img.save(in_png, format="PNG")

        cmd = [str(tesseract), str(in_png), str(out_base), "-l", lang, *extra_args]
        try:
            proc = subprocess.Popen(
                cmd,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
                env=env,
                creationflags=_creation_flags(),
            )
        except OSError as exc:
            raise ConversionError(TESSERACT_INSTALL_GUIDANCE) from exc

        with _PROC_LOCK:
            _ACTIVE_PROCS.add(proc)
        try:
            while proc.poll() is None:
                if cancel_event is not None and cancel_event.is_set():
                    proc.terminate()
                    try:
                        proc.wait(timeout=2.0)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                        proc.wait(timeout=2.0)
                    raise ConversionCancelledError("Conversion cancelled by user.")
                time.sleep(0.05)
            _, stderr_bytes = proc.communicate(timeout=5.0)
        except ConversionCancelledError:
            raise
        except Exception as exc:
            try:
                proc.kill()
                proc.wait(timeout=2.0)
            except Exception:
                pass
            raise ConversionError(f"Tesseract OCR failed: {exc}") from exc
        finally:
            with _PROC_LOCK:
                _ACTIVE_PROCS.discard(proc)

        if proc.returncode != 0:
            err_msg = (stderr_bytes or b"").decode("utf-8", errors="replace").strip()
            raise ConversionError(f"Tesseract OCR failed: {err_msg or f'exit code {proc.returncode}'}")

        out_file = out_base.with_suffix(output_ext)
        if not out_file.is_file():
            return b""
        return out_file.read_bytes()


def _parse_tsv_line_confidences(tsv_text: str) -> list[tuple[str, float]]:
    """Aggregate Tesseract TSV word rows into (line_text, mean_confidence) tuples."""
    lines_map: dict[tuple[str, str, str, str], list[tuple[str, float]]] = {}
    order: list[tuple[str, str, str, str]] = []
    for raw_line in tsv_text.splitlines()[1:]:
        parts = raw_line.split("\t")
        if len(parts) < 12:
            continue
        word = parts[11].strip()
        if not word:
            continue
        try:
            conf = float(parts[10])
        except ValueError:
            continue
        if conf < 0:
            continue
        key = (parts[1], parts[2], parts[3], parts[4])
        if key not in lines_map:
            lines_map[key] = []
            order.append(key)
        lines_map[key].append((word, conf))

    result: list[tuple[str, float]] = []
    for key in order:
        words = lines_map[key]
        text = " ".join(w for w, _ in words)
        mean_conf = sum(c for _, c in words) / len(words)
        result.append((text, mean_conf))
    return result


def ocr_image(
    img: Image.Image,
    lang: str = "ara+eng",
    cancel_event: threading.Event | None = None,
    filter_garbage: bool = False,
) -> str:
    """Run offline Tesseract OCR on a Pillow image with per-process env & immediate cancellation."""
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

    def _extract_from(image_obj: Image.Image, psm: int) -> str:
        if filter_garbage:
            raw = _run_tesseract_file(
                tesseract,
                image_obj,
                lang,
                tessdata_dir,
                ["--oem", "3", "--psm", str(psm), "-c", "tessedit_create_tsv=1", "-c", "tessedit_create_txt=0"],
                ".tsv",
                cancel_event,
            )
            tsv_str = raw.decode("utf-8", errors="replace")
            line_confs = _parse_tsv_line_confidences(tsv_str)
            return filter_ocr_output("", line_confidences=line_confs)
        raw = _run_tesseract_file(
            tesseract,
            image_obj,
            lang,
            tessdata_dir,
            ["--oem", "3", "--psm", str(psm)],
            ".txt",
            cancel_event,
        )
        return raw.decode("utf-8", errors="replace")

    try:
        text = _extract_from(processed, 3)
        if not text.strip():
            check_cancelled(cancel_event)
            text = _extract_from(processed, 6)
        if not text.strip():
            check_cancelled(cancel_event)
            bw = processed.point(lambda v: 0 if v < 180 else 255, mode="1")
            try:
                text = _extract_from(bw, 6)
            finally:
                bw.close()
        if not text.strip() and max(processed.size) > 2000:
            check_cancelled(cancel_event)
            smaller = processed.resize(
                (max(1, processed.width // 2), max(1, processed.height // 2)),
                PilImage.Resampling.LANCZOS,
            )
            try:
                smaller_bw = smaller.point(lambda v: 0 if v < 180 else 255, mode="1")
                try:
                    text = _extract_from(smaller_bw, 6)
                finally:
                    smaller_bw.close()
            finally:
                smaller.close()
    finally:
        processed.close()

    check_cancelled(cancel_event)
    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    return "\n".join(line.rstrip() for line in normalized.splitlines()).strip()


def ocr_image_to_pdf_bytes(
    img: Image.Image,
    lang: str = "ara+eng",
    cancel_event: threading.Event | None = None,
) -> bytes:
    """Run offline Tesseract OCR returning a single-page searchable PDF byte stream (FEAT-04)."""
    import io
    import pymupdf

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

    # Prefer a tessdata dir that also contains pdf.ttf for native Tesseract PDF output
    langs = [part.strip() for part in lang.split("+") if part.strip()] or ["eng"]
    native_dir = tessdata_dir
    sys_tessdata = tesseract.parent / "tessdata"
    if not (native_dir / "pdf.ttf").is_file() and (sys_tessdata / "pdf.ttf").is_file():
        if all((sys_tessdata / f"{l}.traineddata").is_file() for l in langs):
            native_dir = sys_tessdata

    if (native_dir / "pdf.ttf").is_file():
        try:
            pdf_bytes = _run_tesseract_file(
                tesseract,
                img,
                lang,
                native_dir,
                ["--oem", "3", "--psm", "3", "-c", "tessedit_create_pdf=1", "-c", "tessedit_create_txt=0"],
                ".pdf",
                cancel_event,
            )
            if pdf_bytes:
                return pdf_bytes
        except ConversionError:
            pass

    # Deterministic offline fallback (works without pdf.ttf): embed image + invisible PDF text layer (render_mode=3)
    raw_tsv = _run_tesseract_file(
        tesseract,
        img,
        lang,
        tessdata_dir,
        ["--oem", "3", "--psm", "3", "-c", "tessedit_create_tsv=1", "-c", "tessedit_create_txt=0"],
        ".tsv",
        cancel_event,
    )
    tsv_text = raw_tsv.decode("utf-8", errors="replace")

    w_px, h_px = img.size
    dpi = 300.0
    page_w = w_px * (72.0 / dpi)
    page_h = h_px * (72.0 / dpi)
    sx = page_w / max(1.0, float(w_px))
    sy = page_h / max(1.0, float(h_px))

    buf = io.BytesIO()
    img.convert("RGB").save(buf, format="JPEG", quality=88, optimize=True)
    doc = pymupdf.open()
    try:
        page = doc.new_page(width=page_w, height=page_h)
        page.insert_image(pymupdf.Rect(0, 0, page_w, page_h), stream=buf.getvalue())
        for raw_line in tsv_text.splitlines()[1:]:
            parts = raw_line.split("\t")
            if len(parts) < 12:
                continue
            word = parts[11].strip()
            if not word:
                continue
            try:
                conf = float(parts[10])
                left = float(parts[6]) * sx
                top = float(parts[7]) * sy
                height = max(4.0, float(parts[9]) * sy)
            except ValueError:
                continue
            if conf < 0:
                continue
            page.insert_text(
                pymupdf.Point(left, top + height * 0.85),
                word,
                fontsize=max(4.0, height * 0.85),
                fontname="helv",
                render_mode=3,  # Invisible selectable text layer
            )
        return doc.tobytes(deflate=True)
    finally:
        doc.close()


def ocr_pdf_page(
    page: pymupdf.Page,
    lang: str = "ara+eng",
    dpi: int = 300,
    cancel_event: threading.Event | None = None,
    filter_garbage: bool = False,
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
        return ocr_image(img, lang=lang, cancel_event=cancel_event, filter_garbage=filter_garbage)
    finally:
        img.close()
