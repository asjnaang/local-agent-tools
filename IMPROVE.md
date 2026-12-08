# Improvement loop

The program any agent (Claude, Codex, Grok, Gemini, …) follows to make these tools better,
after Karpathy's autoresearch: a human-owned program (this file), one read-only evaluator,
a keep-or-revert loop, and a log of every attempt. Humans edit this file; agents edit the tools.

## Inputs (what to work on), in priority order

Work where the measured cost is. The evaluator only scores this repo's tools, which are a
small share of real cost; it guards against regressions, it does not choose the work.

Records live outside the checkout, in the folder `agentic-usage state` prints
(`field_reports`, `improvements`). They may contain private project details: never commit
them; quote only the reviewed, de-identified case in a PR.

1. `Broken:` items in the field reports (written by agents via `token-retro`): a broken
   tool first, whatever its share.
2. `agentic-usage tools --since <14 days ago> --limit 30`: the tool or command with the
   largest share of re-read input. Ask what local tool, guard or recipe would cut that share
   (for example, unbounded `Read` and `sed` dumps of big files). A tool under ~2% share is
   not worth a pass unless it is broken.
3. `Gap:` items in field reports, then `agentic-usage repeats --since <30 days ago>`: a job
   seen in 3+ sessions becomes a script or an `agentic-*` command.
4. `python3 benchmarks/efficiency/run.py --verbose`: the largest case by tokens, only when
   the inputs above are empty.

Each record carries `Where:` (an improvement repo's name, path and branch, or a working repo's
generic kind, plus the harness) and `Scope:`. Fix at that
scope: an `all-agents` item in the tools or shared rules, a `<harness>-only` item in that
harness's rules file, a `<project kind>-only` item in that repository (not here). Before widening a
scope, check the other records for the same problem from another harness or repository.

## Loop (one item per pass)

1. Pick one item. Write its success check first: the failing test, the benchmark case, or the
   repeated job it replaces. Ambiguous intent: ask the human one concrete question, then stop.
2. Make the smallest change that meets the check. Match existing style; no speculative options.
3. Verify, all three:
   - `.venv/bin/python -m unittest discover -s tests` passes (see CONTRIBUTING.md for setup);
   - `python3 benchmarks/record.py efficiency --base origin/main` and `... traps --base origin/main`
     exit 0: every case keeps its facts, no trap that passed fails, and no case or total costs
     more tokens than the base (results stay in `temp/benchmarks/`, never committed);
   - the item's own check passes.
   For an item chosen by share (input 2), the real check is the share itself: note the
   before value in the `improvements` row description and recheck it a week later.
4. Keep: commit with a plain message, append a `keep` row to the `improvements` log, add a
   `CHANGELOG.md` line under Unreleased, mark the field report `fixed: <commit>`, run
   `install.sh`.
   Revert: `git restore` the change, append a `discard` row with the reason. Never weaken a
   test or the evaluator to get a keep.
5. Next item, until the inputs are empty or the human's budget for this run is spent.

## Rules

- `benchmarks/efficiency/run.py` is the ground truth. Change it only to add a case for a new
  tool or a newly found failure, or to remove machine noise from the score, in its own commit,
  before the change it measures. `record.py` compares totals over shared cases, so an added case
  is not a regression; a scorer change is checked with `--base` (both sides use the new scorer).
  `benchmarks/traps/run.py` follows the same rule; its failing cases are the known-gap list,
  which may only shrink.
- Quality first: a lower score that drops a required fact, an error, a warning or a
  truncation notice is a regression, whatever the number says.
- No downloads, new dependencies, pushes or rule edits without the human's approval.
- Keep entries short: problem, cause, fix, verified, commit.

## Running it unattended

`scripts/improve.sh` runs one pass headless in a separate worktree
(`../.<checkout>-improve`, branch `improve/auto-YYYYMMDD`), never pushes, and notifies with
the result; a human reviews and merges, or opens a PR upstream. `--if-needed` skips the run,
spending no tokens, when the field reports have no open `Broken:`/`Gap:` line.
`scripts/improve.sh --install-weekly` schedules that every Sunday 10:00. It is opt-in per
machine and never enabled by setup.
