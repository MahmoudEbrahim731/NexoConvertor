"""Lossless & Smart-Resize Raster Image converter (PNG, JPG/JPEG, WEBP, BMP, TIFF, ICO, PDF, GIF)."""

from __future__ import annotations

import gc
import io
import shutil
import threading
from pathlib import Path
from typing import TYPE_CHECKING

from app.core.converters.base import (
    BaseConverter,
    ConversionError,
    ProgressCallback,
    atomic_output_path,
    check_cancelled,
    validate_readable_file,
)
from app.core.models import ConversionOptions, FileFormat, QualityPreset, ResizeUnit

if TYPE_CHECKING:
    from PIL import Image

ICO_STANDARD_SIZES = [(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)]
_HEIF_REGISTERED = False


def _ensure_heif_registered() -> None:
    """Lazily register pillow-heif opener for HEIC/HEIF/AVIF support (FEAT-10)."""
    global _HEIF_REGISTERED
    if _HEIF_REGISTERED:
        return
    try:
        import pillow_heif

        pillow_heif.register_heif_opener()
    except ImportError:
        pass
    _HEIF_REGISTERED = True


def _normalize_color_mode(img: Image.Image, icc: bytes | None = None) -> Image.Image:
    """Handle 16-bit grayscale (I;16 -> 8-bit L) and CMYK -> sRGB via ICC profile (FIX-12)."""
    if img.mode in ("I;16", "I;16L", "I;16B", "I"):
        return img.point(lambda v: v * (1.0 / 256.0)).convert("L")
    if img.mode == "CMYK":
        try:
            from PIL import ImageCms

            srgb = ImageCms.createProfile("sRGB")
            if icc:
                src_prof = ImageCms.ImageCmsProfile(io.BytesIO(icc))
                return ImageCms.profileToProfile(img, src_prof, srgb, outputMode="RGB")
        except Exception:
            pass
        return img.convert("RGB")
    return img


def _render_svg_to_pillow(src: Path, options: ConversionOptions) -> Image.Image:
    """Render SVG vector artwork to a crisp RGBA Pillow Image via PySide6.QtSvg (FEAT-10)."""
    import sys

    from PIL import Image as PilImage
    from PySide6.QtCore import QRectF
    from PySide6.QtGui import QGuiApplication, QImage, QPainter
    from PySide6.QtSvg import QSvgRenderer

    validate_readable_file(src)
    if QGuiApplication.instance() is None:
        QGuiApplication(sys.argv[:1])

    renderer = QSvgRenderer(str(src))
    if not renderer.isValid():
        raise ConversionError(f"'{src.name}' is corrupted or not a valid SVG file.")

    default_sz = renderer.defaultSize()
    base_w = max(1, default_sz.width() or 512)
    base_h = max(1, default_sz.height() or 512)
    scale = 2 if max(base_w, base_h) < 1024 else 1
    out_w = base_w * scale
    out_h = base_h * scale

    qimg = QImage(out_w, out_h, QImage.Format.Format_RGBA8888)
    qimg.fill(0)
    painter = QPainter(qimg)
    try:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        renderer.render(painter, QRectF(0, 0, out_w, out_h))
    finally:
        painter.end()

    ptr = qimg.constBits()
    raw = bytes(ptr[: qimg.sizeInBytes()])
    pil_im = PilImage.frombytes("RGBA", (out_w, out_h), raw, "raw", "RGBA", qimg.bytesPerLine(), 1)
    resized = resize_image_smart(pil_im, options)
    if resized is not pil_im:
        pil_im.close()
        return resized
    return pil_im


def load_oriented_image(src: Path) -> tuple[Image.Image, bytes | None]:
    """Load an image with EXIF orientation applied, color normalization, and largest ICO frame."""
    from PIL import Image as PilImage
    from PIL import ImageOps, UnidentifiedImageError

    validate_readable_file(src)
    _ensure_heif_registered()
    try:
        with PilImage.open(src) as img:
            if getattr(img, "ico", None) is not None:
                largest = max(img.ico.sizes(), key=lambda wh: wh[0] * wh[1])
                frame = img.ico.getimage(largest).copy()
                return frame, img.info.get("icc_profile")

            icc = img.info.get("icc_profile")
            oriented = ImageOps.exif_transpose(img)
            oriented.load()
            normalized = _normalize_color_mode(oriented, icc)
            if normalized is not oriented:
                return normalized, None
            return oriented.copy(), icc
    except (UnidentifiedImageError, OSError, ValueError) as exc:
        raise ConversionError(f"'{src.name}' is corrupted or not a supported image file.") from exc


def resize_image_smart(img: Image.Image, options: ConversionOptions) -> Image.Image:
    """Optionally resize an image using Pillow LANCZOS while respecting Lock Aspect Ratio."""
    if not options.resize_enabled:
        return img

    from PIL import Image as PilImage

    w, h = img.size
    if w <= 0 or h <= 0:
        return img

    if options.resize_unit == ResizeUnit.PERCENT:
        pct = max(5, min(400, int(options.resize_percent)))
        if pct == 100:
            return img
        new_w = max(1, round(w * pct / 100.0))
        new_h = max(1, round(h * pct / 100.0))
        return img.resize((new_w, new_h), PilImage.Resampling.LANCZOS)

    target_w = max(0, int(options.resize_width))
    target_h = max(0, int(options.resize_height))
    if target_w == 0 and target_h == 0:
        return img

    if options.lock_aspect_ratio:
        if target_w > 0 and target_h > 0:
            ratio = min(target_w / w, target_h / h)
            new_w = max(1, round(w * ratio))
            new_h = max(1, round(h * ratio))
        elif target_w > 0:
            ratio = target_w / w
            new_w = target_w
            new_h = max(1, round(h * ratio))
        else:
            ratio = target_h / h
            new_w = max(1, round(w * ratio))
            new_h = target_h
    else:
        new_w = target_w if target_w > 0 else w
        new_h = target_h if target_h > 0 else h

    if (new_w, new_h) == (w, h):
        return img
    return img.resize((new_w, new_h), PilImage.Resampling.LANCZOS)


def composite_rgb_white(img: Image.Image) -> Image.Image:
    """Flatten alpha transparency cleanly onto pure white #FFFFFF for RGB-only targets (JPEG)."""
    from PIL import Image as PilImage

    if img.mode in ("RGBA", "LA") or (img.mode == "P" and "transparency" in img.info):
        rgba = img.convert("RGBA")
        bg = PilImage.new("RGBA", rgba.size, (255, 255, 255, 255))
        bg.alpha_composite(rgba)
        return bg.convert("RGB")
    if img.mode != "RGB":
        return img.convert("RGB")
    return img


def pad_to_square_rgba(img: Image.Image) -> Image.Image:
    """Center an image on a transparent square canvas without stretching aspect ratio."""
    from PIL import Image as PilImage

    rgba = img.convert("RGBA")
    side = max(rgba.width, rgba.height)
    if rgba.width == rgba.height:
        return rgba
    canvas = PilImage.new("RGBA", (side, side), (0, 0, 0, 0))
    canvas.alpha_composite(rgba, ((side - rgba.width) // 2, (side - rgba.height) // 2))
    return canvas


def save_images_to_pdf(
    images: list[Image.Image],
    dst_path: Path,
    options: ConversionOptions | None = None,
) -> None:
    """Embed images into a PDF with proper DPI/A4 page scaling and optional JPEG compression (FIX-13)."""
    import pymupdf

    opts = options or ConversionOptions()
    use_jpeg_preset = (
        opts.quality_preset in (QualityPreset.BALANCED, QualityPreset.COMPACT)
        or opts.image_quality_override > 0
    )
    jpeg_q = (
        opts.image_quality_override
        if 1 <= opts.image_quality_override <= 100
        else (72 if opts.quality_preset == QualityPreset.COMPACT else 85)
    )

    pdf = pymupdf.open()
    try:
        for img in images:
            dpi_info = img.info.get("dpi")
            if isinstance(dpi_info, (tuple, list)) and len(dpi_info) >= 2 and dpi_info[0] and dpi_info[1]:
                dpi_x = max(72.0, min(600.0, float(dpi_info[0])))
                dpi_y = max(72.0, min(600.0, float(dpi_info[1])))
                page_w = img.width * (72.0 / dpi_x)
                page_h = img.height * (72.0 / dpi_y)
            else:
                page_w = float(img.width)
                page_h = float(img.height)

            # Cap oversized raw camera photos to A4 bounds while preserving aspect ratio
            max_w, max_h = (842.0, 595.0) if page_w > page_h else (595.0, 842.0)
            if page_w > max_w or page_h > max_h:
                scale = min(max_w / page_w, max_h / page_h)
                page_w *= scale
                page_h *= scale

            has_alpha = img.mode in ("RGBA", "LA") or (img.mode == "P" and "transparency" in img.info)
            buf = io.BytesIO()
            if use_jpeg_preset and not has_alpha:
                rgb = img if img.mode == "RGB" else img.convert("RGB")
                rgb.save(buf, format="JPEG", quality=jpeg_q, optimize=True)
            else:
                rgb_or_rgba = img if img.mode in ("RGB", "RGBA", "L") else img.convert("RGBA")
                rgb_or_rgba.save(buf, format="PNG")
            stream_bytes = buf.getvalue()
            rect = pymupdf.Rect(0, 0, page_w, page_h)
            page = pdf.new_page(width=page_w, height=page_h)
            page.insert_image(rect, stream=stream_bytes)
        pdf.save(str(dst_path), deflate=True)
    finally:
        pdf.close()


def _jpeg_save_kwargs(options: ConversionOptions, icc: bytes | None) -> dict[str, object]:
    if 1 <= options.image_quality_override <= 100:
        kwargs: dict[str, object] = {"quality": options.image_quality_override, "optimize": True}
    elif options.quality_preset == QualityPreset.COMPACT:
        kwargs = {"quality": 70, "optimize": True, "progressive": True}
    elif options.quality_preset == QualityPreset.BALANCED:
        kwargs = {"quality": 84, "optimize": True}
    else:
        kwargs = {"quality": options.jpg_quality, "subsampling": 0}
    if icc and not options.image_strip_exif:
        kwargs["icc_profile"] = icc
    return kwargs


def _webp_save_kwargs(
    options: ConversionOptions,
    icc: bytes | None,
    src_fmt: FileFormat | None = None,
) -> dict[str, object]:
    """Compute WebP save kwargs honoring webp_lossless & source format (FIX-15, FEAT-07)."""
    if 1 <= options.image_quality_override <= 100:
        kwargs: dict[str, object] = {"lossless": False, "quality": options.image_quality_override, "method": 5}
    elif options.quality_preset == QualityPreset.COMPACT:
        kwargs = {"lossless": False, "quality": 70, "method": 6}
    elif options.quality_preset == QualityPreset.BALANCED:
        kwargs = {"lossless": False, "quality": 84, "method": 5}
    else:
        if options.webp_lossless:
            kwargs = {"lossless": True, "quality": 95}
        elif src_fmt in (FileFormat.JPG, FileFormat.JPEG):
            kwargs = {"lossless": False, "quality": 92, "method": 5}
        else:
            kwargs = {"lossless": True, "quality": 95}
    if icc and not options.image_strip_exif:
        kwargs["icc_profile"] = icc
    return kwargs


def _convert_animated_frames(
    src: Path,
    tmp: Path,
    dst_fmt: FileFormat,
    options: ConversionOptions,
    icc: bytes | None,
    src_fmt: FileFormat,
) -> bool:
    """Preserve all animation frames for multi-frame GIF/WEBP/TIFF conversions (FIX-12)."""
    from PIL import Image as PilImage
    from PIL import ImageSequence

    if dst_fmt not in (FileFormat.GIF, FileFormat.WEBP, FileFormat.TIFF):
        return False
    _ensure_heif_registered()
    with PilImage.open(src) as anim:
        n_frames = getattr(anim, "n_frames", 1)
        if n_frames <= 1:
            return False
        durations: list[int] = []
        frames: list[PilImage.Image] = []
        loop = int(anim.info.get("loop", 0))
        for frame in ImageSequence.Iterator(anim):
            durations.append(int(frame.info.get("duration", 100)))
            f_copy = frame.convert("RGBA")
            resized = resize_image_smart(f_copy, options)
            if resized is not f_copy:
                f_copy.close()
                f_copy = resized
            frames.append(f_copy)

    try:
        if dst_fmt == FileFormat.GIF:
            frames[0].save(
                tmp,
                format="GIF",
                save_all=True,
                append_images=frames[1:],
                duration=durations,
                loop=loop,
                disposal=2,
            )
        elif dst_fmt == FileFormat.WEBP:
            wk = _webp_save_kwargs(options, icc, src_fmt=src_fmt)
            frames[0].save(
                tmp,
                format="WEBP",
                save_all=True,
                append_images=frames[1:],
                duration=durations,
                loop=loop,
                **wk,
            )
        elif dst_fmt == FileFormat.TIFF:
            frames[0].save(
                tmp,
                format="TIFF",
                save_all=True,
                append_images=frames[1:],
                compression="tiff_deflate",
            )
    finally:
        for f in frames:
            f.close()
    return True


class ImageConverter(BaseConverter):
    """Handles all raster & SVG image conversions, smart resize/compress, and Image->PDF packaging."""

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
        from PIL import Image as PilImage

        check_cancelled(cancel_event)
        if progress_cb:
            progress_cb(15, f"Loading {src.name}...")

        needs_transform = (
            options.resize_enabled
            or options.quality_preset != QualityPreset.ORIGINAL
            or options.image_strip_exif
            or options.image_quality_override > 0
            or options.png_quantize_8bit
        )
        if src_fmt == dst_fmt and not needs_transform:
            validate_readable_file(src)
            with atomic_output_path(dst) as tmp:
                shutil.copy2(src, tmp)
            if progress_cb:
                progress_cb(100, "Done")
            return [dst]

        # Multi-frame animated GIF/WEBP/TIFF preservation (FIX-12)
        if src_fmt in (FileFormat.GIF, FileFormat.WEBP, FileFormat.TIFF) and dst_fmt in (
            FileFormat.GIF,
            FileFormat.WEBP,
            FileFormat.TIFF,
        ):
            with atomic_output_path(dst) as tmp:
                if _convert_animated_frames(src, tmp, dst_fmt, options, None, src_fmt):
                    if progress_cb:
                        progress_cb(100, "Done")
                    return [dst]

        if src_fmt == FileFormat.SVG:
            img = _render_svg_to_pillow(src, options)
            icc = None
        else:
            raw_img, icc = load_oriented_image(src)
            img = resize_image_smart(raw_img, options)
            if img is not raw_img:
                raw_img.close()

        check_cancelled(cancel_event)
        if progress_cb:
            progress_cb(60, f"Encoding {dst_fmt.label}...")

        try:
            with atomic_output_path(dst) as tmp:
                if dst_fmt == FileFormat.PDF:
                    save_images_to_pdf([img], tmp, options=options)
                elif dst_fmt in (FileFormat.JPG, FileFormat.JPEG):
                    rgb = composite_rgb_white(img)
                    rgb.save(tmp, format="JPEG", **_jpeg_save_kwargs(options, icc))
                elif dst_fmt == FileFormat.PNG:
                    kwargs: dict[str, object] = {"optimize": True}
                    if options.quality_preset != QualityPreset.ORIGINAL:
                        kwargs["compress_level"] = 9
                    if icc and not options.image_strip_exif:
                        kwargs["icc_profile"] = icc
                    out_png = img
                    if options.png_quantize_8bit:
                        out_png = img.convert("RGBA").quantize(colors=256, method=PilImage.Quantize.FASTOCTREE)
                    out_png.save(tmp, format="PNG", **kwargs)
                    if out_png is not img:
                        out_png.close()
                elif dst_fmt == FileFormat.WEBP:
                    img.save(tmp, format="WEBP", **_webp_save_kwargs(options, icc, src_fmt=src_fmt))
                elif dst_fmt == FileFormat.BMP:
                    # FIX-12: Composite RGBA/transparent images onto white for universal BMP viewer support
                    out_im = composite_rgb_white(img) if img.mode in ("RGBA", "LA", "P") else (
                        img if img.mode in ("RGB", "L") else img.convert("RGB")
                    )
                    out_im.save(tmp, format="BMP")
                elif dst_fmt == FileFormat.TIFF:
                    kwargs = {"compression": "tiff_deflate"}
                    if icc and not options.image_strip_exif:
                        kwargs["icc_profile"] = icc
                    img.save(tmp, format="TIFF", **kwargs)
                elif dst_fmt == FileFormat.ICO:
                    sq = pad_to_square_rgba(img)
                    frames = [sq.resize(sz, PilImage.Resampling.LANCZOS) for sz in reversed(ICO_STANDARD_SIZES)]
                    frames[0].save(
                        tmp,
                        format="ICO",
                        append_images=frames[1:],
                        sizes=list(reversed(ICO_STANDARD_SIZES)),
                    )
                elif dst_fmt == FileFormat.GIF:
                    img.convert("RGBA").save(tmp, format="GIF")
                else:
                    raise ConversionError(f"Unsupported image target format: {dst_fmt.label}")
        finally:
            img.close()
            if src.stat().st_size > 5 * 1024 * 1024:
                gc.collect()

        if progress_cb:
            progress_cb(100, "Done")
        return [dst]
