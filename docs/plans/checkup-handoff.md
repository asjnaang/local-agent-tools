# Handoff: checkup-report (2026-12-22)

## State
Unfinished, unmerged. One commit on top of main at the time (4c6a3b3, "agentic-checkup: run the benchmarks on
this machine and report what to improve"), based on 65c3a22; main has since moved 51 commits.

What it adds: `benchmarks/checkup.py` and the `agentic-checkup` launcher. It runs the savings, efficiency and
trap suites, reads hardware and config, and writes `temp/benchmarks/report.html` with suggestions, plus
`checkups.jsonl` and `checkup-latest.json`. Also `checkup_tip()` in `agentic_ready`, nudges in install.sh,
README, benchmarks/README and the skill, 16 tests in `tests/test_checkup.py`, and a CHANGELOG line.

## Tested (2026-12-20, Linux host)
Unit tests: same failures as main on that host (macOS tools missing). `record.py efficiency` 9/9 and traps
12/23 against main, no regressions. Leak scan clean. Not run on a Mac.

## Waits on
`benchmarks/report.py` (now on main) writes the same `temp/benchmarks/report.html`. Merging this branch as is
would make the two overwrite each other.

## Next step
Rebase onto current main, then fold the checkup into report.py instead of a second page:
1. `agentic-checkup` saves its runs and calls `report.py` for the page.
2. Move its extra rules into `report.suggest(hw, sw, latest, picks, commit)`, returning
   (priority, title, because, command): savings rows lost to a missing or wrong helper, free disk for the
   models this memory suits, a server running the wrong model.
3. Add savings to `SUITE_INFO` and `SUITE_ORDER`.
4. Keep the page showing which model runs which job, what worked, and how to decide a promotion.
Then rerun the tests and both benchmark checks against main, and open a pull request.
claude-plugin is built on this branch and follows it.
