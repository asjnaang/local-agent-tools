# Backlog

Open work, newest decisions first. Take one item, write its check first, and keep the change
small (see `IMPROVE.md` and `CONTRIBUTING.md`). Remove an item when its change lands.

## In progress

- **`make-demo-video` skill: scripted, captioned UI demo videos and UI checks with local tools.** Intent, decisions,
  steps and the app-neutral seed engine are in `docs/plans/make-demo-video/` (start with `INTENT.md`, then `PLAN.md`).
  Check: the plan's "Done when".

## Smaller Macs and one model for every job (2026-12-25)

- **`ask-local` does not fit its input to the server's context.** With a 32K server, long files are sent whole and refused.
  Read the limit from the server and split the input before sending. Check: the 52,000-token `ask` case on a 32K server.
- **`agentic-long` is sized for a 64K context.** It keeps up to 120,000 characters of history and allows 16,000-token replies.
  Read the server's limit and size both from it, so a 32K server can run long jobs. Check: a long job on a 32K server.
- **Which memory number is right for a model?** `memory_pressure` and `vm_stat` (wired + anonymous + compressed) disagree by
  up to 25 points, in different directions on two Macs, because weights mapped from disk and weights copied into memory
  are counted differently. Settle it with one model loaded both ways before changing `compare.py` or the headroom checks.
- **A busy port gives the wrong message in `agentic-media websearch`.** Another program on port 8888 gives "did not answer
  JSON". Name the clash and `AGENTIC_SEARXNG_PORT`. Check: a plain HTTP server on that port.
- **`doctor --context` counts missing weights as 0 GB** and says the model fits. Say "not downloaded" instead.
- **A plain `./install.sh` does not refresh the `agentic-llm` runtime.** Say so, or refresh it when its lock changed.

## Local model server under load (2026-12-24)

The server now leaves memory when idle (`bin/llm_on_demand.py`). Measured with the 35B default on `optiq serve` 0.8.4:

- **One long answer blocks every other request.** The server answers this model one request at a time (three at once
  finished after 3.8, 8.1 and 12.2 s), and a request without `max_tokens` may write 32,768 tokens. Probable cause of 8 to
  18 minute gaps and 900 s client timeouts on 2026-12-24, not proven. Measure a lower `--max-tokens` default in
  `scripts/local-sidekick.sh`; the risk is cutting long answers of tools that set no limit. The owner decides.
  Check: a short request behind an unlimited one returns within a set time, and `ask` and `traps-model` lose no case.
- **A request goes on after its client has left.** After a client gave up at 2 s, the next 5-token request waited 21.8 s.
  Idea: the front queues requests itself and drops those whose client is gone; stopping one already running needs a
  change in the engine. Check: a test where a client leaves the queue and its request never reaches the server.
- **Peak memory under load is unchanged**: 33 GB with three 58,000-token prompts. A 50 GB peak was seen once and not
  reproduced; prompts near 144,000 tokens are untested. The engine keeps up to 10% of memory in reusable buffers and has
  no flag for it.
- **Report to mlx-optiq:** `--idle-timeout` logs "freed RAM" but frees none for a model it batches (982 MB before and
  after with a 0.6B model; same code in 0.9.1). Posting it needs the owner's yes.
- **The `ask` case `doc: extract --think` is a coin flip** (3/6 and 4/6 on one server), and answers that pass often say
  the evaluator is "not explicitly named". Make the question or the check decide, so the gate stops failing by chance.

## From the Hacker News local AI ideas (2026-12-21, `docs/plans/hn-local-ai-ideas.md`)

- **`agentic-guard inspect` install and trust vectors.** v1 lists only what runs with no install step. Left: npm
  lifecycle scripts (incl. `prepublish`), `.yarnrc.yml` `yarnPath`, `.pnpmfile.cjs`, `.npmrc`, `binding.gyp`,
  `setup.py`, in-tree build backends, `conftest.py`, stdlib-shadowing files, `.envrc`, VS Code `folderOpen` tasks.
  They fire on most ordinary repos, so add them when a real sent-repo case reaches the field reports.
- **Local implementation route ("cloud plans, local implements").** A `record.py implement` suite (at least 20
  commits whose test fails at the parent, diff answers, fixed sampling) decides whether spec'd single-function edits
  move from the cloud to the local model; the owner sets the pass rate. Plan details are in the plan's Left for later.
- **8-bit KV cache on the GGUF route**: a promotion candidate under the benchmark rule, never a default change alone.
- **`agentic-llm doctor --context` with quantized KV**: measured with FP16 KV on the Mac (within 1% at 32k and 64k); a
  run with `optiq serve` and its `kv_config.json` is still to measure before `--kv-bits 4` can be trusted.

## UI agents: next steps (2026-12-23)

- **Inkling 2 Mini as the eyes.** Two runs each against Holo4-27B: screenshots 16/16 (Holo4 14/16), `ui-eyes` 13/13
  for both in 532 s (Holo4 728 s and 808 s). Before it can be the default: check free memory with an IDE open (it fell
  to 6% once), confirm that a released llama.cpp serves it, and add a llama.cpp option to `agentic-llm eyes`.
- **Android Studio tasks.** "Include ignored folder" is blocked by balloon notifications covering the panel: turn them
  off in the isolated Studio, then make the tasks a `record.py` suite.

## Candidates measured, not built yet (2026-12-15)

- **Semantic code search (plan item 12): keyword part built.** `agentic-code search` (BM25 per definition, no model)
  finds 40 of 51 on the `record.py search` suite (commit subjects as blind queries plus traps) against `rg` 1 of 51.
  Left: the three meaning traps it misses; embeddings are added only if they beat it on that suite
  (`docs/plans/smart-search.md`, item 4). Earlier measurement: Qwen3-Embedding-0.6B 8-bit on mlx-lm 0.32, last-token pooling over
  every function in `bin/` and `scripts/` (525 chunks, 18 s to index): concept queries whose words are not in the
  code found the target in the top 5 for 8/8 queries in two runs, about 300 tokens of results, against `rg` on the
  query's words with 2/8 and 4/8 in its first 15 lines (about 3,400 tokens). Biased: the queries were written by
  someone who knew the targets. Done since: blind queries (commit subjects), meaning traps and the CLI.
  Next: score embeddings on the search suite on the Mac (two runs each); skip in CI without the model.
- **Speech engines (plan item 8): later, with real use cases.** Parakeet TDT 0.6B v3 (sherpa-onnx, int8) was more
  accurate than Apple SpeechTranscriber on three synthetic clips (word error rate 0.07-0.15 vs 0.18-0.21) and
  slower (0.7-1.0 s vs 0.6-0.7 s per 25 s clip, 2.3 s load). Dictation apps built on FluidAudio (Apache-2.0)
  already download CoreML Parakeet v3 models, including a CC-BY-4.0 fine-tune; reusing those needs the
  FluidAudio Swift runtime in the native adapter instead of one `swiftc` file, so it waits. Next: real speech with
  transcripts, then one engine as an opt-in `speech` profile.
- **Qwen4 as the vision model: no.** Qwen4-35B-A3B UD-Q4_K_XL + `mmproj-F16` on llama.cpp 1.1.1 against Holo4-27B
  on six synthetic screenshots, two runs each: Holo4 6/6 both runs (about 29 s); Qwen4 5/6 both runs (5-15 s),
  calling a Submit button covered by a toast "fully visible", the visual-defect case screenshots exist for. The
  vision model stays; one model for text and vision is not reached.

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
- **Qwen4-35B-A3B GGUF: measured twice per suite 2026-12-08; on par, not promoted.** Unsloth UD-Q4_K_XL
  (revision 252c8a4e), llama.cpp 1.1.1 `-c 65536 -ngl 99 --jinja`, no MTP, vs the default OptiQ
  Qwen3.6-35B-A3B, same prompt and scorers, 2 runs each (`record.py compare --suite ask|traps-model`):
  ask 8/8 vs 8/8 every run, median 176 s vs 200 s (Qwen4 faster on reasoning: `doc: extract --think`
  12 s vs 54 s; slower on short answers); model traps 14/14 vs 14/14 every run (direct, trap, image,
  video), 64 s vs 55 s; compact smoke 2/3 recall 1.00 both; compact messy 0/3 both, recall 0.822 and
  0.822 vs 0.859 and 0.793 (the default's own spread is larger than the gap: not a difference).
  Engram is read from SSD by default (`--lazy-mode auto`): 25.3 GB resident vs 34.5 GB with `off`,
  same scores and speed, so "moving Engram to SSD" is already in effect. Decide on promotion with
  more messy-suite cases (3 cases cannot separate the models) and a decision on short-answer latency.
  Next: the smaller quants with lazy Engram on 24–32 GB tiers, mlx-lm Qwen4 when supported, MTP
  once the llama.cpp divergence issue closes. Needs 64k context (truncation case: 52.5k tokens).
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
- UI agents below 36 GB: measure steps-to-goal on the smaller text models and document a floor.
- Pin GitHub Actions to commit SHAs instead of tags.
