# Compact benchmark playbook

This repository aims to spend cloud-model context on work that benefits from
frontier reasoning, while using local models for bounded handoffs when they
preserve the facts a coding agent needs. A compact is useful only if the next
agent can act on it without losing the user's latest decisions, constraints,
file state, test outcome, open risks, or next action. The benchmark measures
those losses and exposes invented claims. It does not assume a local model is
equivalent to a cloud model or that fewer inference calls mean lower total cost.

The working hypothesis is a **hybrid handoff**: deterministic tools collect
file and test evidence, a local model extracts bounded session facts, and a
cloud agent remains responsible for architecture, ambiguous judgments and
review of uncertain handoffs. The user is open to roughly 90% of premium
compact quality if measured on representative work, but the current fixtures
cannot establish that percentage. The saved cloud context should be spent on
better development decisions, not recovered by accepting a misleading summary.

## Start here

From the repository root, inspect `benchmarks/compact/cases/cases.json` for the
short smoke suite or `benchmarks/compact/cases/messy/cases.json` for the harder
suite. The [messy suite](messy/README.md)
tests a reversed decision, a stale CI failure followed by a passing run, and
an instruction embedded in untrusted tool output. Keep the older suite stable:
its saved runs depend on its current inputs and gold facts.

| Item | Role | Sent to model? |
| --- | --- | --- |
| `chat.md`, listed attachments, optional test notes | Synthetic session evidence | Yes |
| `expected.json` | Six fields of gold facts for mechanical scoring | No |
| `review.md` | Human rubric for chronology, authority, risk and omissions | No |
| `benchmarks/compact/runs/PROVIDER/MODEL/RUN/CASE/input.txt` and optional `notes.txt` | Exact assembled input saved for audit | Yes |
| `benchmarks/compact/runs/.../output/compact.json`, `score.json`, `summary.json` | Observed output and computed results | Output only |

The runner reads the manifest, assembles the chat and attachments, hashes the
source files, calls the cached local model, scores the saved JSON, and writes a
run directory. `benchmark import` scores outputs saved by another agent; it
does not call that provider. `benchmark compare` requires matching suite
fingerprints. The fingerprint includes the gold files as well as model input,
so a revised gold answer creates a new comparison cohort.

## Run a frozen comparison

Use a unique run ID. These examples assume the repository root is the current
directory and the Qwen 14B snapshot is already cached. `run` neither downloads
weights nor enables MTP. A nonpassing score returns exit code 2 **after**
writing the result; inspect `summary.json` even if the shell reports failure.

```sh
~/.local/bin/agentic-llm doctor
~/.local/bin/agentic-llm benchmark run \
  --suite benchmarks/compact/cases/messy \
  --model mlx-community/Qwen3-14B-4bit \
  --run-id my-local-run \
  --out benchmarks/compact/runs
```

On an installed toolkit without the checkout, use
`~/.agents/skills/local-compact-test/cases/messy` as `--suite`. For another
cached mlx-lm-compatible model, change only `--model` and `--run-id`, then
record its model revision, runtime, quantization and generation settings. A
GGUF or MTP-specific server needs its own adapter; save its outputs and import
them through the same scoring path. Do not relabel an mlx-lm run as MTP.

For a blind Claude, Grok, Codex or other agent run, provide only each saved
`input.txt`, optional `notes.txt`, and the output contract below. Keep
`expected.json`, `review.md` and earlier outputs out of that agent's context
until all case outputs are saved. Record the actual model identifier, prompt,
settings, date, blind status and provider-reported usage where available.
Save `CASE_ID.json` and optional `CASE_ID.usage.json` in one input directory:

```sh
~/.local/bin/agentic-llm benchmark import \
  --suite benchmarks/compact/cases/messy \
  --provider claude --model MODEL --run-id my-claude-run \
  --input-dir SAVED_OUTPUTS --out benchmarks/compact/runs
~/.local/bin/agentic-llm benchmark compare --runs \
  benchmarks/compact/runs/local/mlx-community--Qwen3-14B-4bit/my-local-run \
  benchmarks/compact/runs/claude/MODEL/my-claude-run
```

The importer cannot prove which input a provider saw or verify its billed
tokens. Preserve provider receipts separately if those claims matter. The
existing Codex reference was written after its author saw the gold facts; it
is labeled **nonblind** and serves as a content example only.

### Output contract for an agent under test

Return one JSON object per case. Use `goal`, `next_action`, `test_status`
(`pass`, `fail` or `unknown`), `decisions` (strings or `{text, why}` objects),
`constraints`, `files_touched` and `gaps`. Keep changed files distinct from
attachments mentioned only as evidence. Preserve the final user-authorized
state; mark unresolved uncertainty in `gaps` or `open_questions`. Additional
handoff prose may help human review, but the current scorer grades only the
six fields in `expected.json` plus whether gaps are present. Importing this
minimal JSON does **not** establish that it satisfies the full production
`agentic-compact/v1` schema.

## Read the score correctly

`exact_recall` counts literally equal expected facts. `normalized_recall`
relaxes case, repeated whitespace and terminal punctuation in prose; paths
and test status remain exact. Neither recognizes semantic paraphrases. A
strict `passed` result requires no missing facts, unexpected scored facts or
gaps. Read all three lists and the case's `review.md`: the scorer cannot judge
whether an apparent decision was superseded, whether a source was trustworthy,
or whether a proposed next action would be safe. A high recall with invented
files or the wrong current test status is a poor handoff.

The first messy-suite results are in
`docs/COMPACT-MESSY-BENCHMARK-2026-11-14.md` in the repository. They
show the purpose of this split. The cached 14B run recovered 9/23 exact facts
and 15/23 with formatting normalization. It treated an old CI failure as the
current status and included an evidence attachment as a changed file. The
nonblind Codex reference recovered 23/23 on both measures. These small,
synthetic cases are diagnostic regressions, not a measured percentage of
frontier quality, a representative workload sample, or proof of token savings.

## Turn a result into an improvement

1. Freeze the input and inspect the model output against its `review.md` and
   source evidence. Name the **substantive** defect before changing prompts,
   merge logic or model choice. Separate formatting misses from missing or
   invented facts.
2. Add a focused regression check for that defect. Fix the smallest pipeline
   seam that caused it; make the deterministic ledger verify real paths and
   select the current test run before treating it as authoritative. The current
   priorities are decision supersession,
   latest-test-run selection, next-action recovery and attachment filtering.
3. Run the focused check, then the project test suite. Rerun the unchanged
   benchmark with a new run ID. Compare both scores and the human rubric;
   preserve the old run as a baseline. A prompt improvement that hides gaps or
   invents facts is a regression even if recall rises.
4. Before changing the default model or routing policy, run **blind** cases
   representative of real handoffs across several projects, compare local and
   cloud outputs at equal acceptable quality, and review misses with a human.
   Route uncertain or high-impact handoffs to a cloud agent. Record actual
   provider usage and the tokens the follow-up agent consumes from the compact
   before claiming cost or context savings. Measure latency and memory
   separately, with repeated runs when speed is the question.

Put new task types in a new suite or versioned manifest so existing run
fingerprints remain useful. Keep synthetic fixtures public and private cases
under ignored `benchmarks/compact/private/` or outside the checkout. New runs
are ignored by Git; force-add only reviewed synthetic references. Preserve
errors, source hashes, model settings, and failed outputs so another developer
can reproduce the comparison.
