# Handoff: Hacker News local AI ideas (PR #12) and the search-corpus pin

Branch · `hn-local-ai-ideas` (PR #12)
Date · 2026-12-22. Plan and decisions: [hn-local-ai-ideas.md](hn-local-ai-ideas.md).

## State

Four items are built, tested and pushed on `hn-local-ai-ideas`:

- More API key shapes in `agentic-leaks` (b3be547, e11efa9).
- `agentic-usage secrets`: keys sent to a cloud model in session logs, values never printed (20764f5, e11efa9).
- `agentic-guard inspect DIR`: what a folder runs on open, in `bin/folder_inspect.py` (9559f39, 0ac0dc8, 47aa811).
- `agentic-llm doctor --context`: will a context length fit in GPU memory (8485355, 61438b7).
- Docs and plan: d724e66, 7d21637, 56e0d13.

The review fixes in 47aa811, e11efa9 and 61438b7 cover the traps stdin hang, symlinked `.git` and hooks,
minified files, `inspect --help`, header-only private keys, the Stripe prod shape, and prefill memory in
the context estimate.

## Tested

- Linux host: 703 tests, the same 6 host-only failures as main.
- `record.py efficiency --base origin/main`: 10/10 at 1,438 tokens, same as main.
- `record.py traps --base origin/main`: 16/24 against 15/24, no regressions.
- Mac cross-check of 56e0d13: efficiency 10/10 at 1,437 tokens (same as main), traps 27/27 against 26/27,
  context estimate within 1% of the measured 16-bit peak (24.59 vs 24.80 GiB, 27.21 vs 27.49 GiB).
- CI on PR #12 is red only on `record.py search`: token rises in 8 cases. The cause is the new files in
  `bin/` joining the live search corpus. The search tool is unchanged (tool delta 0 on all 8), and every
  case still finds its target in the top 5.

## Search gate: corpus pinned (owner's choice, 2026-12-23)

b3a77a3 (from 98ba2a0 on `pin-search-corpus`) makes `benchmarks/search/run.py` search `bin/` and
`scripts/` as they were at `cases.json` `generated_at` (9cbda1a). Each side still runs its own search tool,
so the suite scores the tool, not the repo's growth. `--live` searches the working tree as before.
Regenerating the cases with `make_cases.py` moves the pin on purpose.

`record.py search --base origin/main`: both sides 40/51 at 15,664 tokens, no regressions.
`tests.test_search_bench`: only the history-reproducibility test fails, as it does on main on this host.

## Mac-only checks still open

- `doctor --context` with `--kv-bits 8` against a measured 8-bit peak (not yet run).

## Next step

Check CI on PR #12; the owner merges it. `pin-search-corpus` is no longer needed once PR #12 merges.
