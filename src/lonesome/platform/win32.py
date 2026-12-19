"""Thin Win32 helpers (ctypes + winreg). Everything is a safe no-op on other platforms."""

from __future__ import annotations

import contextlib
import ctypes
import os
import sys
from ctypes import wintypes

from lonesome import APP_NAME

_IS_WINDOWS = sys.platform == "win32"

# SetWindowPos
_HWND_TOPMOST = -1
_HWND_NOTOPMOST = -2
_SWP_NOSIZE = 0x0001
_SWP_NOMOVE = 0x0002
_SWP_NOACTIVATE = 0x0010

# SystemParametersInfoW; documented as: pvParam points to a BOOL that receives TRUE if animations are
# enabled, FALSE otherwise.
_SPI_GETCLIENTAREAANIMATION = 0x1042

_RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"

_user32 = None


def _get_user32():
    """Load user32 once, with explicit prototypes so 64-bit handles are not truncated to C int."""
    global _user32
    if _user32 is None:
        lib = ctypes.WinDLL("user32", use_last_error=True)
        lib.SetWindowPos.argtypes = [
            wintypes.HWND,
            wintypes.HWND,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            wintypes.UINT,
        ]
        lib.SetWindowPos.restype = wintypes.BOOL
        lib.SystemParametersInfoW.argtypes = [wintypes.UINT, wintypes.UINT, ctypes.c_void_p, wintypes.UINT]
        lib.SystemParametersInfoW.restype = wintypes.BOOL
        lib.GetForegroundWindow.argtypes = []
        lib.GetForegroundWindow.restype = wintypes.HWND
        lib.SetForegroundWindow.argtypes = [wintypes.HWND]
        lib.SetForegroundWindow.restype = wintypes.BOOL
        lib.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
        lib.GetWindowThreadProcessId.restype = wintypes.DWORD
        _user32 = lib
    return _user32


def set_topmost(hwnd: int, enabled: bool) -> None:
    """Toggle always-on-top without recreating the window.

    Changing Qt window flags would recreate the native window and drop the no-activate styles, so the
    z-order is changed directly. SWP_NOACTIVATE keeps focus where it was.
    """
    if not _IS_WINDOWS:
        return
    insert_after = _HWND_TOPMOST if enabled else _HWND_NOTOPMOST
    _get_user32().SetWindowPos(hwnd, insert_after, 0, 0, 0, 0, _SWP_NOMOVE | _SWP_NOSIZE | _SWP_NOACTIVATE)


def foreground_window() -> int:
    """Handle of the window the user is working in, or 0."""
    if not _IS_WINDOWS:
        return 0
    return _get_user32().GetForegroundWindow() or 0


def set_foreground(hwnd: int) -> None:
    if _IS_WINDOWS and hwnd:
        _get_user32().SetForegroundWindow(hwnd)


def return_foreground(hwnd: int) -> None:
    """Give focus back to `hwnd`, unless the user has already moved on to another app."""
    current = foreground_window()
    if current:
        owner = wintypes.DWORD(0)
        _get_user32().GetWindowThreadProcessId(current, ctypes.byref(owner))
        if owner.value != os.getpid():
            return
    set_foreground(hwnd)


def system_reduced_motion() -> bool:
    """True when the user turned off "Animation effects" in Windows settings."""
    if not _IS_WINDOWS:
        return False
    enabled = wintypes.BOOL(True)
    ok = _get_user32().SystemParametersInfoW(_SPI_GETCLIENTAREAANIMATION, 0, ctypes.byref(enabled), 0)
    if not ok:
        return False  # unknown: do not strip animation from someone who never asked
    return not enabled.value


def autostart_enabled(name: str = APP_NAME) -> bool:
    if not _IS_WINDOWS:
        return False
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _RUN_KEY, 0, winreg.KEY_READ) as key:
            value, _ = winreg.QueryValueEx(key, name)
    except OSError:
        return False
    return bool(value)


def set_autostart(enabled: bool, command: str, name: str = APP_NAME) -> None:
    if not _IS_WINDOWS:
        return
    import winreg

    with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, _RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
        if enabled:
            winreg.SetValueEx(key, name, 0, winreg.REG_SZ, command)
        else:
            # Already off is fine.
            with contextlib.suppress(FileNotFoundError):
                winreg.DeleteValue(key, name)
