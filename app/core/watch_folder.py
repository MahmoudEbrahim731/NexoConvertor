"""Event-driven Watch Folder service using QFileSystemWatcher with 1.5s stability debouncing."""

from __future__ import annotations

import time
from pathlib import Path

from PySide6.QtCore import QFileSystemWatcher, QObject, QTimer, Signal

from app.core.models import FileFormat

DEBOUNCE_SECONDS = 1.5
_PARTIAL_DOWNLOAD_SUFFIXES = frozenset({".crdownload", ".part", ".tmp", ".download", ".partial"})


class WatchFolderService(QObject):
    """Monitors a folder with 0% idle CPU and emits file_ready once a new file is stable for 1.5s."""

    file_ready = Signal(object)
    status_changed = Signal(bool, str)

    def __init__(self, debounce_seconds: float = DEBOUNCE_SECONDS, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._debounce_seconds = debounce_seconds
        self._watcher = QFileSystemWatcher(self)
        self._watcher.directoryChanged.connect(self._on_directory_changed)

        # Tracks pending files: resolved_path -> (last_size, last_mtime, first_stable_monotonic)
        self._pending: dict[Path, tuple[int, float, float]] = {}
        self._seen_files: set[Path] = set()
        self._watch_dir: Path | None = None
        self._active = False

        self._debounce_timer = QTimer(self)
        self._debounce_timer.setInterval(500)
        self._debounce_timer.timeout.connect(self._check_pending_stability)

    @property
    def is_active(self) -> bool:
        return self._active

    @property
    def watch_dir(self) -> Path | None:
        return self._watch_dir

    def start(self, directory: Path) -> bool:
        self.stop()
        if not directory.exists() or not directory.is_dir():
            self.status_changed.emit(False, f"Watch folder does not exist: {directory}")
            return False

        self._watch_dir = directory.resolve()
        # Snapshot pre-existing files so we only auto-convert newly dropped files
        self._seen_files = {
            p.resolve() for p in self._watch_dir.iterdir() if p.is_file()
        }
        self._pending.clear()
        self._watcher.addPath(str(self._watch_dir))
        self._active = True
        self.status_changed.emit(True, f"Watching {self._watch_dir.name}")
        return True

    def stop(self) -> None:
        if self._watch_dir is not None:
            self._watcher.removePath(str(self._watch_dir))
        self._debounce_timer.stop()
        self._pending.clear()
        self._active = False
        self._watch_dir = None
        self.status_changed.emit(False, "Watch Folder paused")

    def mark_seen(self, path: Path) -> None:
        """Register an output path as already seen so watch-folder outputs never re-trigger (FIX-18)."""
        try:
            self._seen_files.add(path.resolve())
        except OSError:
            pass

    def _on_directory_changed(self, _path: str) -> None:
        if not self._active or self._watch_dir is None:
            return
        self.scan_now()

    def scan_now(self, now: float | None = None) -> list[Path]:
        """Inspect watched folder, update stability tracker, and emit newly stabilized files."""
        if not self._active or self._watch_dir is None or not self._watch_dir.is_dir():
            return []

        ts = time.monotonic() if now is None else now
        for child in self._watch_dir.iterdir():
            if not child.is_file():
                continue
            if child.name.startswith(".nexo_tmp_"):
                continue
            if child.suffix.lower() in _PARTIAL_DOWNLOAD_SUFFIXES:
                continue
            resolved = child.resolve()
            if resolved in self._seen_files or resolved in self._pending:
                continue
            if FileFormat.from_path(resolved) is None:
                continue
            try:
                st = resolved.stat()
                self._pending[resolved] = (st.st_size, st.st_mtime, ts)
            except OSError:
                continue

        if self._pending and not self._debounce_timer.isActive():
            self._debounce_timer.start()

        return self._check_pending_stability(now=ts)

    def _check_pending_stability(self, now: float | None = None) -> list[Path]:
        ts = time.monotonic() if now is None else now
        ready: list[Path] = []
        to_remove: list[Path] = []

        for path, (prev_size, prev_mtime, stable_since) in list(self._pending.items()):
            if not path.is_file():
                to_remove.append(path)
                continue
            try:
                st = path.stat()
            except OSError:
                continue

            if st.st_size != prev_size or st.st_mtime != prev_mtime or st.st_size == 0:
                self._pending[path] = (st.st_size, st.st_mtime, ts)
            elif (ts - stable_since) >= self._debounce_seconds:
                # FIX-18: Verify file is readable (not locked by an active writer) before emitting
                try:
                    with path.open("rb") as fh:
                        fh.read(1)
                except OSError:
                    self._pending[path] = (st.st_size, st.st_mtime, ts)
                    continue
                to_remove.append(path)
                self._seen_files.add(path)
                ready.append(path)

        for p in to_remove:
            self._pending.pop(p, None)

        if not self._pending:
            self._debounce_timer.stop()

        for p in ready:
            self.file_ready.emit(p)
        return ready
