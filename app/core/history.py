"""Lightweight local JSON persistence for the Conversion History drawer."""

from __future__ import annotations

import json
import os
import threading
from dataclasses import asdict
from datetime import datetime
from pathlib import Path

from app.config import get_history_path
from app.core.models import HistoryEntry

MAX_HISTORY_ENTRIES = 100


class HistoryStore:
    """Thread-safe local JSON store for completed conversion and merge jobs."""

    def __init__(self, path: Path | None = None) -> None:
        self._path = path or get_history_path()
        self._lock = threading.Lock()

    def load(self) -> list[HistoryEntry]:
        with self._lock:
            if not self._path.exists():
                return []
            try:
                raw = json.loads(self._path.read_text(encoding="utf-8"))
                if not isinstance(raw, list):
                    return []
                return [
                    HistoryEntry(
                        timestamp=str(item.get("timestamp", "")),
                        mode=str(item.get("mode", "")),
                        input_count=int(item.get("input_count", 1)),
                        target_format=str(item.get("target_format", "")),
                        output_path=str(item.get("output_path", "")),
                        status=str(item.get("status", "Done")),
                    )
                    for item in raw
                    if isinstance(item, dict)
                ]
            except (OSError, json.JSONDecodeError, ValueError):
                return []

    def append(
        self,
        mode: str,
        input_count: int,
        target_format: str,
        output_path: Path | str,
        status: str = "Done",
    ) -> HistoryEntry:
        entry = HistoryEntry(
            timestamp=datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            mode=mode,
            input_count=input_count,
            target_format=target_format,
            output_path=str(output_path),
            status=status,
        )
        entries = self.load()
        entries.insert(0, entry)
        self._save(entries[:MAX_HISTORY_ENTRIES])
        return entry

    def clear(self) -> None:
        self._save([])

    def _save(self, entries: list[HistoryEntry]) -> None:
        with self._lock:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self._path.with_suffix(".tmp")
            tmp.write_text(
                json.dumps([asdict(e) for e in entries], ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            os.replace(tmp, self._path)
