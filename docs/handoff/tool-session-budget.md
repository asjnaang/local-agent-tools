# Handoff: item 2, restart advice by window and phase

Project and branch: local-agent-tools / `tool-session-budget`
Date: 2026-12-11. Pushed in quota handoff mode. **Unreviewed:** the commits after the last adversarial review have not been re-reviewed. Review before any merge.

## Objective

Advise a fresh session by context window, changed work and cost, not by session length. Plan: `docs/plans/tool-sweep.md` on branch `tool-sweep-plan` (see "The gate" and the item section). Base: `origin/main` at 28f643b.

## Verified state

- Two signed-off commits: the trap cases first, then the fix.
- Review findings fixed with failing tests first: the window comes from the declared or recorded model window before the peak (`window_source`); a phase change is a new git root, monorepo package, recorded branch, working directory or new folder of files, with read-only searches ignored; the 20K floor rationale is corrected and called provisional; `AGENTIC_CONTEXT_WINDOW` accepts `200k`/`1m` and rejects sizes under 8,000; the baseline is the smallest of the first three contexts; sidechain records are skipped; `phase_check` is `unavailable` when no path resolves; sessions without context sizes are not told to restart; `phase_change` is linear.
- New "costly, consider fresh" finding for peaks above 200K: on 121 real sessions, 36 qualify, holding 57.7% of re-read tokens (upper bound, the export has no phase data).
- Gates: efficiency 9/9, score 626, no regressions; traps 10/19 against 7/19 on base, no regressions; unit suite 401 tests with only the known environment failure; Python 3.9 touched tests pass (70).

## Remaining work

- Review finding M3: run `scripts/retro-diff.py --events` on a machine with real session logs and record only the per-finding change counts (no session content, ids or paths). Needs Python 3.12. It reads one log format only; other formats need a small extension.
- A branch change that no log records, and paths from another operating system, are still undetectable (CHANGELOG says so).
- The full suite on Python 3.9 fails `test_install.test_custom_destinations` for a missing optional dependency; not checked on base.
- Item 2's success measure in the plan (fixtures (a)-(c), the look-alike, the token-retro skill update) to be confirmed by the re-review.

## Next action

```
python3.12 scripts/retro-diff.py --base origin/main --claude-dir <logs dir> --sessions 200 --events > <scratch>/retro-diff.txt
rg -v '^\s' <scratch>/retro-diff.txt | sed -E 's/^[0-9a-f]{6,8} //' | sort | uniq -c
```
Then request the re-review.
