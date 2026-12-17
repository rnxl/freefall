# Oxytocin: Windows desktop control from Hermes

This fork adds a planner-free MCP transport. Type to Hermes; Hermes sees the screen,
chooses actions, and calls Freefall's native Windows capture / SendInput executor.
No microphone, transcription, Freefall planner, pointer-model service, GUI app,
or second model account is required. Hermes must use a vision-capable model.

## Windows app

For the chat UI with bundled runtimes, download
[Oxytocin for Windows](https://github.com/rnxl/oxytocin/releases).
The local browser preview in the app checkout's `integrations/freefall/desktop/ui`
folder uses sample data and has no desktop access. The app is a fork of Nous Research's
Hermes Agent and uses this Freefall fork for native input and capture.

## Terminal setup

Use Windows 10/11, an unlocked interactive desktop, and Python 3.11+.
Clone the companion fork beside this checkout:

```powershell
git clone -b pre-release https://github.com/rnxl/oxytocin-freefall.git freefall
git clone -b pre-release https://github.com/rnxl/oxytocin.git
cd oxytocin
.\Start-Oxytocin.ps1 -Setup
```

The companion launcher prepares each project's separate dependency environment,
registers this MCP server in a local Hermes profile, and starts Hermes chat.
The launcher discovers the largest suitable vision/tool model on your LAN and
verifies it using a synthetic image and tool call. The other PC's model server
must accept LAN connections. Discovery supports Ollama, LM Studio and compatible
APIs; it rescans at startup when DHCP addresses change. See the companion fork's
`integrations/freefall/README.md` for ports and server settings.
Later run `.\Start-Oxytocin.ps1` without `-Setup`. Use `-DryRun` to record input
without injecting it, or `-Display 2` for the second monitor.

For another MCP client, first run `scripts/setup-desktop.ps1`. Configure a stdio
server whose `command` is the absolute `.venv/Scripts/python.exe` path and whose
`args` are `["-m", "freefall", "desktop", "--mode", "drive"]`. The default mode
without `--mode drive` is dry-run. The stdio server opens no network listener.

## Tools and performance

* `desktop_observe`: JPEG, dimensions, capture duration, one-use `frame_id`.
* `desktop_act(frame_id, lines, settle_ms=60)`: validated batch of 1–32 commands,
  ordered results and the next JPEG in one response. Use screenshot coordinates.
* `desktop_stop`: latched stop; reconnect the MCP server to resume.

Example batch: `click 240 160`, `type "hello"`. Use `press ctrl+l`, `press win`,
`press enter`, `double X Y`, `scroll X Y DX DY` (negative DY scrolls down),
`drag X1 Y1 X2 Y2`, `move X Y`, and `wait MS`. Held keys release at batch end.
Waits total at most 5 seconds. Split batches when navigation changes the layout.

The reduced latency comes from persistent local stdio, native input, no nested
planner, and one tool round trip for a batch plus its resulting screen. Network
model latency still applies. No claim of outperforming Codex/ChatGPT is implied.

## Runtime behavior

Every line is parsed and bounded before any input is posted. Frames expire after
60 seconds and are consumed before execution; retrying an old frame never replays
input. Changed click/drag targets, changed foreground windows, changed display
geometry, or physical input since observation require a new screenshot. Unrelated
background animation does not invalidate a batch. Physical input during execution
stops the connection; Esc twice is the global kill switch. Stop and errors release
held keys. Freefall's existing per-user acting lock excludes other Freefall agents.

Freefall's local safety rules run before each command. Confirmations use MCP form
elicitation, supported by Hermes; clients that cannot collect it deny the action.
The desktop backend has no accessibility tree, so screen interpretation and
authorization of ordinary clicks remain Hermes' responsibility. Screenshots of the
selected monitor are sent to the model configured in Hermes. Elevated windows may
reject SendInput through UIPI. The secure desktop, UAC dialogs and locked sessions
are not supported. Typing speed is application-dependent.

## Verification

```powershell
.\scripts\setup-desktop.ps1 -Dev
.\.venv\Scripts\python.exe -m pytest tests/test_desktop_session.py
.\.venv\Scripts\python.exe scripts/smoke-desktop.py
```

The smoke test uses an isolated scratch window and a real MCP subprocess to
exercise capture, coordinate mapping, mouse input, Unicode typing and stop.
Its timing measures local transport and execution, not model thinking time.
