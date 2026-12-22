# Handoff: claude-plugin (2026-12-22)

## State
Unfinished, unmerged. Two commits on top of 65c3a22: the checkup commit from `checkup-report` (4c6a3b3) and
360580a, "Add a Claude Code plugin for one-line install". Main has since moved 51 commits.

What it adds: `.claude-plugin/marketplace.json` (source `./plugin`), `plugin/.claude-plugin/plugin.json`
(local-agent-tools 0.1.0), a SessionStart hook (`plugin/scripts/session-start.sh`) that prints one line only
when tools are missing, `agentic-ready` reports problems, or there is no checkup report under 30 days (a nudge
stamp in `CLAUDE_PLUGIN_DATA` limits it to once a week), skills `setup` and `checkup`, 8 tests in
`tests/test_claude_plugin.py`, README install lines and a CHANGELOG line. No `bin/` in the plugin.

## Tested (2026-12-20, Linux host)
`claude plugin validate ./plugin --strict` passed. Marketplace add and install into a temporary config dir
worked and the plugin showed as enabled. Unit tests: same failures as main on that host. Benchmark checks
against main: no regressions. Leak scan clean. Not run on a Mac.

## Waits on
`checkup-report` (see `docs/plans/checkup-handoff.md` on that branch): the plugin's checkup skill and nudge
call `agentic-checkup`, which must first be folded into `benchmarks/report.py`.

## Next step
After checkup-report is reworked and merged, rebase this branch onto main (keep both CHANGELOG lines), point
the checkup skill and the nudge at the final command, rerun `claude plugin validate --strict` and the tests,
and open a pull request. The `icon` field is read only by Anthropic's plugin directory listing; add one only
when submitting there.

## Related, finished
Pull requests #6 (session-savings-line) and #7 (homebrew-formula) are complete and ready to merge.
