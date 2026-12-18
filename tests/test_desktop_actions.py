"""Structured actions preserve exact text without a second JSON/command quoting layer."""

import pytest
from pydantic import ValidationError

from freefall.commands import parse_line
from freefall.desktop.actions import DesktopAction
from freefall.desktop.navigation import navigation_url


@pytest.mark.parametrize("text", ['https://github.com', 'quotes "inside" and a \\ path', 'first line\nsecond line'])
def test_structured_type_preserves_exact_text(text):
    action = DesktopAction.model_validate({"op": "type", "text": text})
    parsed = parse_line(action.line(), width=640, height=480)
    assert parsed.verb == "type" and parsed.args["text"] == text


def test_structured_press_and_pointer_use_existing_validation():
    press = parse_line(DesktopAction(op="press", keys="ctrl+l").line(), width=640, height=480)
    assert press.verb == "press"
    pointer = parse_line(DesktopAction(op="move", x=100, y=200).line(), width=640, height=480)
    assert pointer.args == {"x": 100, "y": 200}
    with pytest.raises(ValueError, match="requires"):
        DesktopAction(op="click", x=100).line()
    with pytest.raises(ValidationError):
        DesktopAction(op="press", keys="enter\ntype dangerous")


def test_only_exact_http_browser_navigation_can_be_confirmed_as_a_batch():
    commands = [parse_line(line, width=640, height=480) for line in ['press ctrl+l', 'type "https://github.com"', 'press enter']]
    assert navigation_url(commands, "chrome.exe") == "https://github.com"
    assert navigation_url(commands, "notepad.exe") is None
    assert navigation_url(commands[1:], "chrome.exe") is None
    commands[1] = parse_line('type "javascript:alert(1)"', width=640, height=480)
    assert navigation_url(commands, "chrome.exe") is None
