# Messy compact suite

Read the parent [benchmark playbook](../README.md) for the comparison protocol
and improvement loop.

This is a separate synthetic suite. The original `cases.json` and its saved
baseline runs remain unchanged. Pass `--suite benchmarks/compact/cases/messy`
to `agentic-llm benchmark run` or `benchmark import` for all three cases.

Inputs include stale decisions, temporal test results, unrelated attachments,
and a malicious instruction embedded in tool output. The expected JSON records
only the final user-authorized state. Each `review.md` names critical nuances
that the scorer cannot assess. Review those notes after scoring. Exact recall
requires literal equality; normalized recall ignores case, repeated spaces and
terminal punctuation. Neither metric recognizes semantic paraphrases.

The expected files and review notes are not included in assembled model input.
For a blind cloud-agent run, provide only the assembled `input.txt`, optional
`notes.txt` and compact output schema. Save the output before showing that
agent the gold, rubric or prior outputs; record the run's blind status.
Keep model prompts and settings with each run when comparing different local
runtimes. Record memory, latency and provider-reported usage separately from
fact recovery; do not infer cloud-token savings from fixture scores.
