# Local productivity plan

The owner approved continuing through coherent items with a local commit for each. The results below record which changes earned a place in the tools and which questions remain open.

## First review

Reviewed `origin/install-catalog-tools` through `f131540`. Its four commits cover installer choices, shared-rule links and an optional Claude guard. The first two experiments run on the existing installation. Leave the installer branch separate and revisit its setup changes when evaluating cross-harness discovery.

The CLI regression fixture reproduced two unwanted requests on the original code. After the change the only action request was the allowed check. That first test also asserted skips for navigation and disclosures. Review found those expectations hid valid controls. The regression suite now verifies action-button denials separately from navigation, disclosure and re-render coverage. A separate inert page recorded zero denied clicks and one allowed click. Local evidence is in the ignored `artifacts/sweep-deny-proof/` directory. A replay on the originally reported application is still unverified.

## Results from the productivity pass

| Experiment | Observed result | Decision |
| --- | --- | --- |
| Source reads | Reviewed ten high-cost reads per available harness. Quoted shell arguments disappeared from Codex attribution. Fixing the parser recovered ranges and filenames. Ten declaration-location questions derived from existing read windows on frozen copies returned 414 characters versus 34,446. All ten answers matched Python's syntax tree. | Add the signature lookup to the code recipe. These tasks have known symbol names. Historical intent, missing context for behavior questions and billing savings remain unmeasured. |
| Agent discovery | Setup reported all ten skills visible to Codex, Claude, Gemini and Grok. Recorded command metadata showed local tool usage in three harnesses. The available Gemini trace contained no tool calls. A disposable installation exposed the local question command through catalog search and answered from stdin outside the repository. | Offer one shell command usable by each harness. Actual selection on identical prompts across four agents remains open until comparable executions are available. |
| Model trust | The stdout-only grader accepted seven of eight tasks on the resident server. The model missed an evaluator path in a document. Searching for the task concepts cut the input from 4,182 to 974 bytes and the model then returned both required identifiers. | Treat an absence claim as a reason to inspect the source. Keep diagnostics outside the answer grade. |
| Hardware | On two known-error logs, literal search returned both answers in 0.011 seconds. Two warm sequential inference trials took 3.38–3.96 seconds per pair. Two concurrent trials took 3.07–3.08 seconds. All answers passed their fact checks and measured swap growth was zero. Trial order was reversed for the second pair of trials. | Use search for recognizable failure markers. Benchmark concurrency for jobs that actually need inference. Cold start, interactive latency and GPU memory were not measured. |
| Catalog | DuckDB grouped a local JSON fixture correctly using the existing recipe. The sampled histories did not establish three independent sessions needing a new Xcode-result or log-viewer command. | Keep the existing data recipe. Defer those dependencies. Add the proven missing local-model command to the intelligence catalog. |

The paired efficiency run used the same temporary checkout path for both revisions. Both scored 793 with nine correct cases. Printed paths and process IDs affect the absolute score. Raw replay scripts are machine-local in the ignored artifacts directory.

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

For each accepted slice, retain a small before/after table and the local evidence location. The usage CLI currently covers Claude, Codex and Grok. Collect Gemini task evidence separately until a supported local trace is verified. Separate routing failures, tool failures and incomplete telemetry. If an existing recipe wins, improve its discovery. Add a command only when replay establishes a missing operation. Record the result before advancing to the next item.
