# Backlog

Open work, newest decisions first. Take one item, write its check first, and keep the change
small (see `IMPROVE.md` and `CONTRIBUTING.md`). Remove an item when its change lands.

## In progress

- **`make-demo-video` skill: scripted, captioned UI demo videos and UI checks with local tools.** Intent, decisions,
  steps and the app-neutral seed engine are in `docs/plans/make-demo-video/` (start with `INTENT.md`, then `PLAN.md`).
  Check: the plan's "Done when".

## Waiting on upstream (check each pass; act when the check flips)

Each item names the check that tells you it is ready and the work it unblocks. Run the checks,
update the "last checked" date, and move an item to its section above once it can proceed.

- **Qwen4 in mlx-lm** (`qwen4_moe` / `qwen4exp` model type). Check:
  `gh search prs --repo ml-explore/mlx-lm qwen4 --state open` and whether the installed mlx-lm
  lists a `qwen4*` module under `mlx_lm/models`. Unblocks: an MLX 4-bit Qwen4-35B-A3B in
  `llm-roster.json` and a roster default decision. Last checked 2026-12-08: "Add Qwen4 MoE" and
  "Add image input to Qwen4 MoE" open; mlx-lm 0.31.3 has no `qwen4*` module.
- **Qwen4 on llama.cpp: MTP and Engram.** Check: `gh search issues --repo ggml-org/llama.cpp qwen4`
  for "Speculative decoding (draft-mtp …) greedy output diverges from vanilla on quantized
  targets" and Engram/n-gram SSD offload support in a release. Unblocks: MTP speed-up and
  Engram offload for the GGUF route (the only way Qwen4-35B fits 16–32 GB Macs; Unsloth's guide
  uses `-ot per_layer_token_embd=CPU` to read it from SSD). Last checked 2026-12-08: divergence
  issue open. Loading needs llama.cpp v1.1.1 or later ("model: qwen4", #33626): 0.8.0 knows the
  `qwen4exp` architecture string but fails with `unknown pre-tokenizer type: 'qwen4'`, so a name
  found in the binary is not proof of support; load the model to check.
- **Unsloth's text-only MLX quant of Qwen4.** Their guide lists one for Macs. Check whether it
  loads in the pinned mlx-lm (it needs a `qwen4*` model module) before considering it.
- **Qwen4-35B-A3B GGUF evaluation (Unsloth UD-Q4_K_XL, revision 252c8a4e, downloaded and
  hash-verified 2026-12-08; blocked on llama.cpp >= v1.1.1).** Check:
  serve the GGUF with `llama-server` on the sidekick port and run
  `python3 benchmarks/record.py ask --model <served id> --repeat 3 --against <current default>`
  (default recorded 2026-12-08: OptiQ Qwen3.6-35B-A3B, 7/8, median 192 s; known failure
  `doc: extract --think`).
  That is a smoke gate only (8 fixed cases): it must pass with no case lost and median time at
  most 1.25x. Promotion also needs the compact suites (`benchmarks/compact/`, messy suite
  included) at no fewer gold facts and no invented claims than the current default, and a human
  read of the saved answers (`ask-runs/`). Then evaluate it for UI agents and image input (it
  reads images, which could replace the separate VL model).
- **Benchmarks do not yet measure cloud tokens saved end to end.** `efficiency` counts tool output
  tokens on fixtures; `ask` checks answer facts. Neither measures how much cloud context a real
  session avoids. Check: a replayed-session benchmark (same task with and without the local route,
  cloud input tokens from the harness usage log). Needed before claiming savings percentages.
- **Unsloth re-uploads.** Their GGUF repos get fixed in place. Check the repo's latest commit
  against the pinned revision before re-benchmarking; record the revision in `--notes`.

## Before the first public push

- Run the full-history publication check and verify the final release tree on a fresh Mac.
- Measure local tool selection in fresh agent sessions with ordinary task prompts.

## From the 2026-11-25 Codex review (medium)

- `--plan` always shows `~/.local/bin`, even with `--bin-dir`; render the effective command and
  runtime folders from the preflight JSON. Check: plan output with custom destinations.
- The efficiency benchmark measures fixture output size, not whether agents pick the local tools.
  Add a routing check: the same text and UI tasks in fresh Claude, Codex and Grok sessions,
  recording verified completion, fallback rate and cloud input tokens (paid runs: ask first).

## Setup experience

- Name the RAM choice in plain words: "64 GB: text tasks use Qwen3-14B, the UI agents
  Qwen3.6-35B; weights download only when you ask" instead of "Local models need 16 GB+".
- Uninstall: a one-line headline and "reinstall: ./install.sh" instead of the JSON summary
  (keep JSON behind `--json`).
- One line saying which agents can see the skills ("Skills visible to: Codex, Claude, ...").
- After an upgrade that changes the PDF engine, old `extracted/` caches stay on disk unused;
  offer to remove regenerable caches (`agentic-media doctor --clean`), never silently.

## Local UI agents (carried over from the archived private repo)

- Reliability before any trust claim: `scripts/local-ui-agent.py` on macOS Calculator failed
  some runs (suspects, unverified: button labels changing All Clear/Clear, display not echoing
  input). Target 5 varied tasks x 3 runs at >= 80% pass, with full step output, before
  browser tasks.
- `scripts/local-web-agent.py --cdp`: fix the stale CDP session in `open_page`, then rerun a
  VS Code suite (new file, edit, setting, terminal, go to line, source control) on an
  isolated profile. Likely fixes: Explorer "New File" needs `keys` + `press Enter`; appending
  needs `press Meta+ArrowDown`, `keys`, `press Meta+s`.
- Extend `tests/test_web_ui_tools.py` for press/keys refusals, the repeat guard, `expect_cmd`
  and NEW-first ordering; then port those three to `scripts/local-ui-agent.py`.
- Android Studio deep test on an isolated instance only (`STUDIO_PROPERTIES` pointing at
  throwaway `idea.config.path` / `idea.system.path`), checks by `expect_cmd` on files.
- Grow the local-model trust eval toward the real offload mix (`agentic-usage tools` shows
  Read, sed and cat dominate) and report a pass rate per category.

## Reach

- Measure the RAM tiers on 16, 24 and 32 GB Macs (README marks them as estimates). Record
  hardware, model, task success and time; update the table.
- macOS 15: confirm a full install without OCR on a real macOS 15 machine (the code path is
  tested, the hardware run is not).
- Line OCR (`--mode text`) only needs older Vision APIs; split it from document recognition so
  macOS 15 keeps screenshot OCR.

## Quality and evidence

- **Trap gaps (known failures in `record.py traps`; the list may only shrink).** Take one, make its
  case pass without raising any other case's tokens:
  - `guard: docx read raw`: the guard lets a raw read of a Word file through (zip bytes; hidden
    runs invisible). Route `.docx` and other Office files to a text extraction that marks hidden text.
  - `guard: png named .txt`: the guard trusts the extension; sniff magic bytes for images, PDFs
    and archives before allowing a text read.
  - `pdf: hyphenated needle`: search misses `roll-\nout` for "rollout"; join hyphenated line breaks
    in the search index (keep the original excerpt).
  - (Model traps: all 7 pass on the default model since the ask-local prompt hardening; rerun
    `record.py traps-model` for every new model, Qwen4 included.)
  - `video: one-second screen`: indexing kept 1 screen of 20 and missed a code shown for one
    second; sample densely enough (or by scene change) to catch short-lived screens.

- Spatial reading order for PDFs: PDFium returns drawing order. Add an optional
  position-sorted mode for pages drawn out of order, and fixtures with columns, tables and
  late-drawn headers.
- UI agents below 48 GB: measure steps-to-goal on the smaller text models and document a floor.
- Pin GitHub Actions to commit SHAs instead of tags.
