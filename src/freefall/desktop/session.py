"""On-demand Windows capture and bounded action batches, with no planner call."""

from __future__ import annotations

import asyncio
import ctypes
import hashlib
import sys
import time
import uuid

from ..act.backend import make_input_backend
from ..act.executor import Executor, INPUT_VERBS
from ..act.interrupt import UserInputMonitor
from ..capture.backends import MSSBackend
from ..capture.displays import list_displays
from ..capture.gate import encode_jpeg
from ..clock import SessionClock
from ..commands import Command, parse_line
from ..decide.local import LocalDecider
from ..safety.acting import acting
from ..safety.gate import SafetyGate, Verdict
from ..safety.killswitch import KillSwitch
from ..types import Frame


class Desktop:
    """One MCP connection owns one display and one serialized action stream."""

    def __init__(self, *, live=False, display_index=1, max_edge=1280, capture=None, display=None, backend=None):
        if live and sys.platform != "win32":
            raise ValueError("Desktop drive mode requires Windows")
        if not 320 <= max_edge <= 3840:
            raise ValueError("max_edge must be between 320 and 3840")
        self.live = live
        self.max_edge = max_edge
        if display_index < 1:
            raise ValueError("display_index must be positive (1 = primary display)")
        if display is None:
            displays = list_displays()
            if display_index > len(displays):
                raise ValueError(f"Display {display_index} unavailable; {len(displays)} active displays")
            display = displays[display_index - 1]
            self.native_display = True
        else:
            self.native_display = False
        self.display = display
        self.capture = capture or MSSBackend()
        self.clock = SessionClock()
        self.kill = KillSwitch()
        self.executor = Executor(backend or make_input_backend(live), self.clock, self.kill, live=live)
        self.gate = SafetyGate(LocalDecider(), live=live, platform="windows")
        self.lock = asyncio.Lock()
        self.frame = None
        self.frame_id = None
        self.image = None
        self.foreground = None
        self.user_events = 0
        self.sequence = 0
        self.busy = False
        self.confirming = False
        self.monitor = None

    def start(self):
        if self.live:
            self.monitor = UserInputMonitor(self.kill, on_user_input=self._user_input).start()
            if self.monitor.error:
                self.monitor.stop()
                raise RuntimeError(self.monitor.error)
            self.executor.user_event_count = lambda: self.monitor.user_events
        return self

    def _user_input(self, kind, keycode, at):
        if self.busy and not self.confirming:
            self.kill.trigger("Physical input interrupted the batch; restart the desktop connection to resume")

    def close(self):
        self.kill.trigger("Desktop connection closed")
        self.executor.release_all()
        if self.monitor:
            self.monitor.stop()
            self.monitor = None

    def stop(self):
        self.kill.trigger("Stopped from Hermes; restart the desktop connection to resume")
        # Posting and releasing happen on the event loop, never on the hook thread.
        self.executor.release_all()
        return {"stopped": True, "reason": self.kill.reason}

    def _capture(self):
        started = time.perf_counter()
        if self.native_display and self.display not in list_displays():
            self.kill.trigger("Display geometry changed; restart the desktop connection")
            raise ValueError(self.kill.reason)
        foreground = self._foreground()
        user_events = self.monitor.user_events if self.monitor else 0
        image = self._grab()
        jpeg = encode_jpeg(image, 75)
        digest = hashlib.sha256(image.tobytes()).hexdigest()
        self.sequence += 1
        self.frame = Frame(jpeg, image.width, image.height, self.clock.now(), seq=self.sequence, display=self.display)
        self.frame_id = uuid.uuid4().hex
        self.image = image.copy()
        self.foreground = foreground
        self.user_events = user_events
        metadata = {
            "frame_id": self.frame_id,
            "sequence": self.sequence,
            "width": image.width,
            "height": image.height,
            "display_id": self.display.display_id,
            "mode": "drive" if self.live else "dry-run",
            "stopped": self.kill.stopped,
            "stop_reason": self.kill.reason,
            "capture_ms": round((time.perf_counter() - started) * 1000, 2),
            "screen_hash": digest,
        }
        if self.native_display and sys.platform == "win32":
            from .context_win import snapshot
            metadata["desktop"] = snapshot(self.display, image.width, image.height)
        return metadata, jpeg

    def _grab(self):
        if self.native_display and sys.platform == "win32":
            from .overlay import paused
            with paused():
                return self.capture.grab(self.display, self.max_edge)
        return self.capture.grab(self.display, self.max_edge)

    async def observe(self):
        async with self.lock:
            return self._capture()

    @staticmethod
    def _foreground():
        if sys.platform != "win32":
            return None
        api = ctypes.WinDLL("user32", use_last_error=True)
        api.GetForegroundWindow.restype = ctypes.c_void_p
        return api.GetForegroundWindow()

    async def _restore_foreground(self, window):
        if self._foreground() == window:
            return True
        if sys.platform != "win32" or window is None:
            return False
        api = ctypes.WinDLL("user32", use_last_error=True)
        api.SetForegroundWindow.argtypes = [ctypes.c_void_p]
        api.SetForegroundWindow.restype = ctypes.c_int
        api.SetForegroundWindow(window)
        for _ in range(10):
            if self._foreground() == window:
                return True
            await asyncio.sleep(0.02)
        return False

    def _changed(self, commands, before):
        if before.size != self.image.size or self._foreground() != self.foreground:
            return True
        if self.monitor and self.monitor.user_events != self.user_events:
            return True
        for cmd in commands:
            if "x" in cmd.args:
                a = cmd.args
                x, y = a["x"], a["y"]
                box = (max(0, x - 8), max(0, y - 8), min(before.width, x + 9), min(before.height, y + 9))
                if before.crop(box).tobytes() != self.image.crop(box).tobytes():
                    return True
            elif "x1" in cmd.args:
                a = cmd.args
                for x, y in ((a["x1"], a["y1"]), (a["x2"], a["y2"])):
                    box = (max(0, x - 8), max(0, y - 8), min(before.width, x + 9), min(before.height, y + 9))
                    if before.crop(box).tobytes() != self.image.crop(box).tobytes():
                        return True
        return False

    def _parse(self, lines):
        if not isinstance(lines, list) or not 1 <= len(lines) <= 32:
            raise ValueError("Use 1 to 32 command lines per batch")
        commands = []
        total_wait = 0
        for line in lines:
            if not isinstance(line, str) or len(line) > 4096 or "\n" in line or "\r" in line:
                raise ValueError("Each entry must be one command line of at most 4096 characters")
            cmd = parse_line(line, width=self.frame.width, height=self.frame.height)
            if not isinstance(cmd, Command) or cmd.verb not in INPUT_VERBS:
                raise ValueError(f"Invalid desktop command: {getattr(cmd, 'reason', line)}")
            if cmd.verb == "wait":
                total_wait += cmd.args["ms"]
            commands.append(cmd)
        if total_wait > 5000:
            raise ValueError("A batch may wait at most 5000 ms")
        return commands

    async def _confirm_navigation(self, commands, ask):
        if not (self.live and self.native_display and sys.platform == "win32" and self.gate.confirmations):
            return None
        from .context_win import process_info
        from .navigation import navigation_url

        url = navigation_url(commands, process_info(self._foreground())["process"])
        if not url:
            return None
        return await ask(commands[-1], Verdict("confirm", f"Approve this complete browser navigation: focus the address bar, type {url}, and press Enter. Confirmation happens before any input."))

    async def open_url(self, url, browser, *, confirm=None):
        from .browser import browser_process, dispatch, normalize_url, ready
        from .context_win import input_available, snapshot

        url = normalize_url(url)
        async with self.lock:
            if self.kill.stopped:
                raise ValueError(self.kill.reason)
            if self.live and self.native_display and sys.platform == "win32" and not input_available():
                raise ValueError("Unlock Windows before opening a browser")
            self.busy = self.confirming = True
            try:
                approved = not self.live or bool(confirm and await confirm(url, browser))
                self.confirming = False
                if not approved or self.kill.stopped:
                    metadata, jpeg = self._capture()
                    metadata.update(results=[{"line": "open_url " + url, "status": "blocked", "reason": "Browser opening was not confirmed"}])
                    return metadata, jpeg
                with acting():
                    receipt = dispatch(url, browser) if self.live else {"url": url, "browser": browser}
                # Browser startup and page loading are asynchronous. Wait for the requested
                # host to appear in a real browser title, with a bounded startup deadline.
                started = time.monotonic()
                deadline = started + 10
                while True:
                    facts = snapshot(self.display, 1, 1) if self.live else {}
                    foreground = facts.get("foreground") or {}
                    running = time.monotonic() - started >= 1 and browser_process(foreground, browser)
                    if self.kill.stopped or not self.live or ready(foreground, url, browser) or running or time.monotonic() >= deadline:
                        break
                    await asyncio.sleep(0.25)
                metadata, jpeg = self._capture()
                metadata.update(opened_url=receipt, results=[{"line": "open_url " + url,
                                 "status": "executed" if self.live else "dry-run"}])
                return metadata, jpeg
            finally:
                self.busy = self.confirming = False

    async def act(self, frame_id, lines, *, confirm=None, settle_ms=60):
        if not 0 <= settle_ms <= 1000:
            raise ValueError("settle_ms must be between 0 and 1000")
        async with self.lock:
            if self.kill.stopped:
                raise ValueError(self.kill.reason)
            if self.frame is None or frame_id != self.frame_id:
                raise ValueError("Unknown or consumed frame_id; call desktop_observe again")
            commands = self._parse(lines)  # Validate the entire batch before any input.
            original = self.frame
            age = self.clock.now() - original.t
            if age > 60:
                raise ValueError("Observation expired after 60 seconds; call desktop_observe again")
            self.frame_id = None  # A retry can never replay a partially completed batch.
            results = []
            started = time.perf_counter()
            navigation_approved = False

            async def ask(cmd, verdict):
                if navigation_approved:
                    return not self.kill.stopped
                window = self._foreground()
                self.confirming = True
                try:
                    approved = bool(confirm and await confirm(cmd, verdict))
                    # A human may bring Hermes forward to answer. Never type the
                    # approved text into the chat/terminal that collected the answer.
                    return approved and not self.kill.stopped and await self._restore_foreground(window)
                finally:
                    self.confirming = False

            self.gate.confirm = ask
            # The existing per-user OS lock excludes the app and other Freefall processes.
            with acting():
                self.busy = True
                try:
                    if self.native_display and self.display not in list_displays():
                        raise ValueError("Display geometry changed; restart the desktop connection")
                    # Check observed targets and focus; a blinking caret or a background clock
                    # must not invalidate every batch. MSS excludes the pointer itself.
                    before = self._grab()
                    if self._changed(commands, before):
                        metadata, jpeg = self._capture()
                        metadata.update(results=[], blocked="Screen changed since observation; inspect this new frame")
                        return metadata, jpeg
                    navigation_approved = await self._confirm_navigation(commands, ask)
                    if navigation_approved is False:
                        metadata, jpeg = self._capture()
                        metadata.update(results=[{"line": commands[0].raw, "status": "blocked", "reason": "Browser navigation was not confirmed"}])
                        return metadata, jpeg
                    for cmd in commands:
                        if self.native_display and sys.platform == "win32":
                            from .context_win import input_available
                            if not input_available():
                                results.append({"line": cmd.raw, "status": "blocked", "reason": "Windows is locked or its interactive session is unavailable. Unlock Windows before continuing."})
                                break
                        if self.kill.stopped:
                            results.append({"line": cmd.raw, "status": "stopped", "reason": self.kill.reason})
                            break
                        verdict = await self.gate.check(cmd, original)
                        if verdict.action == "deny":
                            results.append({"line": cmd.raw, "status": "blocked", "reason": verdict.reason})
                            break
                        result = await self.executor.execute(cmd, original)
                        results.append(
                            {
                                "line": cmd.raw,
                                "status": "error" if result.error else ("executed" if self.live else "dry-run"),
                                "error": result.error,
                            }
                        )
                        if result.error:
                            break
                finally:
                    self.executor.release_all()
                    self.gate.held.clear()
                    self.busy = False
            if settle_ms:
                await asyncio.sleep(settle_ms / 1000)
            metadata, jpeg = self._capture()
            metadata.update(results=results, elapsed_ms=round((time.perf_counter() - started) * 1000, 2))
            return metadata, jpeg
