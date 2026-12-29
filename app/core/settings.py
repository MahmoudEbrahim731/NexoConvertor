"""%APPDATA% user settings and built-in/custom quick presets persistence."""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass
from pathlib import Path

from app.config import get_presets_path, get_settings_path


@dataclass(slots=True)
class AppSettings:
    theme: str = "light"
    minimize_to_tray: bool = True
    global_hotkey_enabled: bool = True
    context_menu_registered: bool = False
    watch_folder_enabled: bool = False
    watch_folder_input: str = ""
    watch_folder_output: str = ""
    watch_folder_target: str = "md"
    max_workers: int = 3
    default_output_folder: str = ""
    remember_output_dir: bool = False
    last_output_dir: str = ""
    output_naming_pattern: str = "{name}"


class SettingsStore:
    """Atomic JSON persistence for AppSettings inside %APPDATA%\\NexoConvertor\\."""

    def __init__(self, path: Path | None = None) -> None:
        self._path = path or get_settings_path()

    def load(self) -> AppSettings:
        if not self._path.exists():
            return AppSettings()
        try:
            raw = json.loads(self._path.read_text(encoding="utf-8"))
            if not isinstance(raw, dict):
                return AppSettings()
            defaults = asdict(AppSettings())
            merged = {k: raw.get(k, v) for k, v in defaults.items()}
            merged["max_workers"] = max(1, min(4, int(merged["max_workers"])))
            return AppSettings(**merged)
        except (OSError, json.JSONDecodeError, TypeError, ValueError):
            return AppSettings()

    def save(self, settings: AppSettings) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self._path.with_suffix(".tmp")
        tmp.write_text(json.dumps(asdict(settings), ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, self._path)


@dataclass(slots=True)
class Preset:
    name: str
    mode: str = "separate"
    target_format: str = "md"
    quality_preset: str = "original"
    resize_enabled: bool = False
    resize_unit: str = "px"
    resize_width: int = 0
    resize_height: int = 0
    resize_percent: int = 100
    lock_aspect_ratio: bool = True
    video_resolution: str = "original"
    auto_ocr: bool = True
    force_ocr: bool = False
    ocr_language: str = "ara+eng"
    include_source_headers: bool = False
    # v1.1.0 Expanded Preset fields (100% backward-compatible with v1.0.0 presets; zero passwords stored)
    pdf_split_mode: str = "none"
    pdf_split_every_n: int = 1
    pdf_split_ranges: str = ""
    pdf_rotate_degrees: int = 0
    pdf_searchable_ocr: bool = False
    pdf_target_dpi: int = 0
    pdf_grayscale: bool = False
    pdf_strip_metadata: bool = False
    pdf_watermark_text: str = ""
    pdf_add_page_numbers: bool = False
    pdf_remove_password: bool = False
    image_strip_exif: bool = False
    image_quality_override: int = 0
    png_quantize_8bit: bool = False
    csv_delimiter: str = ","
    csv_utf8_bom: bool = True
    json_format: str = "pretty"
    output_naming_pattern: str = "{name}"
    builtin: bool = False


BUILTIN_PRESETS: tuple[Preset, ...] = (
    Preset(
        name="Merge PDFs → Single Markdown",
        mode="merge",
        target_format="md",
        quality_preset="original",
        auto_ocr=True,
        force_ocr=False,
        include_source_headers=False,
        builtin=True,
    ),
    Preset(
        name="Resize & Compress Images → WebP",
        mode="separate",
        target_format="webp",
        quality_preset="balanced",
        resize_enabled=True,
        resize_unit="px",
        resize_width=1920,
        resize_height=0,
        lock_aspect_ratio=True,
        builtin=True,
    ),
    Preset(
        name="Scanned PDF → Arabic/English Text",
        mode="separate",
        target_format="txt",
        quality_preset="original",
        auto_ocr=True,
        force_ocr=True,
        ocr_language="ara+eng",
        builtin=True,
    ),
)


class PresetStore:
    """Loads built-in presets plus user custom presets from %APPDATA%\\NexoConvertor\\presets.json."""

    def __init__(self, path: Path | None = None) -> None:
        self._path = path or get_presets_path()

    def load_custom(self) -> list[Preset]:
        if not self._path.exists():
            return []
        try:
            raw = json.loads(self._path.read_text(encoding="utf-8"))
            if not isinstance(raw, list):
                return []
            defaults = asdict(Preset(name=""))
            presets: list[Preset] = []
            for item in raw:
                if not isinstance(item, dict) or not item.get("name"):
                    continue
                merged = {k: item.get(k, v) for k, v in defaults.items()}
                merged["builtin"] = False
                presets.append(Preset(**merged))
            return presets
        except (OSError, json.JSONDecodeError, TypeError, ValueError):
            return []

    def all_presets(self) -> list[Preset]:
        return [*BUILTIN_PRESETS, *self.load_custom()]

    def save_custom(self, preset: Preset) -> Preset:
        clean_name = preset.name.strip()
        if not clean_name:
            raise ValueError("Preset name cannot be empty.")
        if any(b.name.lower() == clean_name.lower() for b in BUILTIN_PRESETS):
            raise ValueError(f"Cannot overwrite built-in preset '{clean_name}'.")

        custom = [p for p in self.load_custom() if p.name.lower() != clean_name.lower()]
        saved = Preset(**{**asdict(preset), "name": clean_name, "builtin": False})
        custom.append(saved)
        self._write_custom(custom)
        return saved

    def delete_custom(self, name: str) -> bool:
        existing = self.load_custom()
        filtered = [p for p in existing if p.name.lower() != name.strip().lower()]
        if len(filtered) == len(existing):
            return False
        self._write_custom(filtered)
        return True

    def _write_custom(self, presets: list[Preset]) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self._path.with_suffix(".tmp")
        tmp.write_text(
            json.dumps([asdict(p) for p in presets], ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        os.replace(tmp, self._path)
