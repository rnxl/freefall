"""Exercise native Windows input through a real MCP subprocess in a scratch UI."""

from __future__ import annotations

import argparse
import asyncio
import base64
import ctypes
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path


def fixture(state_path):
    import tkinter as tk

    from freefall._win32 import ensure_dpi_aware

    ensure_dpi_aware()
    root = tk.Tk()
    root.title(f"Freefall Windows verification {os.getpid()}")
    root.geometry("620x240+100+100")
    root.attributes("-topmost", True)
    tk.Label(root, text="Scratch window for native input verification", font=("Segoe UI", 15)).pack(pady=15)
    value = tk.StringVar()
    entry = tk.Entry(root, textvariable=value, font=("Segoe UI", 14), width=38)
    entry.pack(pady=12)
    clicks = [0]

    def clicked():
        clicks[0] += 1

    button = tk.Button(root, text="Record scratch input", command=clicked)
    button.pack()
    api = ctypes.WinDLL("user32", use_last_error=True)
    api.GetAncestor.argtypes = [ctypes.c_void_p, ctypes.c_uint]
    api.GetAncestor.restype = ctypes.c_void_p
    api.SetForegroundWindow.argtypes = [ctypes.c_void_p]
    api.GetForegroundWindow.restype = ctypes.c_void_p

    def activate():
        window = api.GetAncestor(root.winfo_id(), 2)
        root.lift()
        api.SetForegroundWindow(window)
        entry.focus_set()

    def report():
        data = {
            "text": value.get(),
            "clicks": clicks[0],
            "hwnd": api.GetAncestor(root.winfo_id(), 2),
            "foreground": api.GetForegroundWindow(),
            "entry": [entry.winfo_rootx() + entry.winfo_width() // 2, entry.winfo_rooty() + entry.winfo_height() // 2],
            "button": [
                button.winfo_rootx() + button.winfo_width() // 2,
                button.winfo_rooty() + button.winfo_height() // 2,
            ],
        }
        temp = state_path.with_suffix(".next")
        temp.write_text(json.dumps(data), encoding="utf-8")
        temp.replace(state_path)
        root.after(30, report)

    root.after(250, report)
    root.after(150, activate)
    root.after(45000, root.destroy)
    root.mainloop()


async def wait_for(predicate, timeout=10):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        value = predicate()
        if value:
            return value
        await asyncio.sleep(0.03)
    raise TimeoutError("Scratch UI did not reach expected state")


def metadata(result):
    if result.isError:
        raise RuntimeError(str(result.content))
    return json.loads(next(c.text for c in result.content if c.type == "text"))


async def exercise(state_path, output):
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client
    from mcp.types import ElicitResult

    from freefall.capture.displays import pick_display

    display = pick_display(1)

    def read():
        try:
            return json.loads(state_path.read_text(encoding="utf-8"))
        except (FileNotFoundError, json.JSONDecodeError):
            return None

    state = await wait_for(lambda: s if (s := read()) and s["hwnd"] == s["foreground"] else None)
    api = ctypes.WinDLL("user32", use_last_error=True)
    from ctypes import wintypes

    api.WindowFromPoint.argtypes = [wintypes.POINT]
    api.WindowFromPoint.restype = ctypes.c_void_p
    api.GetAncestor.argtypes = [ctypes.c_void_p, ctypes.c_uint]
    api.GetAncestor.restype = ctypes.c_void_p
    for target in ("entry", "button"):
        hit = api.WindowFromPoint(wintypes.POINT(*state[target]))
        if api.GetAncestor(hit, 2) != state["hwnd"]:
            raise RuntimeError(f"Scratch {target} is obscured; no input posted")
    params = StdioServerParameters(
        command=sys.executable,
        args=["-m", "freefall", "desktop", "--mode", "drive"],
        cwd=str(Path(__file__).resolve().parents[1]),
        env=dict(os.environ),
    )
    declined = []
    accepted = []

    async def decline(context, request):
        if "Allow desktop action type " in request.message:
            accepted.append(request.message)
            return ElicitResult(action="accept", content={"approve": True})
        declined.append(request.message)
        return ElicitResult(action="decline")

    async with stdio_client(params) as (reader, writer):
        async with ClientSession(reader, writer, elicitation_callback=decline) as session:
            await session.initialize()
            tools = await session.list_tools()
            assert {t.name for t in tools.tools} == {"desktop_observe", "desktop_act", "desktop_stop"}
            started = time.perf_counter()
            observation = metadata(await session.call_tool("desktop_observe", {}))
            observe_ms = (time.perf_counter() - started) * 1000

            def point(name):
                x, y = state[name]
                return round((x - display.x) * observation["width"] / display.width_pt), round(
                    (y - display.y) * observation["height"] / display.height_pt
                )

            x, y = point("entry")
            bx, by = point("button")
            text = "Freefall Windows — café 你好"
            lines = [f"click {x} {y}", "type " + json.dumps(text, ensure_ascii=False), f"click {bx} {by}"]
            started = time.perf_counter()
            result = await session.call_tool("desktop_act", {"frame_id": observation["frame_id"], "lines": lines})
            batch_ms = (time.perf_counter() - started) * 1000
            after = metadata(result)
            output.mkdir(parents=True, exist_ok=True)
            (output / "after.jpg").write_bytes(
                base64.b64decode(next(c for c in result.content if c.type == "image").data)
            )
            assert [r["status"] for r in after["results"]] == ["executed"] * 3, after
            try:
                actual = await wait_for(lambda: s if (s := read()) and s["clicks"] == 1 and s["text"] == text else None)
            except TimeoutError as exc:
                raise AssertionError(f"Native UI mismatch: {read()}; display: {display}; batch: {after}") from exc
            replay = await session.call_tool("desktop_act", {"frame_id": observation["frame_id"], "lines": lines})
            assert replay.isError, "Consumed frame replay was accepted"
            confirmation = metadata(
                await session.call_tool("desktop_act", {"frame_id": after["frame_id"], "lines": ["press ctrl+w"]})
            )
            assert confirmation["results"][0]["status"] == "blocked" and declined
            stopped = metadata(await session.call_tool("desktop_stop", {}))
            assert stopped["stopped"]
            denied = await session.call_tool(
                "desktop_act", {"frame_id": confirmation["frame_id"], "lines": ['type "wrong"']}
            )
            assert denied.isError
            image = next(c for c in result.content if c.type == "image")
            output.mkdir(parents=True, exist_ok=True)
            (output / "after.jpg").write_bytes(base64.b64decode(image.data))
            report = {
                "evidence": "exercised",
                "platform": sys.platform,
                "python": sys.version.split()[0],
                "native_unicode_text_verified": actual["text"],
                "native_button_clicks_verified": actual["clicks"],
                "observe_roundtrip_ms": round(observe_ms, 2),
                "batch_roundtrip_ms": round(batch_ms, 2),
                "server_batch_ms": after["elapsed_ms"],
                "server_capture_ms": observation["capture_ms"],
                "replay_rejected": True,
                "human_confirmation_decline_verified": True,
                "latched_stop_verified": True,
                "scratch_typing_confirmation_accepted": bool(accepted),
                "scope": "Local MCP and native input only; no live-model latency comparison",
            }
            (output / "verification.json").write_text(
                json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8"
            )
            print(json.dumps(report, indent=2, ensure_ascii=True))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fixture", type=Path)
    parser.add_argument("--output", type=Path, default=Path(".scratch/desktop-smoke"))
    args = parser.parse_args()
    if sys.platform != "win32":
        raise SystemExit("This smoke test requires an interactive Windows desktop")
    if args.fixture:
        fixture(args.fixture)
        return
    with tempfile.TemporaryDirectory(prefix="freefall-smoke-") as folder:
        state = Path(folder) / "state.json"
        # The Windows venv executable is a launcher process. Launch the scratch
        # fixture with the base interpreter so terminate/wait own the actual UI.
        env = dict(os.environ, PYTHONPATH=str(Path(__file__).resolve().parents[1] / "src"))
        process = subprocess.Popen(
            [sys._base_executable, __file__, "--fixture", str(state)],
            env=env,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        try:
            asyncio.run(exercise(state, args.output))
        finally:
            process.terminate()
            process.wait(timeout=5)


if __name__ == "__main__":
    main()
