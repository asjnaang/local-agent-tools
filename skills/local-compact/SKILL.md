---
name: local-compact
description: Use when a session needs compacting, a context window fills, or a phase boundary needs a fresh-session seed.
---
# Local Compact

At a phase boundary, check whether continuing, clearing, delegating a bounded
task, or writing a portable handoff fits. When a compact is needed, use this
artifact workflow. It does not replace a harness's built-in `/compact`.

1. Gather the transcript as a local file and optional test notes. Codex rollout
   JSONL is accepted directly: the CLI keeps user and visible assistant messages,
   excludes tool traffic, and points back to repeated instruction documents.
   Keep originals intact. Review sensitive input before passing it to any agent;
   the CLI's basic redaction is a safeguard, not a secrets audit.
2. Run `agentic-llm doctor` and `agentic-llm roster --task compact`. If the
   selected model is absent, preview `agentic-llm models --id ID`. Download
   only after the user authorizes `--apply`.
3. Run `agentic-llm compact --transcript FILE --out NEW_DIR --git-dir REPO`
   (add `--notes FILE` when test results have been recorded).
4. Return `compact.json`, `compact.md`, and all `gaps`. Review nonempty gaps
   and `input_scope` against the original local evidence before trusting the
   summary. For work across repositories, put their current branch, dirty-file
   and test state in `--notes`; `--git-dir` reads only one checkout. Send only
   the compact to a cloud agent if its sharing authority permits.
5. Seed the next session from `compact.md`, or point native `/compact` at it.

For a repeatable local quality check, compare a saved artifact with an explicit
expected-facts JSON using `agentic-llm eval --compact FILE --expected FILE`.
It reports exact and formatting-tolerant fact recall, unexpected content and
gaps without starting a model or contacting a provider. A passing fixture does
not establish a frontier-quality percentage.
For multi-case and cross-provider comparisons, read the sibling
[local-compact-test](../local-compact-test/SKILL.md) skill.

The ledger owns file and test status. Inspect originals for any decision that
the next session will act on; a local model cannot establish correctness or
frontier-quality parity. Label current notes `Goal:`, `Next:`, and `Tests:` when
the transcript contains superseded plans or stale test results. An explicit
`Tests: unknown` keeps unverified edits from inheriting an earlier pass.
