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

ICO_STANDARD_SIZES = [(16, 16), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)]


def load_oriented_image(src: Path) -> tuple[Image.Image, bytes | None]:
    """Load an image with EXIF orientation applied and largest frame selected for ICO."""
    from PIL import Image as PilImage
    from PIL import ImageOps, UnidentifiedImageError

    validate_readable_file(src)
    try:
        with PilImage.open(src) as img:
            if getattr(img, "ico", None) is not None:
                largest = max(img.ico.sizes(), key=lambda wh: wh[0] * wh[1])
                frame = img.ico.getimage(largest).copy()
                return frame, img.info.get("icc_profile")

            icc = img.info.get("icc_profile")
            oriented = ImageOps.exif_transpose(img)
            oriented.load()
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


def save_images_to_pdf(images: list[Image.Image], dst_path: Path) -> None:
    """Embed one or more Pillow images losslessly into a PDF via PyMuPDF PNG streams."""
    import pymupdf

    pdf = pymupdf.open()
    try:
        for img in images:
            buf = io.BytesIO()
            rgb_or_rgba = img if img.mode in ("RGB", "RGBA", "L") else img.convert("RGBA")
            rgb_or_rgba.save(buf, format="PNG")
            png_bytes = buf.getvalue()
            rect = pymupdf.Rect(0, 0, float(rgb_or_rgba.width), float(rgb_or_rgba.height))
            page = pdf.new_page(width=rect.width, height=rect.height)
            page.insert_image(rect, stream=png_bytes)
        pdf.save(str(dst_path), deflate=True)
    finally:
        pdf.close()


def _jpeg_save_kwargs(options: ConversionOptions, icc: bytes | None) -> dict[str, object]:
    if options.quality_preset == QualityPreset.COMPACT:
        kwargs: dict[str, object] = {"quality": 70, "optimize": True, "progressive": True}
    elif options.quality_preset == QualityPreset.BALANCED:
        kwargs = {"quality": 84, "optimize": True}
    else:
        kwargs = {"quality": options.jpg_quality, "subsampling": 0}
    if icc:
        kwargs["icc_profile"] = icc
    return kwargs


def _webp_save_kwargs(options: ConversionOptions, icc: bytes | None) -> dict[str, object]:
    if options.quality_preset == QualityPreset.COMPACT:
        kwargs: dict[str, object] = {"lossless": False, "quality": 70, "method": 6}
    elif options.quality_preset == QualityPreset.BALANCED:
        kwargs = {"lossless": False, "quality": 84, "method": 5}
    else:
        kwargs = {"lossless": options.webp_lossless or True, "quality": 95}
    if icc:
        kwargs["icc_profile"] = icc
    return kwargs


class ImageConverter(BaseConverter):
    """Handles all raster image conversions, smart resize/compress, and Image->PDF packaging."""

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

        needs_transform = options.resize_enabled or options.quality_preset != QualityPreset.ORIGINAL
        if src_fmt == dst_fmt and not needs_transform:
            validate_readable_file(src)
            with atomic_output_path(dst) as tmp:
                shutil.copy2(src, tmp)
            if progress_cb:
                progress_cb(100, "Done")
            return [dst]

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
                    save_images_to_pdf([img], tmp)
                elif dst_fmt in (FileFormat.JPG, FileFormat.JPEG):
                    rgb = composite_rgb_white(img)
                    rgb.save(tmp, format="JPEG", **_jpeg_save_kwargs(options, icc))
                elif dst_fmt == FileFormat.PNG:
                    kwargs: dict[str, object] = {"optimize": True}
                    if options.quality_preset != QualityPreset.ORIGINAL:
                        kwargs["compress_level"] = 9
                    if icc:
                        kwargs["icc_profile"] = icc
                    img.save(tmp, format="PNG", **kwargs)
                elif dst_fmt == FileFormat.WEBP:
                    img.save(tmp, format="WEBP", **_webp_save_kwargs(options, icc))
                elif dst_fmt == FileFormat.BMP:
                    out_im = img if img.mode in ("RGB", "RGBA", "L") else img.convert("RGBA")
                    out_im.save(tmp, format="BMP")
                elif dst_fmt == FileFormat.TIFF:
                    kwargs = {"compression": "tiff_deflate"}
                    if icc:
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
