"""Domain models, format enums, quality/resize options, and Fidelity Report badge formatter."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path


class FormatCategory(Enum):
    DOCUMENT = "Documents"
    DATA = "Data"
    IMAGE = "Images"
    MEDIA = "Media"


class FileFormat(Enum):
    # Documents
    PDF = "pdf"
    DOCX = "docx"
    MD = "md"
    TXT = "txt"
    HTML = "html"
    RTF = "rtf"
    EPUB = "epub"
    # Data
    CSV = "csv"
    XLSX = "xlsx"
    JSON = "json"
    XML = "xml"
    # Images
    PNG = "png"
    JPG = "jpg"
    JPEG = "jpeg"
    WEBP = "webp"
    BMP = "bmp"
    TIFF = "tiff"
    ICO = "ico"
    HEIC = "heic"
    AVIF = "avif"
    SVG = "svg"
    # Media
    MP4 = "mp4"
    MKV = "mkv"
    MOV = "mov"
    AVI = "avi"
    GIF = "gif"
    MP3 = "mp3"
    WAV = "wav"
    FLAC = "flac"
    OGG = "ogg"

    @property
    def extension(self) -> str:
        return f".{self.value}"

    @property
    def label(self) -> str:
        return self.value.upper()

    @classmethod
    def from_path(cls, path: Path | str) -> FileFormat | None:
        ext = Path(path).suffix.lower().lstrip(".")
        aliases = {
            "htm": "html",
            "tif": "tiff",
            "markdown": "md",
            "mdown": "md",
            "heif": "heic",
        }
        normalized = aliases.get(ext, ext)
        for member in cls:
            if member.value == normalized:
                return member
        return None


class ExecutionMode(Enum):
    SEPARATE = "separate"
    MERGE = "merge"


class ItemStatus(Enum):
    PENDING = "Pending"
    RUNNING = "Converting"
    DONE = "Done"
    FAILED = "Failed"
    CANCELLED = "Cancelled"


class OcrLanguage(Enum):
    ARA_ENG = "ara+eng"
    ARA = "ara"
    ENG = "eng"

    @property
    def label(self) -> str:
        return {
            OcrLanguage.ARA_ENG: "Arabic + English",
            OcrLanguage.ARA: "Arabic",
            OcrLanguage.ENG: "English",
        }[self]


class QualityPreset(Enum):
    ORIGINAL = "original"
    BALANCED = "balanced"
    COMPACT = "compact"

    @property
    def label(self) -> str:
        return {
            QualityPreset.ORIGINAL: "Original (Lossless)",
            QualityPreset.BALANCED: "Balanced (High Quality, Smaller Size)",
            QualityPreset.COMPACT: "Compact (Web/Email)",
        }[self]


class ResizeUnit(Enum):
    PIXELS = "px"
    PERCENT = "percent"


class VideoResolution(Enum):
    ORIGINAL = "original"
    P1080 = "1080p"
    P720 = "720p"

    @property
    def label(self) -> str:
        return {
            VideoResolution.ORIGINAL: "Original",
            VideoResolution.P1080: "1080p (Full HD)",
            VideoResolution.P720: "720p (HD)",
        }[self]


@dataclass(slots=True)
class ConversionOptions:
    include_source_headers: bool = False
    csv_utf8_bom: bool = True
    pdf_render_dpi: int = 300
    jpg_quality: int = 95
    webp_lossless: bool = False
    audio_bitrate: str = "320k"
    auto_ocr: bool = True
    force_ocr: bool = False
    ocr_language: str = "ara+eng"
    # Phase 5: Smart Resize/Compression, Page Range & In-Memory PDF Passwords
    quality_preset: QualityPreset = QualityPreset.ORIGINAL
    resize_enabled: bool = False
    resize_unit: ResizeUnit = ResizeUnit.PIXELS
    resize_width: int = 0
    resize_height: int = 0
    resize_percent: int = 100
    lock_aspect_ratio: bool = True
    video_resolution: VideoResolution = VideoResolution.ORIGINAL
    page_range: str = ""
    per_file_page_ranges: dict[str, str] = field(default_factory=dict)
    pdf_passwords: dict[str, str] = field(default_factory=dict)
    max_workers: int = 3
    # Approved Offline Features (FEAT-01..07, FEAT-09)
    pdf_split_mode: str = "none"  # none | every_page | every_n | ranges
    pdf_split_every_n: int = 1
    pdf_split_ranges: str = ""
    pdf_encrypt_password: str = ""
    pdf_remove_password: bool = False
    pdf_rotate_degrees: int = 0  # 0 | 90 | 180 | 270
    pdf_page_rotations: dict[str, dict[int, int]] = field(default_factory=dict)
    pdf_searchable_ocr: bool = False
    pdf_target_dpi: int = 0  # 0=auto | 72 | 150 | 300
    pdf_grayscale: bool = False
    pdf_strip_metadata: bool = False
    pdf_watermark_text: str = ""
    pdf_add_page_numbers: bool = False
    image_strip_exif: bool = False
    image_quality_override: int = 0  # 0=auto | 1..100
    png_quantize_8bit: bool = False
    csv_delimiter: str = ","
    json_format: str = "pretty"  # pretty | minified | jsonl
    output_naming_pattern: str = "{name}"

    def page_range_for(self, src: Path | str) -> str:
        """Return per-file page range if configured for *src*, else fallback to global page_range."""
        key = str(src)
        if key in self.per_file_page_ranges:
            val = self.per_file_page_ranges[key].strip()
            if val:
                return val
        try:
            resolved = str(Path(src).resolve())
            if resolved in self.per_file_page_ranges:
                val = self.per_file_page_ranges[resolved].strip()
                if val:
                    return val
        except OSError:
            pass
        return self.page_range

    def page_rotations_for(self, src: Path | str) -> dict[int, int]:
        """Return per-page rotation map {1-based page: degrees} for *src* if configured."""
        key = str(src)
        if key in self.pdf_page_rotations:
            return self.pdf_page_rotations[key]
        try:
            resolved = str(Path(src).resolve())
            if resolved in self.pdf_page_rotations:
                return self.pdf_page_rotations[resolved]
        except OSError:
            pass
        return {}


@dataclass(slots=True)
class QueueItem:
    source_path: Path
    file_format: FileFormat
    size_bytes: int
    status: ItemStatus = ItemStatus.PENDING
    progress: int = 0
    output_path: Path | None = None
    error_message: str = ""
    page_range: str = ""
    page_count: int = 0
    output_size_bytes: int = 0
    page_rotations: dict[int, int] = field(default_factory=dict)


@dataclass(slots=True)
class ConversionJob:
    items: list[Path]
    target_format: FileFormat
    output_dir: Path
    mode: ExecutionMode
    merged_filename: str = "merged_output"
    options: ConversionOptions = field(default_factory=ConversionOptions)


@dataclass(slots=True)
class ConversionResult:
    success: bool
    source_paths: list[Path]
    output_path: Path | None
    target_format: FileFormat
    mode: ExecutionMode
    elapsed_seconds: float
    error_message: str = ""
    output_files: list[Path] = field(default_factory=list)
    input_bytes: int = 0
    output_bytes: int = 0


@dataclass(slots=True)
class BatchSummary:
    mode: ExecutionMode
    total_inputs: int
    succeeded: int
    failed: int
    cancelled: bool
    outputs: list[Path] = field(default_factory=list)
    elapsed_seconds: float = 0.0
    errors: list[tuple[str, str]] = field(default_factory=list)
    input_bytes: int = 0
    output_bytes: int = 0
    total_pages: int = 0
    processed_pages: int = 0
    skipped_pages: int = 0
    fidelity_badge: str = ""


@dataclass(slots=True)
class HistoryEntry:
    timestamp: str
    mode: str
    input_count: int
    target_format: str
    output_path: str
    status: str


def _human_bytes(num_bytes: int) -> str:
    if num_bytes < 1024:
        return f"{num_bytes} B"
    if num_bytes < 1024 * 1024:
        return f"{num_bytes / 1024:.1f} KB"
    return f"{num_bytes / (1024 * 1024):.1f} MB"


def format_fidelity_badge(
    summary: BatchSummary,
    target_format: FileFormat,
    source_formats: list[FileFormat],
) -> str:
    """Format a concise post-job Fidelity Report Badge (page fidelity or size delta)."""
    if summary.cancelled or not summary.outputs:
        return ""

    in_b = summary.input_bytes
    out_b = summary.output_bytes
    size_part = ""
    if in_b > 0 and out_b > 0:
        pct_saved = round(((in_b - out_b) / in_b) * 100)
        if pct_saved > 0:
            size_part = f"{_human_bytes(in_b)} → {_human_bytes(out_b)} ({pct_saved}% smaller)"
        else:
            size_part = f"{_human_bytes(in_b)} → {_human_bytes(out_b)}"

    if summary.total_pages > 0:
        src_label = (
            f"{summary.total_inputs} PDF{'s' if summary.total_inputs != 1 else ''}"
            if all(f == FileFormat.PDF for f in source_formats)
            else f"{summary.total_inputs} file{'s' if summary.total_inputs != 1 else ''}"
        )
        out_label = (
            f"1 {target_format.label}"
            if summary.mode == ExecutionMode.MERGE
            else f"{len(summary.outputs)} {target_format.label}"
        )
        page_badge = (
            f"{src_label} ({summary.total_pages} pages) → "
            f"{out_label} ({summary.processed_pages} pages, {summary.skipped_pages} skipped)"
        )
        if size_part and target_format == FileFormat.PDF:
            return f"{page_badge}  |  {size_part}"
        return page_badge

    if size_part:
        return size_part
    return f"{summary.succeeded}/{summary.total_inputs} → {target_format.label}"
