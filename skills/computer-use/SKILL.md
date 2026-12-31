---
name: computer-use
description: Native macOS GUI computer-use via Cua Driver. Background AX snapshots and element clicks without stealing the pointer. Use for installing, clicking through, and verifying real apps. Files, PDFs, images, and browser pages stay on other local-agent-tools recipes.
---

# Computer use

Drive a real Mac app from what is on screen, then continue the user's task. Cua Driver owns desktop input.

## Route

| Surface | Load |
| --- | --- |
| Native app windows, installers, IDE Hosts, Settings | This skill, then [computer-use recipe](../local-agent-tools/references/computer-use.md) and the **cua-driver** skill if present |
| Let the local model drive an app (Android, macOS, Android Studio, VS Code) | `agentic-ui-agent android\|mac`, `agentic-web-agent --cdp`: [recipe › Local-model app agent](../local-agent-tools/references/computer-use.md) |
| http(s) pages | [browser](../local-agent-tools/references/browser.md) |
| Saved screenshots / OCR | [image-efficient](../image-efficient/SKILL.md) |
| PDFs | [pdf-efficient](../pdf-efficient/SKILL.md) |
| Source, git, tests | [code](../local-agent-tools/references/code.md) |

One desktop controller: Cua Driver. Do not add `open -a`, `osascript activate`,
or `cliclick`. Do not register a second computer-use MCP next to `cua-driver`.

## Loop

1. `cua-driver status` (or `agentic-tools doctor --profile desktop`).
2. `launch_app({bundle_id})` — never `open`.
3. `get_window_state({pid, window_id, query})` with `include_screenshot:false`
   unless pixels are required. Save PNGs with `screenshot_out_file`; read them
   with image-efficient.
4. Click `element_token` `<snapshot_id>:N` in `delivery_mode:"background"`.
   Batch with `run_steps` + `observe:{}`.
5. Verify the user's postcondition from a fresh tree, saved PNG, or files.
   Continue the task from that state.

Ask before a click that sends, buys, deletes, installs or grants a permission,
unless the user's request named that very step.

Foreground only if the user allows the window to come forward.

CLI: `computer-use doctor` (also `status`, `connect`, `call`, `wait-unlock`,
`trial-dir`); from a checkout, `python3 computer-use/cli.py`. Trial captures
stay local and are gitignored. If `get_window_state` returns `degraded_reason:
screen_locked`, run `wait-unlock` and do not send input (it would hit the
lock screen). If your MCP client has no `start_session`, omit named
`session` labels.
Setup and agent connect: the recipe. Discovery:
`~/.local/bin/agentic-tools show cua-driver`.
