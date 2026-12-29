"""One-command Windows release builder: PyInstaller (--onedir) + Inno Setup 6 + Portable ZIP + SHA256SUMS."""

from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
import sys
import time
import zipfile
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app.config import APP_VERSION  # noqa: E402

SPEC_PATH = PROJECT_ROOT / "build_exe.spec"
ISS_PATH = PROJECT_ROOT / "installer" / "NexoConvertor.iss"
BUILD_DIR = PROJECT_ROOT / "build"
DIST_DIR = PROJECT_ROOT / "dist"
RELEASE_DIR = PROJECT_ROOT / "release"
ONEDIR_OUT = DIST_DIR / "NexoConvertor"
EXE_OUT = ONEDIR_OUT / "NexoConvertor.exe"
SETUP_OUT = RELEASE_DIR / "NexoConvertor Setup.exe"
PORTABLE_ZIP_OUT = RELEASE_DIR / f"NexoConvertor-{APP_VERSION}-Portable.zip"
SHA256_OUT = RELEASE_DIR / "SHA256SUMS.txt"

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


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _create_portable_zip(source_dir: Path, zip_path: Path) -> None:
    """Package dist/NexoConvertor/ into a clean portable ZIP archive."""
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for file_path in sorted(source_dir.rglob("*")):
            if file_path.is_file():
                arcname = Path(source_dir.name) / file_path.relative_to(source_dir)
                zf.write(file_path, arcname.as_posix())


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

    print(f"[1/6] Cleaning build/, dist/, and release/ in {PROJECT_ROOT} ...")
    _stop_running_app()
    _clean_dirs(BUILD_DIR, DIST_DIR, RELEASE_DIR)
    RELEASE_DIR.mkdir(parents=True, exist_ok=True)

    print("[2/6] Building fast --onedir bundle with PyInstaller ...")
    pyi_cmd = [sys.executable, "-m", "PyInstaller", "--clean", "--noconfirm", str(SPEC_PATH)]
    pyi_res = subprocess.run(pyi_cmd, cwd=str(PROJECT_ROOT))
    if pyi_res.returncode != 0:
        print(f"ERROR: PyInstaller failed with exit code {pyi_res.returncode}", file=sys.stderr)
        return pyi_res.returncode

    if not EXE_OUT.is_file() or not (ONEDIR_OUT / "_internal").is_dir():
        print(f"ERROR: Expected --onedir output missing at {ONEDIR_OUT}", file=sys.stderr)
        return 1

    print(f"[3/6] Compiling installer with Inno Setup ({iscc}) ...")
    iscc_res = subprocess.run([str(iscc), str(ISS_PATH)], cwd=str(PROJECT_ROOT))
    if iscc_res.returncode != 0:
        print(f"ERROR: ISCC.exe failed with exit code {iscc_res.returncode}", file=sys.stderr)
        return iscc_res.returncode

    if not SETUP_OUT.is_file():
        print(f"ERROR: Expected installer not produced at {SETUP_OUT}", file=sys.stderr)
        return 1

    print(f"[4/6] Packaging Portable ZIP ({PORTABLE_ZIP_OUT.name}) ...")
    _create_portable_zip(ONEDIR_OUT, PORTABLE_ZIP_OUT)

    print(f"[5/6] Generating SHA-256 checksums ({SHA256_OUT.name}) ...")
    checksum_lines = [
        f"{_sha256_file(SETUP_OUT)}  {SETUP_OUT.name}",
        f"{_sha256_file(PORTABLE_ZIP_OUT)}  {PORTABLE_ZIP_OUT.name}",
    ]
    SHA256_OUT.write_text("\n".join(checksum_lines) + "\n", encoding="utf-8", newline="\n")

    print("[6/6] Cleaning temporary build/ folder ...")
    _clean_dirs(BUILD_DIR)

    onedir_mb = _dir_size_bytes(ONEDIR_OUT) / (1024 * 1024)
    exe_mb = EXE_OUT.stat().st_size / (1024 * 1024)
    setup_mb = SETUP_OUT.stat().st_size / (1024 * 1024)
    zip_mb = PORTABLE_ZIP_OUT.stat().st_size / (1024 * 1024)
    print(f"\nBuild Complete (v{APP_VERSION}):")
    print(f"  --onedir App : {EXE_OUT} ({exe_mb:.2f} MB launcher; {onedir_mb:.2f} MB total folder)")
    print(f"  Installer    : {SETUP_OUT} ({setup_mb:.2f} MB compressed)")
    print(f"  Portable ZIP : {PORTABLE_ZIP_OUT} ({zip_mb:.2f} MB)")
    print(f"  Checksums    : {SHA256_OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
