# Working on local-agent-tools (for AI agents and humans)

Goal of this repo: make any coding agent do bulky work (PDFs, images, logs, code search,
summaries) with local tools on the user's Mac, so less goes to the cloud model, without
losing output quality. Every change should keep or improve that, measurably.
"The toolkit" and "local toolkit" mean this repo.

## Using the tools while you work here

Read `skills/local-agent-tools/SKILL.md` and only the recipe the task needs. Prefer
deterministic local tools and cached evidence; return bounded, verifiable results with
source references. Preserve errors, coverage/truncation warnings, originals and user changes.
Never silently use a remote model, download weights, accept terms or evict models.

## Changing the code

- **Every change must earn its place. This rule comes first.** A line lands only if it makes the
  tools measurably better: fewer tokens, less time or memory, more correct, safer, or a capability a
  real user needs now. Say which, and show the evidence (a test that failed before, a benchmark row,
  before/after numbers) in the commit message or PR. "Another branch has it", "it was pending",
  "for consistency", "might be useful" and cleanup for its own sake are not reasons. When a change
  shows no gain, do not make it; when existing code no longer earns its place, remove it. Old or
  unmerged work is re-justified against current `main` like new work, never merged in bulk.
- **Everything here must suit anyone who installs it.** One person's or team's working style, agent
  rules, project templates and private tools stay in their own repos, however well they work there. If a
  request would put them here, say so and ask before building it.
- **No change may make the current tools less efficient or less correct; only improvements land.**
  Every change, major or minor, runs `python3 benchmarks/record.py efficiency --base origin/main`
  and `python3 benchmarks/record.py traps --base origin/main`: the current benchmark runs against
  the base tools and your tree on the same machine and fails when any case loses a fact, starts
  failing, disappears or costs more tokens, even if the total falls. CI runs both against the PR base.
  `--accept REASON` is only for a reviewed, intended trade-off (the reason is saved in the row);
  never use it to get past a failure. Model, server, prompt or `ask-local` changes also run
  `record.py ask` and `record.py traps-model` with `--model ID --repeat 2 --against CURRENT_DEFAULT
  --runtime "ENGINE FLAGS"`: no case that passed may fail and the median time may not rise past 1.25x.
  Rows compare only within one config (prompt, suite, weights revision, runtime, server build).
  A model or prompt verdict needs at least two runs of each side; a difference smaller than the
  run-to-run spread of the same config is noise, not a result.
- **A new model, engine or backend (Apple Foundation Models, a new OCR or vision engine, a new
  runtime) is added only when it wins.** Find the best earlier config for the suite with `record.py show`,
  then rerun the candidate, the current default and that config side by side: same suites, machine and
  session, at least two runs each. An old row from another runtime or build only says what to rerun; it
  is never the baseline. Spread is each side's best-to-worst over its own runs. The candidate must beat
  both by more than the larger spread (more cases passed, fewer tokens or less time) and lose no case.
  An earlier config that no longer runs is named as not rerun. A tie, a win within the noise, or a
  model that is not ready (`fm models` showing `modelNotReady`) means it is not added. Record the
  losing result in the machine-local notes so it is not retried blindly.
- **Every model is benchmarked on its own setup, never a plain default.** Before a model runs, read its card and
  the engine's recent releases and fixes for it, and write its setup into `benchmarks/models/<model>.json`: engine and
  minimum version, required server flags, the request fields the card recommends (sampling, thinking or
  `reasoning_effort`, token budget) and the sources with the date checked. `record.py` reads the server that really
  runs (command line, engine and version, llama.cpp `/props`), logs every request the tools send, and saves a row as
  verified only when the server, its flags and every request match that file. Unverified rows give no promotion
  verdict, and `--against` exits 2 on them. A request value replaces a server default, so a sampling flag on the
  server alone changes nothing. The default's file records how it runs today; changing it is a candidate like any other.
- **Results and machine details never enter git,** except the short summary in `BENCHMARKS.md`: by RAM tier, single
  runs marked, no raw rows. Update it there, not in the README, setup docs or skills. `record.py` writes to `temp/benchmarks/`
  (gitignored); `record.py show` lists older runs. Never commit benchmark rows, model answers, logs,
  screenshots, paths, usernames, hostnames, emails, serials or hardware details (chip, RAM of your
  Mac); describe hardware only as a RAM tier. Install the leak hooks once:
  `python3 bin/agentic_leaks.py install-hooks` (the `leak-check` skill; see CONTRIBUTING.md).
  A benchmark is only evidence if it measures the right thing: when a check cannot see a
  regression you can describe, add the case before the change, not after.
- **A change to how `agentic-usage retro` reads sessions** (its findings, errors, costs or wins) also runs
  `python3 scripts/retro-diff.py --base origin/main --events` on real local sessions. Check every changed
  call by hand: a finding that rises needs a reason, and a finding that falls must have been false.
  Unit fixtures alone missed false findings from quoted text for two weeks. Test each classifier directly
  on the exact text (a retro total with thresholds hid four wrong calls), with the look-alike it must not
  match: content a tool returned or displayed, a comment naming the guard, calls from one message.
- Read `CONTRIBUTING.md` first. Setup: `uv venv --python 3.12 .venv` and
  `uv pip sync --require-hashes --python .venv/bin/python requirements.lock`.
- Narrowest check while iterating, e.g. `.venv/bin/python -m unittest tests.test_media`.
  Before finishing: the full suite (`.venv/bin/python -m unittest discover -s tests`), the
  `record.py` checks above, and for installer changes `scripts/check-fresh-install.sh --like-new-mac`.
- Installers and launcher-run tools use the system `python3`, which is 3.9 on a new Mac; keep them
  3.9-compatible. Everything else runs in the uv-provided Python 3.12.
- Installers never overwrite user files, never start background services, never download
  model weights and never change agent permissions unless the user asked for that option.
- No personal paths, names or machine details in tracked files: `tests/test_public_hygiene.py`
  fails on them. Machine-local records (retros, field reports, the improvements log) live in
  the folder `agentic-usage state` prints, never in the repo.
- New dependencies must be pinned with hashes and permissively licensed
  (`scripts/check-licenses.py`).
- Record user-visible changes in their own file, `changelog.d/<topic>.md`, not in `CHANGELOG.md`
  (`changelog.d/README.md`; `scripts/changelog-fragments.py check` must pass).
- To improve the tools from real usage, follow `IMPROVE.md` (one item per pass, the
  benchmark is the read-only evaluator).
