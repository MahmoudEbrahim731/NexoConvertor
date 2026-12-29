"""Deterministic Multi-File-to-Single-File Merge Engine with lazy imports, page ranges & passwords."""

from __future__ import annotations

import gc
import html as html_lib
import io
import tempfile
import threading
from pathlib import Path
from typing import TYPE_CHECKING

from app.core.converters import get_converter
from app.core.converters.base import (
    ConversionCancelledError,
    ConversionError,
    ProgressCallback,
    atomic_output_path,
    check_cancelled,
    validate_readable_file,
)
from app.core.ffmpeg_locator import FFMPEG_INSTALL_GUIDANCE, find_ffmpeg
from app.core.matrix import AUDIO_FORMATS, RASTER_IMAGE_FORMATS, VIDEO_FORMATS
from app.core.models import ConversionOptions, FileFormat
from app.core.page_range import parse_page_range
from app.core.text_fidelity import detect_direction, sanitize_excel_sheet_name

if TYPE_CHECKING:
    import pandas as pd

_DATA_ONLY = {FileFormat.CSV, FileFormat.XLSX, FileFormat.JSON, FileFormat.XML}
_RASTER_SET = set(RASTER_IMAGE_FORMATS)
_VIDEO_SET = set(VIDEO_FORMATS)
_AUDIO_SET = set(AUDIO_FORMATS)


class FileMerger:
    """Merges multiple queued files in exact order into one unified output file."""

    def merge(
        self,
        sources: list[Path],
        target_format: FileFormat,
        output_path: Path,
        options: ConversionOptions,
        cancel_event: threading.Event,
        progress_cb: ProgressCallback | None = None,
    ) -> Path:
        if not sources:
            raise ConversionError("No input files provided for merge.")
        check_cancelled(cancel_event)

        src_formats: list[FileFormat] = []
        for s in sources:
            validate_readable_file(s)
            fmt = FileFormat.from_path(s)
            if fmt is None:
                raise ConversionError(f"Unsupported input file format: {s.name}")
            src_formats.append(fmt)

        if target_format == FileFormat.PDF:
            return self._merge_to_pdf(sources, src_formats, output_path, options, cancel_event, progress_cb)

        if target_format in (FileFormat.XLSX, FileFormat.CSV, FileFormat.JSON, FileFormat.XML):
            return self._merge_to_data(sources, src_formats, target_format, output_path, options, cancel_event, progress_cb)

        if target_format in (FileFormat.MD, FileFormat.TXT, FileFormat.HTML, FileFormat.DOCX, FileFormat.RTF):
            return self._merge_to_document(sources, src_formats, target_format, output_path, options, cancel_event, progress_cb)

        if target_format in (FileFormat.TIFF, FileFormat.GIF, FileFormat.ICO) and all(f in _RASTER_SET for f in src_formats):
            return self._merge_images(sources, target_format, output_path, options, cancel_event, progress_cb)

        if target_format in (_VIDEO_SET | _AUDIO_SET | {FileFormat.GIF}):
            return self._merge_media(sources, src_formats, target_format, output_path, options, cancel_event, progress_cb)

        raise ConversionError(f"Merge into {target_format.label} is not supported for the selected files.")

    def _merge_to_pdf(
        self,
        sources: list[Path],
        src_formats: list[FileFormat],
        output_path: Path,
        options: ConversionOptions,
        cancel_event: threading.Event,
        progress_cb: ProgressCallback | None,
    ) -> Path:
        import pymupdf

        from app.core.converters.document import open_pdf_checked, render_html_to_pdf
        from app.core.converters.image import load_oriented_image, resize_image_smart

        total = len(sources)
        with atomic_output_path(output_path) as tmp_out, tempfile.TemporaryDirectory(prefix="nexo_pdf_") as stage_dir:
            stage = Path(stage_dir)
            out_doc = pymupdf.open()
            try:
                for idx, (src, fmt) in enumerate(zip(sources, src_formats)):
                    check_cancelled(cancel_event)
                    if progress_cb:
                        progress_cb(int((idx / total) * 90), f"Merging {src.name} ({idx + 1}/{total})...")

                    if options.include_source_headers:
                        header_pdf = stage / f"hdr_{idx}.pdf"
                        safe_name = html_lib.escape(src.name)
                        hdr_html = (
                            "<!DOCTYPE html><html><head><meta charset='utf-8'/>"
                            "<style>body{font-family:'Segoe UI',Tahoma,sans-serif;color:#111318;margin:24px;}"
                            "h2{border-bottom:1px solid #DCDEE5;padding-bottom:6px;}</style></head>"
                            f"<body><h2 dir='auto'>{safe_name}</h2></body></html>"
                        )
                        render_html_to_pdf(hdr_html, header_pdf)
                        with pymupdf.open(header_pdf) as hdoc:
                            out_doc.insert_pdf(hdoc)

                    if fmt == FileFormat.PDF:
                        pw = options.pdf_passwords.get(str(src.resolve()))
                        with open_pdf_checked(src, password=pw) as sdoc:
                            selected = parse_page_range(options.page_range, len(sdoc))
                            if selected == list(range(len(sdoc))):
                                out_doc.insert_pdf(sdoc)
                            else:
                                for p_idx in selected:
                                    out_doc.insert_pdf(sdoc, from_page=p_idx, to_page=p_idx)
                    elif fmt in _RASTER_SET:
                        raw_img, _ = load_oriented_image(src)
                        img = resize_image_smart(raw_img, options)
                        if img is not raw_img:
                            raw_img.close()
                        try:
                            buf = io.BytesIO()
                            rgb_or_rgba = img if img.mode in ("RGB", "RGBA", "L") else img.convert("RGBA")
                            rgb_or_rgba.save(buf, format="PNG")
                            rect = pymupdf.Rect(0, 0, float(rgb_or_rgba.width), float(rgb_or_rgba.height))
                            page = out_doc.new_page(width=rect.width, height=rect.height)
                            page.insert_image(rect, stream=buf.getvalue())
                        finally:
                            img.close()
                    else:
                        part_pdf = stage / f"part_{idx}.pdf"
                        converter = get_converter(fmt, FileFormat.PDF)
                        converter.convert(src, part_pdf, fmt, FileFormat.PDF, options, cancel_event)
                        with pymupdf.open(part_pdf) as pdoc:
                            out_doc.insert_pdf(pdoc)

                out_doc.save(str(tmp_out), garbage=3, deflate=True)
            finally:
                out_doc.close()

        gc.collect()
        if progress_cb:
            progress_cb(100, "Merge complete")
        return output_path

    def _merge_to_document(
        self,
        sources: list[Path],
        src_formats: list[FileFormat],
        target_format: FileFormat,
        output_path: Path,
        options: ConversionOptions,
        cancel_event: threading.Event,
        progress_cb: ProgressCallback | None,
    ) -> Path:
        from app.core.converters.data import load_datasets
        from app.core.converters.document import DocBlock, extract_document_blocks, write_blocks

        total = len(sources)
        merged_blocks: list[DocBlock] = []

        for idx, (src, fmt) in enumerate(zip(sources, src_formats)):
            check_cancelled(cancel_event)
            if progress_cb:
                progress_cb(int((idx / total) * 80), f"Extracting {src.name} ({idx + 1}/{total})...")

            if options.include_source_headers:
                merged_blocks.append(DocBlock(kind="divider", text=src.name, direction=detect_direction(src.name)))

            if fmt in _DATA_ONLY:
                datasets = load_datasets(src, fmt)
                for sheet_name, df in datasets.items():
                    if len(datasets) > 1:
                        merged_blocks.append(
                            DocBlock(kind="heading", text=sheet_name, level=2, direction=detect_direction(sheet_name))
                        )
                    rows = [[str(c) for c in df.columns]]
                    for r in df.itertuples(index=False, name=None):
                        rows.append(["" if v is None else str(v) for v in r])
                    joined = " ".join(c for r in rows for c in r)
                    merged_blocks.append(DocBlock(kind="table", rows=rows, direction=detect_direction(joined)))
            else:
                def _file_progress(sub_pct: int, stage: str, file_idx: int = idx) -> None:
                    if progress_cb:
                        overall = int(((file_idx + sub_pct / 100.0) / total) * 85)
                        progress_cb(min(overall, 88), stage)

                file_blocks = extract_document_blocks(
                    src,
                    fmt,
                    cancel_event=cancel_event,
                    options=options,
                    progress_cb=_file_progress,
                )
                merged_blocks.extend(file_blocks)

        check_cancelled(cancel_event)
        if not merged_blocks:
            raise ConversionError("No extractable content was found across the selected files.")
        if progress_cb:
            progress_cb(90, f"Writing merged {target_format.label}...")

        write_blocks(merged_blocks, output_path, target_format, title=output_path.stem)
        gc.collect()
        if progress_cb:
            progress_cb(100, "Merge complete")
        return output_path

    def _merge_to_data(
        self,
        sources: list[Path],
        src_formats: list[FileFormat],
        target_format: FileFormat,
        output_path: Path,
        options: ConversionOptions,
        cancel_event: threading.Event,
        progress_cb: ProgressCallback | None,
    ) -> Path:
        from app.core.converters.data import load_datasets, write_datasets

        total = len(sources)
        merged_datasets: dict[str, pd.DataFrame] = {}
        used_names: set[str] = set()

        for idx, (src, fmt) in enumerate(zip(sources, src_formats)):
            check_cancelled(cancel_event)
            if progress_cb:
                progress_cb(int((idx / total) * 80), f"Loading {src.name} ({idx + 1}/{total})...")

            loaded = load_datasets(src, fmt)
            if len(loaded) == 1:
                df = next(iter(loaded.values()))
                sheet_name = sanitize_excel_sheet_name(src.stem, used_names)
                merged_datasets[sheet_name] = df
            else:
                for raw_sheet, df in loaded.items():
                    sheet_name = sanitize_excel_sheet_name(f"{src.stem}_{raw_sheet}", used_names)
                    merged_datasets[sheet_name] = df

        check_cancelled(cancel_event)
        if not merged_datasets:
            raise ConversionError("No tabular data was found across the selected files.")
        if progress_cb:
            progress_cb(90, f"Writing merged {target_format.label}...")

        write_datasets(merged_datasets, output_path, target_format, options)
        if progress_cb:
            progress_cb(100, "Merge complete")
        return output_path

    def _merge_images(
        self,
        sources: list[Path],
        target_format: FileFormat,
        output_path: Path,
        options: ConversionOptions,
        cancel_event: threading.Event,
        progress_cb: ProgressCallback | None,
    ) -> Path:
        from PIL import Image as PilImage

        from app.core.converters.image import (
            ICO_STANDARD_SIZES,
            load_oriented_image,
            pad_to_square_rgba,
            resize_image_smart,
        )

        total = len(sources)
        loaded_images = []
        try:
            for idx, src in enumerate(sources):
                check_cancelled(cancel_event)
                if progress_cb:
                    progress_cb(int((idx / total) * 75), f"Loading {src.name} ({idx + 1}/{total})...")
                raw_im, _ = load_oriented_image(src)
                im = resize_image_smart(raw_im, options)
                if im is not raw_im:
                    raw_im.close()
                loaded_images.append(im)

            with atomic_output_path(output_path) as tmp:
                if target_format == FileFormat.TIFF:
                    loaded_images[0].save(
                        tmp,
                        format="TIFF",
                        save_all=True,
                        append_images=loaded_images[1:],
                        compression="tiff_deflate",
                    )
                elif target_format == FileFormat.GIF:
                    base_size = loaded_images[0].size
                    frames = [
                        im.convert("RGBA").resize(base_size, PilImage.Resampling.LANCZOS)
                        if im.size != base_size
                        else im.convert("RGBA")
                        for im in loaded_images
                    ]
                    frames[0].save(
                        tmp,
                        format="GIF",
                        save_all=True,
                        append_images=frames[1:],
                        duration=500,
                        loop=0,
                    )
                elif target_format == FileFormat.ICO:
                    sq = pad_to_square_rgba(loaded_images[0])
                    frames = [sq.resize(sz, PilImage.Resampling.LANCZOS) for sz in reversed(ICO_STANDARD_SIZES)]
                    frames[0].save(
                        tmp,
                        format="ICO",
                        append_images=frames[1:],
                        sizes=list(reversed(ICO_STANDARD_SIZES)),
                    )
        finally:
            for im in loaded_images:
                im.close()

        if progress_cb:
            progress_cb(100, "Merge complete")
        return output_path

    def _merge_media(
        self,
        sources: list[Path],
        src_formats: list[FileFormat],
        target_format: FileFormat,
        output_path: Path,
        options: ConversionOptions,
        cancel_event: threading.Event,
        progress_cb: ProgressCallback | None,
    ) -> Path:
        from app.core.converters.media import probe_duration_seconds, run_ffmpeg_with_progress

        if find_ffmpeg() is None:
            raise ConversionError(FFMPEG_INSTALL_GUIDANCE)

        total_dur = sum(probe_duration_seconds(s) for s in sources)
        is_audio_only = all(f in _AUDIO_SET for f in src_formats) or target_format in _AUDIO_SET

        with tempfile.TemporaryDirectory(prefix="nexo_media_") as stage_dir:
            concat_file = Path(stage_dir) / "concat_list.txt"
            lines = []
            for s in sources:
                escaped = s.resolve().as_posix().replace("'", r"'\''")
                lines.append(f"file '{escaped}'")
            concat_file.write_text("\n".join(lines) + "\n", encoding="utf-8")

            if all(f == target_format for f in src_formats):
                try:
                    with atomic_output_path(output_path) as tmp:
                        args = ["-f", "concat", "-safe", "0", "-i", str(concat_file), "-c", "copy", str(tmp)]
                        run_ffmpeg_with_progress(args, total_dur, cancel_event, progress_cb)
                    if progress_cb:
                        progress_cb(100, "Merge complete")
                    return output_path
                except ConversionCancelledError:
                    raise
                except ConversionError:
                    pass

            input_args: list[str] = []
            for s in sources:
                input_args.extend(["-i", str(s)])

            n = len(sources)
            with atomic_output_path(output_path) as tmp:
                if is_audio_only:
                    stream_refs = "".join(f"[{i}:a]" for i in range(n))
                    fcomplex = f"{stream_refs}concat=n={n}:v=0:a=1[outa]"
                    codec_args = {
                        FileFormat.WAV: ["-c:a", "pcm_s16le"],
                        FileFormat.FLAC: ["-c:a", "flac"],
                        FileFormat.MP3: ["-c:a", "libmp3lame", "-b:a", options.audio_bitrate],
                        FileFormat.OGG: ["-c:a", "libvorbis", "-q:a", "6"],
                    }.get(target_format, ["-c:a", "aac", "-b:a", "192k"])
                    args = [*input_args, "-filter_complex", fcomplex, "-map", "[outa]", *codec_args, str(tmp)]
                else:
                    stream_refs = "".join(f"[{i}:v][{i}:a]" for i in range(n))
                    fcomplex = f"{stream_refs}concat=n={n}:v=1:a=1[outv][outa]"
                    args = [
                        *input_args,
                        "-filter_complex",
                        fcomplex,
                        "-map",
                        "[outv]",
                        "-map",
                        "[outa]",
                        "-c:v",
                        "libx264",
                        "-crf",
                        "18",
                        "-pix_fmt",
                        "yuv420p",
                        "-c:a",
                        "aac",
                        "-b:a",
                        "192k",
                        str(tmp),
                    ]
                run_ffmpeg_with_progress(args, total_dur, cancel_event, progress_cb)

        if progress_cb:
            progress_cb(100, "Merge complete")
        return output_path
