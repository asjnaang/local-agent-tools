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
| `traps-model` | The local model on direct and trap tasks, text and media (simple/medium/hard) | a model server | ~1 min/run |
| compact | Session handoff summaries (`compact/run_via_server.py` or `agentic-llm benchmark run`) | a model server | ~1 min/run |

## Use
```sh
python3 benchmarks/record.py efficiency --base origin/main    # every change: paired run on this machine
python3 benchmarks/record.py traps --base origin/main
python3 benchmarks/record.py traps-model --model ID --repeat 2 --runtime "ENGINE FLAGS" [--against DEFAULT_ID]
python3 benchmarks/record.py compare --suite traps-model DEFAULT_ID CANDIDATE_ID   # side-by-side matrix
python3 benchmarks/record.py show                             # history on this machine
```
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

## Add a case
Add one entry to the suite's case list (`efficiency/run.py`, `traps/run.py` `tool_cases`/`model_cases`,
`local-llm/ask_eval.py`): the input is generated in a temp folder, the expected facts and the decoys
are data. A trap names what it tries to fool. Add the case before the change it measures; a failing
case is a known gap in docs/BACKLOG.md until fixed. Design follows public practice: cases as data
and per-sample logs (lm-evaluation-harness, OpenAI evals), document ⇒ OCR ⇒ extraction scoring (Omni
OCR benchmark), utility vs attack success (AgentDojo, BIPIA), several runs per comparison (HELM).
