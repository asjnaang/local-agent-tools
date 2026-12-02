# Local productivity plan

Slice 1 approved. Review the observed click counts before starting slice 2. Later slices are candidates and can change order as field reports accumulate.

## First review

Reviewed `origin/install-catalog-tools` through `f131540`. Its four commits cover installer choices, shared-rule links and an optional Claude guard. The first two experiments run on the existing installation. Leave the installer branch separate and revisit its setup changes when evaluating cross-harness discovery.

The CLI regression fixture reproduced two unwanted requests on the original code. After the change the only action request was the allowed check. The report identified five distinct denied controls across buttons, navigation and disclosures. A separate inert page recorded zero denied clicks and one allowed click. Local evidence is in the ignored `artifacts/sweep-deny-proof/` directory. A replay on the originally reported application is still unverified.

## Starting evidence

The efficiency evaluator currently passes nine of nine cases at score_tokens=778. It measures output size and required facts on fixed tasks. Real-session reread estimates count output carried forward across turns. Neither measure establishes billed savings. The largest aggregate command category in the reviewed usage window was sed. Some range reads are intentional, including continuation instructions emitted by bin/agentic_code.py. Command frequency alone cannot distinguish waste from useful inspection.

The repository already has a CLI catalog, harness discovery table, bounded build logs, browser and device runners, and a local model evaluator. Use their normal entry points for the experiments. Keep the common rule short, put task detail in the owning recipe, and use harness-specific guidance only for a demonstrated harness-specific issue.

## Ordered experiments

| Slice | Work | Decision evidence |
| --- | --- | --- |
| 1. Browser sweep correctness | Reproduce the reported skipped deny check on a local copy or inert page with the same label mismatch. Review every dispatch point covered by the documented button filter. | The numbered behaviors below pass through the real sweep CLI. Record the status and click counts. |
| 2. Reduce repeated source reads | Locally classify a sample of 30 costly reads stratified across harnesses (sed for Claude and Codex, read_file for Grok) by purpose, repeated unchanged range, and existing alternative. Replay ten answerable tasks on frozen copies using the original command and the best existing route, such as symbol lookup, structural search or a narrower range. | Record correct answers, file and line evidence, omitted context, follow-up calls, total returned characters and elapsed time per task. Proposed gate is ten correct paired answers and at least 25% fewer total returned characters including follow-ups. Publish only aggregates. If the sample shows little avoidable work, move to the next cost category. |
| 3. Verify discovery across agents | Give Codex, Claude, Grok and Gemini the same source lookup, failing build and data aggregation task. Check skill visibility separately from actual selection of a tool. Use recorded runs where available and seek approval for paid trials. | Per harness record route chosen, exit status, answer and evidence, retries and returned bytes. Mark missing observations explicitly. Change shared guidance only for a failure seen in two harnesses. |
| 4. Exploit local hardware | Use the existing local model evaluation with available weights. Compare a deterministic extraction, one local inference worker and two concurrent independent jobs on copied logs or documents with known answers. Measure cold and warm runs separately. | Retain inference only for tasks meeting the factual rubric including all errors and source references. Record wall time, throughput, peak memory, system memory pressure and swap change under an ordinary foreground workload. Pick concurrency by observed throughput and responsiveness. |
| 5. Fill catalog gaps | Replay recurrent jobs before expanding the catalog. Candidate comparisons include ast-grep for structural matches, DuckDB for grouped logs, existing build summaries for test failures, and accessibility snapshots for UI evidence. For each, check catalog coverage and try the installed executable first. | Keep a recipe if three independent sessions show the need and replay improves total time or output while preserving required evidence. For a missing dependency document version, license, disk cost, existing fallback and measured or still-unknown benefit before requesting installation. |

## Tool candidates to investigate

| Job from a field report or replay | First local comparison | Result the agent needs |
| --- | --- | --- |
| Trace one failure across several timestamped logs | Compare a DuckDB query with an lnav batch query on copied logs if this job recurs. Check supported formats and batch operation before proposing installation. | First causal error, correlated events and source locations. Count dropped or unparsed records. |
| Explain a failing Apple UI test | Compare the current build summary with extraction from an existing result bundle using the local Xcode toolchain. | Failed test, assertion, source location and attachment reference without a full build transcript. |
| Find where a code construct is used | Compare the installed ast-grep recipe with scoped rg on syntax variants and similarly named unrelated code. | Correct match set, file and line, with unsupported languages identified. |
| Decide whether local inference helps | Time whole jobs, including startup, prompt preparation and source verification. Use the existing model roster and local evaluator. | Accepted answers per minute and source-backed accuracy for each task class. |

## Slice 1 approval rules

1. When a swept button's visible text or resolved label matches the deny expression, record it as skipped before dispatch.
2. When those strings disagree, either match suffices. Cover both directions and preserve the existing case-insensitive behavior.
3. An allowed control still fires once in the reproduction. Existing discovery, result keys and status reporting retain their meaning.
4. Demonstrate the missed match on the current revision and zero denied clicks after the change. Use a counter on an inert target and capture a short local recording. Run the full suite and the unchanged efficiency evaluator before committing the fix.

## Review sequence

For each accepted slice, retain a small before/after table and the local evidence location. The usage CLI currently covers Claude, Codex and Grok. Collect Gemini task evidence separately until a supported local trace is verified. Separate routing failures, tool failures and incomplete telemetry. If an existing recipe wins, improve its discovery. Add a command only when replay establishes a missing operation. Review each result before committing to another slice.
