# Fix log

Short entries for bugs fixed and agent-behaviour changes: problem, cause, fix, how verified, commit.

## 2026-12-15 — one user-linked skill folder stopped every skill update

- Where: local-agent-tools · branch tool-sweep-rest · claude
- Scope: all-agents (anyone who keeps their own copy of a shipped skill and links it in)
- **Problem:** `agentic-ready --repair` stopped at `Conflict: refusing symlink destination
  ~/.agents/skills/make-demo-video`; the router and token-retro skills stayed stale until the link was
  removed by hand.
- **Cause:** the installer refuses to write through any link (right), and treated that as fatal for the
  whole install. `prune_mirrors` would also have deleted unchanged files through such a link.
- **Fix:** a skill folder that is a link is skipped with a note and never claimed; prune never deletes
  through a linked skill folder. Links elsewhere (launchers, runtime) still stop the install.
- **Verified:** new install test red before (the real conflict message), green after; with the prune
  guard removed the same test deletes the private copy, so the guard is load-bearing.

## 2026-12-15 — a screen shown for one second was missing from video frames and search

- Where: local-agent-tools · branch tool-sweep-rest · claude
- Scope: all-agents (any H.264/HEVC recording with B-frames)
- **Problem:** `agentic-media index` on a 20 s clip found one screen; the code shown at 0:13 never
  reached search. The trap `video: one-second screen` failed on every commit.
- **Cause:** the sampler decoded with `-skip_frame noref`; frame 13 is a B-frame (non-reference), so
  ffmpeg never produced it. Test fixtures used mpeg4 without B-frames and could not see it.
- **Fix:** decode every frame.
- **Verified:** new B-frame test red on the old source, green after; trap passes (traps 22 -> 23/26 vs
  origin/main, no regressions); a real 163 s recording keeps the same 48 screens, 1.6 s -> 2.15 s.

## 2026-12-15 — a fresh browser, mcp or diagrams profile install failed

- Where: local-agent-tools · branch tool-sweep-rest · claude
- Scope: all-agents (any fresh install of an npm-based profile with npm 11)
- **Problem:** `agentic-tools install --profile diagrams --apply` into an empty folder exited 1; the
  log said "Missing: diagrams@1.0.0 from lock file". Existing installs hid it.
- **Cause:** the installer ran `npm ci --prefix DIR` from another folder; npm 11.20 then checks the
  lock against a package named after the folder. `npm ci` inside DIR with the same files succeeds.
- **Fix:** npm steps carry `cwd` (the profile folder) and drop `--prefix`.
- **Verified:** new `test_npm_profiles_install_from_their_own_folder` red before, green after; a fresh
  scratch-home install of the diagrams profile now installs `mmdc` and the diagrams trap passes.
  Found by the new optional-profiles CI job's local dry run.

## 2026-12-14 — the unit suite posted real macOS notifications

- Where: local-agent-tools · branch fix-ready-notify-test · claude
- Scope: all-agents (anyone running the suite on a Mac)
- **Problem:** every full test run posted "local-agent-tools: 2 problem(s); run agentic-ready" in
  Notification Center; fifteen runs in one afternoon left fifteen notifications that looked like a
  broken install.
- **Cause:** `test_legacy_scheduled_check_cannot_repair_or_install_a_login_agent` runs
  `agentic-ready --repair --notify` against an empty fixture home (two problems), and `--notify`
  calls the real `osascript`.
- **Fix:** the ready tests put a stand-in `osascript` first on PATH; the test now also asserts the
  notification text it would have sent.
- **Verified:** `tests.test_agentic_ready` 5/5 with no notification posted; the assertion cannot pass
  against the real `osascript`.

## 2026-12-14 — the traps gate counted a missing command as a gain; restart advice missed Codex and Grok

- Where: local-agent-tools · branch review-fixes · claude
- Scope: all-agents (the gate guards every item; the advice reads every harness)
- **Problem:** a trap that failed on the base only because the command did not exist ("Cannot open
  PDF", argparse "invalid choice") or was skipped counted as a known failure, so its pass looked like
  a gain. Restart advice never saw Codex edits named by relative paths, kept a phase change in a log
  without context sizes silent, let the current window setting override a session's recorded window,
  and joined `cd ~/x` onto the current folder (one session: a path repeating itself ten times).
- **Cause:** trap rows kept no error text; `named_paths` took absolute paths only; `cd` targets and
  path arguments were not expanded; the window setting was read first.
- **Fix:** `tool_error()` labels whole error lines only; `record.py` fails such passes. Relative
  paths and patch headers join the working folder; `~` expands; recorded window first; unpriced
  phase changes appear as `context_restart` with an unknown cost.
- **Verified:** failing tests first, with look-alikes (quoted error text, a misled reference, one
  folder only); real sessions: Claude 33 -> 31 findings, Codex 3 -> 4, each changed call checked.

## 2026-12-14 — restart advice called scratch-folder writes "unrelated work"

- Where: local-agent-tools · branch tool-session-budget · claude
- Scope: all-agents (every harness writes notes to scratch, temp or its own state folder)
- **Problem:** on 200 real sessions, 16 of 41 restart findings were "topic" or "cwd" switches into a
  harness scratchpad, `/tmp`, the system temp folder, an agent's memory folder, or a `cd "$VAR"`.
- **Cause:** every written path and `cd` target counted as a place, resolved or not.
- **Fix:** a path is a place only when it has no unexpanded shell syntax and is not temp or agent
  state (`~/.claude`, `~/.codex`, ...) outside a git repo; a call with no path no longer resolves a
  repo from the tool's own working folder.
- **Verified:** four failing tests first (scratch and temp, agent state, unexpanded variable) with
  two look-alikes that must still fire (a real new folder, a cd between real subfolders); real
  sessions 41 -> 33 findings, the scratch and temp ones gone.

## 2026-12-10 — benchmarks/savings.py counts changed with the checkout's folder name

- Where: local-agent-tools · branch main · claude
- Scope: all-agents (the README's headline numbers come from it)
- **Problem:** the same tree gave 160 and 423 tokens in one checkout and 161 and 422 in another.
- **Cause:** tool output includes the run-log and temp paths, and `savings.py` counted them raw.
- **Fix:** count after the efficiency suite's `normalize()` (paths, pids, times); the README demo
  script uses the same rule. Numbers: 1,211 -> 1,155 tokens on all tasks, still 99.0%.
- **Verified:** a new test runs the benchmark under a short and a 60-character `TMPDIR` and
  requires identical output; it failed before the fix.
- **Commit:** this commit

## 2026-12-10 — the efficiency benchmark flagged a new function in bin/agentic_run.py as a regression

- Where: local-agent-tools · branch main · claude
- Scope: all-agents (the benchmark gates every change, whoever makes it)
- **Problem:** adding `collapse()` to `bin/agentic_run.py` failed `record.py efficiency` with
  `code: outline: tokens 56 -> 69`, though the outline per definition was unchanged and the
  total score fell (633 -> 625).
- **Cause:** the `code: outline` and `code: symbol` cases read the live `bin/agentic_run.py`, so
  they scored that file's growth, not the tool's output.
- **Fix:** both cases read a frozen copy, `benchmarks/efficiency/fixtures/sample_tool.py`; the
  base worktree receives this tree's `benchmarks/`, so both sides read the same file.
- **Verified:** with the `agentic-run` change in the tree, `record.py efficiency --base origin/main`
  passes 9/9 with no regressions and no `--accept` (626 against the base's 647).
- **Commit:** this commit

## 2026-12-08 — token-retro saw only mistakes, so habits that worked left no evidence

- Where: local-agent-tools · branch token-retro-wins · claude
- Scope: all-agents (the retro parses Claude, Codex and Grok logs; real wins found in all three)
- **Problem:** a retro listed only avoidable costs. Sessions that kept 100K+ tokens out of context
  with local tools got no credit, and an instinct could only become `accepted` from memory.
- **Cause:** `retro()` measured findings only; nothing compared a local route with the raw one.
- **Fix:** `wins()` measures each local route against the raw route on the same files (current
  size: one whole read, every PDF page, each image, the full `agentic-run` log); a file also read
  whole earns nothing; a win needs 25,000+ tokens saved. Skill: credit only listed wins, use them
  as instinct evidence.
- **Verified:** fixture test (3 wins, small file, undone read, 3 images below the bar, ordering,
  `--save`); on 81 real sessions from the last 3 weeks: 15 have a win (14 reads, 1 run of 40
  on-device image checks); at 10,000 a third of sessions qualified for routine `sed -n` ranges.
- **Commit:** this commit

## 2026-12-08 — agentic-ready failed on every fresh Claude Code install; nothing added the read guard

- Where: local-agent-tools · branch main · claude
- Scope: claude-only (the Read hook is Claude Code's settings.json)
- **Problem:** after a fresh install with Claude Code present, `agentic-ready` reported FAIL "claude guard
  hook"; the only fix was editing settings.json by hand from the docs.
- **Cause:** readiness checked for the hook, but no setup step could add it (work on an old branch also
  never removed it on uninstall, which would leave Claude calling a deleted command).
- **Fix:** `agent-setup guard` (add/remove, backup, leaves linked or invalid files alone); install
  `--guard`, the interactive question, a hint in the default run; uninstall removes the hook.
- **Verified:** throwaway installs: without `--guard` FAIL plus the printed fix; with `--guard` ok;
  uninstall restores the settings file exactly; unit tests for add, idempotence, removal and skips.
- **Commit:** this commit

## 2026-12-08 — Leak checks existed only for this repo; agents leaked elsewhere

- Where: local-agent-tools · branch main · claude
- Scope: all-agents (any agent committing in any repository)
- **Problem:** an agent committed a document with the owner's name 104 times, an account name and
  absolute home paths in another repository; the leak hooks could only run inside this repo, and a
  second, older gate (`scripts/pre_publish_check.py`) did not check machine identifiers.
- **Cause:** the checker read this repo's test file for its rules and resolved paths from this checkout.
- **Fix:** `agentic-leaks` (installed command, stdlib, Python 3.9) checks the current repository:
  staged changes, messages, tracked files and history, with hooks that never overwrite others;
  `leak-check` skill, router row and catalog entry; the hygiene test and the pre-push gate use the
  same rules, now including this machine's identifiers.
- **Verified:** tests in throwaway repos (blocked leak, allowed fixture binary, message, history,
  hooks, outside a repo); run on the other repository's history it flags the leaking commit;
  339 tests pass; fresh install as a new Mac passes and installs the command and the skill.
- **Commit:** this commit

## 2026-12-08 — CI: paired trap run crashed without a media runtime; base runs lost media cases

- Where: local-agent-tools · branch main · claude
- Scope: all-agents (CI and any machine without the media runtime)
- **Problem:** the first CI run after the push failed: `traps/run.py` crashed building image fixtures in the
  base worktree, and the efficiency base had silently run 6 of 9 cases.
- **Cause:** the base worktree has no `.venv` (gitignored) and CI has no media runtime, so the media
  Python was `None`; the trap suite called it anyway. Local runs passed because this Mac has the runtime.
- **Fix:** the base worktree links this tree's `.venv` (as it already shares the OCR helper); without a
  media runtime the trap suite skips media cases (reported as skipped, never faked).
- **Verified:** a fresh worktree with no media runtime runs 4 cases and skips 8 without error; paired runs
  give 9/9 efficiency and 8/12 traps on both sides; unit test for the no-runtime path.
- **Commit:** this commit

## 2026-12-08 — Second adversarial review: prompt boundary, decoy scoring, unbound baselines, Engram claim

- Where: local-agent-tools · branch main · claude
- Scope: all-agents (ask-local and every model benchmark)
- **Problem:** a file could close the `<file>` block and add a question; the trap scorer passed answers
  that stated a decoy after the fact; model rows compared across different prompts, weights or runtimes;
  the backlog called the Qwen4 run "no Engram offload" without checking the loader's default.
- **Cause:** a fixed, guessable delimiter; an ordering rule instead of a rejection check; reference
  selection by model id only; an untested assumption about `--lazy-mode` (default `auto`).
- **Fix:** random per-request boundary tag; sentence-level decoy rule shared by both scorers; config-bound
  rows with required `--runtime`; Engram measured with `--lazy-mode auto` vs `off` (resident memory).
- **Verified:** unit tests for the boundary, contradicting and rejected decoys, and config matching; both
  models run twice on all model suites; see the Qwen4 entry in docs/BACKLOG.md.
- **Commit:** this commit

## 2026-12-08 — Correct answers failed the scorer when bold

- Where: local-agent-tools · branch main · claude
- Scope: all-agents (every model benchmark run)
- **Problem:** Qwen4 answered "does **not** listen on any network port" and failed `code: absent answer`.
- **Cause:** facts and decoys were matched as plain substrings; Markdown emphasis split them.
- **Fix:** `ask_eval.py` and `traps/run.py` drop `*` and backticks before matching (underscores stay:
  they are part of identifiers).
- **Verified:** offline re-score of every saved answer: only that Qwen4 case changed; reference rows of the
  default model unchanged; new unit test.
- **Commit:** this commit

## 2026-12-08 — Paired benchmark runs disagreed with themselves; rejected runs became references

- Where: local-agent-tools · branch main · claude
- Scope: all-agents (every agent and CI run `record.py`)
- **Problem:** running the same tools as base and as working tree gave different scores (668 vs 647
  efficiency; OCR and video trap cases failed only in the base); a rejected model run would have been
  the reference for the next one; trap answers that named a decoy only to reject it counted as leaks;
  one ask case accepted only one of two correct function names.
- **Cause:** the score counted the repo path, which differs per checkout; the base worktree lacks the
  gitignored native OCR helper; `record.py` took the latest row as reference; substring decoy checks.
- **Fix:** the scorer replaces the repo root; both sides use this tree's OCR helper; every row stores its
  regressions and only kept rows (none, or `--accept`) are references; a decoy counts only when it comes
  before the true fact; the ask case accepts `verdict` or `check_read`. Old answers rescored offline
  with the same rules gave the same results as before, so earlier references stay valid.
- **Verified:** `--base HEAD` now matches the working tree exactly (633/633 efficiency, 951/951 traps);
  unit tests for each rule.
- **Commit:** this commit

## 2026-12-08 — Benchmark gate could pass regressions and mislabel models

- Where: local-agent-tools · branch main · claude
- Scope: all-agents (every agent follows the `record.py` gate in AGENTS.md; CI runs it)
- **Problem:** an adversarial review of the first `benchmarks/record.py` found that a failed ask run exited 0,
  `--model` only labelled the row (the server's default answered), one case could break while another improved
  with the same total, the efficiency score changed with the temp path and Python version, and `+dirty` did not
  say which tree was measured.
- **Cause:** the recorder parsed only summary lines, `ask_eval.py` always exited 0, `run.py` scored raw output
  including machine paths and log time stamps, and `ASK_MODEL` was never set. A forced `ASK_MODEL` also skipped
  the `:think` suffix, so forcing a model would have changed the `--think` case.
- **Fix:** per-case JSON from both suites; per-case regression checks (lost fact, dropped case, any case costing
  more tokens, a previously passing case failing, `--against` reference cases and median time); the served model
  is verified and forced; `--repeat N`; answers kept locally; HEAD plus a fingerprint of uncommitted changes;
  scorer normalizes machine noise (new baseline 647, was 780 with noise); `ASK_MODEL` keeps the think suffix;
  CI runs the recorder against the committed history; AGENTS.md: no change may reduce efficiency.
- **Verified:** score identical across three runs and a different temp root; tests for case swaps, dropped and
  rising cases, added cases, first-run failure, reference slowdown and noise normalization; 323 tests pass.
- **Commit:** this commit

## 2026-11-27 — Router skill still carried the retired repo name

- Where: local-agent-tools · branch main · claude
- Scope: all-agents (every harness loads the router skill by this folder name)
- **Problem:** the repo was renamed to local-agent-tools, but the router skill, its folder, the rules block and 44
  files still used the old literal `local-agentic-tools`.
- **Cause:** the rename covered the repo, not the skill name and the paths built from it.
- **Fix:** `skills/local-agentic-tools/` becomes `skills/local-agent-tools/` (`name: local-agent-tools`), with every
  reference updated: installer, harness list, agent-setup router, rules block, docs, tests and fixtures. On reinstall,
  the installer prunes the old unchanged skill copies.
- **Verified:** no tracked file has the old literal; 295 tests pass; `check-fresh-install.sh --like-new-mac` passes;
  benchmark `correct=9/9`.
- **Commit:** this commit

## 2026-11-27 — make-demo-video: MP4 one final dwell too long

- **Problem:** the seed assembler made a 33.6 s MP4 from 29.5 s of recorded frames.
- **Cause:** the ffconcat list repeats the last frame (the concat demuxer needs it), and current ffmpeg plays that
  repeat for its full duration, so the last dwell appeared twice.
- **Fix:** `skills/make-demo-video/scripts/assemble.py` caps the encode at the recorded span (`-t`), prints expected
  vs actual length, and exits 1 when they differ by more than two frames.
- **Verified:** 29.540 s expected vs 29.533 s actual (home tour), 654.460 vs 654.467 s (full tour);
  `tests/test_demo_video_scripts.py`.
- **Commit:** a54ab01

## 2026-11-27 — make-demo-video: captions lost after page loads, labels hid the chapter title

- **Problem:** the first full Datasette take failed frame QA on 9 of 11 chapters.
- **Cause:** `chapter()` set the caption on the current page, and the next `goto` or navigating click loaded a page
  without it. A `point` label also replaced the whole caption, chapter title included.
- **Fix:** the engine keeps the caption and re-applies it whenever the overlay is installed on a new page. Labels and
  `t.note()` now fill line 2 under the chapter title, so QA samples chapter midpoints again.
- **Verified:** a re-take at `SPEED=1.3` (10:54) passes QA 11/11 with 0 problems.
- **Commit:** 1c107ad

## 2026-11-27 — make-demo-video: overlay lost when a click navigates

- **Problem:** the dry run logged `overlay: Execution context was destroyed`.
- **Cause:** re-injecting the overlay right after a click raced the navigation the click started.
- **Fix:** on that error the overlay waits for the load and retries once. It is also re-added on every page load.
- **Verified:** three consecutive dry runs with 0 problems.
- **Commit:** 17b5cc8

## 2026-12-09 — agentic-leaks: ChatGPT sandbox paths flagged as personal

- Where: local-agent-tools · branch main · claude
- Scope: all-agents (agentic-leaks runs from every harness's hooks)
- **Problem:** `agentic-leaks --files` flagged 4 lines of a pasted ChatGPT session handoff (`/home/oai/.skills`) as personal home paths.
- **Cause:** `oai`, the ChatGPT sandbox's service account, was missing from the generic accounts list beside `runner` and `box`.
- **Fix:** add `oai` to `COMMON_ACCOUNTS`.
- **Verified:** the extended `tests.test_agentic_leaks` case fails before the fix and passes after; the scan of a private notes repo went from 4 findings to clean.
- **Commit:** see the commit that adds this entry

## 2026-12-09 — scanned pages were invisible to search on the original file

- Where: local-agent-tools · branch pdf-recognize-scans · grok
- Scope: all-agents (every harness searches PDFs through `agentic-media`)
- **Problem:** a mixed PDF's scanned pages have no text layer, so `search` could not cite them on the original page. Whole-file `ocr` writes a second PDF, and `text --page` does not enter the search index. `index` only reports the empty pages.
- **Cause:** recognition and the search index were separate, and nothing wrote recognized text back under the original path and page number.
- **Fix:** `agentic-media recognize` OCRs only low-text pages and stores that text in the original file's index at those page numbers. `index` does not run recognition; a later index reuses the cache. `pages` still returns the embedded text layer. Tesseract is the fallback without Apple Vision; `--pages` bounds a run; each page commits on its own so an interrupted run resumes.
- **Verified:** `tests.test_media.MediaCLI.test_recognize_puts_empty_page_text_on_the_original_page` (text pages kept, one empty page recognized, second run and `index --force` do not call the recognizer again, original bytes unchanged) and `test_recognize_falls_back_to_tesseract_and_limits_pages`. New traps case `pdf: scanned page` (real OCR on an image-only PDF) passes and fails on the base: traps 9/13 vs 8/13, efficiency 9/9 at 633, no regressions. Full suite passes.
- **Commit:** 856ef61

## 2026-12-09 — token-retro credited local tools but never charged them

- Where: local-agent-tools · branch token-retro-costs · claude
- Scope: all-agents (every harness runs `agentic-usage retro` through the token-retro skill)
- **Problem:** the retro listed wins for local routes, but skipped every local-tool event when it looked for waste, so a session where a local tool failed, was redone the raw way or made the user wait still read as a success.
- **Cause:** `retro()` ignored `agentic-*` events for findings, and nothing measured local-tool failures or time.
- **Fix:** a `costs` ledger beside `wins` (tool's own failures, redone raw, costlier than raw, slow for little), a `net` line with a `mixed` verdict when tokens were saved but time was lost. Time is the run time the tool printed itself (`agentic-run`, `elapsed_ms`, `elapsed_s`), never log timestamps, which also count permission prompts; this works in every harness. bash's `NAME: command not found` counts like zsh's, and a raw read counts as a redo only when it comes after the local step, not earlier in the same request. Denied permissions, tests failing under `agentic-run`, status lines and errors merely quoted by a search are not charged.
- **Verified:** 5 new retro tests (the bash, permission-wait and same-request cases each failed on the first version) and 2 new trap cases fail on the old code and pass; on 59 real sessions (3 weeks, read-only) every remaining charge was checked by hand and was the tool's own failure; one false charge (an installer status line) was found that way and fixed.
- **Also:** "local tools used" counted searches that only name a tool (828 counted, 693 real runs on the same sessions), and the agent's own gate-then-act misses (a masked check gating `&& git commit`, 6 in 6 sessions) were not reported; both fixed, the gate finding checked by hand on real data after excluding heredoc text.
- **Commit:** this commit

## 2026-12-09 — token-retro reported errors that were only quoted

- Where: local-agent-tools · branch main · claude
- Scope: all-agents (the parser reads every harness's sessions the same way; seen in claude sessions)
- **Problem:** a retro of a review session reported 4 findings, 3 of them false. `sandbox_denials` (31% weight) came from test fixtures read with `sed` and from a `git diff`. `local_tool_errors` came from source code that `agentic-code symbol` printed, and `raw_test_build` from `make-demo` inside an `rg` pattern. A retro that blames the wrong thing teaches agents the wrong habit.
- **Cause:** since the first release, `denied`, the error classes and `raw_test_build` searched the whole command and up to 20,000 characters of output for a phrase anywhere in it. Displayed file text and real events looked the same. Sessions that work on the retro itself read exactly those strings, and the earlier costs work fixed the same class only for the new `own_failure`, not for the old detectors next to it. Unit fixtures held only real events, so nothing failed.
- **Fix:** output of commands that only display text (`cat`, `sed`, `rg`, `git diff/show/log`, `agentic-code`, `agentic-media pages/search`, read tools) counts only the reader's own complaint lines (`cat: /x: Operation not permitted`, `fatal:`). Other output skips `path:line:` hits, diff lines and numbered listings, but keeps a shell's own `zsh:1:` errors. A denial must read `...: Operation not permitted`. A test or build counts only as the command run (after `python -m`, `uv run`, `npx`, `./`), not as a word inside it. Kinds and subcommands ignore heredoc bodies.
- **Verified:** a unit test covering each false case and each real one (failed before, passes after), and a traps case `retro: errors only quoted`. `scripts/retro-diff.py --base HEAD --events` on 37 real sessions showed 26 findings removed and none added. Every changed call was checked by hand. Two mistakes of my own were caught this way before commit: a filter that hid `zsh:1:` errors, and heredoc stripping that made different scripts count as retries (+40). Full suite passes. Efficiency 9/9 at 633 and traps 12/16 at 2078 against origin/main, no regressions.
- **Commit:** this commit

## 2026-12-10 — token-retro: tool answers read as failures, parallel calls as redos, pipefail by name

- Where: local-agent-tools · branch review-fixes-codex · claude
- Scope: all-agents (the retro parses every harness; found by an adversarial review of the earlier fixes)
- **Problem:** four classifier errors. (1) `agentic-media text` returning a screenshot that says "No vision
  model" was charged as the tool failing; OCR or search text also raised `local_tool_errors`. (2) `cat build.log`
  showing `error: Operation not permitted` counted as a denial. (3) A local step and a whole read issued in
  one message were charged as `redone_raw`. (4) `# pipefail` in a comment hid a masked gate, `set -o pipefail`
  on an earlier line did not count, and a gate after `;` was never seen.
- **Cause:** failure patterns ran on the tool's whole output, content included; `error`/`fatal` were kept for
  every display command; redo order used result position, not the request; `pipefail` was a substring test
  on one line, anchored at line start.
- **Fix:** match failures on the tool's own report (JSON minus content keys; display commands minus quoted
  lines; other text whole, since `agentic-run` numbers the errors of what it ran); keep `error`/`fatal` only
  for `git`; skip calls from the same request; `masked_gate()` strips comments and heredocs and looks for
  `set ... pipefail` before the match. `retro-diff.py` now compares costs and per-call failures too.
- **Verified:** new direct classifier tests fail on f36e095 and pass; the earlier end-to-end tests had passed
  with these bugs because thresholds hid single calls. retro-diff on 37 real sessions: one rise, a real
  `... && pytest | tail -1 && git commit` after `;`. A first fix dropped a real `agentic-run` "Model absent"
  failure; retro-diff caught it and the text filter was narrowed. Full suite OK; efficiency 9/9 (633), traps
  12/16 (2078), no regressions.
- **Commit:** this commit

## 2026-12-10 — agentic-rules-bench: a case deleted with its rule passed

- Where: local-agent-tools · branch review-fixes-codex · claude
- Scope: all-agents (any repo that benchmarks its rules)
- **Problem:** removing a rule and its case from `rules-bench.json` in one change reported no regression.
- **Cause:** the working-tree case file scored both sides, so the case was absent from the base too.
- **Fix:** read the case file at the base with `git show` (fall back to the current one when the base has
  none or it does not parse) and score the base with it; `compare` then lists the case as removed.
- **Verified:** new test fails on the previous commit and passes; rules-bench suite OK.
- **Commit:** this commit

## 2026-12-10 — recognized page text could never be refreshed

- Where: local-agent-tools · branch review-fixes-codex · claude
- Scope: all-agents
- **Problem:** a page read once (say by the Tesseract fallback) kept that text forever; a better engine
  later could not replace it.
- **Cause:** `recognize_pdf` skipped every page already in `page_ocr`, with no option to redo it.
- **Fix:** `recognize --force` recognizes the selected low-text pages again and replaces their text.
- **Verified:** the recognize test swaps the fake engine's output and checks search finds the new text on
  page 2; it fails on the previous commit (`--force` unknown). Media suite OK.
- **Commit:** this commit

## 2026-12-14 — a sub-agent's model could hide restart advice

- Where: local-agent-tools · branch updated_tools · claude
- Scope: claude-only (sidechain records exist only in Claude Code session logs)
- **Problem:** a session on a 200K model with a sub-agent on a 1M model was judged against 1M, so a
  restart finding past ~120K never showed.
- **Cause:** sidechain sizes were left out of the context samples, but their model ids still went into the
  session's model set, and `model_window` takes the largest window in it.
- **Fix:** only main-session records add their model.
- **Verified:** `test_a_sidechain_model_does_not_widen_the_main_window` failed before (1,000,000 vs
  200,000) and passes after. No real local session has a sidechain-only model today, so findings on real
  data are unchanged. Found by an adversarial review.
- **Commit:** this commit

## 2026-12-14 — a trap could pass on a command that failed

- Where: local-agent-tools · branch updated_tools · claude
- Scope: all-agents (benchmark gate)
- **Problem:** a trap command that printed the expected facts and then exited nonzero counted as a pass.
- **Cause:** the shared `run` helper returned stdout and stderr only; `tool_error` caught only missing
  commands, options and formats.
- **Fix:** traps keep each command's exit status; `judge()` requires 0, or the status `EXPECTED_EXIT`
  names (guard 2, agentic-run 1).
- **Verified:** `test_a_case_fails_when_its_command_exits_with_the_wrong_status` fails on the old runner and
  passes now; the tool traps still pass 21 of 25 with the check on. Found by an adversarial review.
- **Commit:** this commit

## 2026-12-14 — an older yq 4 passed the identity check

- Where: local-agent-tools · branch updated_tools · claude
- Scope: all-agents
- **Problem:** any mikefarah yq counted as installed, but the YAML recipe passes
  `--yaml-fix-merge-anchor-to-spec`, which older yq 4 releases do not have.
- **Cause:** the catalog identity checked only `mikefarah` in `--version`.
- **Fix:** identity `contains` can list several terms; yq's reads `--help` and needs both `mikefarah` and the
  option. Probing the option avoids pinning a version number not verified here.
- **Verified:** `test_an_older_mikefarah_yq_without_the_merge_option_is_not_taken` fails on the old check and
  passes now; `toolbox.py doctor` still finds the installed yq 4.55.1. Found by an adversarial review.
- **Commit:** this commit

## 2026-12-14 — the notify test no longer checked the real AppleScript

- Where: local-agent-tools · branch updated_tools · claude
- Scope: all-agents (macOS)
- **Problem:** since the tests use a stand-in `osascript` (so they post nothing), a malformed notification
  script would have passed.
- **Cause:** the stand-in logged its arguments; nothing checked them as AppleScript.
- **Fix:** the stand-in records the script, and `test_the_notification_script_compiles` compiles it with
  `osacompile`, which checks the script without running it (skipped off macOS).
- **Verified:** with a closing quote removed from the script in `bin/agentic_ready.py` the test fails;
  restored, it passes. Found by an adversarial review.
- **Commit:** this commit

## 2026-12-14 — a rules test wrote the real Codex rules file

- Where: local-agent-tools · branch updated_tools · claude
- Scope: all-agents (any shell with `CODEX_HOME` or `GROK_HOME` set)
- **Problem:** with `CODEX_HOME` set in the shell, the full suite created the managed rules block in the
  real Codex rules file and failed `test_edit_between_preview_and_apply_is_never_overwritten`.
- **Cause:** `RulesTests` cleared the overrides only for subprocesses; the in-process `plan_rules` and
  `apply_rules` read `os.environ` through `harnesses.harness_home`.
- **Fix:** `RulesTests.setUp` clears every override the harness table names from `os.environ` for the test.
- **Verified:** with both overrides pointed at a decoy folder, the old test fails and writes `AGENTS.md`
  there; the new one passes and the folder stays empty. The file the earlier run created held only the
  managed block and was moved aside.
- **Commit:** this commit

## 2026-12-14 — diagram tests saw the real installed mmdc

- Where: local-agent-tools · branch updated_tools · claude
- Scope: all-agents
- **Problem:** once the diagrams profile was installed, `test_missing_renderer_gives_the_install_hint`
  failed (1 != 2), and the real-render test still skipped.
- **Cause:** the tool also looks for `mmdc` in the profile folder under the real home, which the test's
  narrowed PATH does not hide; the real-render test looked on PATH only.
- **Fix:** the tests run the check with a temporary HOME; the real-render test also finds the profile's
  `mmdc` and is opt-in (`AGENTIC_REAL_RENDER=1`), since it starts a headless Chrome. The broken-block trap
  expects exit 1.
- **Verified:** with the profile installed, the diagram tests pass (real render skipped by default, passing
  with `AGENTIC_REAL_RENDER=1`); the trap finds every fact and exits 1 as expected.
- **Commit:** this commit

## 2026-12-14 — a wrong exit status was read as a base tool error

- Where: local-agent-tools · branch updated_tools · claude
- Scope: all-agents (benchmark gate)
- **Problem:** `record.py traps --base origin/main` rejected the diagrams pass: on the base, reading the plan
  exits 0 where the check must exit 1, and the gate called that "failed only with a tool error".
- **Cause:** `judge()` put the exit mismatch in `error`, which `record.py` reserves for a missing command,
  option or format (no evidence either way).
- **Fix:** the mismatch goes in its own `exit` field; `error` holds only `tool_error` labels.
- **Verified:** the traps test asserts no `error` for a wrong exit; the gate passes, 22/26 vs 12/26 on the
  base, no regressions.
- **Commit:** this commit

## 2026-12-14 — savings benchmark crashed without ripgrep

- Where: local-agent-tools · branch main · claude
- Scope: all-agents (CI runner and any machine without `rg`)
- **Problem:** CI on main failed `test_every_task_keeps_its_facts_and_reads_less`: `FileNotFoundError: 'rg'`.
- **Cause:** the code-nav caller row and the yq row run `rg` for their "without" route but did not check for
  it, unlike the web and office rows.
- **Fix:** both rows are left out when `rg` is missing; the diff row, which needs only git, stays.
- **Verified:** `PATH=/usr/bin:/bin benchmarks/savings.py` exited 1 with the error before and runs now (12
  table lines vs 20 with rg); `tests.test_savings` OK; tool traps run to the end without rg.
- **Commit:** this commit

## 2026-12-15 — leak check missed a private commit email

- Where: local-agent-tools · branch main · claude
- Scope: all-agents (any repo where `agentic-leaks` runs before a commit)
- **Problem:** a commit made with a private `user.email` passed `agentic-leaks`, and the email went public on push.
- **Cause:** the scanner checked staged content, messages and history diffs, never the commit's author or
  committer email.
- **Fix:** the pre-commit run scans the author and committer email `git var` reports; `--history` adds each
  commit's `%ae`/`%ce`. Only the email, so a real author name is never blocked.
- **Verified:** new test failed before (`0 != 1`) and passes now, including the name look-alike;
  `agentic-leaks --history` on this repo stays clean.
- **Commit:** this commit

## 2026-12-15 — `agentic-ready --repair` left installed tools stale

- Where: local-agent-tools · branch main · claude
- Scope: all-agents (every machine that updates the repo and relies on `--repair`)
- **Problem:** after a repo update, `agentic-ready --repair` reported ready, but the installed `agentic_leaks.py`
  was still the old copy; only `./install.sh` refreshed it.
- **Cause:** the freshness check compared skills only, never the tool scripts the installer copies into the runtime.
- **Fix:** a `tools current` row compares each installed `bin/*.py` with the repo copy by hash; a difference
  triggers the existing reinstall repair.
- **Verified:** new test failed before (`KeyError: 'tools current'`) and passes; on the real install the row
  named the truly stale `agentic_ready.py`, and `--repair` after the commit refreshed it.
- **Commit:** this commit
