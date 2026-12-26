<p align="center"><img src="docs/icon.svg" width="96" alt=""></p>

<h1 align="center">local-agent-tools</h1>

<p align="center"><b>Your coding agent reads everything. Now it doesn't have to.</b></p>

<p align="center">Also called <b>the toolkit</b> or <b>local toolkit</b>.</p>

<p align="center">
Claude Code, Codex, Grok and other agents send every log line, PDF page and screenshot
to the cloud, and you pay for each token.<br>
local-agent-tools lets your Mac do that heavy reading, so your agent sees only what matters:<br>
<b>96.1% fewer tokens</b> on <a href="#measured-not-promised">nine measured everyday tasks</a>.
</p>

<p align="center">
<a href="#install-in-one-minute">Install</a> ·
<a href="#what-changes">What changes</a> ·
<a href="#measured-not-promised">Measured</a> ·
<a href="#everything-it-can-do">Everything it can do</a> ·
<a href="#your-data-stays-yours">Privacy</a>
</p>

<p align="center"><img src="docs/assets/demo.gif" width="900" alt="The same failing test run: 18,413 tokens read raw, 142 through agentic-run, failure found in both"></p>

---

## What changes

You keep asking your agent the same questions. Behind the scenes, it reads far less.

| You ask | Without it, your agent... | With it, your agent... |
| --- | --- | --- |
| "Why did these tests fail?" | pulls the whole test log into the chat | gets the failure lines and exit code. The full log stays on disk |
| "What does this 200-page PDF say about pricing?" | reads page after page | searches a local index and opens only the matching pages, with page numbers |
| "What does this screenshot say?" | sends the whole image | reads the text on your Mac, or just the cropped area that matters |
| "Where is this function used?" | opens whole files to find out | gets a file outline or the exact definition with line numbers |
| "Did the UI actually work?" | takes screenshot after screenshot | checks the page's state first. A local model can click through, and a script decides pass or fail |

## Measured, not promised

**96.1% fewer tokens across nine everyday tasks, with every required fact kept.**

| Task | Without the tools | With the tools | Saved |
| --- | ---: | ---: | ---: |
| Failing test run, 1,500 tests | 18,413 | 143 | 99.2% |
| Find one function in a 1,694-line file | 22,360 | 154 | 99.3% |
| Map a large file before editing | 22,360 | 551 | 97.5% |
| Find every caller of a function across a 42-file repo | 2,011 | 813 | 59.5% |
| Find one function's change in a 40-file diff | 10,262 | 3,547 | 65.4% |
| Check one dashboard card visually: card, not viewport (estimate) | 1,228 | 64 | 94.7% |
| Read one job's matrix from a 635-line CI workflow | 124 | 23 | 81.4% |
| Answer one question from a 120-page PDF | 68,989 | 127 | 99.8% |
| Read one panel of a Retina screenshot (estimate) | 2,045 | 320 | 84.3% |
| **All tasks** | **147,792** | **5,742** | **96.1%** |

**Where does your setup stand?** After installing, run `agentic-checkup` (about a minute). It runs these
benchmarks on your machine, reads its memory, disk, models and helper tools, and opens a report with
suggestions for that hardware, such as which local model your RAM suits or which helper would turn a
lost row into a saving. The report stays in the checkout's gitignored `temp/benchmarks/`; nothing is uploaded.

Run the table alone in under a minute: `python3 benchmarks/savings.py`. "Without" is what the agent
would read otherwise: the whole log, file, PDF text or screenshot, or for callers the cheaper of two
text routes: every hit of a call regex (`rg -n '\bNAME\s*\('`) plus the lines read to tell a call from
the same text in a string or comment, or the regex with three lines of context (`rg -n -B3`). Text tokens are characters/4;
the screenshot rows use Anthropic's published image-token estimate (the dashboard row needs agent-browser and Chrome and is
left out without them). A task that drops a required
fact counts as no saving. Your own savings depend on your tasks and your agent.

In dollars: `python3 benchmarks/cost.py estimate` prices the same tasks at Anthropic's published API
prices (the date read is in the script), taking each tool output as written to the prompt cache once and
re-read on 10 later requests (`--turns-after N`, `--model sonnet-5.5`). `cost.py sessions` prices your
own recorded Claude Code sessions, and `cost.py live --budget 5` runs the tasks with and without the
tools for pass rate, turns and dollars per task (it spends money and needs an API key; `--dry-run` first).

Optional profiles add rows, not to the total above (the script counts them in its own total once they are installed) (`agentic-tools install --profile web --apply`,
`--profile office`). For the office files the gain is correctness, not tokens:

| Task | Whole file | Narrowest manual route | With the tools |
| --- | ---: | ---: | ---: |
| Read a whole docs page (171 KB of HTML) | 42,733 | 42,733 (the whole page is the task) | 7,067 |
| Answer one question from a 40-slide deck | 31,248 | 14 | 72 + slide cited |
| Find one row in a 3-sheet, 800-row workbook | 43,443 | 65 | 239 + sheet cited |

"Whole file" is the page's HTML or the package's XML. The narrowest manual route already knows the term
and the file: `unzip -p` then `rg -o` for the office files. It reads fewer tokens there, but returns both
SKU-7 prices (10.5 and a hidden sheet's 99.25) with nothing to tell them apart; the tools cite the slide or
sheet and mark the hidden one. On the web page, `rg -n -C2` on the HTML reads 5,599 tokens against the
tool's 262 for a common term and 147 against 256 for a rare one, and finds no `uv add httpx` where the
HTML splits that code across tags.

**No silent regressions.** Every change runs a benchmark that fails if a tool drops a single
fact or returns more tokens than before; a trade-off passes only with a recorded, reviewed reason.

**Already using RTK?** Keep it; the two cover different ground. RTK shortens shell output
(git, test runners, `ls`, `grep`) through a Bash hook. These tools cover what it leaves alone:
PDFs, screenshots, video, office files, code structure and the agent's own whole-file reads. The
hooks don't overlap: RTK's matches Bash and the optional read guard (`--guard`) matches Read
([test](tests/test_rtk_side_by_side.py)). RTK's docs say it leaves commands it has no filter for,
such as `agentic-run -- pytest`, unchanged; either one can shorten a test run.

## Install in one minute

You need an Apple Silicon Mac with Apple Command Line Tools (`xcode-select --install`) and
[uv](https://docs.astral.sh/uv/) (`brew install uv`). No Python setup, no model downloads.

**Linux:** the same commands install the core tools (`agentic-run`, `agentic-code`, `agentic-media`
for PDF text, `agentic-usage` and the rest); you need [uv](https://docs.astral.sh/uv/) and Python 3.
On-device OCR and the MLX model runtime are Mac-only and are skipped; to use a model server you
already run (llama.cpp, Ollama, LM Studio), set `LOCAL_LLM_URL`.

```bash
git clone https://github.com/asjnaang/local-agent-tools.git
cd local-agent-tools
./install.sh --plan    # preview: shows every change and writes nothing
./install.sh           # install (or double-click Setup.command)
```

**In Claude Code**, two commands add a plugin that walks you through the same setup, asks before
each install step, and offers the checkup once the tools work:

```text
/plugin marketplace add asjnaang/local-agent-tools
/plugin install local-agent-tools@local-agent-tools
```

Then ask Claude to run `/local-agent-tools:setup`. The plugin itself installs nothing; setup still
runs `./install.sh` from a clone you choose, after your yes.

Restart your agent and work as usual. To see what this machine gets out of it, run `agentic-checkup`. Setup connects every supported agent it finds, so you
don't have to learn any new commands.

**Safe by design.** It never overwrites a file you changed, and it backs up anything it edits.
It doesn't download models, start background services, change your agent's permissions or
upload your files. To remove it, run `./install.sh --uninstall`.

<details>
<summary><b>What setup changes, options, updates</b></summary>

You don't need to install Python: uv provides Python 3.13 for the tools (into `~/.local/share/uv`)
if you don't have it, and the Python that came with macOS is neither used nor changed. Setup reports native OCR separately so you can still use the
core tools when your macOS version or SDK lacks it.

Prefer to approve each step? `./install.sh --interactive` walks through up to 3 short steps, says
what each one is for and lists each file it would touch before asking. It suggests one optional
text model for the Mac and shows how to preview its download. `./install.sh --uninstall --dry-run`
previews removal.

**What the one-click install does:**

- Installs the commands into `~/.local/bin` and the skills into `~/.agents/skills` (plus a copy
  in the skill folder of any installed agent that doesn't read that one). A hash manifest
  records what it owns; a file you created or edited at any of those paths stops setup
  instead of being overwritten.
- Adds one short, marked block to each installed agent's global rules file (`~/.claude/CLAUDE.md`,
  `~/.codex/AGENTS.md`, ...) so agents use the tools without being asked. It saves a backup
  first (in `~/.local/state/local-agent-tools/rules-backups`, never beside the file), skips files that already point at the tools, and only previews symlinked files or
  files inside a git checkout. Details: [docs/ALL-AGENTS.md](docs/ALL-AGENTS.md).
- Runs a small local source lookup after setup, reports PATH and optional features, and suggests three first tasks. It also prints where your session retros and field reports live.

**What it never does unless you ask:** download model weights, install background services or
login agents, register MCP servers, change agent permissions or settings, install Homebrew
packages, or upload your task files. Setup can download the pinned runtime dependencies.

Optional extras: `--llm` (local text-model runtime; Python packages only, no weights),
`--models` (explicit weights download), `--helpers` (OCRmyPDF and Tesseract for scanned PDFs,
via Homebrew), `--copyleft` (also ffmpeg for video, LGPL/GPL), `--guard` (Claude Code read guard),
`--no-rules`, and `--include-linked`. Run
`agentic-ready --core` for the same basic checks as setup, or `agentic-ready` for the
full status. Existing scheduled checks can still notify, and updates are manual.

To update, `git pull` and run `./install.sh` again; it changes only files it owns. If an update
is interrupted, run it again: a hash journal lets it finish where it stopped.


Setup verifies the tools can run. To verify an agent uses them, look at its tool calls for the
task. If you install another supported agent later, rerun setup to connect it.
If setup reports a PATH problem, run `export PATH="$HOME/.local/bin:$PATH"` in the terminal
you use to start your agent. You can also call a tool by its full path.

</details>

## Everything it can do

| | Task | Start here | Requirements |
| --- | --- | --- | --- |
| 🔎 | Find code and trace a bug | Use scoped `rg` and `git diff`. Use `agentic-code outline` for a file map, `symbol` for a definition with line numbers, `refs` for every definition and call, `search "what it does"` when you can describe code but not name it, or `diff` for a large, conflicted or CRLF diff: changed files first, then one file or hunk. | Python parsing comes with the core. Installed `ast-grep` adds structural search and syntax trees for other languages. |
| 🧪 | Diagnose tests and builds | Run `agentic-run -- CMD`. Read the failure summary and inspect the relevant lines of the saved log. | The project's own test or build command. |
| 📄 | Read PDFs | Use `agentic-media index`, then `search`, `pages`, or `render`. Cite page numbers. For a scan, `recognize` OCRs the low-text pages into that same index. | The core handles embedded text and page rendering. Scanned pages need OCR. |
| 🖼️ | Inspect images and recordings | Use `agentic-media info`, `crop`, `diff`, or `sheet`. Use `text` for OCR and `frames` for distinct screens in a recording. | Native OCR needs macOS 26 and its SDK. Video and audio recipes list their optional media tools. |
| 🖱️ | Verify browser, desktop, or device UI | Start with accessibility or DOM state. Run `agentic-tools list --query browser` or `--query desktop` to find the recipe and prerequisites. | Depends on the task. Examples include Playwright and Chrome for browser checks, Cua Driver for macOS apps, and platform tools for devices. |
| 🧠 | Summarize or extract with a local model | Use `agentic-llm` for bounded text jobs or `agentic-ask` for answers grounded in files and logs. | Install the optional MLX runtime and weights, or use an existing compatible local server where the recipe supports it. |
| 📊 | See where your tokens went | Use `agentic-usage retro` to review a supported agent's recorded session for avoidable work. `agentic-tools list`, `show` and `doctor` find tools. | The catalog comes with the core. Session details depend on the harness. |
| 🔒 | Keep secrets out of git and out of agents' reach | `agentic-leaks` scans commits and history for personal and machine details and API keys. `agentic-usage secrets` lists keys your past sessions sent to a model, so you know what to rotate. `agentic-guard inspect DIR` shows what a folder you were sent would run before you open it with git or an agent. | None. |

The efficiency benchmark measures tool output on fixed tasks. Session retros help
identify avoidable work in a real session. Actual cloud usage depends on the agent
and the task.

<details>
<summary><b>The skills</b></summary>

| Skill | For |
| --- | --- |
| [local-agent-tools](skills/local-agent-tools/SKILL.md) | The router: picks the right recipe for code, data, logs, media, browser, benchmarks, local models |
| [pdf-efficient](skills/pdf-efficient/SKILL.md) | Index first, then search and read only the pages needed |
| [image-efficient](skills/image-efficient/SKILL.md) | Metadata, crops, diffs, on-device OCR, optional local vision |
| [local-llm](skills/local-llm/SKILL.md), [local-compact](skills/local-compact/SKILL.md) | Bounded text jobs and session handoffs on a local MLX model |
| [local-compact-test](skills/local-compact-test/SKILL.md) | Compare compact quality across models and providers |
| [computer-use](skills/computer-use/SKILL.md) | Native macOS apps through Cua Driver |
| [changelog](skills/changelog/SKILL.md) | `changelog.json`, `CHANGELOG.md`, version sync, history archives |
| [token-retro](skills/token-retro/SKILL.md) | Review a recorded agent session for avoidable work |
| [make-demo-video](skills/make-demo-video/SKILL.md) | Capture and verify a scripted UI walkthrough |
| [leak-check](skills/leak-check/SKILL.md) | Keep personal and machine details out of git in any repository (`agentic-leaks`) |
| [model-scout](skills/model-scout/SKILL.md) | Check the Hugging Face top models against this machine and skip what was already checked (`agentic-scout`) |

</details>

<details>
<summary><b>Commands</b></summary>

```bash
agentic-code outline src/app.py              # structure of a file without reading it all
agentic-code refs parse_config src           # who calls it and where it is defined, matched by name
agentic-code search "retry a failed upload" src  # code you can describe but not name, best 5 first
agentic-code diff                            # changed files with counts; then: diff src/app.py --hunk 2
agentic-run -- npm test                      # full log on disk, short summary to the agent
agentic-media index report.pdf               # then: search 'gross margin' --file report.pdf
agentic-media recognize scan.pdf             # OCR low-text pages into that file's index
agentic-media pages report.pdf 2,5 --chars 6000
agentic-media render report.pdf 2 /tmp/page2.png
agentic-media websearch "deploy timeout default"   # a local SearXNG's results, short; then: web URL  (set up once: ./install.sh --with-websearch)
agentic-media quote-check "QUOTE" URL1 URL2    # word for word in each page? copies of one story count once
agentic-media text screenshot.png --chars 3000   # on-device OCR
agentic-media crop screenshot.png /tmp/crop.png --box 0,0,800,400
agentic-tools list --query pdf               # what local tools exist for a task
agentic-usage retro --harness claude --cwd "$PWD"   # this session's avoidable token cost
agentic-usage secrets --since 2026-12-01      # keys sessions sent to a model: where, never the key
agentic-guard inspect ~/Downloads/take-home   # what a sent folder runs before any install step
agentic-llm doctor --context 65536            # will this context fit in GPU memory?
agentic-usage state                          # where your retros and field reports are kept
agentic-usage where [--kind TEXT]            # the Where: line for a field report or fix log
agent-setup rules                            # preview the rules block for each agent
agentic-rules-bench --base HEAD              # in your rules repo: did this rules change gain or regress?
```

Commands return JSON or bounded text. Look for truncation notices and continuation
fields when paging through results. PDF pages are
1-based. Page text follows the PDF's drawing order (PDFium): columns come out column by
column, but a page drawn out of visual order (a header drawn last) reads out of order too.
Search is keyword OR, not semantic; zero matches don't prove absence. OCR can miss
reading order, controls or table cells: verify critical values against the original pixels.

`agentic-tools install --profile NAME` previews optional tool installs (`code`, `data`,
`browser`, `mcp`, `benchmark`, `media`, `intelligence`, `diagrams`); add `--apply` to install. Homebrew
versions resolve at install time; Node profiles use committed integrity locks.

</details>

<details>
<summary><b>How agents use the pack</b></summary>


A standard `./install.sh` connects agents whose supported home folders already
exist. Setup adds a managed **Local agent tools** block to files such as
`~/.codex/AGENTS.md`, `~/.claude/CLAUDE.md`, and
`~/.grok/rules/global-agents.md`. It also installs the skills into the folders
those harnesses discover. Restart the agent so it can read the updated guidance.
The setup receipt shows which files it changed or skipped. See the
[agent setup guide](docs/ALL-AGENTS.md) for exact paths, overrides, and manual setup.

If you are an agent working on a task:

1. Open the [router skill](skills/local-agent-tools/SKILL.md) and read the recipe
   for the current task. Use `agentic-ready --core` when installation status is unclear.
2. Start with deterministic local inspection. Use `agentic-tools show ID` for a
   tool's usage and prerequisites. Use an available local model when the task calls for inference.
3. Return the relevant lines, pages, timestamps, or UI state and the path to the
   saved evidence. Preserve failures and truncation. Verify important findings against the source.

The block guides tool selection. The agent's own instructions and permissions
still govern what it can run and share.

</details>

<details>
<summary><b>Local models (optional)</b></summary>


Local model downloads and services are optional. Start with one model for a
specific task and check current headroom before running a second model or an
emulator. The text roster suggests Qwen3-4B at 16 GB, Qwen3-8B at 24–36 GB, and
Qwen3-14B at 48 GB and above. These are estimates and have not been measured on every tier. Use `agentic-llm roster` for the current recommendations.

Media inference can run directly on the Mac. Server-backed tools default to
loopback. Some tools support explicit remote opt-in via `LOCAL_LLM_ALLOW_REMOTE=1`.

- **Text runtime** (`./install.sh --llm`): `agentic-llm doctor`, `agentic-llm roster`,
  `agentic-llm models --id ID` (preview) and `--apply` (download, only when you approve).
  Weights come from [mlx-community](https://huggingface.co/mlx-community); `HF_HUB_CACHE`,
  `HF_HOME` and `XDG_CACHE_HOME` are honoured so an existing cache is reused.
- **Model server for ask-local and the UI agents**: anything OpenAI-compatible on loopback
  works (LM Studio :1234, Ollama :11434, llama.cpp or `mlx_lm.server` :8080).
  `scripts/local-sidekick.sh setup` sets one up with MLX (downloads the model for your RAM
  and installs a login agent: run it only if you want that). The model loads with the first
  request and leaves memory after 15 idle minutes (`SIDEKICK_IDLE=0` keeps it loaded). Then
  `agentic-ask "question" FILE...` answers from files with `file:line` citations.
- **One faster model for everything (optional, 64 GB):** `SIDEKICK_ENGINE=splash scripts/local-sidekick.sh setup` serves
  Qwen4-35B 4-bit on the [Splash](https://github.com/incoai/splash) engine with separate, tested settings for `ask-local`,
  the UI agents and long tasks ([setup and results](docs/setups/qwen4-splash.md)). You install Splash yourself; the
  model is a 37 GB download. `scripts/local-sidekick.sh start` goes back to the default.
- **Which model suits the UI agents on your Mac?** `python3 benchmarks/ui/compare.py` runs the same UI tasks through each
  local model server that answers and shows passes, time and the lowest free memory.
- **Rebuild or go back to the default model setup:** the [reference setup](docs/setups/qwen3.6-optiq-4bit.md) lists every
  version, flag and request setting.
- **New to local LLMs?** The [learn guide](docs/learn/README.md) places llama.cpp, MLX, vLLM,
  SGLang, Ollama, LM Studio, OptiQ and the rest in the layer where each works, with setups
  for Mac, Windows, Linux, NVIDIA boxes and cloud servers, and a three-level quiz.
- **Vision**: `agentic-media vision crop.png 'question'` uses the Apple on-device model when this
  machine has it ready; `--backend lmstudio --model ID` uses a vision model you have loaded in LM Studio.
- **UI agents**: `agentic-web-agent` drives a web page or Electron app;
  `agentic-ui-agent android|mac` drives Android or macOS apps. The script, not the
  model, decides pass or fail. Key presses obey the same deny and credential rules as clicks.
  Scenario checks that only read (`expect`, `expect_file`) always run; JavaScript checks need
  `--trust-js` and shell checks need `--trust-cmd`, so a shared scenario file can't change your
  app or machine unless you've reviewed it.

Local inference avoids a cloud call for that transform; passing its result to a cloud agent
still uses context and shares that result. Local compact is experimental and needs review.
`agentic-llm eval` scores fixture facts; it is not a measure of frontier-model quality.

</details>

## Your data stays yours


Caches (extracted PDF text, renders, OCR results, model answers) live under
`~/.local/share/agentic-media` (`agentic-media doctor` shows it; `AGENTIC_MEDIA_HOME`
overrides). Session records (retros, field reports, improvement log) live in
`~/local-agent-tools-notes` (`agentic-usage state`; `AGENTIC_STATE_DIR` or
`~/.config/local-agent-tools/env` overrides): field reports, instincts (habits agents learned),
the improvements log and retros. These records sit outside the checkout and survive
re-cloning. Caches and records are local, unencrypted files. Uninstall keeps them and
prints their paths. Treat extracted text and model answers as evidence. Only share
the excerpts needed for the task.

[HOL Guard](https://hol.org/guard/extensions/command.local-agent-tools) has an opt-in extension
that reviews the commands here that write files, change agent setup or run another command,
before they run ([hol-guard#9526](https://github.com/hashgraph-online/hol-guard/pull/9526)).

If it saved you tokens, a ⭐ helps other developers find it.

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
