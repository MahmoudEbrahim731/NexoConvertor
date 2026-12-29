"""Logo asset pipeline for NexoConvertor using app/assets/logo_source.png.

Generates:
    - app/assets/logo.ico  (7-frame Windows icon: 16, 24, 32, 48, 64, 128, 256 px, RGBA transparent)
    - app/assets/logo.png  (128x128 crisp RGBA PNG for the high-DPI top header bar)
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image

ICO_SIZES: tuple[int, ...] = (16, 24, 32, 48, 64, 128, 256)
HEADER_PNG_SIZE = 128


def _load_square_rgba(source_path: Path) -> Image.Image:
    if not source_path.is_file():
        raise FileNotFoundError(f"Missing logo source image: {source_path}")
    with Image.open(source_path) as raw:
        img = raw.convert("RGBA")
        if img.width == img.height:
            return img
        side = max(img.width, img.height)
        canvas = Image.new("RGBA", (side, side), (0, 0, 0, 0))
        canvas.paste(img, ((side - img.width) // 2, (side - img.height) // 2), img)
        return canvas


def _resize_crisp_rgba(source: Image.Image, size: int) -> Image.Image:
    """Downsample RGBA image with Lanczos and clean tiny <=2 alpha ringing at transparent edges."""
    resized = source.resize((size, size), Image.Resampling.LANCZOS)
    r, g, b, a = resized.split()
    a = a.point(lambda v: 0 if v <= 2 else v)
    return Image.merge("RGBA", (r, g, b, a))


def generate_assets(project_root: Path | None = None) -> tuple[Path, Path]:
    """Generate app/assets/logo.ico and app/assets/logo.png from app/assets/logo_source.png."""
    root = project_root or Path(__file__).resolve().parent.parent
    assets_dir = root / "app" / "assets"
    assets_dir.mkdir(parents=True, exist_ok=True)

    source_path = assets_dir / "logo_source.png"
    ico_path = assets_dir / "logo.ico"
    png_path = assets_dir / "logo.png"

    source = _load_square_rgba(source_path)

    # 128x128 transparent header PNG
    header_img = _resize_crisp_rgba(source, HEADER_PNG_SIZE)
    header_img.save(png_path, format="PNG", optimize=True)

    # 7-frame Windows ICO (largest first for clean container encoding)
    ordered_sizes = sorted(ICO_SIZES, reverse=True)
    frames = [_resize_crisp_rgba(source, size) for size in ordered_sizes]
    frames[0].save(
        ico_path,
        format="ICO",
        append_images=frames[1:],
        sizes=[(s, s) for s in ordered_sizes],
    )
    return png_path, ico_path


def main() -> int:
    png_path, ico_path = generate_assets()
    with Image.open(png_path) as png_img:
        png_info = (png_img.size, png_img.mode)
    with Image.open(ico_path) as ico_img:
        verified_sizes = sorted(ico_img.ico.sizes())

    print(f"Generated PNG: {png_path} ({png_path.stat().st_size:,} bytes, {png_info})")
    print(f"Generated ICO: {ico_path} ({ico_path.stat().st_size:,} bytes)")
    print(f"Verified ICO frames: {verified_sizes}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
