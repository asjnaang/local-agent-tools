# Benchmarks

What the tools save, and how the local models did on two Macs, one with 64 GB of memory and one with 36 GB. Measured
in December 2026. These are results from two machines, not a promise for yours: run them yourself with the commands
[below](#run-it-yourself).

## Token savings

Nine everyday tasks, with every required fact kept.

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

### With the optional profiles

These rows need `agentic-tools install --profile web --apply` or `--profile office` and are not in the total above
(the script adds them to its own total once they are installed). For the office files the gain is correctness, not tokens:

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

## Local models

Tests are described in [benchmarks/README.md](benchmarks/README.md). "One run" marks a result that was not repeated: treat
it as a hint.

### Which model for which memory

| Memory | Text tasks | UI agents and `ask-local` | Faster option (Splash) |
| --- | --- | --- | --- |
| 16 GB | Qwen3-4B | the text model | |
| 24 GB | Qwen3-8B | the text model | |
| 36 GB | Qwen3-8B | Qwen3.6-35B-A3B OptiQ | Qwen4-35B, the 36 GB build |
| 48 GB | Qwen3-14B | Qwen3.6-35B-A3B OptiQ | Qwen4-35B, the 36 GB build |
| 64 GB and more | Qwen3-14B | Qwen3.6-35B-A3B OptiQ | Qwen4-35B, the full build |

The picks for UI agents and `ask-local` are measured at 36 GB and 64 GB; everything else is an estimate. `agentic-llm roster` prints the pick for your Mac.
Setups: [the default](docs/setups/qwen3.6-optiq-4bit.md), [the faster option](docs/setups/qwen4-splash.md).

### 64 GB Mac

Every failed answer was read before it was counted.

| Test | Qwen4 on Splash | Qwen3.6 on OptiQ |
| --- | --- | --- |
| `ask`: 8 questions over code, logs and documents | 8 of 8 without thinking, twice, 100-119 s | 7 of 8, about 164 s |
| `traps-model`: 14 traps in text, images and video | 14 of 14, 35-39 s | 14 of 14, 46-50 s |
| 20 UI tasks in web pages, VS Code, Android Studio, Android and a test tool | 20 in 386 s (one run) | 17 to 18 in 504-540 s |
| 24 more UI tasks | 24 in 215 s (one run) | 24 |
| `hard`: 30 seeded questions with thinking, seed 1 | 29 in 179 s | 24 in 1404 s |
| `ui-hard`: 19 web tasks, final agent | 19 and 18, 304 and 249 s | 9 in 565 s |
| `long`: 21 planted bugs, by hidden tests | 21 in 683 s | 7 when its 25 minutes were up |
| `long`: a program from a specification, 23 hidden tests | 23 in 25 minutes | 0 when its 25 minutes were up |

- The lead in UI tasks rests on a few long tasks, and the agents were improved on some of the same tasks.
- Qwen4 wrote 88-98 tokens a second with low thinking. The same weights on llama.cpp scored the same and took about 1.8
  times as long.
- One more `traps-model` run of Qwen3.6 got 9 of 14: it missed all five image and video questions and nothing else. The
  separate vision model was probably not running; that was not confirmed.
- Qwen4 on images (one run each): 40 of 40 buttons found, 20 of 20 missing ones reported as missing, 19 of 20 video clips
  right.
- One Qwen3.6 answer in `hard` counts as right although a too strict check had refused it.
- `hard` varies between runs: the same 30 questions on the same setup gave Qwen4 26 to 30 right in eight later runs, so the
  29 above is one run, not a fixed score.

**The harder cases**, Qwen4 on Splash, two seeds, `hard` run twice on each. "Harder" counts only the newest cases:

| Suite | Right in each run | Harder cases missed, all runs |
| --- | --- | --- |
| `hard`: 44 questions with thinking | 40 / 36 / 37 / 40 | 8 of 56 |
| `ui-hard`: 27 web tasks | 27 / 26 | 1 of 16 |
| `eyes`: 21 screenshots | 21 / 18 | 2 of 16 |
| `video`: 10 screen recordings | 9 / 9 | 2 of 12 |
| `clicks`: 40 targets | 40 / 40 | 0 of 64 |

- That is 13 of 100 harder cases missed without `clicks`, and 13 of 164 (about 8%) with it. `clicks` no longer
  tells good models apart; it only shows a model that cannot point.
- The quick set does not turn Qwen3.6 away: it missed 4 and 5 of the 20 text and web cases (limit 5) and took 13 minutes for them.
  No clearly weak model has been run yet.

**The suites after the change of 2026-12-30**, Qwen4 on Splash, questions drawn after the last tuning. Not comparable with the tables above:

| Suite | Missed | Seconds per run |
| --- | --- | --- |
| `ask`: 20 questions, 3 runs | 12 of 60 (20%) | 162 |
| `traps-model`: 24 traps, 3 runs | 6 of 72 (8%) | 80 |
| `hard`: 44 questions, 3 runs | 14 of 132 (11%) | 141 |
| `eyes`: 26 screenshots, 3 runs | 11 of 78 (14%) | 61 |
| `clicks`: 52 targets, 3 runs | 17 of 156 (11%) | 97 |
| `video`: 12 recordings, 3 runs | 4 of 36 (11%) | 114 |
| `ui`: 19 tasks, single run | 3 of 19 (16%) | 198 |
| `ui-eyes`: 19 tasks, single run, settings not verified | 4 of 19 (21%) | 351 |
| `ui-hard`: 38 tasks, single run | 7 of 38 (18%) | 763 |
| `long`: 2 jobs with 51 hidden checks, single run | 1 of 51 (2%) | 3017 |

- `traps-model` and `long` stay under the aim of 10%. `traps-model` missed none of its 14 older cases, and 6 of 30 newer ones.
  Both `long` jobs used up their 25 minutes.
- Other work used the same model during parts of these runs, so the seconds are upper values.

### 36 GB Mac

Low thinking unless a row says otherwise, other model apps closed.

| Test | Qwen4 36 GB build on Splash | Qwen3.6 on OptiQ | Qwen3-8B |
| --- | --- | --- | --- |
| `hard`, 30 questions, seed 1 / seed 2 | 29 / 30, about 85 s | 26 / 24, about 14 min | 15 (seed 1) |
| `ui --hard`, 19 web tasks, seed 1 / 2 / with the usual apps open | 18 / 19 / 19 | 8 / 8 | 2 (seed 1) |
| `ui`, 13 tasks with Calculator, two runs | 13 of 13 | 13 of 13 | |
| `ask` without thinking, two runs | 7 of 8 (one input larger than 32K) | 8 of 8 | |
| `long`: 21 planted bugs, two runs | high 21 / 21 in 12 and 4 min; low 21 / 17 in about 2 min | | |
| `long`: a program from a specification, 23 hidden tests, two runs | high 23 / 21 in 16 and 13 min; low 23 / 23 in 5 and 11 min | | |

Splash used about 33 GB at its peak, which leaves about 3 GB.

- The `long` rows name their thinking effort. High and low are too close to call over two runs; the setting is high, as on
  the 64 GB build. In three of the eight jobs the model never said it was done.
- The `long` runs shared the Mac with an Android emulator and a virtual machine: free memory fell to 6% and swap reached
  9.8 GB.

## Run it yourself

```sh
agentic-checkup                                  # about a minute; writes a report with suggestions for your Mac
python3 benchmarks/savings.py                    # the token table
python3 benchmarks/ui/compare.py                 # the UI tasks on each local model server that answers
```

Results stay in the checkout's gitignored `temp/benchmarks/`; nothing is uploaded.
