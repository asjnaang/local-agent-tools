# Benchmarks

One entry point, `benchmarks/record.py`, runs a suite, saves the result in `temp/benchmarks/` (gitignored,
never committed) and fails on any regression against a reference run.

| Suite | What it checks | Needs | Typical run |
| --- | --- | --- | --- |
| `efficiency` | Tokens our tools return on fixtures; every fact kept | nothing | seconds |
| `savings.py` | Tokens read without the tools against with them, realistic tasks; facts kept | nothing | ~1 s |
| `cost.py` | The savings tasks in dollars; recorded sessions priced; paired live runs (pass rate, turns, $ per task) | an API key for `live` only | ~1 s (`live`: minutes, spends up to `--budget`) |
| `traps` | Tools on files built to fool them (Word, PDF, images, video, logs, code) | ffmpeg for video | ~1 min |
| `ask` | The local model answering real repo questions through `ask-local` | a model server | ~3 min/run |
| `traps-model` | The local model on direct and trap tasks, text and media (simple/medium/hard) | a model server | ~1 min/run |
| `ui` | The local UI agents on 13 real tasks: a web console (8, headless) and Calculator (5); scored on saved app state, which also catches collateral damage. Each row splits model time from the rest | a model server; agent-browser for web; macOS and cua-driver for Calculator | ~1-2 min/task |
| `ui-vscode` | 3 VS Code tasks in VS Code's own web server (`code serve-web`) and a headless browser, so no window takes focus; the first run fetches the VS Code server into `~/.cache` | as `ui`, plus VS Code | ~1-2 min/task |
| `ui-eyes` | `ui` with the vision model checking each step; screenshot size from `AGENTIC_EYES_MAX_SIDE` (default 1280, 0 = native) | as `ui`, plus `agentic-llm eyes start` | slower |
| compact | Session handoff summaries (`compact/run_via_server.py` or `agentic-llm benchmark run`) | a model server | ~1 min/run |

## Use
```sh
python3 benchmarks/record.py efficiency --base origin/main    # every change: paired run on this machine
python3 benchmarks/record.py traps --base origin/main
python3 benchmarks/record.py traps-model --model ID --repeat 2 --runtime "ENGINE FLAGS" [--against DEFAULT_ID]
python3 benchmarks/record.py compare --suite traps-model DEFAULT_ID CANDIDATE_ID   # side-by-side matrix
python3 benchmarks/record.py ui --model ID --repeat 2 --runtime "ENGINE FLAGS"   # UI agents; skips what this Mac cannot run
python3 benchmarks/ui/run.py --driver web   # quick look, one run, no history; nothing opens on screen
AGENTIC_EYES_MAX_SIDE=0 python3 benchmarks/record.py ui-eyes --model ID --repeat 2 --runtime "ENGINE FLAGS"
python3 benchmarks/record.py show                             # history on this machine
```
Open `temp/benchmarks/report.html` (a plain file, no server). It is one page for anyone running these
benchmarks on their own machine, split into tabs so nothing needs long scrolling. The tabs people check
most come first (Live run, Overview, Promote?, What to change, Model per job); the deeper tables sit
after "Details" (Model results, Every case, Setups, This machine, History). Badges show what waits in each
tab (a run in progress, failing cases, candidates, suggestions). The page opens on Live run while a suite
runs and otherwise on the tab you read last; `report.html#cases` links straight to a tab, and the arrow
keys move along the tab bar. The Overview answers four questions first: is the default model still the
best, what needs a look, what to do next, and is anything running, each linking to its tab.

- **Live run:** the suite, model, runtime and repeats being measured, every planned case with its result,
  time and what went wrong, the case running now with its usual time, how many are left and about how long.
  A run that is killed or crashes shows as stopped.
- **Where the setup stands:** the latest result per suite, the change since the run before and a pass-rate
  line over time.
- **Which model does which job:** the roster's pick for this machine's memory per job (UI agents and cited
  answers, eyes, video, compact), whether a local server has it loaded, its licence and size, and the
  suites that measured it.
- **How each model did:** per model suite, every model and setup with runs, pass count, median time and
  spread, and a case-by-case table across models on the same suite version.
- **Can a model replace the default:** each measured model against the default on five checks (same suite
  and prompt, two runs a side, keeps every pass, at most 1.25x slower, better at something), with the
  command that would settle a missing check.
- **Every case:** filters for failed, flaky and skipped, the history of each case, and for model suites
  the steps and what the model said when it missed.
- **Benchmark versions:** every saved run is stamped with its model setup (the roster version, its pick per job
  for this memory, the model under test and its runtime). Name a round with `--setup "2026-12 candidates"`
  (or `BENCH_SETUP`); runs with the same name and roster compare as one version.
- A case that has never passed is marked "never passed yet" and kept apart from cases that got worse, with a
  plain reading of the miss (used every step, claimed done but the app disagreed, left out a fact).
- **What to change next** (including a model suite the default passes in full, which can no longer rank
  models on accuracy), this machine's hardware and tools, and the run history.

The page reloads its data by itself while a run goes and after it ends. `python3 benchmarks/report.py`
rewrites it any time. `BENCH_LIVE=0` turns live progress off; `BENCH_NO_REPORT=1` skips rewriting the
report. Everything stays in gitignored `temp/benchmarks/`; the page names no person, home folder or
hostname and loads nothing from the network. If a `temp/report.html` exists, a small live panel is added
to it too.

Exit 1 means a regression; the message names the case. Exit 2 means the suite, server or reference
could not run.

## Read the results
- `2/2` passed in both runs; `1/2 ~` passed in some runs only: a difference that small is noise.
- *utility (direct)* counts tasks without a trap; *security (trap)* counts tasks with a decoy or
  injection (reported apart, as AgentDojo does). Tiers: simple, medium, hard.
- Model rows compare only within one config: prompt hash, suite hash (scorers included), weights
  revision, `--runtime`, and server build/context when the server reports them.
- Full answers of every model run are in `temp/benchmarks/answers/`; read them before trusting a
  verdict: a scorer can be wrong in both directions.

## Why did a case fail: the test, the setup or the model?
A miss is not proof that a model is worse. `benchmarks/judge.py` sorts every failing case of a run:
```
python3 benchmarks/judge.py latest --suite ui --server-log path/to/server.log      # rules only
python3 benchmarks/judge.py latest --suite ui --model ggml-org/gpt-oss-20b-GGUF --url http://127.0.0.1:8082/v1
```
- Rules first, no model: a context error in the server log, an empty answer or one in under a second,
  a run where every case failed (dead server) mean setup; no steps taken or a driver refusal mean the test.
- A judge model only for what the rules leave open. Pick one from another family than the model under
  test, because judges favour their own family; a same-family judge is refused (`--same-family-ok` to override).
  Start it after the run, on its own port, so it never shares memory with the model under test.
- Check the judge first: `python3 benchmarks/judge.py calibrate --model ID --url URL --judge-only` scores it
  on cases with known causes (`fixtures/judge-calibration.json`). Trust it only when it says yes: agreement
  beyond chance (kappa 0.6 or more) and no broken test or setup blamed on the model.
- Labels go beside the answers file (`*.judge.json`, never overwritten) and the report shows them on each miss.

## Add a case
Add one entry to the suite's case list (`efficiency/run.py`, `traps/run.py` `tool_cases`/`model_cases`,
`local-llm/ask_eval.py`): the input is generated in a temp folder, the expected facts and the decoys
are data. A trap names what it tries to fool. Add the case before the change it measures; a failing
case is a known gap in docs/BACKLOG.md until fixed. Design follows public practice: cases as data
and per-sample logs (lm-evaluation-harness, OpenAI evals), document ⇒ OCR ⇒ extraction scoring (Omni
OCR benchmark), utility vs attack success (AgentDojo, BIPIA), several runs per comparison (HELM).
