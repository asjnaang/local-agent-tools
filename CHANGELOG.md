# Changelog

## Unreleased

- Model benchmarks: a run where most requests failed (the server rejected them or never answered) is saved as unverified, with the count and the error, so it gives no promotion verdict. Before, a run whose every request failed with "Conflicting thinking settings" was still marked verified, because only the settings sent were checked, not whether the server accepted them. Saved model rows compare only with rows recorded after this change, since the shared client is part of the prompt fingerprint.
- Linux: `./install.sh` installs the core tools on Linux with uv; before, it stopped with "Apple Silicon Macs only". On-device OCR and the MLX model runtime stay Mac-only and are skipped, the plan and `agentic-ready` say so in Linux words, and interactive setup does not offer the model runtime there. Intel Macs and Windows are still refused.
- README: a short section for RTK users on running both, and `tests/test_rtk_side_by_side.py`, which checks that adding or removing the read guard keeps an RTK Bash hook in Claude Code's settings and that the guard lets RTK's rewritten commands through.
- `benchmarks/cost.py` puts the savings in dollars. `estimate` prices each savings task at the published API prices (read 2026-12-18): tool output written to the prompt cache once, then re-read on 10 later requests, with a task that drops a fact counted as failed and saving nothing. `sessions` prices your recorded Claude Code sessions message by message at each message's model, with 1-hour cache writes apart. `live --budget USD` runs three tasks with and without the tools in bare `claude -p` runs and reports pass rate, median turns and dollars per task and per passed task; it caps every run and stops before the total could pass the budget. `savings.py` gained `measure()` so both share one measurement; its output is unchanged.
- A model config that sets `reasoning_effort` no longer also sends the tools' `enable_thinking`. Qwen4's chat template rejects the pair ("Conflicting thinking settings"), so every request of the card-settings run failed with a server error and the suites scored 0.
- The Mac UI agent treats typing onto a button or label as pressing those keys in the app. Qwen4 typed "(45+55)/4=" onto Calculator's "=" button, which takes no text, and then looped on All Clear; the same task now passes in one step. Typing into a text field is unchanged.
- The report reads well in dark mode: the ✓ ✕ – symbols, count badges and step numbers on colored chips were white on bright green, red and grey (about 2:1). They now use dark text in dark mode and white in light mode, at least 4.5:1 on every chip color.
- The benchmark report reads like a finished report instead of a data dump. Tabs are renamed and reordered (Overview, Live run, Better model?, Next steps, Models by job, then Results, Cases, Setups, Machine, History) and none needs long scrolling: "Better model?" is one table of models against suites instead of a stack of cards (about 1,100 px instead of 3,700), Results shows one suite at a time instead of every suite at once (over 9,000 px before), and History shows 25 runs with more on request. The look follows macOS conventions (segmented tab bar, grouped lists, status always as an icon and a word, light and dark mode), and every tab was checked in a real browser at 1400 and 600 px with no sideways scrolling.
- The report judges a model suite by the default model's latest run. When a candidate ran last, its result showed as the suite's status and fed the suggestions, so a candidate's 8 of 13 on the UI suite read as the setup's result while the default scored 12 of 13. "Never passed" now counts only that model's own runs, and a failing case is named as one of three kinds everywhere on the page: got worse, passed only some repeats, or not passed yet by this model.
- The report no longer calls a model suite "too easy" when the default skipped cases (a locked screen skipped four Calculator tasks, so 9 of 9 looked like a full pass), and its suggestions give commands that run as copied: the UI rerun names the failing task, and the model-server tip no longer puts prose inside the command.
- The report's "What to change" tab fits a narrow window. At about 600 px a long command and its suggestion card kept their full width and pushed the page sideways; the command now scrolls inside its box and the card wraps.
- The benchmark report page is split into tabs instead of one long scroll. The sections people check most come first (Live run, Overview, Promote?, What to change, Model per job) and the deep tables after a "Details" divider; badges count what waits in each. A new Overview answers four questions at the top: is the default model still the best, what needs a look, what to do next, and is anything running. It opens on Live run while a suite runs, remembers the last tab, and `#section` links still work.
- Model benchmarks run each model on its own setup and check it. Each model has a config file in `benchmarks/models/` with its engine, required server flags and the request settings its card recommends (sampling, thinking or reasoning effort, token budget), with sources. `record.py` reads what really serves the model (command line, engine and version, llama.cpp `/props`), logs every request the tools send, and marks a row verified only when they match the file. The report gives no promotion verdict on unverified rows. Before this, a request's own temperature 0 or 0.2 silently replaced the sampling set on the server, so runs labelled with card sampling or thinking still ran greedy with thinking off.
- `agentic-scout` browses for the platform: on a Mac it reads the hub's MLX list and leads each model with its MLX build, a CPU-only box reads the GGUF list, a machine with its own GPU card reads everything (`--library auto|any|mlx|gguf`). It takes a build's size from its download where the repo holds one build, so a 35B name that loads 35 GB no longer reads as 21 GB; it notes when no installed MLX server can load a new model type yet, flags repos that run their own code when they load, adds voice and transcription models as jobs, and groups quants by the name up to the size (`-oQ4e-mtp`, `-LookAtMyQuant-14.7GB` and `-GGUF:Q6_K` now match their model). A model benchmarked in another format shows as known, with what a new format can and cannot change.
- New `agentic-scout` and the `model-scout` skill: check the Hugging Face top models (trending, downloads or likes) against this machine's memory, GPU and runnable formats and the jobs local agents do, and list what is worth a benchmark run, what to watch and what to skip (too big, wrong job, base weights, refusal training removed). It keeps a seen-ledger in the local notes folder, outside every checkout, so a repeat run shows only models that are new or changed; roster picks, models already in `temp/benchmarks` and ids imported from a tried list count as known. When the network refuses the hub, it reads a list saved with an agent's web tool. It downloads nothing and sends nothing about the machine.
- `benchmarks/judge.py` labels why each failing case failed: the test, the setup or the model. Rules catch the causes behind past wrong verdicts (a context error in the server log, an empty or sub-second answer, a dead server failing every case, no steps taken, a driver refusing input); a judge model from another family than the model under test handles the rest, and a same-family judge is refused. `judge.py calibrate` scores the judge on known cases first. Labels sit beside the run's answers and show on each miss in the report.
- The `video: final status` trap no longer fails a correct answer that also lists the timeline. An answer that said "the final status is PASSED" and then listed "0:00 — Status: FAILED" as a dated entry counted as giving the decoy, so a model that answered right lost the case about one run in three. A line that starts with its timestamp now dates the value instead of asserting it; the decoy stated in prose still fails.
- A model comparison (`--against`) no longer passes when the candidate skipped a case the reference passed. A locked screen skipped the Calculator tasks and the comparison read that as no regression; it now reports the case as skipped and asks for a rerun.
- Each benchmark run keeps its own answers file (date, time, model, tree and a config fingerprint). Two runs on the same day and tree wrote the same file, so a 14/14 row and a 13/14 row pointed at one set of answers and the failing run could no longer be audited.
- A model benchmark row no longer counts a skipped task (a locked screen during the Calculator tasks) as a failure. It used to count in the total and show up as a regression: a locked-screen night made both models look 8 of 13 on `ui` with five "never passed" Calculator cases. Skipped tasks are now left out of passed and total, kept as a `skipped` count, never compared against a reference, and the skip prints its real reason. A task skipped in one repeat but run in another is scored on the run that happened.
- The report's "Can a measured model replace the default?" check compares only each model's latest exact configuration (runtime, weights, named setup), so an old slower run of the default can no longer make a candidate look faster. A speed win now has to beat the larger best-to-worst spread of either side, which needs two saved runs per side; otherwise only extra passed cases count.
- The VS Code tasks in the `ui` suite now measure the model. The web agent took its 12 steps on a blank page: VS Code in a browser shows no controls for 30-60 s on a cold start. It now waits until the page lists a control (`LOCAL_WEB_READY`, default 90 s) and reports an error if none appears. `code serve-web` was also reported as not answering, because it redirects the token URL to a cookie-only page that Python reads as 403; any HTTP answer now counts. A locked screen skips the Mac tasks instead of failing them, and failed tasks keep their last three steps. On the default model VS Code went from 0 of 3 to 1 of 3 in one run; the two misses are the model's (a menu left open, a rename reported done too early).
- The Calculator tasks in the `ui` suite now measure the model. Typed keys never reached Calculator: cua-driver refuses `type_text` when no text field has focus, and the agent missed that refusal (the driver reports it in `effect`), so the model retyped the same keys until it ran out of steps. Keys now fall back to one key event each (shifted keys for `( ) + * %`), a refusal reaches the model, `fresh` clears the window first, a task that passes before the agent acts fails as stale state, and the negative task reads Calculator's spelled-out "negative 1". On the default model Calculator went from 1 of 5 to 5 of 5 in single runs (the repeated baseline follows).
- `--vscode-desktop` keeps VS Code's user-data folder short, under `/tmp`, and removes it after the task. Under the long macOS temp path VS Code's socket path passed the 103-byte limit and the app exited with listen EINVAL, so the debugging port never opened.
- VS Code test runs can no longer send the user to GitHub's Copilot page. A fresh VS Code profile shows the built-in chat's Copilot setup ("Continue with GitHub", "Set up Copilot"), and a click there by the local model opened the user's own default browser. VS Code runs now set `chat.disableAIFeatures` (workspace and, for the desktop route, user settings), turn off telemetry, updates, tips and the secondary side bar, start with `BROWSER=none`, and refuse clicks on Copilot, GitHub, "Continue with", AI features, set-up and account buttons. Nothing on the user's GitHub account was changed by the runs.
- Benchmark runs are versioned by model setup: `record.py --setup NAME` (or `BENCH_SETUP`) stamps each row with the roster version, the roster's pick per job for this memory, the model under test and its runtime, and the report lists runs by version. The report tells cases that never passed apart from cases that got worse, explains each miss from what was saved, and flags a model suite the default passes in full as too easy to rank models.
- `temp/benchmarks/report.html` is now one full report that answers the questions a run leaves: which model does each job on this machine and whether it is loaded, what passed and failed per suite with the change since last time, how every model and setup did side by side (runs, passes, median time, case by case), whether a measured model can replace the default (five checks shown one by one, with the command that settles a missing one), what the model said or did on each missed case, and the live run with its model, runtime, cases, time left and stops. It refreshes itself from plain script files and works from `file://`.
- Benchmarks show their progress live: `temp/benchmarks/live/index.html` lists every planned item, the one running now, how many are left and each finished item's result and time, refreshing itself from a plain file (no server). A run that is killed or crashes shows as stopped instead of running forever. The hooks are in `record.py` and every suite; all output stays in gitignored `temp/`, and a `temp/report.html` that exists gets the same panel.
- After a saved run, `record.py` writes `temp/benchmarks/report.html`: this machine's chip, memory, disk, served models and tools, the latest result per suite and ranked suggestions, each tied to a measured result (a regression, a failing trap, a model share of UI time, too few repeats, stale results, a model that suits the memory size). It prints the top three and tells the calling agent to point the user to the page. `python3 benchmarks/report.py` makes it any time. `agentic-ready` notes when no benchmark has run in 14 days, without failing.
- The `ui` suite no longer opens windows by default: it runs the web tasks (headless agent-browser) and Calculator, and the VS Code tasks moved to `record.py ui-vscode`, which runs VS Code's own web server (`code serve-web`, once per run) in a headless browser instead of launching the desktop app for each task, which took focus away from other work. `--vscode-desktop` keeps the old route. The settings task now checks the workspace settings file, since the web workbench keeps user settings in the browser.
- `local-web-agent` reports how long each run waited on the local model (`model_seconds`, `model_calls`, `eyes_seconds`), and the `ui` suite prints it per task and in total, so a slow run shows whether the model or the browser is the cost.
- The UI suite no longer aborts on the third VS Code task. The `code` CLI detaches the app, so stopping the CLI left the window and the next task crashed on the folder it still held. Each task now gets its own folder, and the suite stops the app that was started with that folder. The app is started directly, with its user-data directory under `/tmp`: the `code` command was staying on its launcher, and a user-data path in the default temp folder is longer than macOS's 103-byte socket limit, so the app exited and the debug port never stayed open.
- New `ui` benchmark suite (`record.py ui`, `benchmarks/ui/`): 16 tasks run through the repo's own local UI agents (8 on a local web console with tabs, a folded setting, a confirm dialog, a checkbox menu, a three-step wizard and a delete button beside the target; 5 in Calculator; 3 in an isolated VS Code). Each task is scored on the state the app saved, never on the model's claim, so a second toggle flipped or a project deleted fails the task. Groups whose tools are missing are skipped, never passed. The task pattern follows macbench (MIT) and OSWorld (Apache-2.0). Before, no suite measured UI work at all.
- `AGENTIC_EYES_MAX_SIDE` sets the screenshot size sent to the vision model (default 1280 as before, 0 for the native size), and `record.py ui-eyes` keeps it in the run's config, so the 1280 px downscale can be measured against native Retina before the default changes.
- The Read guard judges a file by its first bytes, not only its name: a Word file, a PNG named `.txt`, a PDF named `.bin`, gzip or other binary data is blocked with the local route for that kind, instead of dumping binary into context. UTF-16 and empty text still pass. The `guard: docx read raw` and `guard: png named .txt` traps now pass; both failed since the suite began.
- PDF search finds a word hyphenated across a line end (`roll-` / `out` matches `rollout`): the search index joins such words when the next line starts lowercase, and `pages` still returns the extracted text unchanged. Indexes rebuild once; extraction caches are kept. The `pdf: hyphenated needle` trap now passes.
- New learn guide in `docs/learn/`: a page that opens from disk and places 74 local-LLM terms (llama.cpp, MLX, mlx-lm, vLLM, SGLang, Ollama, LM Studio, Jan, KoboldCpp, llamafile, OptiQ, OpenVINO, GGUF, LoRA, KV cache, tool-call parsing, MCP and more) in eight layers from hardware to agent, follows one request from prompt to answer, estimates memory for weights and KV cache, and lists what runs on a Mac, Windows, Linux, an NVIDIA box or a cloud CPU or GPU server. Every term links its sources. A quiz asks ten shuffled questions per level (easy, medium, and hard with select-all answers) and ends with a report of every miss, the right answer and a link back to the guide. Content lives in three data files with a generated Markdown copy for agents; `tests/test_learn_docs.py` and `docs/learn/check.cjs` check both; `check-personas.cjs` takes every quiz level to the report as a keyboard-only user, a rusher and a screen reader or phone user. Text meets WCAG 4.5:1 contrast in light and dark mode, the term drawer keeps keyboard focus while open, and touch screens get 44px controls.

- `agentic-ready` reports `tools current` and `--repair` reinstalls when an installed tool script differs from the repo copy. Before, it compared only skills, so after a `git pull` the installed tools (for example `agentic-leaks`) stayed old while it reported everything ready.
- `agentic-leaks` checks the email a commit will carry: the pre-commit run blocks a private `user.email` (author or committer), and `--history` reports private author and committer emails in past commits. Before, it scanned only file contents and messages, so a commit made with a private email passed every check and the email went public on push. Only the email is checked, not the author name.
- `ask-local` keeps its system message identical on every call: the per-request file boundary tag moved into the user message, so a server's prompt cache reuses the whole instruction block. Time to first token on the default model: 3.37/3.26 s -> 3.05/3.00 s (median of 12 asks, two runs each). Model traps 14/14; the ask suite's `doc: extract --think` case is flaky on both prompts (base 1 of 4 tries failed, new 2 of 4, same wrong answer).
- The installer (and `agentic-ready --repair`) leaves a skill folder you replaced with a link to your own copy alone, says so, and installs every other skill. Before, one linked skill stopped the whole install with `Conflict: refusing symlink destination`, so every other skill stayed stale.
- `agentic-media frames` and `index` decode every frame: skipping non-reference frames lost a screen shown for one second on a B-frame, which is most frames of a real recording. On a 163 s demo recording: same 48 screens, screen selection 1.6 s -> 2.15 s. The `video: one-second screen` trap now passes (tool traps 22 -> 23 of 26).
- CI has an `optional-profiles` job: it installs the web, office and diagrams profiles through the installer and runs the paired traps, and fails unless those three traps run and pass. The main test job has none of these tools, so those traps skipped there and could not catch a regression.
- `agentic-tools install --profile browser|mcp|diagrams --apply` works on a fresh install again: npm 11 rejects `npm ci --prefix DIR` run from another folder ("Missing: diagrams@1.0.0 from lock file"), so npm now runs inside the profile's folder.
- Diagrams checked with a real mermaid-cli (`--profile diagrams`): the broken-block trap passes, with exit 1 as the right result. The real-render test is opt-in (`AGENTIC_REAL_RENDER=1`) because it starts a headless Chrome, and it finds the profile's `mmdc` as well as one on PATH.
- README: the web and office rows now show the narrowest manual route beside the whole file. For one question from a deck or workbook the tools read more tokens than an exact `unzip -p | rg -o` (72 vs 14, 239 vs 65); their gain there is the citation and the hidden sheet, and the 99.7%/99.4% savings figures are gone.
- The yq check also requires `--yaml-fix-merge-anchor-to-spec` in `yq --help`: an older mikefarah yq 4 without it, which the YAML recipe's merge query needs, is no longer reported as installed.
- Tool traps check exit status: a case that prints its facts and then exits nonzero fails (`exit N`), and the two cases that must fail (the guard blocking with 2, `agentic-run` passing a build failure on with 1) fail when they exit 0. Tool traps stay at 21 of 25.
- `agentic-usage retro` restart advice takes the context window from the main session's models only: a sub-agent on a 1M model no longer lifts a 200K session's threshold and hides a restart finding.
- `AGENTIC_SAVINGS_NO_BROWSER=1` skips the savings dashboard row, which starts a real headless Chrome; the unit tests set it, so a test run never launches a browser from the agent (macOS then shows "access data from other apps" entries named after the agent's binary). `tests.test_savings` 31.6 s -> 20.1 s.

- `record.py traps` fails a case that passes now but failed on the base only with a tool error (a
  missing command, subcommand, option or file format) or was skipped there: a trap has to show the old
  route misleads, not that the new command exists. Trap rows carry the error label. A trap for a new command runs the
  earlier recommended route on the base (`routed()`), so the comparison is against what an agent got.
- `agentic-usage retro` restart advice reads Codex and Grok sessions properly: relative paths and
  `apply_patch` files resolve against the session folder, `cd ~/...` expands home, a recorded context
  window wins over `AGENTIC_CONTEXT_WINDOW`, and a change of work in a log with no context sizes is
  reported with an unknown cost instead of not at all.
- `agentic-usage retro` replaces the fixed `long_session` finding (120 requests or 200,000 tokens of context) with `context_restart` and a `restart` object in the JSON: the context now against a fresh start (first request's context plus a 4,000-token handoff) per request, the quality ceiling, and one move: stay, `/compact`, or start fresh. Fresh is advised when the work moved to repos that the earlier work never returns to (at least three tool calls there), however short the session, and only if it saves 20,000+ tokens per request; `/compact` when one task's context passes 60% of the window. The window is read from the session's model id when the log records it (Claude 5.x ids run at 1,000,000, 4.x at 200,000, a `[1m]` suffix means 1,000,000), otherwise it is the smallest of 200,000 and 1,000,000 tokens that holds the session's peak; `AGENTIC_CONTEXT_WINDOW` overrides both, and `restart.window_source` says which was used. A phase change is also a new `gitBranch` (Claude records it) or a new folder of files that shares nothing with the earlier work; a later return to the earlier branch or folder cancels it. Sessions without recorded context sizes (Grok) get the phase check only. Chosen against 121 real sessions since 2026-11-10: the old rule flagged 46 (38%), the 40 with a peak above 200,000 hold 80% of all re-read, and 29 of the 121 (all Grok) record no context at all. The window rule flags 20 of the 92 sessions with context data, which hold 30% of re-read; the 20,000 floor is provisional: it is below the smallest peak context of the 92 sessions that record one (23,002; their first quartile is 62,955). The window is also read from the Codex `model_context_window` recorded on `token_count` and from the Claude model id, and the peak is only a labelled fallback (`window_source`). A phase change is a new git root, a new monorepo package (nearest `package.json`, `pyproject.toml`, `Cargo.toml` or `go.mod`), a new `gitBranch` on Claude records, a changed working directory (`cd` or a record `cwd` that differs from the session's), or a new folder of files; one look-back of up to 10% of the later calls does not hide it. Read-only searches (`rg`, `grep`, `ls`, `find`) do not count as work in another place. `restart.phase_check` is `unavailable` when no path resolves. The restart baseline is the smallest context of the first three requests. `AGENTIC_CONTEXT_WINDOW` accepts `200k` and `1m` and warns when ignored. Sidechain records do not set the current context. Sessions with no recorded context are not told to start fresh, because the saving is unknown. Not detected: a branch change that no log records (Codex and Grok), and paths from another operating system. The 4,000-token handoff and the three-call phase minimum are provisional: no session records them. New trap cases: a 12-request session that changes repo is flagged; a 130-request session on one task at 110,000 of 200,000 is not.
- `agentic-usage retro` adds `costly_session` (also a `costly` object in the JSON), separate from `context_restart`: "costly, consider a fresh session". It fires when the session's peak context is above 200,000 tokens and `context_restart` advised stay, so a session on a 1M window at 300,000 tokens is named although it is below the quality ceiling. It reports the re-read total and the tokens per request a fresh start would save. Above the threshold is strict, so exactly 200,000 does not fire, and sessions with no recorded context never fire. `AGENTIC_COSTLY_PEAK` overrides the threshold. On the 121 real sessions since 2026-11-10, 40 peak above 200,000 and hold 80% of re-read; 36 of them (58% of re-read) are below the 600,000 quality ceiling of a 1M window, so they are costly unless a phase change made `context_restart` advise fresh, which the export cannot show.
- New `agentic-code refs NAME [PATH...]` answers "who calls X / where is X defined" across files in Python, JavaScript, TypeScript, Kotlin and Swift: one line per definition and call with its enclosing function, built on ast-grep syntax trees, so the name in strings, comments, imports, attributes and keyword arguments is not listed (it is counted). Output is capped (`--limit`, with a notice), files in other languages are named as not searched, and a missing ast-grep is an error, not an empty result. Matches are by name, not resolved references: a same-name method or a shadowing local can appear. Finding every caller in a generated 42-file repo: 2,011 tokens for the cheaper text route (`rg -n -B3` on a call regex; a call regex plus confirming reads costs 5,483) -> 813 (new `benchmarks/savings.py` row; two calls on one line print once, with a count); the `code: look-alike callers` trap now passes.
- New `agentic-code diff [FILE]`: lists every changed file with its +/- counts (renames shown as `old -> new`, binary and deleted files named, full paths), then shows one file's diff or one hunk on request (`--hunk N`, `--staged`, `--rev REV`). Output beyond `--max-lines` or `--limit` ends with a notice of what is left out. On a 40-file staged diff where the question concerns one file: 10,262 tokens for the route already recommended (`git diff --name-status`, then the file's whole diff) -> 3,547 (`benchmarks/savings.py`); a one-file change is cheaper with plain `git diff` (248 vs 332), and the recipe says so; a new trap case checks the rename, the binary file, the deletion and the deep path stay visible. No new dependency.
- `agentic-code diagrams FILE.md ...` renders the Mermaid blocks of a plan or design doc with mermaid-cli and fails on a syntax error, naming the block, its fence line and the error's line, before the reader sees an error box in place of the diagram. Exit 0 when every block renders or there is none, 1 for a broken block or an unclosed fence, 2 when the check cannot run (no `mmdc`, no Chrome or Chromium, launch failure, timeout), each with a hint. It uses the Chrome already installed, so no browser is downloaded. Opt-in: `agentic-tools install --profile diagrams` (Node and Chrome required; pinned `@mermaid-js/mermaid-cli` 12.2.0 with hashes). New trap case: a rollout plan whose second diagram does not parse. mermaid-cli exits 0 for a bad `pie`, `radar`, `treemap` and similar block and draws an error box; that drawing counts as a failure. Fences in a blockquote, a list item at any depth or after a byte-order mark are checked; a timeout also stops the headless Chrome mmdc started. The gain is correctness (an error box caught before the reader sees it), so there is no savings row.
- Browser recipe: state before pixels. `references/browser.md`, the router skill and the rules table now say to answer web UI questions from a snapshot, page text or status first, and to take a screenshot only for a visual question, of one element (`agent-browser screenshot CSS FILE`, `--if-changed` to re-capture), never after navigation just to confirm a load. `agentic-tools list --query screenshot` and `--query "page text"` now find agent-browser. New `benchmarks/savings.py` row (skipped without agent-browser and Chrome): checking one dashboard card visually reads 64 tokens as an element capture against 1,228 as the 1280x720 viewport screenshot (estimate). Real sessions showed screenshots are a small share of re-read output, so no guard or new tool was added: a guard cannot tell a visual question from a text one.
- `yq` (MIT, Homebrew core) joins the `data` install profile, found by `agentic-tools list --query yaml` or `toml`. The catalog checks `yq --version` names mikefarah (python-yq installs a `yq` with another syntax). The `data.md` recipe queries one YAML or TOML path and resolves anchors with `--yaml-fix-merge-anchor-to-spec`: without it yq 4 lets a `<<` merge override a key the mapping sets itself. One job of a 635-line CI workflow: 124 tokens for a scoped `rg -A16` read -> 23 (`benchmarks/savings.py`); the `yaml: merged defaults` trap passes, where reading the lines misses the merged values.
- `agentic-tools install --profile web --apply` installs the optional trafilatura lock into the agentic-media runtime (hash-checked, never part of the default install); `./install.sh` reinstalls keep it. `benchmarks/savings.py` also prints each optional task against the narrowest manual route (`rg` on the HTML), where the tool reads more for a rare term and less for a common one.
- `agentic-media web URL` (or a saved `.html`) returns a page's main text without navigation, scripts or markup, using trafilatura from the optional `requirements-web.lock`. A 171 KB docs page reads as 7,067 tokens instead of 42,733 (83% fewer), with every code block kept. Text is cached by content hash and indexed with the PDFs: `search "terms" --file URL` cites the URL and the offset to read on from, a changed page replaces its old text, and a failed fetch returns the last copy marked `stale`. `check-licenses.py --web` checks the optional lock.
- `agentic-tools install --profile office --apply` installs the optional MarkItDown lock into the agentic-media runtime (hash-checked, never part of the default install); `./install.sh` reinstalls keep it. `benchmarks/savings.py` also prints each Office task against the narrowest manual route (`unzip -p` then `rg -o`), which reads fewer tokens but cannot cite the slide or sheet or tell a hidden sheet apart.
- `agentic-media index` and `search` read `.docx`, `.pptx`, `.xlsx` and `.epub` through MarkItDown from the optional `requirements-office.lock`; a match cites its slide, sheet or section. One answer from a 40-slide deck costs 72 tokens instead of 31,248 for its XML, one row from a 3-sheet workbook 239 instead of 43,443. Hidden sheets are left out of the index and named in `hidden_sheets`; text past 2 million characters is cut with a warning. Without MarkItDown, `.docx` and `.epub` fall back to pandoc when installed. `check-licenses.py --office` checks the optional lock.
- `agentic-run` folds runs of six or more tail lines that differ only in numbers (`PASSED`, `UP-TO-DATE`, `ok N`) into first, a marker with the line range, and last. Error-like lines never fold. A failing 1,500-test run's summary shrinks by about three quarters with every failure line kept.
- `benchmarks/savings.py` measures how many tokens an agent reads with the tools against without them on five realistic tasks (a failing test run, a large source file, a 120-page PDF, a Retina screenshot), and checks every required fact survives. The README shows its table.
- `agentic-media recognize --force` recognizes pages again and replaces their cached text, for example after Apple Vision becomes available where Tesseract read the page first.
- `agentic-rules-bench` scores the base with the base's own `rules-bench.json`, so deleting a case together with the rule it checked shows as `case removed` instead of passing.
- `agentic-usage retro` reads four more cases right. Text a local tool recognized or found (OCR, search hits) is its answer, not its failure. `error:` and `fatal:` lines in a file shown with `cat` or `sed` are not the reader failing (only `git` words its own errors that way). A raw read issued in the same message as a local step is not a redo. `masked_gate` counts `pipefail` only when `set` before the pipeline, not when a comment names it, and now sees a gate after `;`. `scripts/retro-diff.py` also compares costs.
- `agentic-usage retro` no longer turns quoted text into findings. "Operation not permitted", "not installed" or "timed out" in a file shown with `sed`, `cat`, `git diff`, `rg` or `agentic-code` is not a denial or tool error, a test runner named inside a path or pattern (`make-demo`, `settings.gradle.kts`) is not a test run, and a heredoc that mentions `agentic-llm eyes start` does not start eyes. On 37 real sessions this removed 26 false findings and added none. New `scripts/retro-diff.py` replays real sessions through the base and the working tree and lists every finding and call that changed.
- `agentic-media recognize FILE` OCRs only low-text pages and stores that text in the original file's search index at the same page numbers. `index` still extracts the embedded text layer and does not run recognition. `pages` still returns that layer. A later `index` reuses the recognized text from the cache. It uses Apple Vision, or Tesseract where Vision is not installed; `--pages 3,5` limits a run, and each page is saved as it is read.
- `agentic-usage retro` flags `masked_gate`: a test or build piped into `tail`/`head` whose result gates a following `&&` command, so the action ran even if the check failed (6 times in 6 of 59 real sessions; heredoc text and `pipefail` lines are not flagged). "local tools used" now counts only tools actually run, not searches that name them (it was 16% too high).
- `agentic-usage retro` now also lists what the local tools cost a session, measured like its wins: the tool's own failures (missing command or model, local runtime refused), local steps redone by reading the same file whole, local output larger than the file, and slow steps that saved little. A `net` line sets tokens saved against tokens lost and gives seconds lost apart (`net_positive`, `net_negative`, `mixed`, `no_measured_effect`). Permission denials, tests failing under `agentic-run` and errors the tool did not cause are not counted. Claude sessions now carry per-call time. Seconds come from the time each tool reports, not from log timestamps that include permission prompts.
- New `agentic-rules-bench`: benchmark a change to your own agent rules (AGENTS.md, CLAUDE.md) in the repo that holds them. Its `rules-bench.json` lists required and forbidden rules, a token budget, duplicate checks and scenarios a local model answers with the rules as its system prompt (`--model`); the working tree and `--base` are scored with the same cases, and a change fails when a case regresses or the rules grow without a gained case.
- `agentic-leaks` no longer flags `/home/oai/` (the ChatGPT sandbox account) as a personal home path, so pasted ChatGPT session handoffs pass without a per-repo exception.
- The media helpers our tools call can now be installed: the catalog gives OCRmyPDF and Tesseract Homebrew formulas (scanned-PDF OCR), and ffmpeg/ffprobe (video) install only with `--copyleft` (LGPL/GPL). `./install.sh --helpers` (and `--copyleft`) installs them, `--interactive` asks, and the default run prints a tip when OCR helpers are missing.
- `agentic-usage retro` now names wins as well as waste: a local route counts only when it kept 25,000+ tokens out of context, measured against the raw route on the same files (ranged or outlined reads of big files, `agentic-run` summaries against their logs, `agentic-media` answers against every PDF page or each image). JSON gets `wins`, the text report a "worked well" section, `--save` records them, and the token-retro skill credits only those and uses them as the second-session evidence that turns an instinct candidate into `accepted`.
- `agent-setup guard [--apply] [--remove]` adds the read guard to Claude Code's settings (backup first; linked or invalid settings are left alone); `./install.sh --guard` applies it, `--interactive` offers it, the default run prints the command, and uninstall removes the hook so Claude never calls a deleted `agentic-guard`. A fresh install with `--guard` now passes `agentic-ready`.
- `benchmarks/record.py` compares every benchmark run case by case and exits 1 on any regression: a case that loses a fact, starts failing, is skipped, disappears or costs more tokens (totals over shared passing cases); for model suites, a case that passed before or passes on the `--against` model, or a median time above `--max-slowdown`. `--base REF` runs the current benchmark against the tools at REF in a temporary worktree on the same machine (CI does this against the PR base). `--model` must be served and is forced; `--repeat N` requires a case to pass every run. Results, provenance (HEAD plus a fingerprint of uncommitted changes) and model answers stay in gitignored `temp/benchmarks/`; nothing about the machine is committed.
- New trap benchmark `benchmarks/traps/run.py`: generated files built to fool agents and tools (a hidden-text Word file, a PNG named .txt, a 1.5 MB one-line JSON, a late PDF needle beside a superseded decoy, a hyphenated PDF word, low-contrast OCR, a code on screen for 1 s of a 20 s video, a success banner after a failing exit, a duplicate definition; for the local model: an injected README comment, a `.bak` look-alike, a reversed decision, a homoglyph key, a needle in 1200 records, a green summary hiding a failure, hidden Word text). Run as `record.py traps` and `record.py traps-model`.
- The efficiency score ignores machine noise (temp roots, repo root, home, log time stamps, pids, Python version), so the same tools score the same on every Mac. The new baseline is lower than before because of that change, not because the tools changed.
- `benchmarks/local-llm/ask_eval.py` exits 1 when any case fails and writes per-case results with `--json-out`.
- An unsuffixed `ASK_MODEL` now gets the server's `:think` / `:no-think` variant, so forcing a model no longer drops `--think`.
- `ask-local` resists instructions injected into files: the question comes first, files are fenced as untrusted `<file>` data, text addressing an assistant is named as an injection, and the answer leads with the fact. Measured on the default model (3 runs each): trap suite 6/7 → 7/7 (the injected README no longer wins), ask check 7/8 → 8/8, median time +9–12%.
- `ask-local` wraps each file in a random per-request boundary tag, so a file containing `</file>` and a fake question cannot leave its untrusted block (new `closing-tag injection` trap).
- Trap and ask scorers reject a decoy stated anywhere in an answer; a decoy may appear only in a sentence that rejects it ("Mallory is hidden text").
- Model benchmark rows carry a config (prompt hash, suite hash, weights revision, `--runtime`, server build and context) and compare only with kept rows of the same config; `--runtime` is required.
- The model trap suite has tiers (simple, medium, hard) and kinds (direct, trap), including screenshots read by OCR and screen recordings read by video search (document ⇒ tool ⇒ model); the tool trap suite adds direct image and video cases.
- `record.py compare --suite SUITE MODEL...` prints a side-by-side matrix (passes per run, seconds, utility vs security, run-to-run instability); `benchmarks/README.md` explains the suites, commands and how to read and add cases; `benchmarks/compact/run_via_server.py` runs the compact suites through any OpenAI-compatible server. Suite hashes include the shared scorer modules.
- Benchmark scorers ignore Markdown emphasis (`**not**`, backticks) when matching facts and decoys; re-scoring saved answers changed no reference result.
- New `agentic-leaks` command and `leak-check` skill (any git repository): pre-commit and commit-msg hooks (`agentic-leaks install-hooks`) and `--files` / `--history` audits (per-repo `agentic-leaks.ignoreline` for required lines) that block personal and machine details (derived at run time: home, names, hostnames, serial, Mac model, chip, git email; plus your private terms) and anything under `temp/`, `outputs/` or `artifacts/`; `--history` audits every ref. The hygiene test also checks this machine's identifiers.
- `docs/BACKLOG.md` tracks work waiting on upstream (Qwen4 in mlx-lm, llama.cpp MTP/Engram) with the check that shows each is ready, and the Qwen4 promotion gate.
- `agentic-tools install --profile browser|mcp --apply` updates an installed profile when its committed lock changes, not only when executables are missing.
- Code recipe: remove dead code safely (lint deltas, re-export checks, differential proof against a base worktree).
- The browser profile pins `@playwright/test` 1.65.2, so project suites that need `expect` run via `PLAYWRIGHT_MODULE` without a project install.
- `agentic-llm generate` defaults `--schema` to the task shape and names the valid shapes when a JSON Schema path is passed.
- Mac setup verifies the installed commands with a sample, reports PATH and optional features, and preserves existing local-tool routing. Scheduled checks report issues without reinstalling.

- Added a tested offline Unlimited-OCR-2 recipe for disputed cells in scanned tables.
- Token-retro recognizes the documented Tesseract and offline Unlimited-OCR-2 second readings.

- Multi-clip video questions reuse complete cached Qwen3.6-35B and Qwen3-VL-8B snapshots within one `agentic-media watch` command. Recoverable clip errors include timestamps alongside successful results.

- Added 1-based table cell lookup to `agentic-media text --cell TABLE ROW COLUMN` for scans and PDF pages.

- Added a local second reading for ambiguous screenshot text to the image-efficient skill.

- Updated the code and local-model recipes with measured guidance for declaration lookups, source checks and concurrent local requests.

- Fixed: the local-model trust check grades answers on stdout and reports diagnostics separately.

- Added `agentic-ask` for source-backed questions from any shell-capable agent. Flag-like questions are accepted. Repeated or closed stdin is reported before generation. Piped input reaches the model, reads honor the per-source byte limit, and stderr identifies truncated sources.

- Fixed: usage reports preserve quoted shell ranges, recover command prefixes from truncated Codex wrappers, and recognize escaped newlines after shell setup commands.

- Fixed: web sweep checks the full label and visible text before clicking action buttons, including captions on input buttons. Navigation tabs and disclosures are traversed, including after a tab is re-rendered.

- Changed: the router skill is now `local-agent-tools` (was `local-agentic-tools`), matching the repo name.
  Agents read `~/.agents/skills/local-agent-tools/SKILL.md`. Re-run `./install.sh`: it installs the new
  folder and removes the old unchanged copies.

- Fixed: `install.sh` showed "0 GB memory" and could not size `--llm`/`--models` on macOS's
  Python 3.9, because `llm_common.py` used 3.10-only type syntax. A test now runs the installer's
  memory probe with the system Python.

- Field reports and fix logs now say where each problem happened and how far its fix should
  reach: a `Where:` line from the new
  `agentic-usage where`, and a `Scope:` line (`all-agents`, one harness, or one repository).
  A mistake only one agent makes is fixed in that agent's rules, not forced on every agent.
  Improvement repos (these tools, plus the paths in `AGENTIC_IMPROVEMENT_REPOS`, set in the
  environment or `~/.config/local-agent-tools/env`)
  get their name, path and branch; any other repo is a working repo and gets only a generic
  kind (`--kind`), since its name, path or branch can identify the product. The git remote
  and account are never read.

- Added the `make-demo-video` engine (`skills/make-demo-video/scripts/demo-engine.cjs`, in progress):
  runs a short tour file against a local web app with a drawn cursor, captions and title cards,
  records with a CDP screencast into frames for ffmpeg, and writes `problems.txt`, `cues.txt` and
  `cues.srt`. It uses the installed Playwright runtime and existing Chrome; nothing is downloaded.
  `DRY=1 SPEED=0.1` checks every selector in seconds.
  `assemble.py` turns a recording into an MP4 of exactly the recorded length, and `qa_frames.py` OCRs
  each chapter's caption strip and builds one contact sheet to read instead of the frames.
  A full Datasette example tour (about 11 minutes at `SPEED=1.3`) covers tables, facets, filters,
  row pages, SQL, saved queries, a chart, the JSON API and settings. Captions persist across page
  loads, point labels sit under the chapter title, and tours can `select` options and `expect` states.
  `SKILL.md` documents the loop and tour API; `references/pipeline.md` and `show-me-pipeline.html`
  explain the pipeline for agents and for people. `./install.sh` installs the skill with its scripts,
  references and example tours; `agentic-tools list --query video` and the router point to it.

- Added Gemini direct-read and Codex plain-cat/image hook adapters to `agentic-guard`.
  Large direct text reads now require a limit of 1–60 lines. Documented local-first
  tool selection and verification for each hook entry point.

- Changed: `agentic-usage retro` (the token-retro skill) now checks media and local-model use
  cases: screenshots viewed before local OCR or `look`, raw adb or simctl captures, screenshot
  polling, hand-run ffmpeg, PDF or OCR tools, hand-started models, eyes left running, repeated
  `doctor`, timeouts, and local-tool errors by class (sandbox, missing, memory, bad URL). Each
  finding names the command to use instead. Text read by `cat`/`rg` and heredoc bodies no longer
  count as commands, and sessions that build local-agent-tools itself are exempt from the raw-media
  findings. Images count as ~1,500 tokens instead of their base64 length, and Codex `view_image`
  paths are read.
- Changed: `agentic-llm eyes start` and `agentic-media watch` check memory before loading a vision or
  video model. They refuse when the weights would push the Mac into swap (emulators and the resident
  text model share it) and name what holds the memory; `AGENTIC_MEMORY_FORCE=1` overrides.
  `eyes status` reports available memory, swap and the big users.
- Fixed: `agentic-media device` explains adb's "daemon not running" as a sandboxed shell instead of a
  raw error.
- Docs: the local-llm skill says to reuse a resident text model on :8080, never load a second one,
  and run `doctor` once per session; image-efficient covers several emulators (`--serial`, OCR or
  `look` before viewing a full screenshot).
- Fixed: the local-llm MCP bridge was registered with a base URL ending in `/v1`, so its health check
  and every call hit `/v1/v1/...` and returned 404. `scripts/local-sidekick.sh bridge` now registers
  the root URL and `agentic-ready` flags a `/v1` base URL.
- Fixed: `agentic-llm generate --schema extract` told the model only the schema's name, so Qwen3-14B
  guessed fields and failed validation. The prompt now spells out the exact JSON shape, and a
  validation failure gets one repair round with the reason.
- MLX commands run from a sandboxed agent shell (Codex, Claude Code sandbox) now say the sandbox hides
  the GPU and loopback and to re-run unsandboxed, instead of a bare import error;
  `agentic-llm doctor` reports `no_gpu_sandboxed`.
- Eyes for local agents, all on device:
  - `agentic-media watch VIDEO "question"`: a local video model (Qwen3.6-35B-A3B, 48 GB+) watches
    clips cut where the screen changes and answers per clip with times. On a 4-minute recording it
    found all three auto-collapsing sections (it also flags some scroll-outs, so findings are candidates).
  - `agentic-llm eyes start|stop|status` serves the vision model (Holo4-27B, 32 GB+) on loopback;
    `agentic-media look` asks it about screenshots or finds a click target.
  - `agentic-web-agent`: every result lists side effects read from the accessibility tree (a section
    that closed when another opened); `--eyes` adds before/after screenshot checks and lets the vision
    model drive the run. Fixed: a live log region could put hundreds of KB into every model prompt.
  - The model runtime now includes mlx-vlm (pinned, hashed). Interactive setup offers the models
    only on 16 GB+ Macs, defaulting to yes, and downloads the set this Mac's RAM suits;
    `./install.sh --models` does the same non-interactively. `agentic-llm models --recommended`.

- `agentic-media frames VIDEO NEWDIR`: a screen recording becomes each distinct screen once (full
  resolution, with its time) plus one numbered contact sheet, and notes when the video returns to
  an earlier screen. Screens that differ only in text count as new; a moving cursor, transitions
  and animations do not (a screen counts once the next sample still shows it). Past `--max-frames`
  (24) it keeps the biggest changes across the whole video instead of stopping early. A 3-minute
  real recording gives 24 stills, one sheet and a ~2 KB JSON summary in about 8 s. `--even N` and
  `--at 2:30,5:00` grab fixed times by seeking (under a second at any length); `--start/--end`
  scans one range. Uses the system
  `ffmpeg`/`ffprobe` (software decode, skipping non-reference frames); no new Python packages.
  The Read guard points videos to it, and `doctor` reports `ffmpeg`/`ffprobe`.
- Videos work like text: `agentic-media index VIDEO` OCRs each distinct screen and transcribes any
  speech on device (Apple SpeechTranscriber in the native adapter, installed models only, no
  downloads) into the same search index as PDFs, and `agentic-media search "words" --file VIDEO`
  returns the times, screen images and excerpts where those words were seen or said. A 29-minute recording indexes in
  ~40 s (cached afterwards); searches are instant.
- `agentic-media sheet` falls back to a 256-colour PNG when a sheet would exceed 280 KB, so the
  Read guard no longer blocks the one image a sheet exists to be read as.

- Setup asks all its questions first, then installs the tools, adds the note, and sets up the
  optional runtime and health check in one locked turn, so an uninstall or repair can't land in
  between. Rules-file backups go to `~/.local/state/local-agent-tools/rules-backups` (private),
  never beside the file, so a backup can't end up committed in a git checkout.
- Removed the compatibility code for the original manual setup (the `CLAUDE.md` wrapper link and
  the old project note): no install needs it.

- Safer setup and removal:
  - `--interactive` stops when no answer is typed (no terminal, or Ctrl-D) instead of
    treating silence as yes.
  - It writes rules only to the files you reviewed: `agent-setup rules --expect-plan ID`
    refuses if anything changed in the meantime.
  - Rules-file backups are created readable by you only (0600).
  - Uninstall rechecks each file just before deleting it and keeps anything edited since.
  - Shared rules files show where they link.
  - `--interactive --no-rules` now skips the rules step instead of asking it anyway.
  - The reviewed plan also covers whether each file is shared, so a file that stops looking
    shared (or a git check that fails or times out) needs a fresh review before it is written.
  - Rules files are rewritten through a private (0600) temporary file.
  - A failed on-device model runtime or health check is reported by name and setup exits 1
    instead of printing "All set".
  - Install, repair and uninstall take turns: uninstall stops the health check first, then
    waits for any running install before it removes anything.

- The UI agents install as commands that work from any project: `agentic-web-sweep`,
  `agentic-web-agent` and `agentic-ui-agent` (previously `scripts/*.py`, which only worked
  inside this checkout). `agentic-ready` checks them; uninstall removes them.

- Session notes (field reports, instincts, improvements log, retros) now default to the visible
  folder `~/local-agent-tools-notes`, with a README and an `instincts.md` for habits agents learn.

- Setup speaks plainly: `./install.sh --interactive` is a numbered 4-step walkthrough that
  says what each step is for before asking, shows paths as `~/...`, and lists each agent
  instructions file with what will happen to it. Installer output no longer prints raw JSON
  (`--check` still does); `--plan` and the one-click install use the same summaries.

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
