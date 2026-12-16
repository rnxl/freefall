# Windows verification receipt

Verified on Windows x64 with Python 3.12.10, 2026-12-16.

Evidence rung: **exercised** for the native desktop bridge. A real MCP client
started the `freefall desktop --mode drive` subprocess, captured the selected
1920×1080 display at 1280×720, clicked a scratch text field, typed
`Freefall Windows — café 你好`, and clicked its button. The scratch application
independently reported the exact text and one button activation.

The final scratch run measured:

| Operation | Elapsed |
| --- | ---: |
| Observe call, including JPEG response | 128.98 ms |
| Three-command batch and resulting screenshot | 229.21 ms |
| Server execution, settle and capture within that batch | 226.38 ms |

The run also rejected a consumed frame ID, accepted the fixture's explicit
typing confirmation, denied its window-close confirmation, and rejected input
after a latched stop. The fixture verifies that its targets are unobscured and
its real window has foreground focus before posting input. It uses the base
Python interpreter so Windows venv launcher processes cannot orphan the UI.

104 selected tests passed: desktop contracts, command parsing, acting lock,
Windows input, display geometry, hooks, policy, control endpoint, type pacing,
and existing MCP decision labeling. Ruff checks passed for the changed Python
sources. The acting-lock subprocess tests used the base interpreter with the
venv's site packages to avoid killing only a Windows venv launcher shim.

These measurements cover local transport and native input. They do not measure
model inference or establish a speed advantage over Codex or ChatGPT. A real
Hermes vision-model task remains separate from these tests. The companion
launcher can discover and qualify LAN models; no reachable model server was
found during this session's standard-port scan. Desktop screenshots remain
in the ignored `.scratch/desktop-smoke/` folder and are not published.
