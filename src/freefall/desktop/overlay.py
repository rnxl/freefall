"""Pause only the owning Oxytocin cursor window while capturing unmodified pixels."""

from __future__ import annotations

import ctypes
import os
from contextlib import contextmanager
from ctypes import wintypes


def _connection():
    raw = os.environ.get("OXYTOCIN_CURSOR_HWND", "")
    owner = os.environ.get("OXYTOCIN_CURSOR_PID", "")
    if not raw.isdecimal() or not owner.isdecimal():
        return None
    user = ctypes.WinDLL("user32", use_last_error=True)
    user.IsWindow.argtypes = [wintypes.HWND]
    user.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    user.SendMessageTimeoutW.argtypes = [wintypes.HWND, wintypes.UINT, ctypes.c_size_t, ctypes.c_ssize_t,
                                         wintypes.UINT, wintypes.UINT, ctypes.POINTER(ctypes.c_size_t)]
    user.SendMessageTimeoutW.restype = ctypes.c_ssize_t
    handle, pid = int(raw), wintypes.DWORD()
    user.GetWindowThreadProcessId(handle, ctypes.byref(pid))
    if not user.IsWindow(handle) or pid.value != int(owner):
        raise RuntimeError("The AI cursor window is unavailable; reopen Oxytocin")
    return user, handle


@contextmanager
def paused():
    connection = _connection()
    if connection is None:
        yield
        return
    user, handle = connection
    result = ctypes.c_size_t()
    if not user.SendMessageTimeoutW(handle, 0x8116, 1, 0, 2, 1000, ctypes.byref(result)):
        raise RuntimeError("The AI cursor did not acknowledge the screenshot pause")
    try:
        # Wait for DWM to compose the hidden window before reading desktop pixels.
        ctypes.WinDLL("dwmapi").DwmFlush()
        yield
    finally:
        user.SendMessageTimeoutW(handle, 0x8116, 0, 0, 2, 1000, ctypes.byref(result))
