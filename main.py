"""NexoConvertor — Windows 10/11 desktop entry point with Single-Instance IPC & lazy startup."""

from __future__ import annotations

import ctypes
import os
import sys
from pathlib import Path

from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication

from app.config import APP_NAME, APP_USER_MODEL_ID, get_asset_path, setup_logging
from app.core.ipc import (
    SingleInstanceServer,
    acquire_single_instance_lock,
    try_send_to_existing_instance,
)
from app.ui.main_window import MainWindow


def _bind_windows_taskbar_id() -> None:
    """Bind an explicit Windows AppUserModelID so taskbar displays app/assets/logo.ico."""
    if os.name == "nt":
        try:
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_USER_MODEL_ID)
        except Exception:
            pass


def _parse_cli_args(argv: list[str]) -> tuple[list[Path], Path | None]:
    paths: list[Path] = []
    smoke_report: Path | None = None
    i = 1
    while i < len(argv):
        raw = argv[i]
        if raw == "--smoke-check" and i + 1 < len(argv):
            smoke_report = Path(argv[i + 1])
            i += 2
            continue
        if raw.startswith("-"):
            i += 1
            continue
        p = Path(raw)
        if p.exists():
            paths.append(p)
        i += 1
    return paths, smoke_report


def _parse_cli_paths(argv: list[str]) -> list[Path]:
    paths, _ = _parse_cli_args(argv)
    return paths


def _install_smoke_check(window: MainWindow, report_path: Path) -> None:
    """Run an automated frozen/source end-to-end diagnostic check and write JSON report."""
    import importlib
    import json

    from PySide6.QtCore import QTimer, qInstallMessageHandler
    from PySide6.QtWidgets import QSystemTrayIcon

    qt_warnings: list[str] = []

    def _msg_handler(_mode, _ctx, message: str) -> None:
        if message:
            qt_warnings.append(message)

    qInstallMessageHandler(_msg_handler)

    heavy_loaded_at_startup = [
        mod
        for mod in (
            "pandas",
            "openpyxl",
            "pymupdf",
            "fitz",
            "docx",
            "PIL",
            "pillow_heif",
            "pytesseract",
            "PySide6.QtSvg",
        )
        if mod in sys.modules
    ]

    def _finish() -> None:
        from app.core.ocr_engine import find_tessdata_dir, get_ocr_status
        from app.core.win_integration import _build_icon_value, _build_launch_command

        app_inst = QApplication.instance()
        get_qss = lambda: (
            app_inst.styleSheet() if isinstance(app_inst, QApplication) else window.styleSheet()
        )
        initial_theme = window._theme
        initial_qss = get_qss()
        window.toggle_theme()
        toggled_theme = window._theme
        toggled_qss = get_qss()
        window.toggle_theme()
        restored_theme = window._theme
        theme_toggle_ok = (
            toggled_theme != initial_theme
            and bool(toggled_qss)
            and toggled_qss != initial_qss
            and restored_theme == initial_theme
        )

        tessdata_dir, tessdata_missing = find_tessdata_dir("ara+eng")
        ocr_ready, ocr_status = get_ocr_status()

        meipass_raw = getattr(sys, "_MEIPASS", None)
        meipass_path = Path(meipass_raw).resolve() if meipass_raw else None
        tessdata_in_meipass = bool(
            meipass_path
            and tessdata_dir is not None
            and str(tessdata_dir.resolve()).lower().startswith(str(meipass_path).lower())
        )

        required_modules = [
            "app.core.converters.document",
            "app.core.converters.data",
            "app.core.converters.image",
            "app.core.converters.media",
            "app.core.merger",
            "pymupdf",
            "docx",
            "PIL",
            "PIL.ImageCms",
            "pillow_heif",
            "PySide6.QtSvg",
            "pandas",
            "openpyxl",
            "pytesseract",
            "lxml.etree",
            "bs4",
            "markdown",
            "markdownify",
            "striprtf",
        ]
        import_errors: dict[str, str] = {}
        for mod_name in required_modules:
            try:
                importlib.import_module(mod_name)
            except Exception as exc:
                import_errors[mod_name] = repr(exc)

        payload = {
            "frozen": bool(getattr(sys, "frozen", False)),
            "meipass": str(meipass_path) if meipass_path else None,
            "meipass_exists": bool(meipass_path and meipass_path.is_dir()),
            "executable": str(Path(sys.executable).resolve()),
            "logo_ico_exists": get_asset_path("logo.ico").is_file(),
            "logo_png_exists": get_asset_path("logo.png").is_file(),
            "window_icon_valid": not window.windowIcon().isNull(),
            "tray_available": QSystemTrayIcon.isSystemTrayAvailable(),
            "tray_icon_valid": bool(window._tray is not None and not window._tray.icon().isNull()),
            "heavy_loaded_at_startup": heavy_loaded_at_startup,
            "theme_toggle_ok": theme_toggle_ok,
            "qt_warnings": qt_warnings,
            "queued_files": [str(item.source_path.resolve()) for item in window.queue_panel._items],
            "tessdata_dir": str(tessdata_dir) if tessdata_dir else None,
            "tessdata_in_meipass": tessdata_in_meipass,
            "tessdata_missing": tessdata_missing,
            "ocr_ready": ocr_ready,
            "ocr_status": ocr_status,
            "hkcu_command": _build_launch_command(),
            "hkcu_icon": _build_icon_value(),
            "bundled_imports_ok": len(import_errors) == 0,
            "import_errors": import_errors,
        }
        report_path.parent.mkdir(parents=True, exist_ok=True)
        report_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
        qInstallMessageHandler(None)
        window.quit_application()

    QTimer.singleShot(4500, _finish)


def main() -> int:
    setup_logging()
    _bind_windows_taskbar_id()

    cli_paths, smoke_report = _parse_cli_args(sys.argv)
    instance_lock = None
    if smoke_report is None:
        instance_lock = acquire_single_instance_lock()
        if instance_lock is None:
            # Another instance is already running or booting (e.g. Explorer multi-select); retry delivery
            if try_send_to_existing_instance(cli_paths, retries=25, retry_delay_ms=150):
                return 0
            # Primary exited before we connected; try taking over cleanly
            instance_lock = acquire_single_instance_lock()
            if instance_lock is None and try_send_to_existing_instance(cli_paths, retries=10, retry_delay_ms=150):
                return 0

    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setQuitOnLastWindowClosed(False)

    ico_path = get_asset_path("logo.ico")
    if ico_path.is_file():
        app.setWindowIcon(QIcon(str(ico_path)))

    window = MainWindow()

    ipc_server = SingleInstanceServer(parent=window)
    ipc_server.files_received.connect(window.add_files_to_queue)
    ipc_server.activate_requested.connect(window.summon_window)
    ipc_server.start()

    def _cleanup_on_quit() -> None:
        ipc_server.close()
        if instance_lock is not None:
            instance_lock.unlock()
        ocr_mod = sys.modules.get("app.core.ocr_engine")
        if ocr_mod is not None and hasattr(ocr_mod, "terminate_active_subprocesses"):
            ocr_mod.terminate_active_subprocesses()
        media_mod = sys.modules.get("app.core.converters.media")
        if media_mod is not None and hasattr(media_mod, "terminate_active_subprocesses"):
            media_mod.terminate_active_subprocesses()

    app.aboutToQuit.connect(_cleanup_on_quit)

    if cli_paths:
        window.add_files_to_queue(cli_paths)

    window.show()

    if smoke_report is not None:
        _install_smoke_check(window, smoke_report)

    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
