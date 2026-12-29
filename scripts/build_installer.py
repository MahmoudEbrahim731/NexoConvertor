"""One-command Windows release builder: PyInstaller (--onedir) + Inno Setup 6 (NexoConvertor Setup.exe)."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
SPEC_PATH = PROJECT_ROOT / "build_exe.spec"
ISS_PATH = PROJECT_ROOT / "installer" / "NexoConvertor.iss"
BUILD_DIR = PROJECT_ROOT / "build"
DIST_DIR = PROJECT_ROOT / "dist"
RELEASE_DIR = PROJECT_ROOT / "release"
ONEDIR_OUT = DIST_DIR / "NexoConvertor"
EXE_OUT = ONEDIR_OUT / "NexoConvertor.exe"
SETUP_OUT = RELEASE_DIR / "NexoConvertor Setup.exe"

INNO_INSTALL_CMD = (
    "winget install --id JRSoftware.InnoSetup -e "
    "--accept-package-agreements --accept-source-agreements"
)


def find_iscc() -> Path | None:
    """Locate Inno Setup 6 compiler (ISCC.exe) dynamically without hardcoded user paths."""
    found_path = shutil.which("ISCC") or shutil.which("iscc")
    if found_path:
        return Path(found_path)

    candidates = [
        Path(r"C:\Program Files (x86)\Inno Setup 6\ISCC.exe"),
        Path(r"C:\Program Files\Inno Setup 6\ISCC.exe"),
    ]
    local_app_data = os.environ.get("LOCALAPPDATA")
    if local_app_data:
        candidates.append(Path(local_app_data) / "Programs" / "Inno Setup 6" / "ISCC.exe")

    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return None


def _stop_running_app() -> None:
    if os.name != "nt":
        return
    subprocess.run(
        [
            "powershell",
            "-NoProfile",
            "-Command",
            "Get-Process -Name NexoConvertor -ErrorAction SilentlyContinue | Stop-Process -Force",
        ],
        check=False,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


def _clean_dirs(*dirs: Path) -> None:
    for d in dirs:
        if not d.exists():
            continue
        for attempt in range(5):
            try:
                shutil.rmtree(d)
                break
            except PermissionError:
                if attempt == 4:
                    raise
                time.sleep(0.6)


def _dir_size_bytes(directory: Path) -> int:
    return sum(p.stat().st_size for p in directory.rglob("*") if p.is_file())


def main() -> int:
    if not SPEC_PATH.is_file():
        print(f"ERROR: Missing PyInstaller spec: {SPEC_PATH}", file=sys.stderr)
        return 1
    if not ISS_PATH.is_file():
        print(f"ERROR: Missing Inno Setup script: {ISS_PATH}", file=sys.stderr)
        return 1

    iscc = find_iscc()
    if iscc is None:
        print(
            "ERROR: Inno Setup 6 (ISCC.exe) was not found.\n"
            f"Install it via:\n  {INNO_INSTALL_CMD}",
            file=sys.stderr,
        )
        return 1

    print(f"[1/4] Cleaning build/, dist/, and release/ in {PROJECT_ROOT} ...")
    _stop_running_app()
    _clean_dirs(BUILD_DIR, DIST_DIR, RELEASE_DIR)
    RELEASE_DIR.mkdir(parents=True, exist_ok=True)

    print("[2/4] Building fast --onedir bundle with PyInstaller ...")
    pyi_cmd = [sys.executable, "-m", "PyInstaller", "--clean", "--noconfirm", str(SPEC_PATH)]
    pyi_res = subprocess.run(pyi_cmd, cwd=str(PROJECT_ROOT))
    if pyi_res.returncode != 0:
        print(f"ERROR: PyInstaller failed with exit code {pyi_res.returncode}", file=sys.stderr)
        return pyi_res.returncode

    if not EXE_OUT.is_file() or not (ONEDIR_OUT / "_internal").is_dir():
        print(f"ERROR: Expected --onedir output missing at {ONEDIR_OUT}", file=sys.stderr)
        return 1

    print(f"[3/4] Compiling installer with Inno Setup ({iscc}) ...")
    iscc_res = subprocess.run([str(iscc), str(ISS_PATH)], cwd=str(PROJECT_ROOT))
    if iscc_res.returncode != 0:
        print(f"ERROR: ISCC.exe failed with exit code {iscc_res.returncode}", file=sys.stderr)
        return iscc_res.returncode

    if not SETUP_OUT.is_file():
        print(f"ERROR: Expected installer not produced at {SETUP_OUT}", file=sys.stderr)
        return 1

    print("[4/4] Cleaning temporary build/ folder ...")
    _clean_dirs(BUILD_DIR)

    onedir_mb = _dir_size_bytes(ONEDIR_OUT) / (1024 * 1024)
    exe_mb = EXE_OUT.stat().st_size / (1024 * 1024)
    setup_mb = SETUP_OUT.stat().st_size / (1024 * 1024)
    print("\nBuild Complete:")
    print(f"  --onedir App : {EXE_OUT} ({exe_mb:.2f} MB launcher; {onedir_mb:.2f} MB total folder)")
    print(f"  Installer    : {SETUP_OUT} ({setup_mb:.2f} MB compressed)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
