"""Lazy converter registry routing (src_fmt, dst_fmt) without importing heavy libs at startup."""

from __future__ import annotations

from app.core.converters.base import BaseConverter, ConversionError
from app.core.matrix import AUDIO_FORMATS, DOC_FORMATS, RASTER_IMAGE_FORMATS, VIDEO_FORMATS
from app.core.models import FileFormat

_DOC_SET = set(DOC_FORMATS)
_DOC_INPUT_SET = _DOC_SET | {FileFormat.EPUB}
_DATA_ONLY = {FileFormat.CSV, FileFormat.XLSX, FileFormat.JSON, FileFormat.XML}
_RASTER_SET = set(RASTER_IMAGE_FORMATS) | {FileFormat.HEIC, FileFormat.AVIF}
_VIDEO_SET = set(VIDEO_FORMATS)
_AUDIO_SET = set(AUDIO_FORMATS)

_INSTANCES: dict[str, BaseConverter] = {}


def _get_cached(kind: str) -> BaseConverter:
    conv = _INSTANCES.get(kind)
    if conv is not None:
        return conv
    if kind == "document":
        from app.core.converters.document import DocumentConverter

        conv = DocumentConverter()
    elif kind == "data":
        from app.core.converters.data import DataConverter

        conv = DataConverter()
    elif kind == "image":
        from app.core.converters.image import ImageConverter

        conv = ImageConverter()
    elif kind == "media":
        from app.core.converters.media import MediaConverter

        conv = MediaConverter()
    else:
        raise ConversionError(f"Unknown converter kind: {kind}")
    _INSTANCES[kind] = conv
    return conv


def get_converter(src_fmt: FileFormat, dst_fmt: FileFormat) -> BaseConverter:
    """Return the lazily instantiated BaseConverter for the given source and target formats."""
    if src_fmt in _VIDEO_SET or src_fmt in _AUDIO_SET or src_fmt == FileFormat.GIF:
        return _get_cached("media")
    if dst_fmt in _VIDEO_SET or dst_fmt in _AUDIO_SET:
        return _get_cached("media")

    if src_fmt == FileFormat.MD and dst_fmt in _DATA_ONLY:
        return _get_cached("data")
    if src_fmt in _DATA_ONLY:
        return _get_cached("data")

    if src_fmt == FileFormat.SVG:
        return _get_cached("image")

    if src_fmt in _RASTER_SET:
        if dst_fmt in (_DOC_SET - {FileFormat.PDF}):
            return _get_cached("document")
        return _get_cached("image")

    if src_fmt in _DOC_INPUT_SET:
        return _get_cached("document")

    raise ConversionError(f"No converter registered for {src_fmt.label} -> {dst_fmt.label}")
