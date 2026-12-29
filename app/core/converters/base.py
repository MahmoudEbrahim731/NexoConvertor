"""Abstract converter contract, atomic temp-file staging, and collision-safe output paths."""

from __future__ import annotations

import os
import threading
import uuid
from abc import ABC, abstractmethod
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from pathlib import Path

from app.core.models import ConversionOptions, FileFormat

ProgressCallback = Callable[[int, str], None]


class ConversionError(RuntimeError):
    """Raised when a conversion or merge fails cleanly with a user-facing message."""


class ConversionCancelledError(Exception):
    """Raised when a conversion or merge is aborted by user cancellation."""


def check_cancelled(cancel_event: threading.Event | None) -> None:
    if cancel_event is not None and cancel_event.is_set():
        raise ConversionCancelledError("Operation cancelled by user.")


def validate_readable_file(src: Path) -> None:
    """Verify source file exists, is not locked/unreadable, and is non-empty."""
    if not src.exists() or not src.is_file():
        raise ConversionError(f"File not found: '{src.name}'.")
    try:
        with src.open("rb"):
            pass
        size = src.stat().st_size
    except (PermissionError, OSError) as exc:
        raise ConversionError(
            f"'{src.name}' is locked or cannot be read. Close it in other applications and try again."
        ) from exc
    if size == 0:
        raise ConversionError(f"'{src.name}' is empty (0 bytes) and has no content to convert.")


def resolve_safe_output_path(
    output_dir: Path,
    stem: str,
    extension: str,
    protected_paths: Sequence[Path] = (),
) -> Path:
    """Resolve a collision-free output path, auto-incrementing _1, _2... without overwriting."""
    output_dir.mkdir(parents=True, exist_ok=True)
    ext = extension if extension.startswith(".") else f".{extension}"
    clean_stem = (stem or "output").strip() or "output"
    protected = {p.resolve() for p in protected_paths}

    candidate = output_dir / f"{clean_stem}{ext}"
    counter = 1
    while candidate.exists() or candidate.resolve() in protected:
        candidate = output_dir / f"{clean_stem}_{counter}{ext}"
        counter += 1
    return candidate


@contextmanager
def atomic_output_path(final_path: Path) -> Iterator[Path]:
    """Yield a sibling temporary file preserving suffix; commit via os.replace() only on success."""
    final_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = final_path.parent / f".nexo_tmp_{uuid.uuid4().hex}{final_path.suffix}"
    try:
        yield tmp_path
        if not tmp_path.exists() or tmp_path.stat().st_size == 0:
            raise ConversionError(f"Output file was not generated cleanly: {final_path.name}")
        os.replace(tmp_path, final_path)
    except BaseException:
        tmp_path.unlink(missing_ok=True)
        raise


class BaseConverter(ABC):
    """Common interface implemented by all category converters."""

    @abstractmethod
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
        """Convert src -> dst and return all created output file paths."""
