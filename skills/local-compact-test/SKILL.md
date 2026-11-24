---
name: local-compact-test
description: Use when benchmarking session compact quality across local models or comparing saved Claude, Grok, Codex and other provider outputs on the same fixtures.
---
# Test Local Compact

Read the [benchmark playbook](cases/README.md) before adding fixtures,
comparing providers or changing the compact pipeline. It owns the run commands,
output contract, score meanings and improvement loop.

1. Choose the short suite or `cases/messy`; freeze its inputs and gold facts.
2. Run a cached local model, or give a cloud agent only assembled inputs and the
   output contract. Save its output before revealing gold, rubrics or prior runs.
3. Import saved outputs, compare runs with the same suite fingerprint, then
   inspect missing facts, extras, gaps and each case's human rubric.
4. Fix a named substantive failure with a focused regression check. Rerun the
   unchanged suite under a new run ID; retain the old result.

Record model and runtime identity, settings, blind status and actual provider
usage when available. Keep private cases in the ignored private directory and
commit only reviewed synthetic runs. Fixture recall and elapsed time alone do
not establish frontier-quality parity or cloud-token savings.
