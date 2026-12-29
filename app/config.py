"""Application configuration, PyInstaller-safe asset resolution, and %APPDATA% persistence."""

from __future__ import annotations

import logging
import os
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path

APP_NAME = "NexoConvertor"
APP_VERSION = "1.0.0"
APP_USER_MODEL_ID = "NexoConvertor.Desktop.App.1"


def get_base_dir() -> Path:
    """Return the runtime bundle directory (supports source, PyInstaller --onefile, and --onedir _internal)."""
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        return Path(meipass)
    if getattr(sys, "frozen", False):
        exe_parent = Path(sys.executable).resolve().parent
        internal = exe_parent / "_internal"
        return internal if internal.is_dir() else exe_parent
    return Path(__file__).resolve().parent.parent


def get_exe_dir() -> Path:
    """Return the directory beside the running executable (or project root in source mode)."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return get_base_dir()


def get_asset_path(filename: str) -> Path:
    """Resolve an asset inside app/assets/ safely in dev and frozen builds."""
    return get_base_dir() / "app" / "assets" / filename


def get_appdata_dir() -> Path:
    """Return %APPDATA%\\NexoConvertor\\ so config/history/logs work from Program Files."""
    base = os.environ.get("APPDATA")
    root = Path(base) if base else (Path.home() / "AppData" / "Roaming")
    app_dir = root / APP_NAME
    app_dir.mkdir(parents=True, exist_ok=True)
    return app_dir


def get_logs_dir() -> Path:
    """Return the writable logs directory inside %APPDATA%\\NexoConvertor\\logs."""
    logs_dir = get_appdata_dir() / "logs"
    logs_dir.mkdir(parents=True, exist_ok=True)
    return logs_dir


def get_history_path() -> Path:
    """Return %APPDATA%\\NexoConvertor\\history.json."""
    return get_appdata_dir() / "history.json"


def get_settings_path() -> Path:
    """Return %APPDATA%\\NexoConvertor\\settings.json."""
    return get_appdata_dir() / "settings.json"


def get_presets_path() -> Path:
    """Return %APPDATA%\\NexoConvertor\\presets.json."""
    return get_appdata_dir() / "presets.json"


def get_clipboard_staging_dir() -> Path:
    """Return %APPDATA%\\NexoConvertor\\clipboard_staging for pasted screenshots/text."""
    staging = get_appdata_dir() / "clipboard_staging"
    staging.mkdir(parents=True, exist_ok=True)
    return staging


def setup_logging() -> logging.Logger:
    """Configure rotating UTF-8 file logging in %APPDATA%\\NexoConvertor\\logs\\app.log."""
    logger = logging.getLogger("nexoconvertor")
    if logger.handlers:
        return logger

    logger.setLevel(logging.INFO)
    log_file = get_logs_dir() / "app.log"
    handler = RotatingFileHandler(
        log_file,
        maxBytes=2 * 1024 * 1024,
        backupCount=3,
        encoding="utf-8",
    )
    formatter = logging.Formatter(
        "%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )
    handler.setFormatter(formatter)
    logger.addHandler(handler)
    return logger
