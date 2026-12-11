# Handoff: item 3, web page extraction

Project and branch: local-agent-tools / `tool-web-extract`
Date: 2026-12-11. Pushed in quota handoff mode. **Unreviewed:** the commits after the last adversarial review have not been re-reviewed. Review before any merge.

## Objective

Extract readable text from web pages instead of reading raw HTML. Plan: `docs/plans/tool-sweep.md` on branch `tool-sweep-plan` (see "The gate" and the item section). Base: `origin/main` at 28f643b.

## Verified state

- Optional install profile `agentic-tools install --profile web --apply`, with tests; end-to-end apply on a clean runtime verified.
- `benchmarks/savings.py` prints a second table against the narrowest manual route (rg on the HTML): the tool wins on a common term (262 vs 5,599 tokens) and loses on a rare term (256 vs 147). Raw rg misses code that the HTML splits across tags.
- Trap validity tests show the old route is misled.

## Remaining work

- Not yet reviewed adversarially.
- Under the tightened gate, the trap fails on base only because the tool errors "Cannot open PDF"; it needs a case where the old route misleads.
- Decision for the owner: the tool loses on tokens for rare terms; keep it for correctness, or record it as a loser.
- Full gates and `scripts/check-licenses.py --web` not rerun; test_savings and README totals not re-verified; add tests for the HTTP 404 path and `--force`.
- A CI change is held back as a patch because the push token lacks workflow scope.
- Expect merge conflicts with tool-office-docs (savings.py, CHANGELOG, catalog.json, README, check-licenses.py, traps/run.py).
- Gates for every item: `python3 benchmarks/record.py efficiency --base origin/main` and `python3 benchmarks/record.py traps --base origin/main` (no regressions, the trap must fail on base for a real reason, not a missing command), the full unit suite, and the touched tests on Python 3.9. Known environment-only failures that also fail on main: `test_public_hygiene.test_no_personal_data_in_tracked_files` and `test_agentic_ready.test_repair_never_installs_from_a_branch_other_than_main`.

## Next action

Run the unit suite, then the efficiency and trap gates against origin/main.
