<p align="center"><img src="assets/oxytocin.png" alt="Oxytocin icon" width="88"></p>

# Oxytocin · Freefall backend

This is the Windows desktop-control companion to [Oxytocin](https://github.com/rnxl/oxytocin), a chat app forked from [Nous Research's Hermes Agent](https://github.com/NousResearch/hermes-agent). It is a fork of [walidboulanouar/freefall](https://github.com/walidboulanouar/freefall), retaining Freefall's MIT license, history, and module names.

Type a task in Oxytocin. Hermes uses your local vision model to choose actions, while this backend captures your Windows screen and executes native mouse and keyboard input. Its persistent MCP mode returns a batch's resulting screenshot in the same call. Voice input and a second planner model are not required.

[Get the Windows app](https://github.com/rnxl/oxytocin/releases) · [UI preview source](https://github.com/rnxl/oxytocin/tree/pre-release/integrations/freefall/desktop/ui) · [MCP setup and behavior](docs/hermes-windows.md)

The Oxytocin Windows app bundles this backend and its Python runtime. It keeps automatic discovery of large vision/tool models on your private network, a chat UI, a desktop preview, and a Stop control. The web preview uses sample responses and has no desktop access.

For source use, see [Windows + Hermes setup](docs/hermes-windows.md). The upstream Freefall product guide is preserved in [README.freefall.md](README.freefall.md). Oxytocin is an independent fork; it is not an official Nous Research or Freefall release.

Structured actions avoid nested command-string escaping. The original lines interface remains available. Browser navigation batches can ask for confirmation before editing starts, so returning from the confirmation window does not interrupt address-bar entry. Windows shortcuts allow a brief focus-settling interval before typing.

## Windows observation facts

Desktop observations include the foreground process and title, visible window titles, screenshot-relative pointer position, and interactive-session availability. Full process paths are not returned. Live input is blocked while Windows is locked or its interactive session is unavailable. Oxytocin uses these facts alongside screenshots and action receipts to catch unsupported completion claims.

## Verification

The Windows MCP bridge has contract tests and a native scratch-window smoke script at `scripts/smoke-desktop.py`. Actual capture and native input have been exercised on Windows. The full Oxytocin app has also exercised the bundled Python bridge, discovery, real screen capture, and Stop. Gemma 4 abliterated 12B has completed a real Chromium navigation task through the bundled bridge, with three native inputs, a screen check, and an independent browser URL check. This verifies one task, not general agent reliability or a speed comparison.
