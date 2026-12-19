import contextlib
import ctypes
import sys
import uuid
from ctypes import wintypes

import pytest

from lonesome.platform import win32

windows_only = pytest.mark.skipif(sys.platform != "win32", reason="Windows only")

GWL_EXSTYLE = -20
WS_EX_TOPMOST = 0x00000008
WS_POPUP = 0x80000000
WS_VISIBLE = 0x10000000
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_NOACTIVATE = 0x08000000


def test_module_exports_spec_interface():
    for name in ("set_topmost", "system_reduced_motion", "autostart_enabled", "set_autostart"):
        assert callable(getattr(win32, name))


def test_default_autostart_name_is_app_name():
    from lonesome import APP_NAME

    assert win32.autostart_enabled.__defaults__ == (APP_NAME,)
    assert win32.set_autostart.__defaults__ == (APP_NAME,)


@windows_only
def test_system_reduced_motion_matches_raw_query():
    enabled = wintypes.BOOL()
    ok = ctypes.windll.user32.SystemParametersInfoW(0x1042, 0, ctypes.byref(enabled), 0)
    assert ok
    assert win32.system_reduced_motion() is (not enabled.value)


@windows_only
def test_autostart_round_trip_with_throwaway_name():
    name = f"lonesome-test-{uuid.uuid4().hex}"
    command = r'"C:\does\not\exist.exe" --test'
    try:
        assert win32.autostart_enabled(name) is False
        win32.set_autostart(True, command, name)
        assert win32.autostart_enabled(name) is True
        win32.set_autostart(False, command, name)
        assert win32.autostart_enabled(name) is False
        win32.set_autostart(False, command, name)  # disabling twice must not raise
    finally:
        import winreg

        key_path = win32._RUN_KEY
        with (
            winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path, 0, winreg.KEY_SET_VALUE) as key,
            contextlib.suppress(FileNotFoundError),
        ):
            winreg.DeleteValue(key, name)


@windows_only
def test_set_topmost_on_throwaway_offscreen_window():
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    user32.CreateWindowExW.argtypes = [
        wintypes.DWORD,
        wintypes.LPCWSTR,
        wintypes.LPCWSTR,
        wintypes.DWORD,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        wintypes.HWND,
        wintypes.HMENU,
        wintypes.HINSTANCE,
        wintypes.LPVOID,
    ]
    user32.CreateWindowExW.restype = wintypes.HWND
    user32.DestroyWindow.argtypes = [wintypes.HWND]
    user32.DestroyWindow.restype = wintypes.BOOL
    user32.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.GetWindowLongW.restype = ctypes.c_long

    # Why not fully hidden: measured here, z-order changes on a never-shown window were applied or ignored
    # depending on its position. A 1x1 no-activate tool window far off-screen is deterministic, invisible
    # to the user, and cannot take focus.
    hwnd = user32.CreateWindowExW(
        WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW,
        "STATIC",
        "lonesome-test",
        WS_POPUP | WS_VISIBLE,
        -32000,
        -32000,
        1,
        1,
        None,
        None,
        None,
        None,
    )
    assert hwnd
    try:
        assert not user32.GetWindowLongW(hwnd, GWL_EXSTYLE) & WS_EX_TOPMOST
        win32.set_topmost(hwnd, True)
        assert user32.GetWindowLongW(hwnd, GWL_EXSTYLE) & WS_EX_TOPMOST
        win32.set_topmost(hwnd, False)
        assert not user32.GetWindowLongW(hwnd, GWL_EXSTYLE) & WS_EX_TOPMOST
    finally:
        user32.DestroyWindow(hwnd)


@pytest.mark.skipif(sys.platform == "win32", reason="non-Windows no-op behaviour")
def test_non_windows_is_safe():
    win32.set_topmost(0, True)
    assert win32.system_reduced_motion() is False
    assert win32.autostart_enabled("x") is False
    win32.set_autostart(True, "cmd", "x")
    assert win32.autostart_enabled("x") is False
