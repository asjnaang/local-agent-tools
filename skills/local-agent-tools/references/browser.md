# Browser and native UI verification

For repeated checks use the application's existing Playwright tests and locked
dependencies. Prefer functional assertions, small saved reports, failure traces
and reviewed screenshots. This repository's `node ui-checks/check.cjs` tests only
its synthetic fixture. Preserve exit status and full failure artifacts.

A project script that reads `PLAYWRIGHT_MODULE` (or requires `@playwright/test` for `expect`) runs
with the pinned profile, no project install:
`PLAYWRIGHT_MODULE=~/.local/share/agentic-tools/browser/node_modules/@playwright/test node SUITE.cjs`.
Plain `chromium` scripts may point at `.../node_modules/playwright` instead. Install nothing per run.

For exploration use the installed Playwright CLI path returned by
`agentic-tools doctor --profile browser`; its managed default is:

```sh
~/.local/share/agentic-tools/browser/node_modules/.bin/playwright-cli --help
```

Consult that pinned CLI's help for `open`, sessions, snapshots and screenshots.
Use existing Chrome with `--browser chrome`, a named task session, local test
pages and an isolated profile. Save snapshots and inspect relevant references;
use stable roles/labels for actions. Review pixels for clipping, canvas and
layout that DOM assertions miss. Close the owned task session after use.
Do not attach to a personal browser/profile or download browsers automatically.
Generate repeatable project tests after exploration instead of repeating a
long model-driven click sequence. Never auto-approve screenshot baselines.

For short interactive exploration, the same pinned browser profile also provides
`agent-browser`. Its accessibility snapshots are compact and refs are temporary:

```sh
AB=~/.local/share/agentic-tools/browser/node_modules/.bin/agent-browser
[ -x "$AB" ] || AB=$(command -v agent-browser) || { echo "agent-browser missing"; exit 1; }
"$AB" --version
"$AB" --session task-name open http://127.0.0.1:PORT
"$AB" --session task-name snapshot -i
"$AB" --session task-name click @e1
"$AB" --session task-name close
```

The profile path is where `install.sh` puts it on macOS; other hosts may provide
it on `PATH` instead. Check that `--version` matches the pin in
`references/browser/package.json` (an older version means the install needs
updating, not that the task should skip the browser route).

Take a new snapshot after page changes. The CLI discovers existing Google Chrome
on macOS, so this profile does not run `agent-browser install` or download Chrome.
Use an isolated session and local fixture; avoid personal profiles and cloud
providers. The CLI starts a per-session local daemon and browser on first use;
close the owned session afterward. Read `agent-browser skills get core` only when
its broader workflow is needed. Keep repeatable assertions in project Playwright
tests; CLI snapshots alone do not verify behavior or pixels. No speed or token
savings are assumed without a representative equal-correctness comparison.

## State before pixels

A capture costs roughly 1,000 to 1,600 tokens and is re-read on every later request; a snapshot, status or
text read costs a few hundred at most. Ask the question in this order:

1. **State**: `ui-web.sh SESSION status | text [CSS] | snap [REGEX]`, `agent-browser snapshot -i`, or the browser
   MCP's page-text, read-page and find tools. A page that loaded, a message that appeared, a value that
   changed, a control that exists: state answers all of these. Never take a screenshot after navigation to
   confirm the page loaded; `get url`, `status` or one snapshot does.
2. **A screenshot only for a visual question**: layout, clipping, overlap, colour, a chart or canvas, image
   content. Whether a user can see or use a control is visual too: the DOM says a button exists and is
   enabled even when an overlay covers it, it is clipped or it is off-screen. Capture the one element: `agent-browser screenshot CSS FILE` (or `ui-web.sh SESSION screenshot CSS
   FILE`); a viewport capture only when the whole screen's layout is the question, never `--full`. Check it with
   `agentic-media text FILE` or `crop` before viewing it. Re-capturing a view after an action:
   `agent-browser screenshot --if-changed`.
3. **State and pixels disagree, or state is hidden** (canvas, shadow DOM, an element that must be seen to be
   trusted): the capture is then the right evidence; take it, scoped to that element.

For native macOS apps without an XCTest target, use [computer-use](computer-use.md)
(Cua Driver). For apps that ship XCTest/XCUITest, reuse `xcodebuild test` and its
result bundles. macOS permissions remain user-managed.

Use [MCP](mcp.md) when the harness needs a persistent structured browser/debugging
interface. Avoid simultaneously loading several browser controllers for one task.

## Local web UI testing with zero cloud tokens

Three scripts in this repo, cheapest first. All drive agent-browser, keep full snapshots on disk and print
only short results. Point them at a sandboxed server (copied data, stub device tools) when the app can
start real work.

```sh
agentic-web-sweep URL [--tabs 'nav button'] [--watch '#preview'] \
  [--fake '**/api/list={"items":[]}'] [--block '**/api/start*'] --out sweep.json [--triage]
agentic-web-agent --url URL --scenarios scenarios.json --json results.json [--hint 'app notes']
agentic-web-agent --cdp 9333 --scenarios s.json   # attach to Chrome/Electron (VS Code) started with --remote-debugging-port=9333; plugin panels included
scripts/ui-web.sh SESSION open URL | snap [REGEX] | text [CSS] | status | wait REGEX | ask "question" | close
```

- `agentic-web-sweep` (no model): every select option, checkbox, radio, empty/invalid text value and
  non-destructive button on every tab. It reports JS errors, 5xx and network failures, 4xx rejections
  (and which ones showed the user nothing), blocked requests and unlabelled controls. `--deny` skips buttons
  by label. `--block`/`--fake` abort or answer requests inside the browser.
- `agentic-web-agent` (local model on the sidekick, or any OpenAI-compatible URL via `LOCAL_LLM_URL` and
  `LOCAL_LLM_KEY`): one goal per scenario, one JSON action per step from a trimmed snapshot. The script, not
  the model, decides PASS from a regex over visible text, status messages and form values. Deny-listed
  clicks are refused before they happen. Every result lists `observations`: collapsible controls (sections,
  menus) that opened or closed although the step targeted another one, read exactly from the accessibility
  tree. `--eyes` (needs `agentic-llm eyes start`) also has the local vision model compare before/after
  screenshots after each step and drive the run with the same model; its findings are marked unconfirmed
  (scrolling can look like a change), so confirm them before reporting a bug.
- `ui-web.sh`: interactive driving with saved snapshots. `ask` sends the page to `ask-local.sh`.

Gotchas measured on agent-browser 0.43.0:
- The first command of a new session starts the session daemon, which inherits that command's
  stdout/stderr. A caller reading those pipes (`| grep`, Python `capture_output`) then never sees EOF and
  hangs. Run the first `open` with output to /dev/null, then use `get url`. All three scripts do this.
- `select @ref` fires `change` but not `input`. A person's selection fires both (HTML spec), so forms that
  update on `input` stay stale. `agentic-web-agent` fires the missing `input` event.
- `snapshot -i` omits `<summary>`, so closed `<details>` content is unreachable. The agent opens closed
  `<details>` before each snapshot (`LOCAL_WEB_OPEN_DETAILS=0` keeps them closed).
- Network routing is `agent-browser network route GLOB --abort|--body JSON`, not `route`.
- Headless Chrome denies clipboard writes. The sweep files those errors as environment, not app defects.
