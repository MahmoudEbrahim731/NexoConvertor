"""Offline FFmpeg & FFprobe discovery and capability probe for Windows."""

from __future__ import annotations

import os
import shutil
import subprocess
from functools import lru_cache
from pathlib import Path

from app.config import get_base_dir, get_exe_dir

FFMPEG_INSTALL_GUIDANCE = (
    "FFmpeg was not found on this system. Media conversions (MP4, MKV, MOV, AVI, MP3, WAV, FLAC, OGG) "
    "require FFmpeg offline.\n\n"
    "Install offline via Windows Package Manager:\n"
    "  winget install Gyan.FFmpeg\n\n"
    "Or copy ffmpeg.exe and ffprobe.exe into the application's ./bin/ folder and restart NexoConvertor."
)


def _creation_flags() -> int:
    return getattr(subprocess, "CREATE_NO_WINDOW", 0)


def _find_binary(name: str) -> Path | None:
    exe_name = f"{name}.exe" if os.name == "nt" else name
    candidates = [
        get_exe_dir() / "bin" / exe_name,
        get_exe_dir() / exe_name,
        get_base_dir() / "bin" / exe_name,
        get_base_dir() / exe_name,
    ]
    for candidate in candidates:
        if candidate.is_file():
            return candidate

    found = shutil.which(name)
    if found:
        return Path(found)

    winget_link = Path.home() / "AppData" / "Local" / "Microsoft" / "WinGet" / "Links" / exe_name
    if winget_link.is_file():
        return winget_link

    return None


def find_ffmpeg() -> Path | None:
    return _find_binary("ffmpeg")


def find_ffprobe() -> Path | None:
    return _find_binary("ffprobe")


@lru_cache(maxsize=1)
def get_ffmpeg_status() -> tuple[bool, str]:
    """Return (is_available, version_summary_or_guidance)."""
    ffmpeg = find_ffmpeg()
    if ffmpeg is None:
        return False, FFMPEG_INSTALL_GUIDANCE

    try:
        proc = subprocess.run(
            [str(ffmpeg), "-version"],
            capture_output=True,
            text=True,
            timeout=5,
            creationflags=_creation_flags(),
        )
        first_line = (proc.stdout or proc.stderr or "").splitlines()
        if proc.returncode == 0 and first_line:
            return True, first_line[0].strip()
        return True, str(ffmpeg)
    except (OSError, subprocess.SubprocessError):
        return False, FFMPEG_INSTALL_GUIDANCE


def clear_ffmpeg_cache() -> None:
    get_ffmpeg_status.cache_clear()
