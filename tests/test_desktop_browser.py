"""Browser launch URLs stay data and only known executables can be selected."""

import pytest

from freefall.desktop.browser import dispatch, executable, normalize_url, ready


@pytest.mark.parametrize("value", ["javascript:alert(1)", "file:///C:/secret", "https://user:pass@github.com", "https://github.com\ncmd.exe"])
def test_only_plain_http_addresses_are_accepted(value):
    with pytest.raises(ValueError):
        normalize_url(value)


def test_chromium_can_be_found_while_closed_and_url_is_one_argument(tmp_path, monkeypatch):
    binary = tmp_path / "Chromium/Application/chrome.exe"
    binary.parent.mkdir(parents=True)
    binary.touch()
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    assert executable("chromium") == binary
    calls = []
    monkeypatch.setattr("freefall.desktop.browser.shell_open", lambda *args: calls.append(args))
    receipt = dispatch("https://github.com", "chromium")
    assert receipt == {"url":"https://github.com/", "browser":"chromium"}
    assert calls == [(binary, "https://github.com/", binary.parent)]
    with pytest.raises(ValueError):
        executable("cmd.exe")


def test_a_matching_title_in_a_different_application_is_not_a_browser():
    assert ready({"title":"GitHub - Chromium", "process":"chrome.exe"}, "https://github.com/", "chromium")
    assert not ready({"title":"GitHub", "process":"notepad.exe"}, "https://github.com/", "chromium")
