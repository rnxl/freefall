"""Small, read-only Win32 facts that accompany the selected display's screenshot."""

from __future__ import annotations

import ctypes
from ctypes import wintypes
from pathlib import PureWindowsPath


class SessionDetails(ctypes.Structure):
    """WTSINFOEX_LEVEL1_W, matching the Windows SDK alignment."""
    _fields_ = [("session_id", wintypes.DWORD), ("state", ctypes.c_int), ("flags", wintypes.LONG),
                ("station", wintypes.WCHAR * 33), ("user", wintypes.WCHAR * 21), ("domain", wintypes.WCHAR * 18),
                ("logon", ctypes.c_int64), ("connect", ctypes.c_int64), ("disconnect", ctypes.c_int64),
                ("last_input", ctypes.c_int64), ("current", ctypes.c_int64),
                ("incoming", wintypes.DWORD), ("outgoing", wintypes.DWORD),
                ("incoming_frames", wintypes.DWORD), ("outgoing_frames", wintypes.DWORD),
                ("incoming_compressed", wintypes.DWORD), ("outgoing_compressed", wintypes.DWORD)]


class SessionInfo(ctypes.Structure):
    _fields_ = [("level", wintypes.DWORD), ("details", SessionDetails)]


def process_info(handle):
    user, kernel = ctypes.WinDLL("user32", use_last_error=True), ctypes.WinDLL("kernel32", use_last_error=True)
    user.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.QueryFullProcessImageNameW.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)]
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    pid, process = wintypes.DWORD(), ""
    user.GetWindowThreadProcessId(handle, ctypes.byref(pid))
    process_handle = kernel.OpenProcess(0x1000, False, pid.value)
    if process_handle:
        try:
            path, size = ctypes.create_unicode_buffer(32768), wintypes.DWORD(32768)
            if kernel.QueryFullProcessImageNameW(process_handle, 0, path, ctypes.byref(size)):
                process = PureWindowsPath(path.value).name
        finally:
            kernel.CloseHandle(process_handle)
    return {"process": process, "pid": pid.value}


def input_available():
    """Read the current session's lock state; never unlock or switch desktops."""
    wts = ctypes.WinDLL("wtsapi32", use_last_error=True)
    wts.WTSQuerySessionInformationW.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.c_int,
                                               ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(wintypes.DWORD)]
    wts.WTSQuerySessionInformationW.restype = wintypes.BOOL
    wts.WTSFreeMemory.argtypes = [ctypes.c_void_p]
    pointer, size = ctypes.c_void_p(), wintypes.DWORD()
    if not wts.WTSQuerySessionInformationW(None, 0xFFFFFFFF, 25, ctypes.byref(pointer), ctypes.byref(size)):
        return False
    try:
        if size.value < ctypes.sizeof(SessionInfo):
            return False
        info = ctypes.cast(pointer, ctypes.POINTER(SessionInfo)).contents
        if not (info.level == 1 and info.details.state == 0 and info.details.flags == 1):
            return False
        user = ctypes.WinDLL("user32", use_last_error=True)
        user.GetForegroundWindow.restype = wintypes.HWND
        foreground = user.GetForegroundWindow()
        # LockApp can cover an otherwise unlocked WTS session.
        return bool(foreground) and process_info(foreground)["process"].lower() not in {"lockapp.exe", "logonui.exe"}
    finally:
        wts.WTSFreeMemory(pointer)


def snapshot(display, width, height):
    user = ctypes.WinDLL("user32", use_last_error=True)
    user.GetForegroundWindow.restype = wintypes.HWND
    user.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    user.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
    user.IsWindowVisible.argtypes = [wintypes.HWND]
    foreground = user.GetForegroundWindow()
    windows = []

    def describe(handle):
        rect = wintypes.RECT()
        if not user.IsWindowVisible(handle) or not user.GetWindowRect(handle, ctypes.byref(rect)):
            return None
        if rect.right <= display.x or rect.left >= display.x + display.width_pt or rect.bottom <= display.y or rect.top >= display.y + display.height_pt:
            return None
        title = ctypes.create_unicode_buffer(512)
        user.GetWindowTextW(handle, title, len(title))
        if not title.value or title.value == "Oxytocin AI cursor":
            return None
        return {"title": title.value, **process_info(handle)}

    callback_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def collect(handle, _data):
        info = describe(handle)
        if info:
            windows.append(info)
        return len(windows) < 24

    user.EnumWindows.argtypes = [callback_type, wintypes.LPARAM]
    user.EnumWindows(callback_type(collect), 0)
    point = wintypes.POINT()
    user.GetCursorPos(ctypes.byref(point))
    cursor = {"x": round((point.x - display.x) * width / display.width_pt),
              "y": round((point.y - display.y) * height / display.height_pt)}
    return {"input_available": input_available(), "foreground": describe(foreground), "windows": windows, "cursor": cursor}
