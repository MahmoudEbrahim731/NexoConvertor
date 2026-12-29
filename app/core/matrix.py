"""Authoritative Single-File Conversion Matrix & Multi-File Merge Target Resolver."""

from __future__ import annotations

from app.core.models import ExecutionMode, FileFormat, FormatCategory

DOC_FORMATS: tuple[FileFormat, ...] = (
    FileFormat.PDF,
    FileFormat.DOCX,
    FileFormat.MD,
    FileFormat.TXT,
    FileFormat.HTML,
    FileFormat.RTF,
)

DATA_FORMATS: tuple[FileFormat, ...] = (
    FileFormat.CSV,
    FileFormat.XLSX,
    FileFormat.JSON,
    FileFormat.XML,
    FileFormat.MD,
)

RASTER_IMAGE_FORMATS: tuple[FileFormat, ...] = (
    FileFormat.PNG,
    FileFormat.JPG,
    FileFormat.JPEG,
    FileFormat.WEBP,
    FileFormat.BMP,
    FileFormat.TIFF,
    FileFormat.ICO,
)

IMAGE_FORMATS: tuple[FileFormat, ...] = RASTER_IMAGE_FORMATS + (FileFormat.PDF,)

VIDEO_FORMATS: tuple[FileFormat, ...] = (
    FileFormat.MP4,
    FileFormat.MKV,
    FileFormat.MOV,
    FileFormat.AVI,
)

AUDIO_FORMATS: tuple[FileFormat, ...] = (
    FileFormat.MP3,
    FileFormat.WAV,
    FileFormat.FLAC,
    FileFormat.OGG,
)

MEDIA_FORMATS: tuple[FileFormat, ...] = VIDEO_FORMATS + (FileFormat.GIF,) + AUDIO_FORMATS

_DOC_SET = set(DOC_FORMATS)
_DOC_INPUT_SET = _DOC_SET | {FileFormat.EPUB}
_DATA_SET = set(DATA_FORMATS)
_RASTER_SET = set(RASTER_IMAGE_FORMATS)
_RASTER_INPUT_SET = _RASTER_SET | {FileFormat.HEIC, FileFormat.AVIF}
_IMAGE_INPUT_SET = _RASTER_INPUT_SET | {FileFormat.SVG}
_VIDEO_SET = set(VIDEO_FORMATS)
_AUDIO_SET = set(AUDIO_FORMATS)

SAME_FORMAT_OPTIMIZABLE: frozenset[FileFormat] = frozenset(
    {
        FileFormat.PDF,
        FileFormat.PNG,
        FileFormat.JPG,
        FileFormat.JPEG,
        FileFormat.WEBP,
        FileFormat.BMP,
        FileFormat.TIFF,
        FileFormat.MP4,
        FileFormat.MKV,
        FileFormat.MOV,
        FileFormat.AVI,
        FileFormat.MP3,
        FileFormat.OGG,
    }
)


def _build_single_targets() -> dict[FileFormat, list[FileFormat]]:
    targets: dict[FileFormat, list[FileFormat]] = {}

    for fmt in DOC_FORMATS:
        t = [f for f in DOC_FORMATS if f != fmt]
        if fmt == FileFormat.PDF:
            t.extend(f for f in RASTER_IMAGE_FORMATS if f != FileFormat.ICO)
        if fmt == FileFormat.MD:
            t.extend([FileFormat.CSV, FileFormat.XLSX, FileFormat.JSON, FileFormat.XML])
        targets[fmt] = t

    targets[FileFormat.EPUB] = [
        FileFormat.PDF,
        FileFormat.MD,
        FileFormat.TXT,
        FileFormat.HTML,
        FileFormat.DOCX,
    ]

    for fmt in (FileFormat.CSV, FileFormat.XLSX, FileFormat.JSON, FileFormat.XML):
        t = [f for f in DATA_FORMATS if f != fmt]
        t.extend([FileFormat.HTML, FileFormat.TXT, FileFormat.PDF])
        targets[fmt] = t

    for fmt in RASTER_IMAGE_FORMATS:
        t = [f for f in IMAGE_FORMATS if f != fmt]
        t.extend([FileFormat.GIF, FileFormat.MD, FileFormat.TXT, FileFormat.DOCX, FileFormat.HTML, FileFormat.RTF])
        targets[fmt] = t

    for fmt in (FileFormat.HEIC, FileFormat.AVIF):
        t = list(IMAGE_FORMATS)
        t.extend([FileFormat.GIF, FileFormat.MD, FileFormat.TXT, FileFormat.DOCX, FileFormat.HTML, FileFormat.RTF])
        targets[fmt] = t

    targets[FileFormat.SVG] = [
        FileFormat.PNG,
        FileFormat.JPG,
        FileFormat.WEBP,
        FileFormat.PDF,
    ]

    for fmt in VIDEO_FORMATS:
        t = [f for f in VIDEO_FORMATS if f != fmt]
        t.append(FileFormat.GIF)
        t.extend(AUDIO_FORMATS)
        targets[fmt] = t

    targets[FileFormat.GIF] = [
        FileFormat.MP4,
        FileFormat.MKV,
        FileFormat.MOV,
        FileFormat.AVI,
        FileFormat.PNG,
        FileFormat.JPG,
        FileFormat.WEBP,
        FileFormat.TIFF,
        FileFormat.PDF,
    ]

    for fmt in AUDIO_FORMATS:
        targets[fmt] = [f for f in AUDIO_FORMATS if f != fmt]

    return targets


SINGLE_TARGETS: dict[FileFormat, list[FileFormat]] = _build_single_targets()


def get_category(fmt: FileFormat) -> FormatCategory:
    if fmt in _DOC_INPUT_SET:
        return FormatCategory.DOCUMENT
    if fmt in _DATA_SET:
        return FormatCategory.DATA
    if fmt in _IMAGE_INPUT_SET:
        return FormatCategory.IMAGE
    return FormatCategory.MEDIA


def get_valid_single_targets(
    formats: list[FileFormat],
    include_same_format: bool = False,
) -> list[FileFormat]:
    """Return valid target formats for Convert Separately mode given queued source formats."""
    if not formats:
        return []

    unique = list(dict.fromkeys(formats))
    if len(unique) == 1:
        targets = list(SINGLE_TARGETS.get(unique[0], []))
        if include_same_format and unique[0] in SAME_FORMAT_OPTIMIZABLE and unique[0] not in targets:
            targets.append(unique[0])
        return targets

    # Mixed queue: allow targets reachable by every file (including pass-through if already in target format)
    allowed_sets = [set(SINGLE_TARGETS.get(f, [])) | {f} for f in unique]
    common = set.intersection(*allowed_sets)
    ordered = [f for f in FileFormat if f in common]
    return ordered


def get_valid_merge_targets(formats: list[FileFormat]) -> list[FileFormat]:
    """Return valid single-file merge targets for a homogeneous or heterogeneous queue."""
    if not formats:
        return []

    fset = set(formats)
    result: list[FileFormat] = []

    def _add(*items: FileFormat) -> None:
        for item in items:
            if item not in result:
                result.append(item)

    # Pure or mixed Documents + Data -> Document/Text targets
    if fset <= (_DOC_INPUT_SET | _DATA_SET):
        _add(
            FileFormat.MD,
            FileFormat.PDF,
            FileFormat.DOCX,
            FileFormat.HTML,
            FileFormat.TXT,
            FileFormat.RTF,
        )

    # Pure Data -> Multi-sheet XLSX and unified tabular outputs
    if fset <= _DATA_SET:
        # Prioritize XLSX first when merging data files
        prioritized = [
            FileFormat.XLSX,
            FileFormat.CSV,
            FileFormat.JSON,
            FileFormat.XML,
            FileFormat.MD,
            FileFormat.PDF,
            FileFormat.HTML,
            FileFormat.TXT,
        ]
        result = []
        _add(*prioritized)

    # Pure Raster Images -> Multi-page PDF, OCR Document outputs, TIFF, animated GIF
    # (ICO excluded from multi-image merge: single-icon target only; FIX-14)
    if fset <= _RASTER_INPUT_SET:
        _add(
            FileFormat.PDF,
            FileFormat.MD,
            FileFormat.TXT,
            FileFormat.DOCX,
            FileFormat.HTML,
            FileFormat.RTF,
            FileFormat.TIFF,
            FileFormat.GIF,
        )

    # Mixed Documents + Images (+ Data) -> Unified PDF or OCR-backed Document outputs
    if fset <= (_DOC_INPUT_SET | _DATA_SET | _RASTER_INPUT_SET):
        _add(
            FileFormat.PDF,
            FileFormat.MD,
            FileFormat.TXT,
            FileFormat.DOCX,
            FileFormat.HTML,
            FileFormat.RTF,
        )

    # Pure Video -> Unified Video / GIF / Audio
    if fset <= _VIDEO_SET:
        _add(*VIDEO_FORMATS, FileFormat.GIF, *AUDIO_FORMATS)

    # Pure Audio -> Unified Audio
    if fset <= _AUDIO_SET:
        _add(*AUDIO_FORMATS)

    return result


def requires_ffmpeg(
    sources: list[FileFormat],
    target: FileFormat,
    mode: ExecutionMode,
) -> bool:
    """Return True if executing this job requires the offline FFmpeg binary."""
    if target in _VIDEO_SET or target in _AUDIO_SET:
        return True
    if any(s in _VIDEO_SET or s in _AUDIO_SET for s in sources):
        return True
    if target == FileFormat.GIF and any(s in _VIDEO_SET for s in sources):
        return True
    if mode == ExecutionMode.MERGE and target == FileFormat.GIF and any(s in _VIDEO_SET for s in sources):
        return True
    return False
