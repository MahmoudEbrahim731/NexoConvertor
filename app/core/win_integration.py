"""Windows HKCU Right-Click Context Menu (no Admin/UAC) and Global Hotkey (Ctrl+Shift+N)."""

from __future__ import annotations

import ctypes
import os
import sys
from collections.abc import Callable
from pathlib import Path

from PySide6.QtCore import QAbstractNativeEventFilter

from app.config import APP_NAME, get_asset_path

_HKCU_SHELL_KEY = r"Software\Classes\*\shell\NexoConvertor"
_HKCU_CMD_KEY = rf"{_HKCU_SHELL_KEY}\command"
_HKCU_DIR_SHELL_KEY = r"Software\Classes\Directory\shell\NexoConvertor"
_HKCU_DIR_CMD_KEY = rf"{_HKCU_DIR_SHELL_KEY}\command"

_WM_HOTKEY = 0x0312
_MOD_CONTROL = 0x0002
_MOD_SHIFT = 0x0004
_MOD_NOREPEAT = 0x4000
_VK_N = 0x4E
_HOTKEY_ID = 0x4E58  # "NX"

_DWMWA_USE_IMMUTABLE_DARK_MODE = 20
_DWMWA_USE_IMMUTABLE_DARK_MODE_LEGACY = 19
_DWMWA_CAPTION_COLOR = 35
_DARK_CAPTION_COLORREF = 0x00120D0B  # #0B0D12 in BGR
_LIGHT_CAPTION_COLORREF = 0x00F8F6F5  # #F5F6F8 in BGR


def apply_windows_titlebar_theme(hwnd: int, dark: bool) -> bool:
    """Sync native Windows 10/11 title bar appearance with Dark/Light mode via dwmapi."""
    if os.name != "nt" or not hwnd:
        return False
    try:
        dwmapi = ctypes.windll.dwmapi
        hwnd_ptr = ctypes.c_void_p(int(hwnd))
        dark_flag = ctypes.c_int(1 if dark else 0)
        hr = dwmapi.DwmSetWindowAttribute(
            hwnd_ptr,
            ctypes.c_uint(_DWMWA_USE_IMMUTABLE_DARK_MODE),
            ctypes.byref(dark_flag),
            ctypes.sizeof(dark_flag),
        )
        if hr != 0:
            hr = dwmapi.DwmSetWindowAttribute(
                hwnd_ptr,
                ctypes.c_uint(_DWMWA_USE_IMMUTABLE_DARK_MODE_LEGACY),
                ctypes.byref(dark_flag),
                ctypes.sizeof(dark_flag),
            )
        # Optional Windows 11 exact caption background tint (safely ignored on Win10)
        try:
            caption = ctypes.c_uint(_DARK_CAPTION_COLORREF if dark else _LIGHT_CAPTION_COLORREF)
            dwmapi.DwmSetWindowAttribute(
                hwnd_ptr,
                ctypes.c_uint(_DWMWA_CAPTION_COLOR),
                ctypes.byref(caption),
                ctypes.sizeof(caption),
            )
        except Exception:
            pass
        return hr == 0
    except Exception:
        return False


def _build_launch_command() -> str:
    if getattr(sys, "frozen", False):
        return f'"{Path(sys.executable).resolve()}" "%1"'
    python_exe = Path(sys.executable).resolve()
    pythonw = python_exe.with_name("pythonw.exe")
    launcher = pythonw if pythonw.is_file() else python_exe
    main_py = Path(__file__).resolve().parent.parent.parent / "main.py"
    return f'"{launcher}" "{main_py}" "%1"'


def _build_icon_value() -> str | None:
    if getattr(sys, "frozen", False):
        return f'"{Path(sys.executable).resolve()}",0'
    ico_path = get_asset_path("logo.ico")
    return str(ico_path.resolve()) if ico_path.is_file() else None


def is_context_menu_registered() -> bool:
    """Return True if 'Convert with NexoConvertor' is registered under HKCU."""
    if os.name != "nt":
        return False
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _HKCU_SHELL_KEY):
            return True
    except OSError:
        return False


def _notify_shell_associations_changed() -> None:
    """Notify Windows Explorer immediately so new/removed context-menu verbs appear without reboot."""
    if os.name != "nt":
        return
    try:
        ctypes.windll.shell32.SHChangeNotify(0x08000000, 0x0000, None, None)
    except Exception:
        pass


def _build_context_menu_entries() -> list[tuple[str, dict[str, str], str, str]]:
    """Build exact HKCU registry structure matching installer/NexoConvertor.iss."""
    icon_val = _build_icon_value()
    launch_cmd = _build_launch_command()
    entries: list[tuple[str, dict[str, str], str, str]] = []
    for shell_key, cmd_key in (
        (_HKCU_SHELL_KEY, _HKCU_CMD_KEY),
        (_HKCU_DIR_SHELL_KEY, _HKCU_DIR_CMD_KEY),
    ):
        values: dict[str, str] = {
            "": f"Convert with {APP_NAME}",
            "MultiSelectModel": "Player",
        }
        if icon_val:
            values["Icon"] = icon_val
        entries.append((shell_key, values, cmd_key, launch_cmd))
    return entries


def register_context_menu() -> tuple[bool, str]:
    """Register HKCU file & folder right-click verbs with MultiSelectModel=Player (no Admin/UAC)."""
    if os.name != "nt":
        return False, "Context menu integration is only available on Windows."
    import winreg

    try:
        for shell_key, values, cmd_key, launch_cmd in _build_context_menu_entries():
            with winreg.CreateKey(winreg.HKEY_CURRENT_USER, shell_key) as key:
                for val_name, val_data in values.items():
                    winreg.SetValueEx(key, val_name, 0, winreg.REG_SZ, val_data)
            with winreg.CreateKey(winreg.HKEY_CURRENT_USER, cmd_key) as c_key:
                winreg.SetValueEx(c_key, "", 0, winreg.REG_SZ, launch_cmd)
        _notify_shell_associations_changed()
        return True, f"Registered 'Convert with {APP_NAME}' in Explorer right-click menu."
    except OSError as exc:
        return False, f"Failed to register context menu: {exc}"


def unregister_context_menu() -> tuple[bool, str]:
    """Remove HKCU file & folder right-click context menu entries cleanly."""
    if os.name != "nt":
        return False, "Context menu integration is only available on Windows."
    import winreg

    try:
        for key_path in (_HKCU_CMD_KEY, _HKCU_SHELL_KEY, _HKCU_DIR_CMD_KEY, _HKCU_DIR_SHELL_KEY):
            try:
                winreg.DeleteKey(winreg.HKEY_CURRENT_USER, key_path)
            except FileNotFoundError:
                pass
        _notify_shell_associations_changed()
        return True, "Removed right-click context menu entry."
    except OSError as exc:
        return False, f"Failed to remove context menu: {exc}"


class _MSG(ctypes.Structure):
    _fields_ = [
        ("hwnd", ctypes.c_void_p),
        ("message", ctypes.c_uint),
        ("wParam", ctypes.c_size_t),
        ("lParam", ctypes.c_ssize_t),
        ("time", ctypes.c_uint),
        ("pt_x", ctypes.c_long),
        ("pt_y", ctypes.c_long),
    ]


class GlobalHotkeyFilter(QAbstractNativeEventFilter):
    """Registers Windows Ctrl+Shift+N global hotkey via user32.RegisterHotKey (zero polling)."""

    def __init__(self, callback: Callable[[], None]) -> None:
        super().__init__()
        self._callback = callback
        self._registered = False
        self._hwnd: int | None = None

    def register(self, hwnd: int | None = None) -> bool:
        if os.name != "nt" or self._registered:
            return self._registered
        try:
            target_hwnd = int(hwnd) if hwnd else 0
            ok = ctypes.windll.user32.RegisterHotKey(
                ctypes.c_void_p(target_hwnd),
                _HOTKEY_ID,
                _MOD_CONTROL | _MOD_SHIFT | _MOD_NOREPEAT,
                _VK_N,
            )
            if ok:
                self._registered = True
                self._hwnd = target_hwnd
            return bool(ok)
        except Exception:
            return False

    def unregister(self) -> None:
        if os.name != "nt" or not self._registered:
            return
        try:
            ctypes.windll.user32.UnregisterHotKey(ctypes.c_void_p(self._hwnd or 0), _HOTKEY_ID)
        except Exception:
            pass
        self._registered = False
        self._hwnd = None

    def nativeEventFilter(self, event_type, message):  # type: ignore[override]
        if self._registered and os.name == "nt":
            try:
                if bytes(event_type) in (b"windows_generic_MSG", b"windows_dispatcher_MSG"):
                    msg_ptr = int(message)
                    msg = _MSG.from_address(msg_ptr)
                    if msg.message == _WM_HOTKEY and msg.wParam == _HOTKEY_ID:
                        self._callback()
                        return True, 0
            except Exception:
                pass
        return False, 0
