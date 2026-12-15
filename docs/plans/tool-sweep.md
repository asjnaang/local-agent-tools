# Plan: tool sweep — cover every bulky input an agent reads

Status: planned (2026-12-10). One branch per work item, each made from `main`. An agent picking this
up reads AGENTS.md, CONTRIBUTING.md and IMPROVE.md first, then works one item at a time.

## Goal

Every kind of input that makes a coding agent burn cloud tokens has a local route that returns
less and loses nothing. A tool lands only when it wins on the benchmark; the sweep exists so no
input type is left uncovered by accident, not so the catalog grows.

## Evidence: where tokens actually go

`agentic-usage tools --harness all --since 2026-11-10` over 121 real sessions (Claude Code, Codex,
Grok): about 676M tokens re-read from tool output (each output is re-sent on every later request
until compaction).

| Share | Source | What it means |
| ---: | --- | --- |
| ~50% | `sed`, `rg`, `grep`, `cat`, `Read`, `read_file` | reading code: ranges, whole files, broad searches |
| ~5% | `python3` one-liners, `ls`, `wc`, `for` loops | ad hoc inspection |
| ~4% | `git diff`, `git status`, `git log`, `git ls-files` | whole diffs and long listings |
| ~4% | browser tool screenshots, web search and fetch | 1,500–3,900 tokens per call, the costliest per call |
| ~2% | `agentic-run`, `agentic-media`, `agentic-code` | the local routes (already small) |

Public reports agree: the main cost is conversation length (one analysis: 28K tokens per turn in
short conversations, 360K in long ones), so session hygiene matters as much as any tool.

**Order of work follows the evidence:** code navigation first, then web pages, then the rest.

## The gate every candidate goes through

From AGENTS.md; nothing here relaxes it.

1. **Earns its place**: fewer tokens, less time, more correct, or safer, shown by a number. "Popular",
   "another tool has it" and "might be useful" are not reasons.
2. **Case first**: add the savings row (`benchmarks/savings.py`) and a trap case
   (`benchmarks/traps`) that the current tools fail or do worse on, before adding the tool.
   - The savings row measures the route the router already recommends for that input on the same
     input (for example `git diff --name-status` then `git diff -- FILE`, or a scoped `rg`), not only
     a read of the whole input. If the new tool doesn't beat that route, its case must rest on a
     situation where it does (bounds, encodings, conflicts) or it is recorded as a loser.
   - The trap is a real case where the old route misleads or floods context (a huge conflict, a
     CRLF change, a YAML anchor, a look-alike name). Failing only because the command is missing
     does not count, and the expected facts are never the new tool's own output format.
   - Each item also runs a small set of tricky inputs (encodings, line endings, empty, huge,
     malformed) through the new path.
3. **No regressions**: `record.py efficiency --base origin/main` and `record.py traps --base origin/main`
   pass. The traps gate enforces case 2's rule: a case that passes now but failed on the base only with
   a tool error (missing command, subcommand, option or format) or was skipped there fails the gate.
   A trap for a new command uses `routed(new, old)` in `traps/run.py`, so the base side runs the route
   the recipe recommended before (code-nav: `rg -n -w NAME`) and must fail as a misled answer; model or engine changes also run the matched rerun (candidate, current default and best
   earlier config, two or more runs each, win larger than the spread).
4. **Licence and pinning**: permissive licence (`scripts/check-licenses.py`), pinned with hashes.
   Exception: a Homebrew formula (for example `yq`) can't be hash-pinned by the catalog; it is
   installed by formula name and its install check confirms the expected tool and version family.
   Copyleft tools go to the `alternatives` profile only, never the defaults.
5. **Optional by default**: new tools join an install profile (`code`, `data`, `media`, ...), not the
   core, unless the core needs them. Installers stay Python 3.9 compatible and never install without
   the owner asking.
6. **Routing**: the router skill and the right recipe name the tool for its input type, in one line.
   Every tool added is one more thing the agent reads, so a tool that doesn't win is removed.
7. **Losers are recorded** in the machine-local notes with their numbers, so nobody retries them blindly.
8. Each item: CHANGELOG entry under Unreleased, a fix-log entry if it fixes a bug, one commit per
   coherent change, no push without the owner.

## Input sweep

| Input | Current route | Gap | Candidate (licence) | Priority |
| --- | --- | --- | --- | --- |
| Code, any language (incl. `.kt`, `.swift`, `.ts`) | `rg`, `agentic-code outline/symbol` (Python AST; `ast-grep` for others) | no "who calls this" or "go to definition" across files; agents read ranges with `sed` | **Serena** MCP (MIT, language-server backed, 40+ languages), or `agentic-code refs` built on `ast-grep` | P1 |
| Long sessions | rules say fresh session per phase | one fixed threshold for every model; no phase detection | `agentic-usage` window-aware, phase-aware restart advice with the cost each way | P1 |
| Web pages, docs sites | cloud web fetch or raw `curl` | no main-content extraction | **trafilatura** (Apache-2.0) in `agentic-media` (`web URL`, cached, cited) | P1 |
| git diffs | `git diff` whole | large diffs pasted whole | `agentic-run`-style budget: `--stat` first, then per file and hunk (no new dependency) | P2 |
| Word, PowerPoint, Excel, EPUB | `pandoc` (GPL, optional) for .docx only | .pptx, .xlsx, .epub uncovered | **MarkItDown** (MIT) in `agentic-media index/search` | P2 |
| Browser state | snapshot-first recipe | agents still take screenshots (1.5K tokens each) | measure, then tighten the recipe or the guard; no new tool | P2 |
| PDFs with complex tables | `agentic-media` (PDFium text), `scanned-tables.md` | table structure lost in text | **Docling** (MIT, heavy) as an opt-in engine, only if it wins the matched rerun | P3 |
| YAML, TOML configs | `python3` one-liners, `sed` | no query tool like `jq` | **yq** (MIT) in the `data` profile | P3 |
| CSV, Parquet, JSON | DuckDB, jq, SQLite | covered | none (xsv is unmaintained; DuckDB does more) | — |
| Images, screenshots | `agentic-media` crop, OCR, sheet | covered | none | — |
| Audio, video | `agentic-media frames/index` with on-device speech | accuracy in other languages unknown | **whisper.cpp** (MIT) only if it wins a matched rerun; **PySceneDetect** (BSD) only if it beats `frames` | P3 |
| Diagrams (`show-me` plans, Mermaid) | written by hand, unchecked | a broken diagram is found by the reader | **@mermaid-js/mermaid-cli** (MIT) render and check in the design recipes | P3 |
| Plain text, Markdown, logs | `rg`, `sed -n`, `agentic-run` | covered | none | — |
| Repo overview | `rg --files`, `agentic-code outline` | covered | none (`tree`, `tokei`, Repomix rejected below) | — |

### Rejected, with reasons

- **Repomix and similar packers**: they put the whole repo in context, the opposite of this pack's goal.
- **xsv**: unmaintained; DuckDB covers it with SQL.
- **tree, fd, tokei**: `rg --files` and `agentic-code outline` already give structure with less output.
- **htmlq**: needs the page's CSS selector up front; trafilatura finds the main content by itself.
- **difftastic**: easier for people to read, but no fewer tokens than a budgeted `git diff`.
- **semgrep**: heavy, and its rule licences complicate defaults; `ast-grep` covers structural search.

## Work items (one branch each, in this order)

### 1. `tool-code-nav` — cross-file code navigation (P1)
- Case first: a savings row "find every caller of a function across a mid-size repo" (raw: `rg` hits
  plus the `sed` ranges an agent reads to confirm) and a trap where text search returns a look-alike
  name.
- Try both: `agentic-code refs NAME` on `ast-grep` (no new dependency) and Serena over MCP. Keep the
  one that wins; Serena's tool descriptions cost tokens on every session, so it must win by more than
  that overhead on a small repo too, or it goes in an opt-in profile.
- Done when: the savings row shows the gain, traps pass, and the code recipe routes "who calls X" to it.
- Outcome: `agentic-code refs` won. First row: 399 tokens against 8,067 for `rg` hits plus confirming
  reads on a 41-file repo (superseded). Final row, scored against the cheaper text route: 2,011 tokens for
  `rg -n -B3` on a call regex (5,483 for the regex plus confirming reads) -> 813, 59.5% saved. On real
  code a distinctive name is cheaper with `rg -n -w` (39 vs 93 tokens); the recipe says so. Matches are by name, not resolved
  references: same-name methods and shadowing locals can appear, and the docs must say so.
  Serena cost more tokens per query and about 2.5 to 3 s against 0.06 s, and its lock fails the
  licence check (about 50 dependencies without a licence identifier) with no installer for an
  optional Python lock. Serena is not shipped and is recorded as a measured loser; it can come back
  only if `refs` falls short on a real repo.

### 2. `tool-session-budget` — restart at the right moment (P1)
- The cost of a request is the whole context re-sent, so a long session burns quota per turn even far
  below the model's window. Quality is a separate limit: the window size decides when length starts
  to hurt answers. The rule to encode: **restart when the work changes, not at a fixed size.**
- Replace the fixed `long_session` finding in `agentic-usage retro` with:
  - **harness- and window-aware thresholds**: the quality ceiling is a share of the model's window
    (the owner's working rule: about 60%), read from the session's model, never one number for all;
  - **cost of continuing against restarting**: current context per request against a fresh
    session's baseline (system prompt, tools and rules, mostly cached) plus the task context it
    would need back; report the estimated tokens per request each way;
  - **phase change detection**: a new repo or working directory, a new branch, or a topic with no
    overlap in files touched since the last milestone; flag "unrelated work in a long context"
    there, not at a request count;
  - a suggestion that names the cheaper move: stay, `/compact`, or write the handoff
    (`local-compact`) and start fresh.
- Case first: fixtures for (a) a long session on one task (no flag), (b) a short session that
  switches repos (flag at the switch), (c) a 1M-window model at 25% vs a 200K model at 60%,
  and the look-alike: a long session whose later phases reuse the same files (no flag).
- Done when: the fixtures pass, `scripts/retro-diff.py --base origin/main --events` on real sessions
  shows each changed call checked by hand (AGENTS.md), and the token-retro skill reports the trade-off
  with numbers instead of a fixed "start fresh".

### 3. `tool-web-extract` — web pages to main text (P1)
- `agentic-media web URL` (or `index` on a saved `.html`): trafilatura main text, cached by URL and
  hash, searchable like PDFs, citations with the URL.
- Case first: savings row for a real-size docs page saved as a fixture (raw HTML against extracted
  text, facts kept), and a trap page whose navigation repeats the needle.
- Done when: rows pass, the licence check passes, and the router names it for web pages.

### 4. `tool-git-diff-budget` — budgeted diffs (P2)
- `agentic-run`-style: `--stat` summary, then the hunks for one file on request; no dependency.
- Case first: a savings row for a 40-file diff where the question concerns one file.

### 5. `tool-office-docs` — Word, PowerPoint, Excel, EPUB (P2)
- MarkItDown behind `agentic-media index/search` for `.docx/.pptx/.xlsx/.epub`; pandoc stays the
  optional fallback.
- Case first: savings rows for a 40-slide deck and a multi-sheet workbook; a trap with a hidden sheet.

### 6. `tool-browser-snapshots` — fewer screenshots (P2)
- Measure screenshot share per session with `agentic-usage tools`; tighten the browser recipe or the
  guard where a snapshot answers the question. No new tool unless measurement shows one is needed.

### 7. `tool-yq` — YAML and TOML queries (P3)
- Catalog entry in the `data` profile and a one-line recipe in `data.md`; savings row on a large
  CI workflow file.

### 8. `tool-media-engines` — speech, scene cuts, document OCR (P3)
- Each one is a new engine: a matched rerun against the current route (two or more runs each, same
  machine and session), added only when it wins by more than the spread and loses no case.
- Speech: candidates in order are Apple SpeechAnalyzer (on-device, no weights to download),
  parakeet-mlx with Parakeet TDT 0.6B v3 (published runs: 5-10x faster than whisper-large-v3-turbo
  with lower English WER, 25 languages), then whisper.cpp for languages Parakeet lacks.
- Document OCR: Apple Vision stays the default (fast; weak on multi-column order and formulas).
  Candidates for the hard pages: an OCR-specific small VLM through mlx-vlm (dots.mocr 3B or GLM-OCR
  0.9B, both MIT) against Docling. Published olmOCR-Bench puts general VLMs (Qwen3-VL 8B) about 20
  points under OCR-specific models, so the trap is a multi-column or formula page.
- PySceneDetect against the current frame-difference sampler.

### 9. `tool-diagrams` — check Mermaid before showing it (P3)
- mermaid-cli renders the diagram the `show-me` plans include; a syntax error is caught before the
  owner sees it. Opt-in, since it needs Node and a headless browser.

### 10. `tool-model-qwen4` — finish the Qwen4 promotion decision (P2)
- Already measured on 2026-12-08 (`docs/BACKLOG.md`): the Unsloth UD-Q4_K_XL GGUF on llama.cpp ties
  the default OptiQ Qwen3.6-35B-A3B on every suite (ask 8/8, model traps 14/14), is faster on
  reasoning and slower on short answers, and already reads Engram from SSD (25.3 GB resident). Not
  promoted. Do not rerun that comparison; it stays the baseline for this item.
- Remaining, from the backlog: more messy-suite compact cases (3 cannot separate the models), a
  decision on short-answer latency, MTP once the llama.cpp divergence issue closes, and the MLX
  route once a pinned mlx-lm release has a `qwen4*` module. Also as the vision model against the
  current vision and video models: one model for both would free about 19 GB.

### 11. `tool-prompt-cache` — reuse the shared prompt prefix (P2)
- `ask-local` and the MCP server send the same instructions each call. Measure a warm prefix cache
  (`mlx_lm.server` prompt cache; `llama-server` cache reuse) on repeated asks: time to first token,
  cold and warm. Lands only with a measured gain and no answer change.

### 12. Semantic code search — candidate only (P3)
- Local embedding search MCPs (published claims 70-98% fewer tokens, vendor-measured). Considered
  only with a trap where `rg` and `agentic-code refs` both miss (a concept query whose words are not
  in the code), and the MCP's own per-turn tool-definition cost counted against its savings.

## Integration branch `updated_tools` (2026-12-14)

All finished work collects on one branch, `updated_tools`, cut from `origin/main`. It reaches `main`
once, at the end, as one change that shows every item's gain against today's `main`.

Per tool branch, one at a time:
1. `git fetch --all --prune` first, every time. Start from the remote branch (`origin/tool-*`) and take any
   commit pushed since the last fetch; if `origin/main` moved, merge it into `updated_tools` before
   rebasing the item on it. "N behind" on a branch whose commits were squashed counts only those
   originals; check with `git log HEAD..origin/BRANCH` that nothing else is there.
2. Rebase it onto `updated_tools`, so it carries the items already integrated.
3. Finish the handoff's remaining work; fold fixes into the item's own commits (no WIP), sign off,
   drop `docs/handoff/*.md`, add CHANGELOG and fix-log entries.
4. Test on real local data where the item reads it (sessions, repos, documents), not only fixtures.
5. Gates against `updated_tools`: `record.py efficiency --base updated_tools` and `record.py traps
   --base updated_tools` (no regression against the integrated work; the item's trap fails on the
   base for a real reason), full unit suite, touched tests on Python 3.9, `agentic-leaks`.
6. Record the item's numbers in the status table below, then merge it into `updated_tools` with
   `git merge --no-ff --signoff`.

At the end: the gates once more with `--base origin/main` on `updated_tools`, a summary of every
item's before/after numbers, then the owner decides on review, push and merge to `main`. Nothing is
pushed before that yes; the remote `tool-*` branches stay as they are.

Order: `tool-code-nav`; `tool-git-diff-budget` (resolve its `agentic_code.py` overlap with code-nav
once); `tool-diagrams` (fix F1 first); `tool-yq`; `tool-browser-snapshots` (it changes when an agent
takes a screenshot, so it needs a case where page state is right but the defect is visual: clipping,
overlap or a covered control, and the recipe must still send that case to a screenshot); `tool-web-extract`, then `tool-office-docs`
(12 shared files). The owner keeps web-extract and office-docs for correctness and citations; each
still needs a trap where the old route misleads, or it is recorded as a loser. Then items 8, 10,
11 and 12 as new branches.

| Item | Branch | State | Evidence |
| --- | --- | --- | --- |
| Plan | `tool-sweep-plan` | in `updated_tools` | documents only |
| Review | `review-fixes` | in `updated_tools` | gate rejects passes over a base tool error or skip; restart advice reads Codex and Grok; real sessions Claude 33 -> 31, Codex 3 -> 4 |
| 2 | `tool-session-budget` | in `updated_tools` | traps 15/19 vs 12/19 on main; scratch and temp false findings removed (41 -> 33) |
| 1 | `tool-code-nav` | in `updated_tools` | caller row 2,011 -> 813 tokens vs the cheaper text route (59.5%); trap passes, base misled via `rg -n -w`; distinctive names routed to `rg -w` (real repo: 39 vs 93) |
| 4 | `tool-git-diff-budget` | in `updated_tools` | 40-file diff 10,262 -> 3,547 (65.4%); real 21-file diff, one file 6,445 -> 3,296; conflict and CRLF traps pass, base misled (14,008 tokens) |
| 9 | `tool-diagrams` | in `updated_tools` | F1 fixed; real mermaid-cli (profile install): trap passes with exit 1, real-render test passes (opt-in) |
| 6 | `tool-browser-snapshots` | in `updated_tools` | dashboard card 1,228 -> 64 (estimate); recipe guard test for visual defects |
| 7 | `tool-yq` | in `updated_tools` | yq 4.55.1 (mikefarah, identity checked); CI job 124 -> 23 vs scoped `rg -A16`; merge-key trap passes, base misled; found yq 4 lets a `<<` merge override a key unless `--yaml-fix-merge-anchor-to-spec` |
| 3 | `tool-web-extract` | in `updated_tools` | web profile installed (licences checked); docs page 42,733 -> 7,067; trap passes, base `rg` on HTML misled; 404 and `--force` tested |
| 5 | `tool-office-docs` | in `updated_tools` | office profile installed; deck 31,248 -> 72, workbook 43,443 -> 239; hidden-sheet trap passes, base unzip+rg misled; pandoc fallback tested with a mock |
| 8, 10, 11, 12 | `tool-sweep-rest` | see the section below | |

### Adversarial review, 2026-12-14 (Codex), and what changed

| Finding | Verdict | Action |
| --- | --- | --- |
| High: the traps gate accepted a "gain" over a base that only errored | valid | `traps/run.py` labels tool errors; `record.py` fails a new pass over a base tool error or skip |
| Read-only calls hide a change of work | partly valid | measured on 200 real sessions: keeping them gives 34 findings, not 33, adding false ones (model folder, `/Applications`); kept as is |
| Codex events lose the working folder | valid | relative paths and `apply_patch` headers resolve against the session folder; `cd ~/...` expands home |
| Grok phase change silent without sizes | valid | shown as `context_restart` with an unknown cost; a small saving is no longer called "no sizes" |
| Setting overrides a recorded window | valid | recorded window first, then the setting |
| Browser exemption | valid | trap required (above) |
| Stale code-nav numbers | valid | marked superseded; rerun before merge |

Real sessions after the fixes: Claude 33 -> 31 restart findings (the same-name and home-path false
ones gone), Codex 3 -> 4 (relative patches now seen).

Decisions on the way: `agentic-usage` does not count `agentic-code diff` or `refs` as savings (a
past diff's raw size cannot be re-measured from a log). A guidance-only change (browser recipe) is
guarded by a recipe test, not a trap, since a trap runs the same tools on both sides.

### Second adversarial review, 2026-12-14 (Codex, `updated_tools` vs `origin/main`)

The 26 vs 25 trap count is the Mermaid case: skipped on the branch (no mmdc), failed on the base, so the
skip hides no earlier pass and adds no new pass over a base error.

| Finding | Verdict (checked in code) | Proposed action |
| --- | --- | --- |
| A. Sidechain model ids widen the main session's window (`bin/agentic_usage.py:387-391`, `model_window` takes the max) | valid: sidechain sizes are excluded but their models are not | count main-session models only; mixed 1M/200K test; `retro-diff.py --events` on real sessions |
| B. Traps ignore exit codes (`benchmarks/efficiency/run.py:25-28` returns stdout+stderr only) | valid; `tool_error` catches only missing command/option/format lines | carry the return code; fail on an unexpected nonzero exit, with named exceptions; rerun traps vs `origin/main` |
| C. Gates can pass without the new routes | partly: the efficiency suite has none of them, but the traps do whenever the optional tools are installed; CI has no web/office/mmdc, so those traps skip there | left for the owner: an optional-profile CI job costs installs and minutes |
| D. Office/web headline uses a whole-package baseline | partly: `README.md:72-80` already gives the scoped route (14 vs 72, 65 vs 239), but the table's % reads as the gain | name the baseline in the table; lead with citations and the hidden sheet as the gain |
| E. yq identity accepts a mikefarah yq without `--yaml-fix-merge-anchor-to-spec` (`bin/toolbox.py:54-76`) | valid in code; the first version with the flag (Codex: 4.47.1) not verified locally | probe the flag rather than pin a version |
| F. The notify test no longer runs real AppleScript | valid, low | compile the script with `osacompile` (no notification posted) |

Outcome (owner chose A, B, D, E, F; C left for later: an optional-profile CI job costs installs and CI
minutes and needs the owner's yes):

| Item | Commit | Evidence |
| --- | --- | --- |
| A | `2948e90` | mixed 1M/200K test red before, green after; no real local session has a sidechain-only model (`retro-diff` does not cover restart findings, so checked by a direct scan) |
| B | `1087e4e` | `judge()` test red on the old runner; `guard: minified json` (2) and `run: success banner` (1) must exit as named; tool traps still 21/25 |
| D | `c16e503` | README office rows show the narrowest manual route (14, 65) beside the tool (72, 239); savings percentages removed |
| E | `56009e0` | older-yq test red before; `toolbox.py doctor` still finds yq 4.55.1. Not verified: whether `brew install yq` upgrades an outdated yq |
| F | `5cd37d0` | `osacompile` test fails with a broken quote, passes restored |
| found in sanity | `a5f285e` | with `CODEX_HOME` set, `RulesTests` wrote the real Codex rules file (created, nothing overwritten; moved aside). Old test writes into a decoy, new one does not |

Final gates on `5cd37d0`+`a5f285e`: unit suite 524 OK (18 skipped) with `CODEX_HOME` set; efficiency 9/9,
626 tokens on both sides; traps 21/25, 3,636 tokens vs base `c94a123` 12/26, 16,477, no regressions. The
26 vs 25 is the Mermaid trap (skipped here, failed on the base).

## Branch `tool-sweep-rest` (2026-12-15): items 8, 10, 11, 12, finding C, the skill-link conflict

Done when: each item is built and gated (`record.py efficiency` and `traps --base origin/main`, model
suites for prompt changes) or recorded with numbers as not added; unit suite green; merged to `main`
with CI green; `agentic-ready --repair` brings every skill current.

| Item | Result | Evidence |
| --- | --- | --- |
| C | `a7dbc3e` CI job `optional-profiles` | installs web, office, diagrams through `toolbox.py`; fails unless those three traps run and pass. Local dry run in a scratch home: all three pass |
| found by C | `f157a95` npm profiles install from their own folder | npm 11 rejects `npm ci --prefix DIR` from elsewhere; fresh diagrams install failed. Test red before, green after |
| 8 scene cuts | `fb7a447` decode every frame | the one-second-screen trap failed because `-skip_frame noref` dropped B-frames, not because of the detector; traps 22 -> 23/26. PySceneDetect not needed |
| 8 speech | not added | Parakeet TDT v3 (weights on disk) more accurate on 3 TTS clips (WER 0.07-0.15 vs 0.18-0.21) but slower (0.7-1.0 s vs 0.6-0.7 s per clip, 2.3 s load); TTS-only evidence, new dependency, weights download for others |
| 8 OCR | not added | Unlimited-OCR-2 exact on a two-column page where Apple Vision misread f as t in 4 words (sporadic), 5.5 s vs under 1 s; Apple kept column order. Needs a real hard-page set |
| 10 Qwen4 | blocked upstream; vision: no (Holo4 6/6, Qwen4 5/6, missed a covered button; `docs/BACKLOG.md`) | mlx-lm Qwen4 PRs #2140/#2141 open; llama.cpp MTP divergence #25618 open; no Qwen4 mmproj on disk for the vision check (download). More messy compact cases not written |
| 11 | `8c6bfe2` fixed system message in `ask-local` | TTFT 3.37/3.26 s -> 3.05/3.00 s; traps-model 14/14; ask `doc: extract --think` flaky on both prompts (base 1/4, new 2/4 tries, same answer) |
| 12 | candidate, measured | embedding top-5 8/8 vs `rg` 2-4/8 on concept queries (biased queries); build needs blind queries and a trap (`docs/BACKLOG.md`) |
| skill link | `66fcda9` installer skips a user-linked skill folder | test red before with the real conflict, green after; prune guard proven load-bearing |

Left for later (owner): weight downloads (Qwen4 mmproj, an embedding model, any OCR/speech engine for
other users); Parakeet as an opt-in `speech` profile once real speech with transcripts exists; a hard-page
OCR set; more messy compact cases for the Qwen4 decision; the flaky `doc: extract --think` ask case.

## Hand-off notes for the implementing agent

- Work in order; stop and report after each item with its numbers (before/after tokens, cases,
  checks). The owner reviews each branch before the next merges.
- Pinned Python dependencies go into the project's locks (`requirements*.lock`) with hashes.
  System-wide installs (Homebrew, npm globals) need the owner's yes each time.
- Keep machine details out of git (`agentic-leaks`, `tests/test_public_hygiene.py`).
- Recheck the evidence table after items 1–3 with the same `agentic-usage tools` command and record
  the new shares in the plan.
