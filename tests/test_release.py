"""Unit tests for PyInstaller frozen-path resolution, HKCU frozen registry commands, and build_exe.spec."""

from __future__ import annotations

import re
import sys
from pathlib import Path

import main as app_main
from app.config import get_asset_path, get_base_dir, get_exe_dir
from app.core.ocr_engine import find_tessdata_dir
from app.core.win_integration import _build_icon_value, _build_launch_command

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def test_frozen_meipass_and_exe_dir_resolution(tmp_path: Path, monkeypatch) -> None:
    fake_meipass = tmp_path / "_MEI99999"
    fake_assets = fake_meipass / "app" / "assets"
    fake_assets.mkdir(parents=True)
    (fake_assets / "logo.ico").write_bytes(b"ICO")

    fake_exe_dir = tmp_path / "install_dir"
    fake_exe_dir.mkdir(parents=True)
    fake_exe = fake_exe_dir / "NexoConvertor.exe"
    fake_exe.write_bytes(b"MZ")

    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "_MEIPASS", str(fake_meipass), raising=False)
    monkeypatch.setattr(sys, "executable", str(fake_exe))

    assert get_base_dir() == fake_meipass
    assert get_asset_path("logo.ico") == fake_assets / "logo.ico"
    assert get_exe_dir() == fake_exe_dir.resolve()


def test_frozen_hkcu_registry_uses_exe_directly_and_embedded_icon(tmp_path: Path, monkeypatch) -> None:
    fake_meipass = tmp_path / "_MEI12345"
    fake_meipass.mkdir()
    fake_exe = tmp_path / "NexoConvertor.exe"
    fake_exe.write_bytes(b"MZ")

    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "_MEIPASS", str(fake_meipass), raising=False)
    monkeypatch.setattr(sys, "executable", str(fake_exe))

    cmd = _build_launch_command()
    icon = _build_icon_value()

    assert cmd == f'"{fake_exe.resolve()}" "%1"'
    assert "python" not in cmd.lower()
    assert "main.py" not in cmd.lower()
    assert icon == f'"{fake_exe.resolve()}",0'
    assert "_MEI12345" not in icon


def test_frozen_tessdata_resolution_from_meipass(tmp_path: Path, monkeypatch) -> None:
    fake_meipass = tmp_path / "_MEI77777"
    fake_tess = fake_meipass / "app" / "assets" / "tessdata"
    fake_tess.mkdir(parents=True)
    (fake_tess / "ara.traineddata").write_bytes(b"ARA")
    (fake_tess / "eng.traineddata").write_bytes(b"ENG")

    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "_MEIPASS", str(fake_meipass), raising=False)

    found_dir, missing = find_tessdata_dir("ara+eng")
    assert missing == []
    assert found_dir == fake_tess.resolve()


def test_parse_cli_args_skips_smoke_check_flag_and_value(tmp_path: Path) -> None:
    sample = tmp_path / "sample.txt"
    sample.write_text("hello", encoding="utf-8")
    report = tmp_path / "report.json"
    report.write_text("{}", encoding="utf-8")

    paths, smoke_path = app_main._parse_cli_args(
        ["NexoConvertor.exe", str(sample), "--smoke-check", str(report)]
    )
    assert paths == [sample]
    assert smoke_path == report
    assert app_main._parse_cli_paths(["NexoConvertor.exe", str(sample), "--smoke-check", str(report)]) == [sample]


def test_build_exe_spec_static_audit() -> None:
    from app.config import APP_VERSION

    assert APP_VERSION == "1.1.0"

    spec_path = PROJECT_ROOT / "build_exe.spec"
    assert spec_path.is_file(), "build_exe.spec must exist at project root"

    content = spec_path.read_text(encoding="utf-8")
    assert "console=False" in content
    assert "exclude_binaries=True" in content
    assert "COLLECT(" in content
    assert 'icon="app/assets/logo.ico"' in content or "icon='app/assets/logo.ico'" in content
    assert "app/assets/logo.ico" in content
    assert "app/assets/logo.png" in content
    assert "app/assets/icons" in content
    assert "app/assets/tessdata" in content
    for pkg in ("pytest", "tkinter", "matplotlib", "scipy"):
        assert f'"{pkg}"' in content or f"'{pkg}'" in content
    assert not re.search(r"[A-Za-z]:\\Users\\", content), "No hardcoded C:\\Users\\ paths allowed"
    assert not re.search(r"F:\\", content), "No hardcoded F:\\ paths allowed"


def test_inno_setup_script_static_audit() -> None:
    from app.config import APP_VERSION

    iss_path = PROJECT_ROOT / "installer" / "NexoConvertor.iss"
    assert iss_path.is_file(), "installer/NexoConvertor.iss must exist"

    content = iss_path.read_text(encoding="utf-8")
    assert f'#define MyAppVersion "{APP_VERSION}"' in content
    assert "PrivilegesRequired=lowest" in content
    assert "PrivilegesRequiredOverridesAllowed=dialog" in content
    assert "WizardStyle=modern" in content
    assert r"SetupIconFile=..\app\assets\logo.ico" in content
    assert r"UninstallDisplayIcon={app}\{#MyAppExeName}" in content
    assert "Compression=lzma2/ultra64" in content
    assert "SolidCompression=yes" in content
    assert "uninsdeletekey" in content
    assert "ChangesAssociations=yes" in content
    assert "UsePreviousTasks=no" in content
    assert "OutputBaseFilename=NexoConvertor Setup" in content
    assert 'Name: "contextmenu"' in content
    assert "Flags: checkedonce" in content
    assert "Flags: unchecked" not in content
    assert r'Subkey: "Software\Classes\*\shell\NexoConvertor"' in content
    assert r'Subkey: "Software\Classes\Directory\shell\NexoConvertor"' in content
    assert 'ValueName: "MultiSelectModel"; ValueData: "Player"' in content
    assert not re.search(r"[A-Za-z]:\\Users\\", content), "No hardcoded C:\\Users\\ paths allowed"
    assert not re.search(r"F:\\", content), "No hardcoded F:\\ paths allowed"


def test_zero_legacy_beige_or_brass_colors_in_app() -> None:
    forbidden = ("#B5945B", "#F6F4EF", "#EFECE4", "#DFDAD0", "#9E7F49", "#F3EDE1", "#C8A86E")
    app_dir = PROJECT_ROOT / "app"
    hits: list[str] = []
    for py_file in app_dir.rglob("*.py"):
        text = py_file.read_text(encoding="utf-8")
        for hex_code in forbidden:
            if hex_code.lower() in text.lower():
                hits.append(f"{py_file.relative_to(PROJECT_ROOT)}:{hex_code}")
    assert hits == [], f"Legacy beige/brass hex codes still present: {hits}"


def test_single_instance_lock_and_multiselect_retry_backoff(qapp_session, tmp_path: Path) -> None:
    """Verify QLockFile elects one primary and try_send_to_existing_instance retries until server binds."""
    import threading
    import time

    from PySide6.QtCore import QEventLoop, QTimer

    from app.core.ipc import (
        SingleInstanceServer,
        acquire_single_instance_lock,
        try_send_to_existing_instance,
    )

    lock_name = f"NexoConvertor_TestLock_{tmp_path.name}"
    lock1 = acquire_single_instance_lock(lock_name)
    assert lock1 is not None
    try:
        assert acquire_single_instance_lock(lock_name) is None
    finally:
        lock1.unlock()

    # Simulate cold Explorer multi-select: secondary client retries before primary binds QLocalServer
    srv_name = f"NexoConvertor_RetryIPC_{tmp_path.name}"
    sample = tmp_path / "multi_file.txt"
    sample.write_text("hello", encoding="utf-8")

    received: list[list[Path]] = []
    server = SingleInstanceServer(server_name=srv_name)
    server.files_received.connect(lambda paths: received.append(paths))

    sent_ok: list[bool] = []

    def _secondary_sender() -> None:
        ok = try_send_to_existing_instance(
            [sample],
            server_name=srv_name,
            timeout_ms=250,
            retries=15,
            retry_delay_ms=60,
        )
        sent_ok.append(ok)

    t = threading.Thread(target=_secondary_sender, daemon=True)
    t.start()

    # Delay server start by 180ms so client must retry cleanly
    time.sleep(0.18)
    assert server.start()

    loop = QEventLoop()
    QTimer.singleShot(1500, loop.quit)
    server.files_received.connect(lambda _p: loop.quit())
    loop.exec()
    t.join(timeout=3.0)
    server.close()

    assert sent_ok == [True]
    assert received and received[0] == [sample]
