"""Non-blocking Qt6 QThread worker with bounded concurrency, fidelity metrics & password wipe."""

from __future__ import annotations

import logging
import threading
import time
import traceback
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from PySide6.QtCore import QObject, Signal, Slot

from app.core.converters.base import (
    ConversionCancelledError,
    ConversionError,
    resolve_safe_output_path,
)
from app.core.matrix import AUDIO_FORMATS, VIDEO_FORMATS
from app.core.models import (
    BatchSummary,
    ConversionJob,
    ConversionResult,
    ExecutionMode,
    FileFormat,
    format_fidelity_badge,
)
from app.core.page_range import parse_page_range

logger = logging.getLogger("nexoconvertor.worker")
_HEAVY_MEDIA = set(VIDEO_FORMATS) | set(AUDIO_FORMATS)


def _count_pdf_pages_safe(paths: list[Path], passwords: dict[str, str], page_range: str) -> tuple[int, int]:
    """Return (total_pdf_pages, processed_pdf_pages) across queued PDFs without raising."""
    pdf_paths = [p for p in paths if FileFormat.from_path(p) == FileFormat.PDF and p.is_file()]
    if not pdf_paths:
        return 0, 0
    try:
        import pymupdf
    except Exception:
        return 0, 0

    total = 0
    processed = 0
    for p in pdf_paths:
        try:
            with pymupdf.open(p) as doc:
                if doc.needs_pass:
                    pw = passwords.get(str(p.resolve()))
                    if not pw or not doc.authenticate(pw):
                        continue
                n_pages = len(doc)
                total += n_pages
                try:
                    processed += len(parse_page_range(page_range, n_pages))
                except Exception:
                    processed += n_pages
        except Exception:
            continue
    return total, processed


class ConversionWorker(QObject):
    """Runs ConversionJob off the GUI thread with bounded concurrency & zero password persistence."""

    job_started = Signal(int, str)
    item_progress = Signal(int, int, str)
    item_finished = Signal(int, object)
    batch_finished = Signal(object)
    error_occurred = Signal(int, str, str)

    def __init__(self, job: ConversionJob) -> None:
        super().__init__()
        self._job = job
        self._cancel_event = threading.Event()
        self._path_lock = threading.Lock()

    def cancel(self) -> None:
        """Thread-safe cancellation trigger called from the UI thread."""
        self._cancel_event.set()

    @Slot()
    def run(self) -> None:
        started_at = time.perf_counter()
        job = self._job
        self.job_started.emit(len(job.items), job.mode.value)
        try:
            if job.mode == ExecutionMode.MERGE:
                self._run_merge(started_at)
            else:
                self._run_separate(started_at)
        finally:
            # Wipe in-memory PDF passwords immediately after job finishes
            job.options.pdf_passwords.clear()

    def _compute_worker_count(self, src_formats: list[FileFormat]) -> int:
        if len(self._job.items) <= 1:
            return 1
        user_cap = max(1, min(4, int(self._job.options.max_workers)))
        is_heavy = (
            self._job.target_format in _HEAVY_MEDIA
            or any(f in _HEAVY_MEDIA or f == FileFormat.PDF for f in src_formats)
            or self._job.options.force_ocr
        )
        return min(2, user_cap) if is_heavy else user_cap

    def _run_separate(self, started_at: float) -> None:
        from app.core.converters import get_converter

        job = self._job
        src_formats = [f for p in job.items if (f := FileFormat.from_path(p)) is not None]
        input_bytes = sum(p.stat().st_size for p in job.items if p.is_file())
        total_pages, processed_pages = _count_pdf_pages_safe(
            job.items, job.options.pdf_passwords, job.options.page_range
        )

        outputs: list[Path] = []
        errors: list[tuple[str, str]] = []
        succeeded = 0
        failed = 0
        cancelled = False
        reserved_paths: list[Path] = list(job.items)

        def _process_one(idx: int, src: Path) -> tuple[int, ConversionResult | None, bool, str]:
            if self._cancel_event.is_set():
                return idx, None, True, ""

            item_start = time.perf_counter()
            src_fmt = FileFormat.from_path(src)
            if src_fmt is None:
                msg = f"Unsupported format: {src.name}"
                return (
                    idx,
                    ConversionResult(
                        success=False,
                        source_paths=[src],
                        output_path=None,
                        target_format=job.target_format,
                        mode=ExecutionMode.SEPARATE,
                        elapsed_seconds=0.0,
                        error_message=msg,
                    ),
                    False,
                    "",
                )

            out_dir = job.output_dir if job.output_dir else src.parent
            with self._path_lock:
                dst = resolve_safe_output_path(
                    out_dir,
                    src.stem,
                    job.target_format.extension,
                    protected_paths=reserved_paths,
                )
                reserved_paths.append(dst)

            try:
                converter = get_converter(src_fmt, job.target_format)
                created = converter.convert(
                    src=src,
                    dst=dst,
                    src_fmt=src_fmt,
                    dst_fmt=job.target_format,
                    options=job.options,
                    cancel_event=self._cancel_event,
                    progress_cb=lambda pct, stage, i=idx: self.item_progress.emit(i, pct, stage),
                )
                elapsed = time.perf_counter() - item_start
                return (
                    idx,
                    ConversionResult(
                        success=True,
                        source_paths=[src],
                        output_path=created[0] if created else dst,
                        target_format=job.target_format,
                        mode=ExecutionMode.SEPARATE,
                        elapsed_seconds=elapsed,
                        output_files=created,
                    ),
                    False,
                    "",
                )
            except ConversionCancelledError:
                self.item_progress.emit(idx, 0, "Cancelled")
                return idx, None, True, ""
            except (ConversionError, Exception) as exc:
                tb = traceback.format_exc()
                logger.error("Failed converting %s -> %s: %s\n%s", src, job.target_format.label, exc, tb)
                return (
                    idx,
                    ConversionResult(
                        success=False,
                        source_paths=[src],
                        output_path=None,
                        target_format=job.target_format,
                        mode=ExecutionMode.SEPARATE,
                        elapsed_seconds=time.perf_counter() - item_start,
                        error_message=str(exc),
                    ),
                    False,
                    tb,
                )

        max_workers = self._compute_worker_count(src_formats)
        results_by_idx: dict[int, tuple[ConversionResult | None, bool, str]] = {}

        if max_workers == 1:
            for idx, src in enumerate(job.items):
                r_idx, res, was_cancelled, tb = _process_one(idx, src)
                results_by_idx[r_idx] = (res, was_cancelled, tb)
                if was_cancelled:
                    cancelled = True
                    break
        else:
            with ThreadPoolExecutor(max_workers=max_workers) as pool:
                futures = {pool.submit(_process_one, idx, src): idx for idx, src in enumerate(job.items)}
                for fut in as_completed(futures):
                    r_idx, res, was_cancelled, tb = fut.result()
                    results_by_idx[r_idx] = (res, was_cancelled, tb)
                    if was_cancelled:
                        cancelled = True

        for idx in sorted(results_by_idx.keys()):
            res, was_cancelled, tb = results_by_idx[idx]
            if was_cancelled or res is None:
                continue
            if res.success:
                succeeded += 1
                outputs.extend(res.output_files)
            else:
                failed += 1
                errors.append((job.items[idx].name, res.error_message))
                self.error_occurred.emit(idx, res.error_message, tb)
            self.item_finished.emit(idx, res)

        output_bytes = sum(p.stat().st_size for p in outputs if p.is_file())
        summary = BatchSummary(
            mode=ExecutionMode.SEPARATE,
            total_inputs=len(job.items),
            succeeded=succeeded,
            failed=failed,
            cancelled=cancelled,
            outputs=outputs,
            elapsed_seconds=time.perf_counter() - started_at,
            errors=errors,
            input_bytes=input_bytes,
            output_bytes=output_bytes,
            total_pages=total_pages,
            processed_pages=processed_pages if succeeded > 0 else 0,
            skipped_pages=max(0, total_pages - processed_pages) if succeeded > 0 else total_pages,
        )
        summary.fidelity_badge = format_fidelity_badge(summary, job.target_format, src_formats)
        self.batch_finished.emit(summary)

    def _run_merge(self, started_at: float) -> None:
        from app.core.merger import FileMerger

        job = self._job
        src_formats = [f for p in job.items if (f := FileFormat.from_path(p)) is not None]
        input_bytes = sum(p.stat().st_size for p in job.items if p.is_file())
        total_pages, processed_pages = _count_pdf_pages_safe(
            job.items, job.options.pdf_passwords, job.options.page_range
        )

        out_dir = job.output_dir if job.output_dir else job.items[0].parent
        stem = job.merged_filename.strip() or f"{job.items[0].stem}_merged"
        dst = resolve_safe_output_path(
            out_dir,
            stem,
            job.target_format.extension,
            protected_paths=job.items,
        )

        def _broadcast_progress(pct: int, stage: str) -> None:
            for idx in range(len(job.items)):
                self.item_progress.emit(idx, pct, stage)

        try:
            final_path = FileMerger().merge(
                sources=job.items,
                target_format=job.target_format,
                output_path=dst,
                options=job.options,
                cancel_event=self._cancel_event,
                progress_cb=_broadcast_progress,
            )
            elapsed = time.perf_counter() - started_at
            result = ConversionResult(
                success=True,
                source_paths=list(job.items),
                output_path=final_path,
                target_format=job.target_format,
                mode=ExecutionMode.MERGE,
                elapsed_seconds=elapsed,
                output_files=[final_path],
            )
            for idx in range(len(job.items)):
                self.item_finished.emit(idx, result)

            output_bytes = final_path.stat().st_size if final_path.is_file() else 0
            summary = BatchSummary(
                mode=ExecutionMode.MERGE,
                total_inputs=len(job.items),
                succeeded=len(job.items),
                failed=0,
                cancelled=False,
                outputs=[final_path],
                elapsed_seconds=elapsed,
                input_bytes=input_bytes,
                output_bytes=output_bytes,
                total_pages=total_pages,
                processed_pages=processed_pages,
                skipped_pages=max(0, total_pages - processed_pages),
            )
            summary.fidelity_badge = format_fidelity_badge(summary, job.target_format, src_formats)
            self.batch_finished.emit(summary)
        except ConversionCancelledError:
            summary = BatchSummary(
                mode=ExecutionMode.MERGE,
                total_inputs=len(job.items),
                succeeded=0,
                failed=0,
                cancelled=True,
                outputs=[],
                elapsed_seconds=time.perf_counter() - started_at,
            )
            self.batch_finished.emit(summary)
        except (ConversionError, Exception) as exc:
            tb = traceback.format_exc()
            logger.error("Merge failed (%d files -> %s): %s\n%s", len(job.items), job.target_format.label, exc, tb)
            msg = str(exc)
            self.error_occurred.emit(-1, msg, tb)
            summary = BatchSummary(
                mode=ExecutionMode.MERGE,
                total_inputs=len(job.items),
                succeeded=0,
                failed=len(job.items),
                cancelled=False,
                outputs=[],
                elapsed_seconds=time.perf_counter() - started_at,
                errors=[("Merge", msg)],
            )
            self.batch_finished.emit(summary)
