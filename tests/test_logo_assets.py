"""Verify NexoConvertor brand assets (128x128 logo.png and 7-frame transparent logo.ico)."""

from __future__ import annotations

from PIL import Image
from PySide6.QtGui import QPixmap

from app.config import get_asset_path


def test_logo_png_is_crisp_transparent_128px(qapp_session) -> None:
    png_path = get_asset_path("logo.png")
    assert png_path.is_file()
    with Image.open(png_path) as img:
        rgba = img.convert("RGBA")
        assert rgba.size == (128, 128)
        w, h = rgba.size
        assert rgba.getpixel((0, 0))[3] == 0
        assert rgba.getpixel((w - 1, 0))[3] == 0
        assert rgba.getpixel((0, h - 1))[3] == 0
        assert rgba.getpixel((w - 1, h - 1))[3] == 0
    pix = QPixmap(str(png_path))
    assert not pix.isNull()
    assert pix.width() == 128 and pix.height() == 128


def test_logo_ico_has_seven_transparent_frames() -> None:
    ico_path = get_asset_path("logo.ico")
    assert ico_path.is_file()
    expected = [(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)]
    with Image.open(ico_path) as ico:
        assert sorted(ico.ico.sizes()) == expected
        for sz in expected:
            frame = ico.ico.getimage(sz).convert("RGBA")
            w, h = frame.size
            assert frame.getpixel((0, 0))[3] == 0
            assert frame.getpixel((w - 1, 0))[3] == 0
            assert frame.getpixel((0, h - 1))[3] == 0
            assert frame.getpixel((w - 1, h - 1))[3] == 0
