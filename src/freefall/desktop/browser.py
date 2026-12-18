"""Open an HTTP(S) URL in a known Windows browser without simulated typing."""

from __future__ import annotations

import ctypes
import os
import subprocess
from ctypes import wintypes
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from pydantic import AnyHttpUrl, TypeAdapter

Browser = Literal["default", "chromium", "chrome", "edge", "firefox"]


def normalize_url(value):
    url = str(TypeAdapter(AnyHttpUrl).validate_python(value))
    parsed = urlsplit(url)
    if parsed.username or parsed.password or any(c in value for c in "\r\n\0"):
        raise ValueError("Use an HTTP(S) address without embedded credentials or control characters")
    return url


def executable(browser):
    folders = {"chromium": "Chromium/Application/chrome.exe", "chrome": "Google/Chrome/Application/chrome.exe",
               "edge": "Microsoft/Edge/Application/msedge.exe", "firefox": "Mozilla Firefox/firefox.exe"}
    if browser not in folders:
        raise ValueError("Choose Chromium, Chrome, Edge, Firefox or the default browser")
    candidates = [Path(root) / folders[browser] for key in ("LOCALAPPDATA", "PROGRAMFILES", "PROGRAMFILES(X86)")
                  if (root := os.environ.get(key))]
    return next((path for path in candidates if path.is_file()), None)


def shell_open(file, parameters=None, directory=None):
    """The caller supplies a known executable or a validated HTTP(S) URL; no shell command."""
    shell = ctypes.WinDLL("shell32", use_last_error=True)
    shell.ShellExecuteW.argtypes = [wintypes.HWND, wintypes.LPCWSTR, wintypes.LPCWSTR,
                                    wintypes.LPCWSTR, wintypes.LPCWSTR, ctypes.c_int]
    shell.ShellExecuteW.restype = ctypes.c_ssize_t
    ole = ctypes.WinDLL("ole32")
    ole.CoInitializeEx.argtypes = [ctypes.c_void_p, wintypes.DWORD]
    ole.CoInitializeEx.restype = ctypes.c_long
    ole.CoUninitialize.restype = None
    status = ole.CoInitializeEx(None, 6)
    if status < 0 and status != -2147417850:  # RPC_E_CHANGED_MODE already has a COM apartment.
        raise OSError(f"Windows browser initialization failed ({status})")
    initialized = status >= 0
    try:
        result = shell.ShellExecuteW(None, "open", str(file), parameters, str(directory) if directory else None, 1)
        if result <= 32:
            raise OSError(f"Windows could not open the browser (ShellExecute error {result})")
    finally:
        if initialized:
            ole.CoUninitialize()


def dispatch(url, browser: Browser):
    url = normalize_url(url)
    if browser == "default":
        shell_open(url)
    else:
        path = executable(browser)
        if path is None:
            raise ValueError(f"{browser.title()} is not installed in its standard Windows location")
        shell_open(path, subprocess.list2cmdline([url]), path.parent)
    return {"url": url, "browser": browser}


def browser_process(foreground, browser):
    processes = {"chromium": "chrome.exe", "chrome": "chrome.exe", "edge": "msedge.exe", "firefox": "firefox.exe"}
    process = foreground.get("process", "").lower()
    allowed = {"chrome.exe", "msedge.exe", "firefox.exe", "brave.exe", "opera.exe", "librewolf.exe"}
    return process in allowed and (browser == "default" or process == processes.get(browser))


def ready(foreground, url, browser):
    label = (urlsplit(url).hostname or "").removeprefix("www.").split(".")[0]
    return browser_process(foreground, browser) and label.lower() in foreground.get("title", "").lower()
