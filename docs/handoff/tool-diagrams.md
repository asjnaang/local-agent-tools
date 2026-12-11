# Handoff: item 9, Mermaid diagram check

Project and branch: local-agent-tools / `tool-diagrams`
Date: 2026-12-11. Pushed in quota handoff mode. **Unreviewed:** the commits after the last adversarial review have not been re-reviewed. Review before any merge.

## Objective

Check Mermaid diagrams render, with exit codes 0, 1 and 2 and an opt-in profile. Plan: `docs/plans/tool-sweep.md` on branch `tool-sweep-plan` (see "The gate" and the item section). Base: `origin/main` at 28f643b.

## Verified state

- Item commit pushed. Review gates: efficiency 9/9 equal to base, traps 8/17 vs 7/17, no regressions; npm install from the lock works without a Chrome download.

## Remaining work

- Review MAJOR F1: for `pie`, `packet`, `radar`, `treemap`, `architecture` and `info` blocks, mmdc draws an error SVG and exits 0, so the tool reports ok. In `render_mermaid` (`bin/agentic_code.py`), after exit 0 read the SVG and fail on `aria-roledescription="error"` or `Syntax error in text`. Add a test against the real mmdc.
- Minors: fences in a blockquote, a list item indented 4+ spaces, or after a BOM are skipped; record why there is no savings row (the gain is correctness); make the trap use the `pie` false pass; licence-check the npm tree (OFL fonts, FontAwesome) and fix THIRD-PARTY.md's lockfile count (three); kill Chrome on timeout and surface the sandbox refusal when run as root; README profile list and rows; a global mmdc on PATH beats the pinned one.

## Next action

Write the failing `pie` test, then fix `render_mermaid`.
