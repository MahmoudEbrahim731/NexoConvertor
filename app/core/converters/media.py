"""Offline FFmpeg Audio/Video/GIF converter with real-time progress and cancellation."""

from __future__ import annotations

import json
import shutil
import subprocess
import threading
from pathlib import Path
from typing import Any

from app.core.converters.base import (
    BaseConverter,
    ConversionCancelledError,
    ConversionError,
    ProgressCallback,
    atomic_output_path,
    check_cancelled,
    validate_readable_file,
)
from app.core.ffmpeg_locator import FFMPEG_INSTALL_GUIDANCE, find_ffmpeg, find_ffprobe
from app.core.matrix import AUDIO_FORMATS, IMAGE_FORMATS, VIDEO_FORMATS
from app.core.models import ConversionOptions, FileFormat, QualityPreset, VideoResolution

_VIDEO_SET = set(VIDEO_FORMATS)
_AUDIO_SET = set(AUDIO_FORMATS)
_IMAGE_SET = set(IMAGE_FORMATS)


def _creation_flags() -> int:
    return getattr(subprocess, "CREATE_NO_WINDOW", 0)


_ACTIVE_PROCS: set[subprocess.Popen[str]] = set()
_PROC_LOCK = threading.Lock()


def terminate_active_subprocesses() -> None:
    """Terminate any running FFmpeg subprocesses cleanly on cancel or app exit."""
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


def probe_media_streams(src: Path) -> dict[str, Any]:
    """Probe video/audio/subtitle stream metadata via ffprobe (FIX-16, FIX-17)."""
    info: dict[str, Any] = {
        "has_video": False,
        "has_audio": False,
        "has_subtitle": False,
        "width": 0,
        "height": 0,
        "fps": 30.0,
        "video_codec": "",
        "audio_codec": "",
        "pix_fmt": "",
    }
    ffprobe = find_ffprobe()
    if ffprobe is None:
        return info
    try:
        proc = subprocess.run(
            [
                str(ffprobe),
                "-v",
                "error",
                "-show_streams",
                "-of",
                "json",
                str(src),
            ],
            capture_output=True,
            text=True,
            timeout=10,
            creationflags=_creation_flags(),
        )
        if proc.returncode != 0 or not proc.stdout.strip():
            return info
        data = json.loads(proc.stdout)
        for st in data.get("streams", []):
            ctype = st.get("codec_type")
            if ctype == "video" and not info["has_video"]:
                info["has_video"] = True
                info["width"] = int(st.get("width") or 0)
                info["height"] = int(st.get("height") or 0)
                info["video_codec"] = str(st.get("codec_name") or "").lower()
                info["pix_fmt"] = str(st.get("pix_fmt") or "").lower()
                rate = str(st.get("avg_frame_rate") or st.get("r_frame_rate") or "30/1")
                if "/" in rate:
                    num, den = rate.split("/", 1)
                    if float(den) > 0:
                        fps = float(num) / float(den)
                        if 1.0 <= fps <= 120.0:
                            info["fps"] = fps
            elif ctype == "audio":
                if not info["has_audio"]:
                    info["audio_codec"] = str(st.get("codec_name") or "").lower()
                info["has_audio"] = True
            elif ctype == "subtitle":
                info["has_subtitle"] = True
    except (OSError, ValueError, json.JSONDecodeError, subprocess.SubprocessError):
        pass
    return info


def probe_duration_seconds(src: Path) -> float:
    """Return media duration in seconds via ffprobe (0.0 if unavailable)."""
    ffprobe = find_ffprobe()
    if ffprobe is None:
        return 0.0
    try:
        proc = subprocess.run(
            [
                str(ffprobe),
                "-v",
                "error",
                "-show_entries",
                "format=duration",
                "-of",
                "default=noprint_wrappers=1:nokey=1",
                str(src),
            ],
            capture_output=True,
            text=True,
            timeout=10,
            creationflags=_creation_flags(),
        )
        if proc.returncode == 0 and proc.stdout.strip():
            return max(0.0, float(proc.stdout.strip()))
    except (OSError, ValueError, subprocess.SubprocessError):
        pass
    return 0.0


def run_ffmpeg_with_progress(
    args: list[str],
    total_duration: float,
    cancel_event: threading.Event,
    progress_cb: ProgressCallback | None = None,
) -> None:
    """Execute FFmpeg without a console window, parsing -progress pipe:1 and honoring cancel."""
    ffmpeg = find_ffmpeg()
    if ffmpeg is None:
        raise ConversionError(FFMPEG_INSTALL_GUIDANCE)

    cmd = [str(ffmpeg), "-hide_banner", "-nostdin", "-y", *args, "-progress", "pipe:1", "-loglevel", "error"]
    proc = subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
        creationflags=_creation_flags(),
    )
    with _PROC_LOCK:
        _ACTIVE_PROCS.add(proc)
    stderr_chunks: list[str] = []

    def _drain_stderr() -> None:
        assert proc.stderr is not None
        stderr_chunks.append(proc.stderr.read())

    stderr_thread = threading.Thread(target=_drain_stderr, daemon=True)
    stderr_thread.start()

    try:
        assert proc.stdout is not None
        for line in proc.stdout:
            if cancel_event.is_set():
                proc.terminate()
                try:
                    proc.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    proc.kill()
                raise ConversionCancelledError("Media conversion cancelled by user.")

            stripped = line.strip()
            if stripped.startswith("out_time_us=") and total_duration > 0 and progress_cb:
                try:
                    us = int(stripped.split("=", 1)[1])
                    pct = min(99, max(1, int((us / 1_000_000.0 / total_duration) * 100)))
                    progress_cb(pct, f"Encoding ({pct}%)...")
                except ValueError:
                    pass
            elif stripped == "progress=end" and progress_cb:
                progress_cb(99, "Finalizing...")

        ret = proc.wait()
        stderr_thread.join(timeout=2)
        if cancel_event.is_set():
            raise ConversionCancelledError("Media conversion cancelled by user.")
        if ret != 0:
            err = "".join(stderr_chunks).strip() or f"FFmpeg exited with code {ret}"
            raise ConversionError(f"FFmpeg conversion failed: {err}")
    finally:
        with _PROC_LOCK:
            _ACTIVE_PROCS.discard(proc)
        if proc.poll() is None:
            proc.kill()


def _crf_and_audio_bitrate(options: ConversionOptions) -> tuple[str, str]:
    if options.quality_preset == QualityPreset.COMPACT:
        return "28", "128k"
    if options.quality_preset == QualityPreset.BALANCED:
        return "23", "192k"
    return "18", options.audio_bitrate


def _video_scale_filter(options: ConversionOptions) -> list[str]:
    """Return video filter ensuring even dimensions for libx264/yuv420p compatibility (FIX-16)."""
    if options.video_resolution == VideoResolution.P1080:
        return ["-vf", "scale=-2:'min(1080,ih)',pad=ceil(iw/2)*2:ceil(ih/2)*2"]
    if options.video_resolution == VideoResolution.P720:
        return ["-vf", "scale=-2:'min(720,ih)',pad=ceil(iw/2)*2:ceil(ih/2)*2"]
    return ["-vf", "pad=ceil(iw/2)*2:ceil(ih/2)*2"]


def build_ffmpeg_args(
    src: Path,
    tmp_dst: Path,
    src_fmt: FileFormat,
    dst_fmt: FileFormat,
    options: ConversionOptions,
    stream_copy: bool = False,
) -> list[str]:
    """Construct clean, high-fidelity FFmpeg argument lists for any media conversion edge."""
    base = ["-i", str(src), "-map_metadata", "0"]
    crf, audio_br = _crf_and_audio_bitrate(options)

    # Video -> GIF (two-filter single-pass palettegen/paletteuse)
    if src_fmt in _VIDEO_SET and dst_fmt == FileFormat.GIF:
        vf = (
            "fps=15,scale='min(720,iw)':-1:flags=lanczos,"
            "split[s0][s1];[s0]palettegen=stats_mode=diff[p];"
            "[s1][p]paletteuse=dither=bayer:bayer_scale=5"
        )
        return [*base, "-vf", vf, str(tmp_dst)]

    # GIF -> Video (even-dimension pad for yuv420p compatibility)
    if src_fmt == FileFormat.GIF and dst_fmt in _VIDEO_SET:
        pad = "pad=ceil(iw/2)*2:ceil(ih/2)*2"
        if dst_fmt == FileFormat.AVI:
            return [*base, "-vf", pad, "-c:v", "mpeg4", "-qscale:v", "2", "-an", str(tmp_dst)]
        return [
            *base,
            "-vf",
            pad,
            "-c:v",
            "libx264",
            "-crf",
            crf,
            "-preset",
            "medium",
            "-pix_fmt",
            "yuv420p",
            "-movflags",
            "+faststart",
            "-an",
            str(tmp_dst),
        ]

    # Video or Audio -> Audio
    if dst_fmt in _AUDIO_SET:
        vn = ["-vn"] if src_fmt in _VIDEO_SET else []
        if dst_fmt == FileFormat.WAV:
            return [*base, *vn, "-c:a", "pcm_s16le", str(tmp_dst)]
        if dst_fmt == FileFormat.FLAC:
            return [*base, *vn, "-c:a", "flac", str(tmp_dst)]
        if dst_fmt == FileFormat.MP3:
            return [*base, *vn, "-c:a", "libmp3lame", "-b:a", audio_br, str(tmp_dst)]
        if dst_fmt == FileFormat.OGG:
            q = "4" if options.quality_preset == QualityPreset.COMPACT else "6"
            return [*base, *vn, "-c:a", "libvorbis", "-q:a", q, str(tmp_dst)]

    # Video -> Video
    if src_fmt in _VIDEO_SET and dst_fmt in _VIDEO_SET:
        scale_args = _video_scale_filter(options)
        has_custom_scale = options.video_resolution != VideoResolution.ORIGINAL
        if (
            stream_copy
            and not has_custom_scale
            and options.quality_preset == QualityPreset.ORIGINAL
            and dst_fmt in (FileFormat.MP4, FileFormat.MKV, FileFormat.MOV)
        ):
            extra = ["-movflags", "+faststart"] if dst_fmt in (FileFormat.MP4, FileFormat.MOV) else []
            return [*base, "-map", "0:v:0", "-map", "0:a?", "-map", "0:s?", "-c", "copy", *extra, str(tmp_dst)]
        if dst_fmt == FileFormat.AVI:
            return [
                *base,
                *scale_args,
                "-map",
                "0:v:0",
                "-map",
                "0:a?",
                "-c:v",
                "mpeg4",
                "-qscale:v",
                "2",
                "-c:a",
                "libmp3lame",
                "-b:a",
                audio_br,
                str(tmp_dst),
            ]
        extra = ["-movflags", "+faststart"] if dst_fmt in (FileFormat.MP4, FileFormat.MOV) else []
        sub_codec = "mov_text" if dst_fmt in (FileFormat.MP4, FileFormat.MOV) else "copy"
        return [
            *base,
            *scale_args,
            "-map",
            "0:v:0",
            "-map",
            "0:a?",
            "-map",
            "0:s?",
            "-c:v",
            "libx264",
            "-crf",
            crf,
            "-preset",
            "medium",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-b:a",
            audio_br,
            "-c:s",
            sub_codec,
            *extra,
            str(tmp_dst),
        ]

    raise ConversionError(f"Unsupported media conversion: {src_fmt.label} -> {dst_fmt.label}")


class MediaConverter(BaseConverter):
    """Handles all FFmpeg audio/video/GIF conversions and GIF->Image via Pillow."""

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
        check_cancelled(cancel_event)
        validate_readable_file(src)

        needs_transcode = (
            options.quality_preset != QualityPreset.ORIGINAL
            or options.video_resolution != VideoResolution.ORIGINAL
        )
        if src_fmt == dst_fmt and not needs_transcode:
            with atomic_output_path(dst) as tmp:
                shutil.copy2(src, tmp)
            if progress_cb:
                progress_cb(100, "Done")
            return [dst]

        # GIF -> Still Image / PDF uses Pillow directly (no FFmpeg required)
        if src_fmt == FileFormat.GIF and dst_fmt in _IMAGE_SET:
            from app.core.converters.image import ImageConverter

            return ImageConverter().convert(src, dst, src_fmt, dst_fmt, options, cancel_event, progress_cb)

        if find_ffmpeg() is None:
            raise ConversionError(FFMPEG_INSTALL_GUIDANCE)

        # FIX-16: Verify audio stream exists before Video -> Audio extraction
        if src_fmt in _VIDEO_SET and dst_fmt in _AUDIO_SET:
            stream_info = probe_media_streams(src)
            if find_ffprobe() is not None and not stream_info["has_audio"]:
                raise ConversionError(f"'{src.name}' contains no audio track to extract.")

        duration = probe_duration_seconds(src)
        if progress_cb:
            progress_cb(5, f"Converting {src.name}...")

        # Try fast lossless stream copy only when dimensions are even & codecs are container-universal
        can_try_copy = (
            src_fmt in _VIDEO_SET
            and dst_fmt in (FileFormat.MP4, FileFormat.MKV, FileFormat.MOV)
            and not needs_transcode
        )
        if can_try_copy and find_ffprobe() is not None:
            sinfo = probe_media_streams(src)
            even_dims = sinfo["width"] > 0 and sinfo["height"] > 0 and sinfo["width"] % 2 == 0 and sinfo["height"] % 2 == 0
            if not even_dims:
                can_try_copy = False
            elif dst_fmt in (FileFormat.MP4, FileFormat.MOV):
                v_ok = sinfo["video_codec"] in ("h264", "hevc", "av1") and sinfo["pix_fmt"] in ("", "yuv420p")
                a_ok = (not sinfo["has_audio"]) or sinfo["audio_codec"] in ("aac", "mp3", "ac3", "eac3", "opus")
                if not (v_ok and a_ok):
                    can_try_copy = False
        if can_try_copy:
            try:
                with atomic_output_path(dst) as tmp:
                    args = build_ffmpeg_args(src, tmp, src_fmt, dst_fmt, options, stream_copy=True)
                    run_ffmpeg_with_progress(args, duration, cancel_event, progress_cb)
                if progress_cb:
                    progress_cb(100, "Done")
                return [dst]
            except ConversionCancelledError:
                raise
            except ConversionError:
                pass

        with atomic_output_path(dst) as tmp:
            args = build_ffmpeg_args(src, tmp, src_fmt, dst_fmt, options, stream_copy=False)
            run_ffmpeg_with_progress(args, duration, cancel_event, progress_cb)

        if progress_cb:
            progress_cb(100, "Done")
        return [dst]
