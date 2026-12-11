# Handoff: item 7, structured data with yq

Project and branch: local-agent-tools / `tool-yq`
Date: 2026-12-11. Pushed in quota handoff mode. **Unreviewed:** the commits after the last adversarial review have not been re-reviewed. Review before any merge.

## Objective

Query YAML, TOML and similar files with yq instead of reading them whole. Plan: `docs/plans/tool-sweep.md` on branch `tool-sweep-plan` (see "The gate" and the item section). Base: `origin/main` at 28f643b.

## Verified state

- Item commit pushed. No review fixes started.

## Remaining work

- Review MAJOR: gate 2 (a trap) was skipped and the repo doesn't say so. Add a trap that fails on base for a real reason, such as a YAML anchor or merge-key case.
- Minors: measure against an `rg -n -A16` baseline and a realistic workflow; keep the key name in query output; document `-p toml -oy` and `-e` in data.md; the install check must require "mikefarah" in `yq --version`; add a DCO sign-off to the item commit.
- Gates for every item: `python3 benchmarks/record.py efficiency --base origin/main` and `python3 benchmarks/record.py traps --base origin/main` (no regressions, the trap must fail on base for a real reason, not a missing command), the full unit suite, and the touched tests on Python 3.9. Known environment-only failures that also fail on main: `test_public_hygiene.test_no_personal_data_in_tracked_files` and `test_agentic_ready.test_repair_never_installs_from_a_branch_other_than_main`.

## Next action

Write the anchor or merge-key trap case and confirm it fails on base.
