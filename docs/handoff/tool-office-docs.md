# Handoff: item 5, Office and EPUB search

Project and branch: local-agent-tools / `tool-office-docs`
Date: 2026-12-11. Pushed in quota handoff mode. **Unreviewed:** the commits after the last adversarial review have not been re-reviewed. Review before any merge.

## Objective

Search Word, PowerPoint, Excel and EPUB files with citations to slide, sheet or section. Plan: `docs/plans/tool-sweep.md` on branch `tool-sweep-plan` (see "The gate" and the item section). Base: `origin/main` at 28f643b.

## Verified state

- Item commit (signed off) plus a WIP commit adding `--profile office`.
- Against unzip plus rg the tool reads more tokens (72 vs 14 on a deck, 239 vs 65 on a workbook) but adds a citation and avoids a hidden sheet's wrong price.

## Remaining work

- Not yet reviewed adversarially.
- Trap fails on base only because of "Cannot open PDF"; needs a real misleading case under the tightened gate.
- Decision for the owner: keep for correctness and citations, or record as a loser on tokens.
- Mocked-pandoc test for the fallback; full gates and `scripts/check-licenses.py --office` not rerun.
- Expect merge conflicts with tool-web-extract.
- Gates for every item: `python3 benchmarks/record.py efficiency --base origin/main` and `python3 benchmarks/record.py traps --base origin/main` (no regressions, the trap must fail on base for a real reason, not a missing command), the full unit suite, and the touched tests on Python 3.9. Known environment-only failures that also fail on main: `test_public_hygiene.test_no_personal_data_in_tracked_files` and `test_agentic_ready.test_repair_never_installs_from_a_branch_other_than_main`.

## Next action

Run the unit suite, then the efficiency and trap gates against origin/main.
