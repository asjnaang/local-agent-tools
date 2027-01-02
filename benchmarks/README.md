# Benchmarks

One entry point, `benchmarks/record.py`, runs a suite, saves the result in `temp/benchmarks/` (gitignored,
never committed) and fails on any regression against a reference run.

| Suite | What it checks | Needs | Typical run |
| --- | --- | --- | --- |
| `checkup.py` | All of the above that needs nothing extra, plus this machine's hardware, models and tools; writes `temp/benchmarks/report.html` with suggestions (`agentic-checkup`) | nothing | ~1 min |
| `efficiency` | Tokens our tools return on fixtures; every fact kept | nothing | seconds |
| `savings.py` | Tokens read without the tools against with them, realistic tasks; facts kept | nothing | ~1 s |
| `cost.py` | The savings tasks in dollars; recorded sessions priced; paired live runs (pass rate, turns, $ per task) | an API key for `live` only | ~1 s (`live`: minutes, spends up to `--budget`) |
| `traps` | Tools on files built to fool them (Word, PDF, images, video, logs, code) | ffmpeg for video | ~1 min |
| `ask` | The local model answering real repo questions through `ask-local` | a model server | ~3 min/run |
| `search` | `agentic-code search` on 46 of this repo's commit subjects (the functions each commit changed) and 5 traps; a target must be in the top 5. Without the command it scores `rg` on the same words. `search/embed_eval.py` scores embeddings on the same cases | nothing (`embed_eval.py`: a local embedding server) | ~10 s |
| `traps-model` | The local model on direct and trap tasks, text and media (simple/medium/hard) | a model server | ~1 min/run |
| `ui` | The local UI agents on 19 real tasks: web pages (14, headless) and Calculator (5); scored on saved app state, which also catches collateral damage. Each row splits model time from the rest | a model server; agent-browser for web; macOS and cua-driver for Calculator | ~1-2 min/task |
| `ui-vscode` | 3 VS Code tasks in VS Code's own web server (`code serve-web`) and a headless browser, so no window takes focus; the first run fetches the VS Code server into `~/.cache` | as `ui`, plus VS Code | ~1-2 min/task |
| `ui-eyes` | `ui` with the vision model checking each step; screenshot size from `AGENTIC_EYES_MAX_SIDE` (default 1280, native above 1920 px; 0 = always native) | as `ui`, plus `agentic-llm eyes start` | slower |
| `quick.py` | Is a model worth the full suites? 49 cases from the five suites below; stops once too many are missed | as `ui-hard` and `eyes` | ~5 min on a fast model |
| `hard` | 44 seeded questions through `ask-local --think`, one exact answer each, computed and never typed in | a model server | ~2 to 4 min/run |
| `ui-hard` | 38 web tasks on `ui/hard.html` and `ui/harder.html`: opening dialogs, short notices, look-alikes, lists that reorder, results from the command line, and faults to report | as `ui`, web part | ~13 min/run |
| `eyes` | 26 drawn screenshots with one right answer: small text, a faint selection, one changed value, counts | a model that reads images | ~1 min/run |
| `clicks` | 52 targets through `agentic-media look --point`, at full size; four of them are not on the screen | as `eyes` | ~2 min/run |
| `video` | 12 screen recordings through `agentic-media watch`, always the whole clip | as `eyes`, plus ffmpeg | ~2 min/run |
| `long` | 2 unattended code jobs through `agentic-long`, scored by hidden tests (a third, `bugs`, with `--only`) | a model server, macOS | up to 50 min/run |
| compact | Session handoff summaries (`compact/run_via_server.py` or `agentic-llm benchmark run`) | a model server | ~1 min/run |

## Use
```sh
python3 benchmarks/record.py efficiency --base origin/main    # every change: paired run on this machine
python3 benchmarks/record.py traps --base origin/main
python3 benchmarks/record.py search --base origin/main    # code search: agentic-code search against rg
python3 benchmarks/record.py traps-model --model ID --repeat 2 --runtime "ENGINE FLAGS" [--against DEFAULT_ID]
python3 benchmarks/record.py compare --suite traps-model DEFAULT_ID CANDIDATE_ID   # side-by-side matrix
python3 benchmarks/record.py ui --model ID --repeat 2 --runtime "ENGINE FLAGS"   # UI agents; skips what this Mac cannot run
python3 benchmarks/ui/run.py --driver web   # quick look, one run, no history; nothing opens on screen
AGENTIC_EYES_MAX_SIDE=0 python3 benchmarks/record.py ui-eyes --model ID --repeat 2 --runtime "ENGINE FLAGS"
python3 benchmarks/record.py show                             # history on this machine
```
Two kinds of model suites: `ask`, `traps-model` and `ui` are **safety checks** (a good setup passes all of them, and a
change may not lose a case). `hard`, `ui-hard`, `eyes`, `video` and `long` are a **measuring stick**: the best current model still misses
some, so use them to compare candidates, never as a gate. Their newer cases have the tier `harder`; give the miss rate of that tier apart,
because the older ones are nearly always passed. `clicks` is a screen: a strong model passes it, a weak one does not. The safety suites have a tier `harder` too: its cases
never fail the gate one by one: only their number counts, only against a reference model, and only a drop larger than chance explains.

**Keep something to win.** When the current default misses less than 10% of a model suite, make it harder: raise the amounts, the steps and the
look-alikes of a kind of question, never drop or add questions by whether this one model passes them, which would flatter every other model.
Tune on seeds 101 and 102, stop, then report seeds 1 to 3. Read every miss before you count it: a wrong key, an answer cut short or a tool that
refuses a needed click is a fault of the test. A kind that is always missed needs a proof that it can be solved. The tool suites (`efficiency`,
`traps`, `search`) test this repository's code and must pass in full. A suite may not get slower: short questions are asked three at a time, so
the seconds of one case include waiting for the others.

Open `temp/benchmarks/report.html` (a plain file, no server). It is one page for anyone running these
benchmarks on their own machine, split into tabs so no tab needs long scrolling. The tabs people check
most come first (Overview, Live run, Better model?, Next steps, Models by job); the deeper tables sit after
a divider (Results, Cases, Setups, Machine, History). Badges show what waits in each tab. The page opens on
Live run while a suite runs and otherwise on the tab you read last; `report.html#cases` links straight to a
tab, and the arrow keys move along the tab bar. It follows the system's light or dark mode and fits a
window down to about 600 px without scrolling sideways.

- **Overview:** is the default model still the best (and on which suites other models win or lose), how
  many cases need a look, how many suites pass in full, the last or running suite, the next step, and one
  row per suite with its score, change and status. A model suite is judged by the default model's latest
  run, never by the candidate that happened to run last.
- **Live run:** the suite, model, runtime and repeats being measured, every planned case with its result,
  time and what went wrong in plain words, the case running now with its usual time, how many are left and
  about how long. A run that is killed or crashes shows as stopped.
- **Better model?:** one row per measured model, one column per suite, each cell Better, Same, Worse,
  Slower or Needs runs with the score and time beside the default's. Select a row for the five checks
  behind it (same suite and prompt, two runs a side, keeps every pass, at most 1.25x slower, better at
  something) and the command that would settle a missing one.
- **Next steps:** ranked, each with its reason and a command to copy. A failing case is named as one of
  three kinds, the same words the Overview uses: it got worse (it passed before for this model), it passed
  only some tries (unsteady), or this model has never passed it. One missed try counts as unsteady; a case
  got worse only when at least its last two tries all missed. A model suite the default passes in full is
  flagged as too easy to rank models on accuracy.
- **Models by job:** the roster's pick for this machine's memory per job (UI agents and cited answers,
  eyes, video, compact), whether a local server has it loaded, its licence and size, and its score per
  suite with a link to how the other models did. To show your own choice above it, save
  `temp/benchmarks/decisions.json`: `{"date": "2026-01-31", "summary": "...", "jobs": [{"job": "Clicks",
  "use": "model A", "why": "...", "sure": "3 runs each"}]}`. It is only shown; it switches no model.
- **Results:** pick a suite to see every model and setup on its newest version, best first, with runs,
  passes and time, a case-by-case table, and older suite versions folded away.
- **Cases:** filters for failing, flaky and skipped, each case's history for the shown model, and for
  model suites what the model said or did when it missed.
- **Setups:** every saved run is stamped with its model setup (the roster version, its pick per job for
  this memory, the model under test and its runtime). Name a round with `--setup "2026-12 candidates"`
  (or `BENCH_SETUP`); runs with the same name and roster compare as one version.
- **Machine** and **History:** hardware, served models and tools, and every saved run, newest first.

The page reloads its data by itself while a run goes and after it ends. `python3 benchmarks/report.py`
rewrites it any time. `BENCH_LIVE=0` turns live progress off; `BENCH_NO_REPORT=1` skips rewriting the
report. Everything stays in gitignored `temp/benchmarks/`; the page names no person, home folder or
hostname and loads nothing from the network. If a `temp/report.html` exists, a small live panel is added
to it too.

Exit 1 means a regression; the message names the case. Exit 2 means the suite, server or reference
could not run.

## Is a new model worth the time?
```sh
ASK_MODEL=ID python3 benchmarks/quick.py --seed 7       # a new seed for each timing: servers answer a repeated question from their cache
```
It is meant to turn away a clearly weak model, never to rank two good ones: with 49 cases, a difference of a few is noise. `BENCHMARKS.md` says what it has been shown on. No server, or a server that
answers with errors, gives "no verdict" and exit status 2, not a rejection.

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

## Avoid this
- **Counting a miss you have not read.** Read the answer beside the files first. Unfair misses we have seen: a list in another
  order, the right name with an extra word, a rule that could be read two ways, a pattern whose `.` did not match a new line,
  and the first number in a reply taken for the answer.
- **Blaming the model for the tool.** Give it the whole picture and the whole clip once. If it then succeeds, the tool shrank or
  cut something. The same goes for an agent that has no action for what the task needs.
- **Trusting "ok" or "0 passed" without a real answer.** A server that is down, or that answers every call with an error, looks
  like a weak model or like a healthy setup. Look for one real reply first.
- **Timing a repeated question.** Servers answer it from their cache. Use new input for each timed run, one request at a time.
- **Comparing setups with different context sizes or server flags.** A prompt that no longer fits fails like a wrong answer.
- **Reading one run as the score.** The same 30 `hard` questions gave the same model 26 to 30. Before you blame a change for a lower
  number, run the old and the new code on the same server and seeds.
- **Testing with another job's settings.** The settings for quick questions turn thinking off, which lowers `hard` by about 4 of 30.

## Add a case
Add one entry to the suite's case list (`efficiency/run.py`, `traps/run.py` `tool_cases`/`model_cases`,
`local-llm/ask_eval.py`): the input is generated in a temp folder, the expected facts and the decoys
are data. A trap names what it tries to fool. Add the case before the change it measures; a failing
case stays a known gap, shown by every run, until fixed. Design follows public practice: cases as data
and per-sample logs (lm-evaluation-harness, OpenAI evals), document ⇒ OCR ⇒ extraction scoring (Omni
OCR benchmark), utility vs attack success (AgentDojo, BIPIA), several runs per comparison (HELM).
