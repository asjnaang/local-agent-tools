# Native desktop computer-use

See a native app, click its controls, read the result, continue the user's
task. The executable is
**cua-driver**. This pack does not vendor it, start its daemon, or register
its MCP. `doctor --profile desktop` reports PATH presence only.

## When to use it

Use Cua for **native windows** (IDEs, Settings, installers, Finder, Electron
chrome). Use the [browser](browser.md) recipe for http(s) pages. Use
[image-efficient](../../image-efficient/SKILL.md) on saved PNGs. Use
[code](code.md) to read source instead of screenshotting an editor.

If `cua-driver` is missing, report it and finish with available local tools.
Do not install it, grant TCC, or connect MCP unless the user authorized that
in this task.

## Observe, act, verify

1. `cua-driver status` and `cua-driver permissions status --json`. Not running (after an update, for
   example): `open -n -g -a CuaDriver --args serve`.
   Accessibility is required. Screen Recording is required only for pixels.
2. `cua-driver call launch_app '{"bundle_id":"com.example.app"}'`.
   Never `open -a`, `osascript activate`, or `cliclick` — those steal focus.
3. `list_windows({app})` then `get_window_state({pid, window_id, query})`.
   Start with `include_screenshot:false`. Cap with `query` / `max_elements`.
   Electron trees may need a second read.
4. Act with `element_token` `"<snapshot_id>:N"` for row `[N]`,
   `delivery_mode:"background"`. Prefer `run_steps` with `observe:{}`.
   Tokens die on the next snapshot of that window.
5. Pixels only when the tree is empty, `degraded`, or lies (Monaco, canvas).
   `screenshot_out_file` under a run directory; inspect with image-efficient.
   Do not inline the PNG into a cloud turn.
6. Verify the user's postcondition (`verify_state`, a fresh query, or files
   the GUI wrote). Then continue. Stop when it holds.

Foreground (`delivery_mode:"foreground"` / `bring_to_front`) only with
explicit permission to raise the window.

Load the **cua-driver** skill when it is installed (`~/.agents/skills/cua-driver`)
for the full tool schema. `cua-driver describe <tool>` is the live schema.

## Optional setup (authorized tasks only)

```sh
cua-driver --version
cua-driver permissions status --json
# Install or repair: download a pinned release from the official Cua project,
# verify its checksum, read the script, then run it. Never pipe a remote script
# into a shell. Each Mac installs its own copy.
# Human TCC: cua-driver permissions grant
# MCP for your agent (does not start servers from this pack):
# cua-driver connect --client NAME        # for example claude or codex
```

An agent the driver does not know: add a stdio MCP server named `cua-driver` to its
settings, with the full path of `cua-driver` as the command and `mcp` as its argument
(`computer-use connect --apply --client grok` does this for Grok).
Do not also add a duplicate Python computer-use MCP.

`agentic-tools install --profile desktop` lists cua-driver as **manual**.
It never brew-installs it and never registers MCP.

## Measured limits (cua-driver 0.86.0; the open panel was last tested on 0.51.5)

- Snapshots and screenshot context belong to a session. Separate `cua-driver call` processes are separate
  sessions unless every call passes the same `session` label, so a click after a read fails
  (`stale_element_token`, `screenshot_context_missing` or a plain-text `AX action failed`). Use one label per job
  (`agentic-ui-agent mac` does), or one `run_steps` call that reads, acts and observes.
- `run_steps` step syntax is `{"tool":"click","args":{...}}` or `{"click":{...}}`. `arguments` is
  rejected.
- The macOS open panel from `osascript choose folder` (and any NSOpenPanel run out of process by
  `openAndSavePanelService`) did not respond to AX clicks, pixel clicks or background or foreground
  hotkeys. Foreground HID refused with "could not resolve target window". Test the code path behind the
  dialog through its API or a stub instead, and expect the dialog's own timeout.
  (A 120 s osascript timeout closed it twice during the test.)

## Local-model app agent: Android, macOS, Electron (zero cloud tokens)

One loop for every surface: read the screen as text, the local model picks ONE action, the script checks a
regex. Deny-listed taps (delete, reset, login, pay, install, allow...) are refused and typing into password,
token, card or PIN fields is always refused. A model "done" never passes a run.

| Surface | Command | Reads | Acts |
| --- | --- | --- | --- |
| Android app (device or emulator) | `agentic-ui-agent android --serial S --package P` | `uiautomator dump` | `adb input` tap/text/swipe/back |
| Native macOS app | `agentic-ui-agent mac --bundle-id B` (or `--pid N --window W` to attach) | Cua AX tree, plus popup windows | Cua background AX press / type |
| Java/Swing (Android Studio, IntelliJ) | `ready` first (below), then `mac --pid N --window W` | AX tree after a warm-up read | AX press; IDE actions via Search Everywhere |
| Canvas, games, near-empty AX trees | `mac ... --ocr on` (auto below 6 elements) | window PNG + on-device Vision OCR boxes | Cua pixel click (window must be visible) |
| Electron (VS Code, Slack) and Chrome | start with `--remote-debugging-port=9333`, then `agentic-web-agent --cdp 9333` | full DOM accessibility snapshot | agent-browser |

Measured 2026-11-23 (Qwen3.6-35B-A3B 4-bit, no-think, :8080): Android Settings 4 goals 8/8 over two runs,
1-3 steps, 14-34 s each; VS Code 4/4 goals in 1-2 steps, 4-8 s each; Calculator 12 x 7 PASS in 5 taps;
Android Studio "open Search Everywhere" PASS in 1 step; OCR pixel click on Calculator landed.

### First after launching an IDE: `ready`

Startup dialogs (trust project, usage data, sign in) are separate windows of the same process, so an agent that
watches one window waits behind them. Start the IDE yourself to know its pid, then clear them without a model:

    agentic-ui-agent ready --pid N --expect 'REGEX of the project window title' --trust-folder PROJECT_DIR

- It reads every visible window on each pass and presses only "Trust Project", "Don't send" and "Skip for now",
  each only in the dialog it knows. Trust also needs `--trust-folder`, and the dialog must name that folder.
- Exit 0: ready. 1: not ready in time, or the app exited. 3: a person must look; it prints the window title, its
  buttons and the path of a small screenshot. Never press sign-in, terms, data sharing or install buttons yourself.
- Match your own process by its project path, never by app name: the user's IDE may be running too.
- After any refused or ineffective click, list all windows of the pid again before the next action.
- Dialogs come back: Android Studio asked about trust and sign-in again on the second start of the same profile.
- "No window on screen" after the timeout: Android Studio can freeze while starting, before any window shows (7 of 9
  starts on a loaded Mac with nothing reading its windows). Stop that process and start it again, one IDE at a time.
- VS Code: prevent the dialogs instead. Start your isolated profile with `--skip-welcome --skip-release-notes
  --disable-workspace-trust` (your own folder only), then use `--cdp`. Without the flags a Welcome dialog covers the page.
- Not seen by it: macOS permission and keychain prompts (another process), dialogs without accessibility text,
  other languages, and wording an IDE update changed (reported as unknown).

Traps found while making it work:

- Never read a window that is not on screen: a starting JVM lists hidden placeholders, and one read took up to 17 s.

- `uiautomator dump` fails while the screen animates ("could not get idle state"): the driver retries.
  An empty list makes the model scroll forever, so the step line prints the element count.
- Android `input text` appends; the driver deletes the field's current text first. `fresh: true` in a
  scenario starts the launcher activity with `am start -S --activity-clear-task`.
- Java apps return a 2-element AX tree on the first query and 30-50 on the next; their popups (Search
  Everywhere, dialogs) are separate untitled windows, so the driver reads new windows first. Swing lists
  expose every row twice (AXRow + AXStaticText); the driver drops duplicates.
- Verify on labels and values only: a case-insensitive `actions` matched the tree's own `[actions=[press]]`
  markup and passed a run with zero steps. The driver strips that markup before the regex.
- The model loses count in long tap sequences (pressed 1, x, skipped 2); the `keys` action types a
  sequence into the focused window in one step, refused while a credential field is listed.
- VS Code/Electron `--user-data-dir` must be a short path: its socket path over 104 bytes fails with
  `listen EINVAL`. Use `mktemp -d /tmp/vsc.XXXX`, plus `--extensions-dir` there to stay isolated.

Not covered or not measured: iOS simulator (no driver yet; `xcrun simctl` + XCTest is the route),
Safari/Firefox pages, Android apps with secure (FLAG_SECURE) or WebView/Compose screens lacking text in the
dump (use `--ocr`-style screenshots there; not built for Android yet), long multi-screen goals (> 6
steps were not tested), and Unsloth Studio as the model (needs a Studio API key: `LOCAL_LLM_URL`,
`LOCAL_LLM_KEY`). Vision OCR misses single glyphs (found 10 of a calculator's keys), so OCR is a fallback
for text-heavy screens, not a replacement for the AX tree. Attaching to a user's running IDE acts in their
window: keep goals reversible and close popups (Escape) afterwards.

## Isolation

One desktop controller per job. Do not combine Cua with Playwright MCP on
the same native window. Browser pages stay on the browser profile.
