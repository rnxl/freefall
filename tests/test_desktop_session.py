"""Contracts for the planner-free Windows desktop transport."""

import asyncio
import sys
from contextlib import nullcontext

import pytest
import brain_host
from PIL import Image

from freefall.act.quartz import DryRunBackend
from freefall.desktop.session import Desktop
from freefall.types import DisplayGeometry
from freefall.safety.gate import Verdict


@pytest.mark.skipif(sys.platform != "win32", reason="Windows session guard")
def test_unavailable_native_desktop_posts_no_input(desktop, monkeypatch):
    desktop.native_display = True
    monkeypatch.setattr("freefall.desktop.session.list_displays", lambda: [desktop.display])
    monkeypatch.setattr("freefall.desktop.context_win.input_available", lambda: False)
    monkeypatch.setattr("freefall.desktop.context_win.snapshot", lambda *_: {"input_available": False})

    async def scenario():
        observed, _ = await desktop.observe()
        result, _ = await desktop.act(observed["frame_id"], ["move 50 60"], settle_ms=0)
        assert result["results"][0]["status"] == "blocked"
        assert "locked" in result["results"][0]["reason"]
        assert not desktop.executor.backend.posted

    asyncio.run(scenario())


class Capture:
    def __init__(self):
        self.image = Image.new("RGB", (640, 480), "white")

    def grab(self, display, max_edge):
        return self.image.copy()


@pytest.fixture
def desktop(monkeypatch):
    brain_host.as_brain_host(monkeypatch, "windows")
    monkeypatch.setattr("freefall.desktop.session.acting", nullcontext)
    return Desktop(capture=Capture(), display=DisplayGeometry(1, -640, 0, 640, 480, 1), backend=DryRunBackend())


def test_batch_returns_new_image_and_consumes_frame(desktop):
    async def scenario():
        first, _ = await desktop.observe()
        result, image = await desktop.act(first["frame_id"], ["click 50 60", 'type "hello"'], settle_ms=0)
        assert [r["status"] for r in result["results"]] == ["dry-run", "dry-run"]
        assert result["frame_id"] != first["frame_id"]
        assert image.startswith(b"\xff\xd8")
        events = desktop.executor.backend.posted
        assert any(e.kind == "unicode" and e.text == "hello" for e in events)
        assert any(e.x is not None and e.x < 0 for e in events)
        count = len(events)
        with pytest.raises(ValueError, match="consumed"):
            await desktop.act(first["frame_id"], ['type "duplicate"'], settle_ms=0)
        assert len(events) == count

    asyncio.run(scenario())


@pytest.mark.parametrize("approved", [True, False])
def test_navigation_confirmation_precedes_all_input_and_is_reused(desktop, monkeypatch, approved):
    asked = []

    async def restored(_window):
        return True

    async def preflight(commands, ask):
        return await ask(commands[-1], Verdict("confirm", "Approve the complete navigation"))

    async def confirm(_command, _verdict):
        assert not desktop.executor.backend.posted
        asked.append(True)
        return approved

    monkeypatch.setattr(desktop, "_foreground", lambda: 17)
    monkeypatch.setattr(desktop, "_restore_foreground", restored)
    monkeypatch.setattr(desktop, "_confirm_navigation", preflight)
    desktop.gate.live = True

    async def scenario():
        first, _ = await desktop.observe()
        result, _ = await desktop.act(first["frame_id"], ['press ctrl+l', 'type "https://github.com"', 'press enter'], confirm=confirm, settle_ms=0)
        assert asked == [True]
        assert bool(desktop.executor.backend.posted) == approved
        assert len(result["results"]) == (3 if approved else 1)
        if not approved:
            assert result["results"][0]["status"] == "blocked"

    asyncio.run(scenario())


def test_dry_run_browser_open_does_not_launch_or_prompt(desktop, monkeypatch):
    async def forbidden(*_):
        raise AssertionError("Dry-run must not ask for live browser authorization")
    def launch(*_):
        raise AssertionError("Dry-run must not open a browser")
    monkeypatch.setattr("freefall.desktop.browser.dispatch", launch)

    async def scenario():
        metadata, image = await desktop.open_url("https://github.com", "chromium", confirm=forbidden)
        assert metadata["results"] == [{"line":"open_url https://github.com/", "status":"dry-run"}]
        assert image.startswith(b"\xff\xd8")

    asyncio.run(scenario())


def test_entire_batch_validated_before_first_input(desktop):
    async def scenario():
        first, _ = await desktop.observe()
        for lines in (['type "hello"', "click 900 10"], ['type "hello"', "prose"], ["wait 3000", "wait 3000"]):
            with pytest.raises(ValueError):
                await desktop.act(first["frame_id"], lines, settle_ms=0)
            assert not desktop.executor.backend.posted

    asyncio.run(scenario())


def test_changed_target_blocks_and_background_animation_does_not(desktop):
    async def scenario():
        first, _ = await desktop.observe()
        desktop.capture.image.putpixel((50, 60), (0, 0, 0))
        blocked, _ = await desktop.act(first["frame_id"], ["click 50 60"], settle_ms=0)
        assert blocked["results"] == [] and blocked["blocked"]
        assert not desktop.executor.backend.posted
        desktop.capture.image.putpixel((500, 400), (0, 0, 0))
        result, _ = await desktop.act(blocked["frame_id"], ["click 50 60"], settle_ms=0)
        assert result["results"][0]["status"] == "dry-run"

    asyncio.run(scenario())


def test_stop_cancels_pending_commands_and_releases_keys(desktop):
    async def scenario():
        first, _ = await desktop.observe()
        reached_wait = asyncio.Event()
        original_execute = desktop.executor.execute

        async def execute(cmd, frame):
            if cmd.verb == "wait":
                reached_wait.set()
            return await original_execute(cmd, frame)

        desktop.executor.execute = execute
        task = asyncio.create_task(
            desktop.act(first["frame_id"], ["hold shift", "wait 100", 'type "must not type"'], settle_ms=0)
        )
        await reached_wait.wait()
        desktop.stop()
        result, _ = await task
        assert result["stopped"]
        assert not any(e.kind == "unicode" for e in desktop.executor.backend.posted)
        assert desktop.executor.held.keys == []
        with pytest.raises(ValueError, match="Stopped"):
            await desktop.act(result["frame_id"], ['type "blocked"'], settle_ms=0)

    asyncio.run(scenario())


def test_drive_confirmation_decline_and_cleanup(desktop):
    async def scenario():
        desktop.gate.live = True
        first, _ = await desktop.observe()
        asked = []

        async def decline(cmd, verdict):
            asked.append(cmd.raw)
            return False

        result, _ = await desktop.act(
            first["frame_id"], ["press ctrl+w", 'type "blocked"'], confirm=decline, settle_ms=0
        )
        assert asked == ["press ctrl+w"]
        assert result["results"][0]["status"] == "blocked"
        assert not desktop.executor.backend.posted

    asyncio.run(scenario())


def test_confirmed_typing_refuses_when_original_window_cannot_be_restored(desktop):
    async def scenario():
        desktop.gate.live = True
        first, _ = await desktop.observe()

        async def approve(cmd, verdict):
            return True

        async def cannot_restore(window):
            return False

        desktop._restore_foreground = cannot_restore
        result, _ = await desktop.act(first["frame_id"], ['type "hello world"'], confirm=approve, settle_ms=0)
        assert result["results"][0]["status"] == "blocked"
        assert not desktop.executor.backend.posted

    asyncio.run(scenario())
