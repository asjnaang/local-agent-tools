# Handoff: item 4, diff budget

Project and branch: local-agent-tools / `tool-git-diff-budget`
Date: 2026-12-11. Pushed in quota handoff mode. **Unreviewed:** the commits after the last adversarial review have not been re-reviewed. Review before any merge.

## Objective

Read large, conflicted or CRLF diffs within a token budget with `agentic-code diff`. Plan: `docs/plans/tool-sweep.md` on branch `tool-sweep-plan` (see "The gate" and the item section). Base: `origin/main` at 28f643b.

## Verified state

- WIP commit on top of the item commit fixes review M1 (CRLF, form feed, U+2028), M2 (combined conflict headers obey the budget), M3 (merge-commit `--rev` crash), M4 (savings now against the scoped name-status route: 10,262 to 3,547, 65.4%; a small one-file change loses, 332 vs 248), M5 (two new traps: conflict flood and CRLF), plus `--max-lines`/`--limit` >= 1, untracked count, copy detection, `--` documented.
- Unit tests pass on 3.12 and 3.9.

## Remaining work

- Confirm both new traps fail on base.
- `bin/agentic_usage.py` does not count `agentic-code diff` (decide what the raw cost of a diff is).
- `catalog.json`: add `diff` to the agentic-code purpose and aliases.
- README "Measured, not promised" table and headline; note that the diff row's baseline is the scoped git route.
- Routing text (rules, SKILL.md, references/code.md) and CHANGELOG still claim the old numbers; rewrite to: name-status plus `git diff -- FILE` for small diffs, `agentic-code diff FILE` for large, conflicted or CRLF diffs.
- The item commit lacks a DCO sign-off: squash the WIP and amend with `-s`.
- Gates for every item: `python3 benchmarks/record.py efficiency --base origin/main` and `python3 benchmarks/record.py traps --base origin/main` (no regressions, the trap must fail on base for a real reason, not a missing command), the full unit suite, and the touched tests on Python 3.9. Known environment-only failures that also fail on main: `test_public_hygiene.test_no_personal_data_in_tracked_files` and `test_agentic_ready.test_repair_never_installs_from_a_branch_other_than_main`.

## Next action

Run `python3 benchmarks/record.py traps --base origin/main` and check both new traps fail on base.
