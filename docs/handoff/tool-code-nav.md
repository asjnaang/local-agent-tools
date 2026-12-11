# Handoff: item 1, code navigation (refs)

Project and branch: local-agent-tools / `tool-code-nav`
Date: 2026-12-11. Pushed in quota handoff mode. **Unreviewed:** the commits after the last adversarial review have not been re-reviewed. Review before any merge.

## Objective

Make `agentic-code refs` the default route for finding callers and references. Plan: `docs/plans/tool-sweep.md` on branch `tool-sweep-plan` (see "The gate" and the item section). Base: `origin/main` at 28f643b.

## Verified state

- After the review: a stronger trap with decoys and a savings row against a call regex (5,483 to 892 tokens, 83.7%), then a WIP commit.
- Review M1 fixed: `sg` is used only when `sg --version` identifies ast-grep; non-JSON output is an error (outline too).
- Review M2 fixed: JSX elements count as component calls. Also: decorators and Kotlin callable references listed as `ref`, object-literal and class-field functions are definitions, minified lines show context, prose and config files are not reported as unsearched code, the fallback and rg skip the same directories, definitions show qualified names, output says matches are by name, not resolved.
- `tests.test_agentic_code`, `test_traps` and `test_savings` pass on Python 3.12.

## Remaining work

- Docs and CHANGELOG still overclaim and carry older numbers: say matches are by name, not resolved (same-name methods and shadowing locals can appear) in `skills/local-agent-tools/references/code.md`, SKILL.md, README and CHANGELOG.
- Rerun `benchmarks/savings.py` and restate the README row, totals and CHANGELOG; also measure an `rg -n -B3` call-regex route.
- Restate item 1's outcome paragraph in the plan with the honest numbers.
- Gates for every item: `python3 benchmarks/record.py efficiency --base origin/main` and `python3 benchmarks/record.py traps --base origin/main` (no regressions, the trap must fail on base for a real reason, not a missing command), the full unit suite, and the touched tests on Python 3.9. Known environment-only failures that also fail on main: `test_public_hygiene.test_no_personal_data_in_tracked_files` and `test_agentic_ready.test_repair_never_installs_from_a_branch_other_than_main`.
- Squash the WIP commit, keep the sign-off, request re-review of M1-M3.

## Next action

Edit `skills/local-agent-tools/references/code.md` to remove the overclaim, then run the gates.
