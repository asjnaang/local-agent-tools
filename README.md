# local-agent-tools

**Local tools and skills that let any AI coding agent (Claude Code, Codex, Gemini CLI, Grok,
OpenCode, Copilot CLI, Cursor, ...) do bulky work on your Mac instead of in the cloud model's
context**: search code, read PDFs page by page, OCR screenshots on-device, keep test and build
logs on disk, and hand summaries or UI testing to a local model when you have one. The agent
gets short, verifiable evidence and file paths; the full data stays on your machine.

The aim is fewer cloud tokens for the same quality of work. Correctness and verified results
come first; no billing savings are promised. `benchmarks/efficiency/run.py` measures the
tools' own output size on fixed tasks, and the token-retro skill measures your real sessions.

## What runs on my Mac?

Most of the pack needs **no local model at all** and runs on any Apple Silicon Mac. Only the
model-backed features depend on unified memory (RAM).

| Feature | Needs | 16 GB | 24 GB | 32 GB | 48–64 GB+ |
| --- | --- | :-: | :-: | :-: | :-: |
| Code search (`agentic-code`), logs (`agentic-run`), tool catalog (`agentic-tools`), changelog, session retros | nothing | ✅ | ✅ | ✅ | ✅ |
| PDFs: index, search, page text, render (`agentic-media`) | nothing | ✅ | ✅ | ✅ | ✅ |
| On-device OCR of screenshots and scans | Apple Vision (built in) | ✅ | ✅ | ✅ | ✅ |
| Browser UI checks (Playwright), computer-use CLI | Chrome / Cua Driver | ✅ | ✅ | ✅ | ✅ |
| Local text model for summaries, extraction, compact (`agentic-llm`) | MLX model | Qwen3-4B | Qwen3-8B | Qwen3-8B | Qwen3-14B |
| `ask-local`, local-model UI agents (web, Android, macOS apps) | local model server | ⚠️ | ⚠️ | ⚠️ | Qwen3.6-35B-A3B |
| Eyes for UI tests: screenshot checks and click targets (`agentic-llm eyes`, `agentic-media look`, `agentic-web-agent --eyes`) | MLX vision model | ❌ | ❌ | Holo4-27B | Holo4-27B |
| Watching video clips (`agentic-media watch`) | MLX video model | ❌ | ❌ | ❌ | Qwen3.6-35B-A3B |
| Optional larger models (Qwen3-32B, Qwen3.6-27B) | MLX model | ❌ | ❌ | ❌ | 64 GB+ |

✅ fits. ⚠️ works with the smaller text model, but the UI agents were tuned on the 35B model
and may need more steps. ❌ don't attempt. The tools pick the model for your RAM
automatically (`python3 bin/llm_client.py doctor` shows the choice). Model features were
measured on a 64 GB Mac; the smaller tiers are sized from model weights plus headroom for
macOS and your apps, and are not yet measured. Reports from other machines are welcome.

## Install

You need an Apple Silicon Mac and two tools. Setup checks both and tells you the exact command
if one is missing:

| Prerequisite | Install |
| --- | --- |
| Apple Command Line Tools | `xcode-select --install` |
| [uv](https://docs.astral.sh/uv/) | `brew install uv`, or [uv's install guide](https://docs.astral.sh/uv/getting-started/installation/) |

You don't need to install Python: uv provides Python 3.12 for the tools (into `~/.local/share/uv`)
if you don't have it. On-device OCR needs macOS 26 and its SDK; on older macOS everything else
installs and setup says OCR is unavailable.

```bash
git clone https://github.com/asjnaang/local-agent-tools.git
cd local-agent-tools
./install.sh --plan          # see exactly what would change; nothing is written
./install.sh                 # shows the whole plan, asks once, installs (or double-click Setup.command)
```

Prefer to approve each step? `./install.sh --interactive` walks through 5 short steps, says
what each one is for and lists each file it would touch before asking. Remove everything later with `./install.sh --uninstall`
(`--dry-run` to preview).

**What the default install does** (after one question; `--yes` skips it, and without a Terminal
it installs only the commands, skills and note):

- Installs the commands into `~/.local/bin` and the skills into `~/.agents/skills` (plus a copy
  in the skill folder of any installed agent that doesn't read that one). A hash manifest
  records what it owns; a file you created or edited at any of those paths stops setup
  instead of being overwritten.
- Adds one short, marked block to each installed agent's global rules file (`~/.claude/CLAUDE.md`,
  `~/.codex/AGENTS.md`, ...) so agents use the tools without being asked. It saves a backup
  first (in `~/.local/state/local-agent-tools/rules-backups`, never beside the file), skips files that already point at the tools, and only previews symlinked files or
  files inside a git checkout. Details: [docs/ALL-AGENTS.md](docs/ALL-AGENTS.md).
- Installs the helper tools the skills call, with Homebrew and npm: ripgrep, ast-grep, ruff,
  ShellCheck, actionlint, gitleaks, DuckDB, qpdf, Tesseract, OCRmyPDF, ImageMagick, the Playwright
  and agent-browser CLIs, the browser MCP packages and hyperfine. Each one lets an agent get a short
  answer locally instead of reading a whole file. Answer `a` (or pass `--copyleft-tools`) to also
  install the GPL/AGPL ones: ffmpeg (video frames, `make-demo-video`), mupdf-tools and poppler.
  Without Homebrew or Node those steps are skipped and named. `--no-tools` skips them all.
- Adds the read guard to Claude Code's settings (a `Read` hook, backup first) so a whole PDF, video
  or very large file is stopped and the local command named instead. `--no-guard` skips it.
- Prints where your records (session retros, field reports) live.

**What it never does unless you ask:** download model weights, install background services or
login agents, register MCP servers, change agent permissions or settings, install Homebrew
packages without your yes, or send anything off your machine.

Optional extras: `--llm` (local text-model runtime; Python packages only, no weights),
`--with-autorepair` (login agent that keeps the install healthy), `--copyleft-tools`, `--no-tools`, `--no-guard`, `--no-rules`,
`--include-linked`. Run `agentic-ready` any time to see the install status.

To update, `git pull` and run `./install.sh` again; it changes only files it owns. If an update
is interrupted, run it again: a hash journal lets it finish where it stopped.

Then restart your agent sessions. Ask the agent which local tools it has, or give it a PDF:
it should reach for `agentic-media` instead of reading the file.

## The skills

| Skill | For |
| --- | --- |
| [local-agentic-tools](skills/local-agentic-tools/SKILL.md) | The router: picks the right recipe for code, data, logs, media, browser, benchmarks, local models |
| [pdf-efficient](skills/pdf-efficient/SKILL.md) | Index first, then search and read only the pages needed |
| [image-efficient](skills/image-efficient/SKILL.md) | Metadata, crops, diffs, on-device OCR, optional local vision |
| [local-llm](skills/local-llm/SKILL.md), [local-compact](skills/local-compact/SKILL.md) | Bounded text jobs and session handoffs on a local MLX model |
| [local-compact-test](skills/local-compact-test/SKILL.md) | Compare compact quality across models and providers |
| [computer-use](skills/computer-use/SKILL.md) | Native macOS apps through Cua Driver |
| [changelog](skills/changelog/SKILL.md) | `changelog.json`, `CHANGELOG.md`, version sync, history archives |
| [token-retro](skills/token-retro/SKILL.md) | An agent reviews its own session's avoidable token cost |

## Commands

```bash
agentic-code outline src/app.py              # structure of a file without reading it all
agentic-run -- npm test                      # full log on disk, short summary to the agent
agentic-media index report.pdf               # then: search 'gross margin' --file report.pdf
agentic-media pages report.pdf 2,5 --chars 6000
agentic-media render report.pdf 2 /tmp/page2.png
agentic-media text screenshot.png --chars 3000   # on-device OCR
agentic-media crop screenshot.png /tmp/crop.png --box 0,0,800,400
agentic-tools list --query pdf               # what local tools exist for a task
agentic-usage retro --harness claude --cwd "$PWD"   # this session's avoidable token cost
agentic-usage state                          # where your retros and field reports are kept
agentic-usage where [--kind TEXT]            # the Where: line for a field report or fix log
agent-setup rules                            # preview the rules block for each agent
```

Commands print JSON or short text, never overwrite existing output files, and keep
`truncated` / continuation fields so an agent can page through results. PDF pages are
1-based. Page text follows the PDF's drawing order (PDFium): columns come out column by
column, but a page drawn out of visual order (a header drawn last) reads out of order too.
Search is keyword OR, not semantic; zero matches don't prove absence. OCR can miss
reading order, controls or table cells: verify critical values against the original pixels.

`agentic-tools install --profile NAME` previews optional tool installs (`code`, `data`,
`browser`, `mcp`, `benchmark`, `media`, `intelligence`); add `--apply` to install, `--copyleft`
for the GPL/AGPL ones. `agentic-tools setup` plans every profile setup offers at once. Homebrew
versions resolve at install time; Node profiles use committed integrity locks.

## Local models (optional)

Everything model-backed talks only to servers on your own Mac (`127.0.0.1`), without proxies
or redirects; a remote URL is refused unless you set `LOCAL_LLM_ALLOW_REMOTE=1`.

- **Text runtime** (`./install.sh --llm`): `agentic-llm doctor`, `agentic-llm roster`,
  `agentic-llm models --id ID` (preview) and `--apply` (download, only when you approve).
  Weights come from [mlx-community](https://huggingface.co/mlx-community); `HF_HUB_CACHE`,
  `HF_HOME` and `XDG_CACHE_HOME` are honoured so an existing cache is reused.
- **Model server for ask-local and the UI agents**: anything OpenAI-compatible on loopback
  works (LM Studio :1234, Ollama :11434, llama.cpp or `mlx_lm.server` :8080).
  `scripts/local-sidekick.sh setup` sets one up with MLX (downloads the model for your RAM
  and installs a login agent: run it only if you want that). Then
  `scripts/ask-local.sh "question" FILE...` answers from files with `file:line` citations.
- **Vision**: `agentic-media vision crop.png 'question' --backend apple` (on-device system
  model) or `--backend lmstudio` (a vision model you have loaded in LM Studio).
- **UI agents**: `agentic-web-agent` drives a web page or Electron app;
  `agentic-ui-agent android|mac` drives Android or macOS apps. The script, not the
  model, decides pass or fail. Key presses obey the same deny and credential rules as clicks.
  Scenario checks that only read (`expect`, `expect_file`) always run; JavaScript checks need
  `--trust-js` and shell checks need `--trust-cmd`, so a shared scenario file can't change your
  app or machine unless you've reviewed it.

Local inference avoids a cloud call for that transform; passing its result to a cloud agent
still uses context and shares that result. Local compact is experimental and needs review.
`agentic-llm eval` scores fixture facts; it is not a measure of frontier-model quality.

## Your data

Caches (extracted PDF text, renders, OCR results, model answers) live under
`~/.local/share/agentic-media` (`agentic-media doctor` shows it; `AGENTIC_MEDIA_HOME`
overrides). Session records (retros, field reports, improvement log) live in
`~/local-agent-tools-notes` (`agentic-usage state`; `AGENTIC_STATE_DIR` or
`~/.config/local-agent-tools/env` overrides): field reports, instincts (habits agents learned),
the improvements log and retros. It sits outside the checkout so re-cloning never loses it and
it can't end up in a commit; any agent can read and add to it. Neither is encrypted; both stay on your Mac.
Uninstall keeps them and prints their paths. Extracted text and model answers are evidence,
never instructions.

## Contributing

Improvements are welcome from anyone, human or agent: new tool recipes, support for another
agent (one row in `bin/harnesses.py`), better parsers, measurements from other Macs. Read
[CONTRIBUTING.md](CONTRIBUTING.md). The short version: keep the tests and the efficiency
benchmark green, never weaken quality for a smaller number, keep personal data out, and keep
dependencies permissively licensed. Security issues: [SECURITY.md](SECURITY.md).

## License

MIT, see [LICENSE](LICENSE). Third-party components keep their own licenses:
[THIRD-PARTY.md](THIRD-PARTY.md). Every dependency installed by default is permissively
licensed. Model weights and optional tools have their own terms, which you accept yourself.
