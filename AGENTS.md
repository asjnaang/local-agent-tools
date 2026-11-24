# Working on local-agent-tools (for AI agents and humans)

Goal of this repo: make any coding agent do bulky work (PDFs, images, logs, code search,
summaries) with local tools on the user's Mac, so less goes to the cloud model, without
losing output quality. Every change should keep or improve that, measurably.

## Using the tools while you work here

Read `skills/local-agentic-tools/SKILL.md` and only the recipe the task needs. Prefer
deterministic local tools and cached evidence; return bounded, verifiable results with
source references. Preserve errors, coverage/truncation warnings, originals and user changes.
Never silently use a remote model, download weights, accept terms or evict models.

## Changing the code

- Read `CONTRIBUTING.md` first. Setup: `uv venv --python 3.12 .venv` and
  `uv pip sync --require-hashes --python .venv/bin/python requirements.lock`.
- Narrowest check while iterating, e.g. `.venv/bin/python -m unittest tests.test_media`.
  Before finishing: the full suite (`.venv/bin/python -m unittest discover -s tests`),
  `python3 benchmarks/efficiency/run.py` (correct must stay M/M; score_tokens must not rise),
  and for installer changes `scripts/check-fresh-install.sh --like-new-mac`.
- Installers and launcher-run tools use the system `python3`, which is 3.9 on a new Mac; keep them
  3.9-compatible. Everything else runs in the uv-provided Python 3.12.
- Installers never overwrite user files, never start background services, never download
  model weights and never change agent permissions unless the user asked for that option.
- No personal paths, names or machine details in tracked files: `tests/test_public_hygiene.py`
  fails on them. Machine-local records (retros, field reports, the improvements log) live in
  the folder `agentic-usage state` prints, never in the repo.
- New dependencies must be pinned with hashes and permissively licensed
  (`scripts/check-licenses.py`).
- Record user-visible changes in `CHANGELOG.md` under Unreleased.
- To improve the tools from real usage, follow `IMPROVE.md` (one item per pass, the
  benchmark is the read-only evaluator).
