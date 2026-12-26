# Changelog

Entries not yet folded in are in `changelog.d/`.

## Unreleased

## 0.2.0 (not released yet)

### Changed: check these when you update

- The router skill is now `local-agent-tools` (was `local-agentic-tools`). Run `./install.sh` again: it installs the new
  folder and removes unchanged old copies. The support for the first manual setup is gone.
- The UI agents are commands that work from any project: `agentic-web-sweep`, `agentic-web-agent` and `agentic-ui-agent`
  (before: `scripts/*.py`).
- Session notes are kept in `~/local-agent-tools-notes` by default.
- The local model server loads the model with the first request and gives the memory back after 15 idle minutes.
  `SIDEKICK_IDLE=0` keeps it loaded.
- From 36 GB of memory, the UI agents and `ask-local` use Qwen3.6-35B-A3B OptiQ instead of Qwen3-8B.
- `agentic-media vision` picks its backend by itself (`--backend auto`); an explicit `--model` means LM Studio.
- `ask-local` refuses input larger than the server's context, instead of sending it.
- `SIDEKICK_ENGINE` in the per-user settings file is now used.
- Splash on 64 GB: run `scripts/local-sidekick.sh setup` once to add screenshots and video. Until then it serves text only.
- `computer-use connect --apply` needs `--client NAME`. Without a name it used to change Grok's settings.

### Added

- **One faster local model for every job (optional, 36 GB and up).** `SIDEKICK_ENGINE=splash` serves Qwen4-35B for
  questions and UI agents; the 64 GB build also does long jobs and reads screenshots and video.
- **`agentic-long`** works on a long job with a local model until your check command passes.
- **Claude Code plugin** for setup, a checkup and a session-start note.
- **Linux:** the core tools install with uv. On-device OCR and the MLX models stay Mac-only.
- **`agentic-checkup`** measures the tools on your machine and opens a report with suggestions.
- **`agentic-scout`** and the `model-scout` skill look for newer open models that fit your memory.
- **Web pages and search:** `agentic-media web` returns a page's main text, `websearch` asks a local SearXNG that the
  installer can set up, and `quote-check` tests whether a quote is really on the page.
- **Word, PowerPoint, Excel and EPUB files** can be indexed and searched, with the slide, sheet or section cited.
- **Video and screenshots:** `agentic-media frames`, `index` and `search` find moments in a recording by the words seen or
  said; `watch` and `look` ask a local vision model. Each checks free memory before it loads a model.
- **Scans and tables:** `recognize` reads only pages without text, `text --cell` returns one table cell, and a recipe covers
  hard scanned tables with a local model.
- **Code:** `agentic-code search` finds code by description, `refs` finds definitions and callers, `diff` lists large diffs
  by file, `diagrams` checks Mermaid blocks.
- **Safety:** `agentic-leaks` finds personal details and keys before a commit, `agentic-guard inspect` lists what a folder
  you were sent could run, `agentic-usage secrets` finds keys that already reached a model.
- **`agentic-llm doctor --context N`** says whether a long context fits in memory.
- **`agentic-rules-bench`** measures a change to your own agent rules.
- **`agentic-ask`** answers questions from local files with cited lines, and resists instructions hidden in them.
- **`make-demo-video`** records captioned walkthroughs of a web interface.
- **Learn guide** to local models, with a quiz, and an exact record of the default model setup.
- **Optional helpers:** `yq` for YAML and TOML, and browser, MCP and diagram profiles that install from locked versions.

### Improved

- **UI agents** see the text of a page, dialogs and notices, not only its buttons; keep notes between pages; wait only as long
  as needed; can report faults; and refuse to repeat an action that changes nothing.
- **Android Studio, IntelliJ and VS Code:** startup dialogs can be cleared without a model, plugin panels are readable, and the
  desktop agent works with cua-driver 0.86.
- **The read guard** judges a file by its content, not its name, covers more agents, and can be added or removed with
  `agent-setup guard`.
- **`agentic-usage retro`** names the local tool that would have saved tokens, says when a fresh session is cheaper, and
  reports fewer false findings.
- **`agentic-run`** folds repeated test lines, and errors say when a sandbox hides the GPU, adb or a local server.
- **Setup** asks everything first, writes only what you reviewed, keeps private backups, repairs outdated tools, and leaves files
  you changed alone.
- **Local model calls** work with more servers and send the settings each model expects.
- **Dependencies** with published security advisories were updated, and CI checks every lock against new ones.

### For contributors

- Benchmarks compare every change with the base, case by case, and fail on a lost fact or more tokens. New suites cover
  traps, UI tasks, vision, hard questions, long jobs and dollar cost, each model runs on its recommended setup, and one
  live report shows the results. Results are summarised in `BENCHMARKS.md`.
- Each change adds its own file under `changelog.d/`.
- Internal plans and the backlog are no longer in the repository.

## 0.1.0 - first public release

Earlier development happened privately; this release brings it together. In order of how it
grew:

- **Media**: content-addressed PDF index and keyword search, bounded page text, page render,
  on-device Apple OCR and document recognition, image info/crop/diff/sheet, optional local
  vision (Apple on-device model or an LM Studio worker on loopback).
- **Tool catalog**: `agentic-tools` discovery of shell, code, data, browser, MCP, benchmark and
  media tools, with preview-first optional installs from locked profiles.
- **Context tools**: `agentic-code` (outline, symbol), `agentic-run` (logs on disk),
  `agentic-guard` (blocks whole-file reads of large inputs), `agentic-usage`
  (usage summary, tool ranking, repeated jobs, per-session retro).
- **Local text models**: an isolated mlx-lm runtime with a RAM-based roster, JSON generation
  with bounded repair rounds, ledger-backed session compact and a benchmark suite.
- **Agents for every harness**: skills mirrored into each agent's skill folder; an additive,
  reversible rules block for each agent's global rules file (`agent-setup rules`).
- **Computer use and UI agents**: Cua Driver CLI for native macOS apps; local-model agents for
  web pages, Electron apps, Android and macOS apps, with script-decided outcomes.
- **Release hardening**: PDF engine moved to pypdfium2 (permissive licences only by default);
  one loopback-only model client; machine-local state folder for records; one-click,
  interactive, plan and uninstall modes; privacy and licence checks in CI.
