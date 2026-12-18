"""Recognize an exact browser navigation batch for confirmation before editing starts."""

from urllib.parse import urlsplit


def navigation_url(commands, process):
    if process.lower() not in {"chrome.exe", "msedge.exe", "firefox.exe", "brave.exe", "opera.exe", "librewolf.exe"}:
        return None
    if len(commands) != 3:
        return None
    focus, text, enter = commands
    if focus.verb != "press" or focus.args.get("keys") != ["control", "l"]:
        return None
    if text.verb != "type" or enter.verb != "press" or enter.args.get("keys") != ["return"]:
        return None
    value = text.args["text"]
    try:
        url = urlsplit(value)
        if url.scheme not in {"http", "https"} or not url.hostname or url.username or url.password or any(c in value for c in "\r\n"):
            return None
    except ValueError:
        return None
    return value
