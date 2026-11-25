# Backlog

Open work, newest decisions first. Take one item, write its check first, and keep the change
small (see `IMPROVE.md` and `CONTRIBUTING.md`). Remove an item when its change lands.

## Before the first public push

- **Background health check (`--with-autorepair`): stop offering it.** Interactive setup still
  asks to add a login item that re-runs the installer from the checkout every 4 hours. For a
  public tool that reads as a red flag: an always-on job that installs whatever is on `main`.
  Syncing works like any other repo: `git pull`, then `./install.sh`; `agentic-ready` already
  reports a stale install. Do: drop the question from `--interactive` and the plan summary;
  keep the flag only if it becomes notify-only (check and tell, never reinstall), documented as
  "for people who sync one checkout across several Macs"; otherwise remove it and its plist
  code. Check: `scripts/check-fresh-install.sh --like-new-mac`, `tests/test_setup_ui.py`.
- **No `.bak` files inside git repositories.** When the rules block is added to a rules file
  that lives in a git checkout (`--include-linked`), `FILE.bak-<time>` lands in that repo as an
  untracked file and can be committed by accident. Git already is the backup there: skip the
  copy for files inside a work tree, or keep backups under the state folder
  (`agentic-usage state`). Check: a test that applies to a file in a temp git repo and asserts
  `git status` shows only the intended change.
- **Warn before adding a second routing table.** If a rules file already has its own local-tools
  routing (for example a table naming `agentic-run` / `agentic-media`), adding the block doubles
  what every session loads. Detect it (block's commands already present in active Markdown),
  report "already routes to these tools" and skip unless forced. Check: unit test in
  `tests/test_agent_setup.py`.

## From the 2026-11-25 Codex review (medium)

- `--plan` always shows `~/.local/bin`, even with `--bin-dir`; render the effective command and
  runtime folders from the preflight JSON. Check: plan output with custom destinations.
- The efficiency benchmark measures fixture output size, not whether agents pick the local tools.
  Add a routing check: the same text and UI tasks in fresh Claude, Codex and Grok sessions,
  recording verified completion, fallback rate and cloud input tokens (paid runs: ask first).

## Setup experience

- Name the RAM choice in plain words: "64 GB: text tasks use Qwen3-14B, the UI agents
  Qwen3.6-35B; weights download only when you ask" instead of "Local models need 16 GB+".
- Finish setup by running `agentic-ready` and showing its checks, then three "next" lines
  (restart agents, try a PDF, how to undo).
- Uninstall: a one-line headline and "reinstall: ./install.sh" instead of the JSON summary
  (keep JSON behind `--json`).
- One line saying which agents can see the skills ("Skills visible to: Codex, Claude, ...").
- After an upgrade that changes the PDF engine, old `extracted/` caches stay on disk unused;
  offer to remove regenerable caches (`agentic-media doctor --clean`), never silently.

## Local UI agents (carried over from the archived private repo)

- Reliability before any trust claim: `scripts/local-ui-agent.py` on macOS Calculator failed
  some runs (suspects, unverified: button labels changing All Clear/Clear, display not echoing
  input). Target 5 varied tasks x 3 runs at >= 80% pass, with full step output, before
  browser tasks.
- `scripts/local-web-agent.py --cdp`: fix the stale CDP session in `open_page`, then rerun a
  VS Code suite (new file, edit, setting, terminal, go to line, source control) on an
  isolated profile. Likely fixes: Explorer "New File" needs `keys` + `press Enter`; appending
  needs `press Meta+ArrowDown`, `keys`, `press Meta+s`.
- Extend `tests/test_web_ui_tools.py` for press/keys refusals, the repeat guard, `expect_cmd`
  and NEW-first ordering; then port those three to `scripts/local-ui-agent.py`.
- Android Studio deep test on an isolated instance only (`STUDIO_PROPERTIES` pointing at
  throwaway `idea.config.path` / `idea.system.path`), checks by `expect_cmd` on files.
- Grow the local-model trust eval toward the real offload mix (`agentic-usage tools` shows
  Read, sed and cat dominate) and report a pass rate per category.

## Reach

- Measure the RAM tiers on 16, 24 and 32 GB Macs (README marks them as estimates). Record
  hardware, model, task success and time; update the table.
- macOS 15: confirm a full install without OCR on a real macOS 15 machine (the code path is
  tested, the hardware run is not).
- Line OCR (`--mode text`) only needs older Vision APIs; split it from document recognition so
  macOS 15 keeps screenshot OCR.

## Quality and evidence

- Spatial reading order for PDFs: PDFium returns drawing order. Add an optional
  position-sorted mode for pages drawn out of order, and fixtures with columns, tables and
  late-drawn headers.
- UI agents below 48 GB: measure steps-to-goal on the smaller text models and document a floor.
- Pin GitHub Actions to commit SHAs instead of tags.
