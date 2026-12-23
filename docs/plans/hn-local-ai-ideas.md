# Plan: ideas from Hacker News local AI threads

Branch: `hn-local-ai-ideas` from `origin/main` (1c0beff) · Started: 2026-12-21 · State: built; Mac checks in Results still open

## Goal
Turn what people running local AI and coding agents reported on Hacker News between 2026-10-21 and 2026-12-21 into
four small, measured changes that make local-agent-tools safer for agents and more reliable for local models, on any
harness. Each item says what it changes, why it helps, and the check that must pass before it is kept.

Non-goals: changing the default model stack (Qwen3.6-35B-A3B OptiQ text, Holo4-27B eyes) or reopening the model
hunt; a sandbox or firewall (the harness's job); any install that downloads weights or starts a service.

## How each change helps
| # | Change | What gets better | How we know |
| --- | --- | --- | --- |
| 1 | Key patterns for today's API keys | `agentic-leaks` (pre-commit hook where `install-hooks` was run, `--files`, `--history`) stops missing 7 common key families | tests with keys built at run time |
| 2 | `agentic-guard inspect DIR` (v1: what runs without an install step) | an agent or user learns, in one bounded call and before running anything, what a copied, zipped or cloned folder would execute on a git command or when an agent starts in it, and whether its code runs decoded payloads | fixture tests, a traps case, a typical JavaScript repo with a husky `prepare` script exits 0 |
| 3 | `agentic-usage secrets` | you learn which keys went to a cloud model in a past session, so you can rotate them | fixture sessions; no key text ever printed |
| 4 | `agentic-llm doctor --context N` | you know before a long local run whether its context fits the GPU memory budget, instead of finding out by swapping or crashing halfway (expected to save failed runs; not measured by this plan) | hybrid, dense and sliding-window config fixtures against hand-computed KV sizes; the old dense formula fails the hybrid fixture |
| 5 | Docs | agents pick the new commands from the router skill and rules block | hygiene and docs tests |

## Done when
- [x] Items 1-5 are committed one per commit, each with its own check passing.
- [x] Full test suite, `record.py efficiency` and `record.py traps` against `origin/main` pass with no regression.
- [x] README, router skill, rules block, CHANGELOG and `docs/BACKLOG.md` describe what shipped and its measured limits.

## Analysis

### Sources (HN item ids; full notes in the owner's private notes repo)
| Item | Points / comments | What it showed |
| --- | --- | --- |
| 50806994 | 516 / 431 (Dec 8) | "Local LLM development is here?": one real task done twice. Local Qwen4-35B-A3B: implementation 89 min, 10 corrections. Cloud model: 58 min, 4 corrections. The author says local generation speed was similar and the extra time was corrections ("worse in guessing what I really wanted"); the ~80% token saving from "cloud plans, local implements" is the author's projection. Comments: test, lint and review gates help small models self-correct; 50-100k context ceilings with repeated compaction on 32 GB GPUs. |
| 50808755 | comment | One user's llama.cpp server flags for 131k context on a 24 GB GPU, including an 8-bit KV cache (`--cache-type-k/v q8_0`, "roughly halves context memory"). |
| 50603845 | 786 / 321 (Nov 22) | A 96 GB Mac running out of memory halfway through a long context; coherence lost at 250-300k tokens. |
| 50380704 | 96 / 34 (Nov 5) | Stroq (264 stars, Apache-2.0, needs Node 22) audits agent sessions. A commenter was sent two repos with a hidden `eval()` and a git hook that an IDE agent missed; Stroq's `inspect` warns before opening a folder, and `sent` reports keys that reached other parties. |
| 50381045 | 5 / 5 (Nov 5) | Local model first, a cloud model when the local plan is weak. |

### What the repo does today (read at 1c0beff)
- `bin/agentic_guard.py` is a stdin hook only (`main()`, :135): it redirects large reads to local tools. It never
  looks at what a folder will run. No installed hook passes it arguments (`bin/agent_setup.py:598` installs the bare
  command), so an argument can safely select a CLI mode.
- `bin/agentic_leaks.py` scans staged changes, tracked files and history (`main()`, :196) and exits 2 outside a git
  repo. Its `token` pattern (:39) covers `ghp_`, `github_pat_`, `sk-` + 32 alphanumerics, `xox[abp]-` and `AKIA`.
  Checked 2026-12-21 with keys built in Python: it misses Anthropic `sk-ant-api03-…`, OpenAI `sk-proj-…`, Google
  `AIza…`, Stripe `sk_live_…`, Hugging Face `hf_…`, GitLab `glpat-…` and Slack `xoxe-…`.
- `bin/agentic_usage.py` already streams Claude, Codex and Grok session JSONL (`records()` :28, `claude_sessions()`
  :43, `codex_sessions()` :75, `grok_sessions()` :107; default folders :1547-1553) for token counts. Nothing reads
  the text of those sessions for secrets.
- `agentic-llm doctor` (`bin/llm.py:117`) reports availability and RAM tier, not whether a context fits. The learn
  guide's browser calculator (`docs/learn/learn.js:127`) uses 2 x layers x KV heads x head dim x context x sequences
  x bits / 8, which ignores hybrid and sliding-window layers and quantization overhead.

### Risks
- R1: a new key pattern fires on text that is not a key (docs, fixtures, near misses).
- R2: session files change shape between harness versions, or a field the scan reads is missing.
- R3: `inspect` flags ordinary repos (husky `prepare`, pytest `conftest.py`), so users learn to ignore it.
- R4: a memory estimate that is mostly weights hides a wrong KV formula (23 GB weights vs ~0.64 GB FP16 KV at 32k for
  the default model: 10 of 40 layers hold a KV cache).
- R5: adding a CLI mode to `agentic-guard` breaks its stdin hook mode.

## Decisions
| Question | Answer | By |
| --- | --- | --- |
| Where the pre-open check lives | `agentic-guard inspect DIR`; an argument selects the CLI, stdin hook mode is unchanged | default (one launcher already installed; same "before the agent acts" job) |
| Where the session scan lives | `agentic-usage secrets`: it already parses sessions and works outside a git repo; it imports item 1's patterns | default |
| Adopt Stroq instead | No: Node 22 and a full policy engine; we need two stdlib checks | default |
| Local implementation route ("cloud plans, local implements") | Its own plan, `docs/plans/local-implement.md`, written when the owner confirms the decision rule (see Left for later) | default (it is larger than items 1-4 together and needs an owner decision) |
| Build order | 1 key patterns, 2 session secrets (needs 1), 3 inspect (runs only), 4 context estimator, 5 docs | owner's reviewer, accepted |
| `inspect` scope | v1 reports only what runs without an install or trust step, plus code that runs decoded payloads; install scripts, `.envrc`, VS Code tasks, `conftest.py` and long base64 move to Left for later | owner's reviewer, accepted (R3) |
| `secrets --since` | a date (YYYY-MM-DD) like every other `agentic-usage` subcommand; default 30 days ago | owner's reviewer, accepted |
| `--context` KV bits | 16-bit unless `--kv-bits`; a shipped `kv_config.json` is reported only, because plain mlx-lm 0.32 does not apply it | owner's agent's Mac measurement |
| Key shapes | lengths and suffixes from gitleaks' rules (MIT), ended by `(?![\w-])` | owner's reviewer, accepted |
| Plan check | `python3 <branch-loop skill>/scripts/plan_check.py docs/plans/hn-local-ai-ideas.md` passes (exit 0, 2026-12-21, on the cloud host after the owner's skills were linked) | default |

## Review
A separate agent reviewed the first draft against the code at 1c0beff. Fixed from it: two wrong line references;
how new key patterns must end; `.git/config` command keys and more install and agent-start vectors for item 2; exit
rules that avoid firing on every JavaScript repo; item 3's overstated premise and local sessions; item 4's memory
budget (Metal working set, recurrent and sliding-window state, quantization overhead, peak memory); a misread of the
89 vs 58 minute source; overclaims in the table; item 5 (local implementation) moved to its own plan. All findings
were accepted; none rejected. Second review, by the owner's agent on the Mac (2026-12-21), with every "today" claim re-run at HEAD: accepted:
key shapes from gitleaks (it catches 8 of 9 synthetic keys and misses Anthropic's), `inspect` narrowed to what runs
with decoded-payload code now exiting 1, `alias.*` with `!`, `includeIf.*.path`, `diff.external`, `core.askPass`
added; argv parsed before stdin; `--since` as a date; Grok text from `chat_history.jsonl`; KV fields under
`text_config`, OptiQ's `kv_config.json`, mlx-lm's quantized-KV start (5000 tokens); the budget from
`max_recommended_working_set_size`; the 15%-of-total Mac check replaced by KV-only checks (R4); risks R1-R5 added.
Adjusted: the reviewer's "prefer Claude api-request lines" is not built: no such lines were available to test
here, so the scan reads message content only and names that limit. Rejected: none.
Third review, the owner's agent cross-checking PR #12 on the Mac (2026-12-21), all accepted: the traps case read the
terminal under base tools (now given empty stdin); `inspect` followed a `.git` link out of the folder and crashed, and
missed a hook that is a link (both fixed and tested); the context estimate grew 0.22 GiB from 32k to 64k where peak
memory grew 2.69 GiB (now counts one prefill chunk's attention and assumes 16-bit KV, since plain mlx-lm ignores
`kv_config.json`); a key header alone counted as a private key in `secrets` (now needs the key body); minified files
gave a false positive (now skipped and counted); `inspect --help` exited 2; Stripe `_prod_` keys were missed. The
Slack `xoxe.xoxp-` token it named is already found by the older `xoxp-` rule.

## Items (one commit each)
1. **Key patterns.** Add to `PATTERNS['token']` in `bin/agentic_leaks.py`, with gitleaks' lengths and suffixes:
   `sk-ant-(api03|admin01)-` + 93 + `AA`; `sk-(proj|svcacct|admin)-` + 58-74 + `T3BlbkFJ` + 58-74; `AIza` + 35;
   `(sk|rk)_live_` + 10-99; `hf_` + 34 letters; `glpat-` + 20, and the routable `glpat-…` + `.` + 9; `xoxe-` digit `-`
   + 146. Each ends with `(?![\w-])`. Findings still print the rule, never the text. Why: the commit check is the last
   stop before a key is public, and the keys agents handle most today pass it. Check: `tests.test_agentic_leaks`
   builds each key at run time (no key text in the repo): before a quote, at end of line, inside JSON, a URL and a
   `.env` line, one ending in `-`, and a one-character-short near miss for each (R1); `agentic-leaks --files` on this
   repo stays clean.
2. **`agentic-usage secrets [--since YYYY-MM-DD] [--cwd DIR] [--harness …] [--json]`.** Default since: 30 days ago.
   Reads only what is sent to the model: Claude `message.content` (text, tool inputs, tool results) of user and
   assistant lines, Codex message, function-call and function-output payloads, Grok `*/*/chat_history.jsonl`
   content, tool calls and results. Not Claude `toolUseResult` copies, snapshots or summaries. Matches item 1's
   patterns and private keys; prints harness, session id, date, file and line, where (user, assistant, tool input,
   tool result) and the rule, never the value, with "rotate this key" advice. A session whose models are all
   non-cloud ids is marked "local model" and does not set the exit code; others exit 1. Why: a key in the message
   content of a session sent to a cloud endpoint was very likely sent to the provider, and today nothing tells you.
   Check: tests with Claude, Codex and Grok fixture JSONL: a key in each sent place is found, one in each unsent field
   is not, a local-model session is marked and exits 0, a malformed line is skipped (R2), and no key text reaches
   stdout or stderr. Known limits: a key wrapped across a line break in pasted text; images; request bodies stored
   outside message content.
3. **`agentic-guard inspect DIR [--json]`** (v1). Lists, with file:line, what would run without an install or trust
   step. Exit 1 on any finding, 0 when clean, 2 on a usage error:
   - git, in a copied or zipped folder (a clone copies none of these): executable non-`*.sample` files in
     `.git/hooks/` and in the `core.hooksPath` directory; command-valued keys in `.git/config` and `config.worktree`
     (`core.fsmonitor`, `core.sshCommand`, `core.pager`, `core.editor`, `core.askPass`, `diff.external`,
     `filter.*.clean|smudge|process`, `diff.*.textconv`, `credential.helper`, `gpg.program`, `gpg.*.program`,
     `alias.*` starting with `!`), following `include.path` and `includeIf.*.path` only inside DIR;
   - agent start: `hooks`, `statusLine` and `apiKeyHelper` in `.claude/settings.json` and `.claude/settings.local.json`;
     `hooks` and `mcpServers` in `.gemini/settings.json`; servers with a `command` in `.mcp.json`, `.cursor/mcp.json`
     and `.vscode/mcp.json`; `.devcontainer` `initializeCommand` (runs on the host); hidden Unicode (bidirectional or
     tag characters) in `AGENTS.md`, `CLAUDE.md`, `.cursorrules` and `.claude/commands|skills`;
   - decoded payloads: `eval`, `exec`, `Function` or `child_process` on the same line as base64, hex or char-code
     decoding, in source files (skips `node_modules`, `.git`, vendored folders; files over 1 MB).
   Stdlib, Python 3.9, no network; never runs, imports or sources anything from DIR; does not follow symlinks out of
   DIR; bounded output. The command line is parsed before stdin, so hook mode (no arguments) is unchanged. Why: in one
   call, before anything runs, the user or agent learns whether a folder they were sent will execute code on its own,
   on any harness. Check: `tests.test_agentic_guard` on a fixture with one of each finding, a clean repo, and a
   typical JavaScript repo with a husky `prepare` script and a `conftest.py` (exit 0, R3); hook-mode tests unchanged
   plus one hook call with no arguments (R5); a "sent folder" case in `benchmarks/traps/run.py`.
4. **`agentic-llm doctor --context N [--model ID|PATH] [--kv-bits 16|8|4]`.** From the snapshot's `config.json`
   (fields under `text_config` when present), `kv_config.json` (OptiQ's per-layer KV bits) and the weights size
   (`model.safetensors.index.json` `total_size`, else file sizes) it estimates: weights; KV cache of full-attention
   layers; sliding-window layers at most their window; the fixed state of linear-attention layers; quantized KV at
   bits + 0.5 per element (group scales and biases at group size 64), applied only past mlx-lm's quantized-KV start
   (5000 tokens). Prefill working memory is not counted (stated in the output). The budget is Metal's
   `max_recommended_working_set_size` when MLX is importable (on Linux or without MLX: 75% of RAM, marked as a
   guess). Prints each part, "fits" or "does not fit", and the largest context that fits; exit 1 when it does not
   fit. The learn page calculator is unchanged; the CLI says it extends it. Why: a long local run that swaps or dies
   halfway wastes the run and sends the work back to the cloud; this answers before starting. Check: unit tests with
   a hybrid fixture shaped like the default model (40 layers, 10 full-attention, 2 KV heads, head dim 256: FP16 KV at
   32,768 tokens is 640 MiB, and 64k minus 32k is another 640 MiB, which the old dense formula gets 4x wrong, R4),
   a dense and a sliding-window fixture, `kv_config.json` bits, and a missing-model error. Peak memory on the Mac is
   a one-off note in Results, not a gate.
5. **Docs** for what shipped: README command table, router skill recipes ("before opening a folder you were sent",
   "did a key reach a cloud model", "will this context fit"), `rules/local-agent-tools.md`, CHANGELOG,
   `docs/BACKLOG.md`. Check: `tests.test_public_hygiene` (no new findings), `tests.test_learn_docs` where touched;
   each `--help` matches what the docs name.

## Variant paths
| Item | Path | Test or observation |
| --- | --- | --- |
| 1 | R1: key before a quote, at end of line, inside JSON, a URL, a `.env` line, ending in `-`; one character short | `test_current_api_key_families_are_tokens_and_near_misses_are_not` (fails on the old pattern: every family missed); `agentic-leaks --files` on this repo: same 6 host-only findings as before |
| 2 | R2: malformed JSONL line; missing `message`; key in `toolUseResult` only; Grok and Codex shapes; local-model session | `SecretsTests.test_finds_keys_in_sent_content_only_with_place_and_rule` (a bad line, a `toolUseResult`-only key, an image block and a Codex `event_msg` copy are not reported; Claude, Codex, Grok and a local session are); `test_no_logs_or_no_keys_is_a_clean_exit` |
| 2 | a private-key header alone vs a header with its body | `test_finds_keys_in_sent_content_only_with_place_and_rule` (session k1: header in the user message not reported, header and body reported) |
| 2 | no key text in stdout or stderr, also with `--json`; `--since` and `--cwd` | `run_secrets` asserts on every call; `test_since_and_cwd_filter_and_text_names_the_rotation`; a 200 MB generated log scanned in 5.9 s on the cloud host |
| 3 | R3: husky `prepare` and `conftest.py` only: exit 0 | `InspectTests.test_ordinary_repos_are_clean`; 10 popular repos (express, requests, flask, axios, got, husky, fastapi, MCP servers, vscode-remote-try-node, prettier): 9 clean, 1 true finding (a `SessionStart` hook in the MCP servers repo) |
| 3 | R5: hook mode with no arguments still reads stdin and answers as before | `InspectTests.test_hook_mode_without_arguments_still_reads_stdin` and the 12 existing `GuardTests` unchanged |
| 3 | `.git` linked out of DIR; a hook that is a link inside or outside DIR; minified files; `--help` | `test_symlinked_git_folder_and_hooks`, `test_minified_files_are_skipped_and_counted_and_help_works` |
| 3 | traps case with an open terminal under base tools | `record.py traps --base origin/main` with stdin held open by a pipe: before the fix the base side timed out and exited 2; after it, 16/24 against 15/24 |
| 3 | symlink out of DIR; `include.path` outside DIR; invalid JSON settings; not a git folder | `test_links_out_of_the_folder_bad_json_and_odd_git_layouts` (also a `.git` file pointing out and a bare repo); `test_every_auto_run_vector_is_listed_and_nothing_runs` (a marker file proves nothing ran); traps case `guard: sent folder` |
| 4 | R4: hybrid fixture KV at 32k and 64k-32k against hand numbers; dense and sliding-window fixtures; `kv_config.json` bits | `tests.test_llm_context` (640 MiB at 32k and +640 MiB to 64k; quantized 4-bit with group overhead and the 5000-token start; dense, sliding-window and interval configs; largest fit at the exact edge) |
| 4 | Mac measurement: 32k and 64k peak memory and their difference | `test_prefill_scores_and_the_mac_measurement` (24.80 and 27.49 GiB within 2%, +2.69 GiB within 5%; the KV-only estimate it replaces grew 0.22 GiB); fixture checked against the default model's published config (16 query heads, 2 KV heads of 256, 30 linear and 10 full-attention layers) |
| 4 | model not downloaded; config without KV fields | `test_snapshot_fit_largest_context_and_missing_model`, `test_cli_prints_json_with_a_summary_and_exits_on_the_fit`, `test_dense_and_sliding_window_configs` (ValueError) |

`python3 <skill>/scripts/plan_check.py docs/plans/hn-local-ai-ideas.md` must pass before each item commit.

## Status
- [x] 1 Key patterns
- [x] 2 agentic-usage secrets
- [x] 3 agentic-guard inspect (v1)
- [x] 4 agentic-llm doctor --context
- [x] 5 Docs

## Results
Checked 2026-12-21 on the cloud host (Linux, Python 3.12 venv; no MLX, no session logs, no OCR):
- Done when 1, items committed one per commit: b3be547 (keys), 20764f5 (secrets), 9559f39 (inspect),
  8485355 (context fit), d724e66 (docs); each item's own tests listed in Variant paths pass.
- Done when 2: full suite 700 tests, the same 6 host-only failures as `origin/main` and nothing new (base 686 tests:
  `test_native` needs macOS, `test_public_hygiene` reads this host's home folder in `tests/pdf_fixture.py:29`,
  `test_search_bench` needs full history, plus three tools missing here). `record.py efficiency --base origin/main`:
  10/10, 1,438 tokens, same as base, no regressions. `record.py traps --base origin/main`: 16/24 against 15/24, the
  new `guard: sent folder` case passes, no regressions (the other 8 need OCR, media or ast-grep, missing here).
- Done when 3: README, router skill, rules block (one row), `references/code.md`, `local-llm` skill, catalog,
  CHANGELOG and `docs/BACKLOG.md` updated.
- `inspect` on ten popular repositories: nine clean; the MCP servers repository has a real Claude Code
  `SessionStart` hook. On a security tool's repository it lists 15 lines that run decoded payloads; they are that
  tool's own test vectors, which is what the check is meant to show.
- CI on the PR (macOS runner): 704 tests OK; efficiency 10/10 same as base; traps 21/22 against 20/22. The search
  suite flagged two things. (1) One history case (6786aff, "Guard bulky reads across supported agent hooks") lost
  its target from the top 5, because the new inspect functions lived in `agentic_guard.py` and matched "guard" and
  "hooks". Fixed by moving inspect into `bin/folder_inspect.py`, which the guard loads only for the CLI, so the read
  hook that runs before every file read loads no extra code: the suite is back to 40/51, as on main. (2) 11 cases
  print 2-33 more tokens: the suite searches the live `bin/` and `scripts/`, so any added definition changes what
  ranks 6-10 and the match counts in the header (case 2873eac: only results 6-10 and the header differ). The tool
  did not change; owner decision on pinning the search corpus is in Left for later.
- On the owner's Mac (their agent, 2026-12-21): full suite on the branch with only a lock collision from parallel
  runs failing (passes alone); efficiency 10/10, 1,438 tokens as on main; traps 27/27 against 26/27;
  `check-fresh-install.sh --like-new-mac` passes; all `bin/` files import on Python 3.9; hook mode unchanged on three
  events. `doctor --context` there: budget 51.84 GiB from Metal's recommended working set. mlx-lm 0.32.0 with FP16
  KV: peak 24.80 GiB at 32k, 27.49 GiB at 64k. `secrets --since 2026-11-21`: 166 files in 4 s, one real token found
  (the owner was told to rotate it), two header-only private-key false positives (fixed), one AWS key id inside a
  presigned URL. `inspect` over 10 local repos: findings real except one minified file (fixed).
- 8-bit KV, measured 2026-12-24 on a 64 GB Mac: default model, mlx-lm 0.32.0, mlx 0.32.4, `kv_bits=8`, group size 64,
  quantized from token 5000, peak from `mx.get_peak_memory()`. Both 8-bit lengths were run twice with the same peak; the
  16-bit run repeats the earlier measurement as a control. The estimate is within 1.2%, so the code stays as it is.

  | Context | KV bits | Estimate | Measured peak | Gap |
  | --- | --- | --- | --- | --- |
  | 32,768 | 16 (control) | 24.59 GiB | 24.80 GiB | -0.8% |
  | 32,768 | 8 | 24.29 GiB | 24.52 GiB | -0.9% |
  | 65,536 | 8 | 26.63 GiB | 26.95 GiB | -1.2% |

  8-bit KV saves 0.28 GiB at 32k and 0.54 GiB at 64k (against the earlier 27.49 GiB) on this model: only 10 of its 40
  layers hold a KV cache.
- Not verified here: the Metal budget from `mx.device_info()` and peak memory of the default model at 32k and 64k
  (needs the Mac); `secrets` on real Claude, Codex and Grok logs (none on this host; fixtures follow the shapes the
  existing parsers read); whether each agent asks for workspace trust before running project hooks or MCP servers.

## Left for later
- **Search suite corpus** (owner's decision): `benchmarks/search/run.py` searches the live tree, so any PR that adds
  code to `bin/` or `scripts/` can raise its tokens without a change to `agentic-code search`. Proposed: search a
  snapshot of `bin/` and `scripts/` at `cases.json`'s `generated_at` commit, in its own commit, so the suite measures
  the tool. It changes an evaluator, so it waits for the owner.
- **`inspect` install and trust vectors** (npm lifecycle scripts incl. `prepublish`, `.yarnrc.yml` `yarnPath`,
  `.pnpmfile.cjs`, `.npmrc`, `binding.gyp`, `setup.py`, in-tree build backends, `conftest.py`, stdlib-shadowing files,
  `.envrc`, VS Code `folderOpen` tasks, long base64): add when a real sent-repo case shows up in field reports
  (IMPROVE.md inputs 1-3); they fire on most ordinary repos (R3).
- **Local implementation route** (HN 50806994, 50381045): a `record.py implement` suite (a new model suite kind next
  to `traps-model`) to decide whether spec'd single-function edits can move from the cloud to the local model. Its
  own plan, `docs/plans/local-implement.md`, must settle: at least 20 cases from commits whose test fails at the parent
  and passes at the commit, excluding functions new at the parent; the model gets the parent file, its imports, the
  commit subject and the failing test within a fixed token budget; answers as a unified diff, so "files touched
  outside the target" can fail; sampling temperature and seed recorded so two runs differ for a reason; stdlib unit
  tests only; a runner check in CI (reference answer passes every case, empty answer fails every case). Owner decision
  needed: the pass rate that moves the route in `skills/local-llm/SKILL.md:66` (suggested: at least 80% within 3
  tries on both runs, with no write outside the target). The sidekick's `optiq serve` says it speaks the Anthropic
  API (`scripts/local-sidekick.sh:10`), so Claude Code through `ANTHROPIC_BASE_URL` is a harness variant to check on
  the Mac first.
- **Overnight queue** for bounded `generate` and `ask` jobs on power and idle (HN 50806994, 50446520): when a real
  list of overnight jobs exists.
- **Remote access recipe** over Tailscale, bound to the tailnet address with a token, never 0.0.0.0 (HN 50561508):
  only if the owner wants it; `LOCAL_LLM_ALLOW_REMOTE=1` is today's opt-in.
- **8-bit KV cache** on the GGUF route (HN 50808755): a promotion candidate under the benchmark rule
  (`record.py compare`, two runs a side), never a default change by itself.
- Skipped: new models named in the threads (model hunt closed), browser agents (the UI suite covers it), sandboxes and
  agent firewalls (harness scope), speech models (already in `docs/BACKLOG.md`).
