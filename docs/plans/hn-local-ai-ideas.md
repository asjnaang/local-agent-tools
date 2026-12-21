# Plan: ideas from Hacker News local AI threads

Branch: `hn-local-ai-ideas` from `origin/main` (1c0beff) · Started: 2026-12-21 · State: plan only, nothing built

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
| 2 | `agentic-guard inspect DIR` | an agent or user learns, in one bounded call and before running anything, what a copied, zipped or cloned folder would execute on a git command, agent start, install or open | fixture tests, a traps case, a false-positive count on popular clean repos; tokens compared with a manual audit of the same files |
| 3 | `agentic-usage secrets` | you learn which keys went to a cloud model in a past session, so you can rotate them | fixture sessions; no key text ever printed |
| 4 | `agentic-llm doctor --context N` | you know before a long local run whether its context fits the GPU memory budget, instead of finding out by swapping or crashing halfway (expected to save failed runs; not measured by this plan) | estimate vs peak memory measured on the Mac |
| 5 | Docs | agents pick the new commands from the router skill and rules block | hygiene and docs tests |

## Done when
- [ ] Items 1-5 are committed one per commit, each with its own check passing.
- [ ] Full test suite, `record.py efficiency` and `record.py traps` against `origin/main` pass with no regression.
- [ ] README, router skill, rules block, CHANGELOG and `docs/BACKLOG.md` describe what shipped and its measured limits.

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

## Decisions
| Question | Answer | By |
| --- | --- | --- |
| Where the pre-open check lives | `agentic-guard inspect DIR`; an argument selects the CLI, stdin hook mode is unchanged | default (one launcher already installed; same "before the agent acts" job) |
| Where the session scan lives | `agentic-usage secrets`: it already parses sessions and works outside a git repo; it imports item 1's patterns | default |
| Adopt Stroq instead | No: Node 22 and a full policy engine; we need two stdlib checks | default |
| Local implementation route ("cloud plans, local implements") | Its own plan, `docs/plans/local-implement.md`, written when the owner confirms the decision rule (see Left for later) | default (it is larger than items 1-4 together and needs an owner decision) |
| Plan check | `python3 <branch-loop skill>/scripts/plan_check.py docs/plans/hn-local-ai-ideas.md` passes (exit 0, 2026-12-21, on the cloud host after the owner's skills were linked) | default |

## Review
A separate agent reviewed the first draft against the code at 1c0beff. Fixed from it: two wrong line references;
how new key patterns must end; `.git/config` command keys and more install and agent-start vectors for item 2; exit
rules that avoid firing on every JavaScript repo; item 3's overstated premise and local sessions; item 4's memory
budget (Metal working set, recurrent and sliding-window state, quantization overhead, peak memory); a misread of the
89 vs 58 minute source; overclaims in the table; item 5 (local implementation) moved to its own plan. All findings
were accepted; none rejected. A second review by another agent is requested by the owner before building.

## Items (one commit each)
1. **Key patterns.** Add these shapes to `PATTERNS['token']` in `bin/agentic_leaks.py`: `sk-ant-(api03|admin01)-…`,
   `sk-(proj|svcacct|admin)-…`, `AIza` + 35, `(sk|rk)_live_…`, `hf_…`, `glpat-…`, `xoxe-…`. End each new alternative
   with `(?![A-Za-z0-9_-])`, not `\b`, because these keys can end in `-` or `_` and `\b` then fails before a quote.
   Findings still print the rule, never the text. Why: the commit check is the last stop before a key is public, and
   the keys agents handle most today pass it. Check: `tests.test_agentic_leaks` builds each key at run time (no key
   text in the repo), including one ending in `-` before a quote, inside JSON, a URL and a `.env` line, and a
   too-short near miss; existing tests, `tests.test_public_hygiene` and `agentic-leaks --files` on this repo stay clean.
2. **`agentic-guard inspect DIR`.** Lists, with file:line, a kind and a severity, what the folder would execute.
   Severity `runs` (exit 1):
   - on any git command in a copied or zipped folder (a clone copies none of these): executable non-`*.sample`
     files in `.git/hooks/` and in the `core.hooksPath` directory; command-valued keys in `.git/config` and
     `config.worktree` (`core.fsmonitor`, `core.sshCommand`, `core.pager`, `core.editor`, `filter.*.clean|smudge|process`,
     `diff.*.textconv`, `credential.helper`, `gpg.program`), following `include.path` only inside DIR;
   - when an agent starts in the folder: `hooks`, `statusLine` and `apiKeyHelper` in `.claude/settings.json` and
     `.claude/settings.local.json`; `hooks` and `mcpServers` in `.gemini/settings.json`; command servers in `.mcp.json`,
     `.cursor/mcp.json` and `.vscode/mcp.json`; `.devcontainer` `initializeCommand` (runs on the host).
   Severity `install` (reported, exit unchanged): `package.json` `preinstall`, `install`, `postinstall`, `prepare`;
   `.yarnrc.yml` `yarnPath`; `.pnpmfile.cjs`; `.npmrc` `node-options` and `script-shell`; `binding.gyp`; `setup.py`;
   an in-tree build backend (`backend-path` in `pyproject.toml`); `conftest.py`; top-level files named like standard
   library modules (`json.py`, which run on `python -c` or `-m` from that folder); devcontainer `postCreateCommand`
   and `postStartCommand`.
   Severity `after-trust` (reported): `.envrc` (needs `direnv allow`); `.vscode/tasks.json` tasks with
   `runOn: folderOpen` (need Workspace Trust and allowed automatic tasks).
   Severity `suspicious` (reported, never changes the exit code): `eval`, `exec`, `new Function` or `child_process`
   fed by base64 or hex decoding; base64 string literals over 500 characters in source files; hidden Unicode
   (bidirectional or tag characters) in `AGENTS.md`, `CLAUDE.md`, `.cursorrules` and `.claude/commands|skills`, the
   route for hidden instructions to an agent.
   Stdlib, Python 3.9, no network; never runs, imports or sources anything from DIR; does not follow symlinks out of
   DIR; bounded text or `--json`. Why: in one call, before anything runs, the user or agent learns whether a folder
   they were sent will execute code on its own, on any harness, without opening each file. Check:
   `tests.test_agentic_guard` on a fixture with one of each kind and on a clean repo (no findings), hook-mode tests
   unchanged; a "sent repo" case in `benchmarks/traps/run.py`; a false-positive count recorded for about 10 popular
   clean repos (the `install` findings expected, no `runs` findings); an efficiency case comparing `inspect` output
   with a manual audit that reads the same candidate files.
3. **`agentic-usage secrets [--since DAYS] [--cwd DIR]`.** Default `--since 30`. Streams the session files and
   matches item 1's patterns and private keys only in the content that is sent to the model: user and assistant
   message content, tool inputs and tool results inside messages; not raw `toolUseResult` copies, file-history
   snapshots or summaries. Prints harness, session id, date, JSONL line, where it appeared and the rule, never the
   value, with "rotate this key" advice; a session whose model or base URL is loopback is labelled "local, not sent";
   exit 1 on a finding in a sent session. Why: a key in message content of a session sent to a cloud endpoint was very
   likely sent to the provider, and today nothing tells you. Check: tests with Claude, Codex and Grok fixture JSONL, a
   key in each sent place and in each unsent field (only the sent ones reported), a local session, an assertion that
   no key text reaches stdout or stderr, and a 200 MB generated fixture under 30 s. Known limit: a key wrapped across a
   line break in pasted text is missed.
4. **`agentic-llm doctor --context N [--model ID] [--kv-bits 16|8|4]`.** From the model's `config.json` in the HF
   cache and its snapshot it estimates, for context N: weights; KV cache of full-attention layers (sliding-window
   layers in `layer_types` hold at most their window); the fixed recurrent state of linear-attention layers; a
   quantized KV cache at about 8.5 or 4.5 bits per element (group scales and biases at group size 64); the MTP head
   where the model ships one; and prefill working memory for one `prefill_step_size` chunk. It compares the total with
   the GPU budget, Metal's recommended working-set size (lower than RAM by default; `iogpu.wired_limit_mb` when set),
   not with free RAM, and prints each part, "fits" or "does not fit", and the largest context that fits. The learn
   page calculator is left as is and the CLI says it extends it. Why: a long local run that swaps or dies halfway
   wastes the run and sends the work back to the cloud; this answers before starting. Check: unit tests with dense,
   hybrid (linear plus full attention) and sliding-window config fixtures against hand-computed numbers; on the Mac,
   the estimate against peak memory (`mx.get_peak_memory()`, not RSS) for the default model at 32k and 64k context,
   within 15%.
5. **Docs** for items 1-4 only: README command table, router skill recipes ("before opening a folder you were sent",
   "did a key reach a cloud model", "will this context fit"), `rules/local-agent-tools.md`, CHANGELOG,
   `docs/BACKLOG.md`. Check: `tests.test_public_hygiene`, `tests.test_learn_docs` where touched; each `--help` matches
   what the docs name.

## Variant paths
| Item | Path | Test or observation |
| --- | --- | --- |
| 1 | key at end of line, before a quote, inside a URL, JSON string, `.env` line; a near miss | finding / no finding |
| 2 | symlink pointing outside DIR; unreadable file; huge minified file; `include.path` outside DIR | not followed; reported and skipped; bounded time; not followed, reported |
| 2 | invalid `package.json` or `settings.json` | reported unreadable, rest still checked |
| 2 | DIR is not a git repo, or is a bare repo | no git section / bare config still checked |
| 3 | malformed JSONL line; key in an unsent field; local session | skipped; not reported; labelled local |
| 4 | model not downloaded; config without KV fields; MoE config | clear error; clear error; experts do not change KV |

`python3 <skill>/scripts/plan_check.py docs/plans/hn-local-ai-ideas.md` must pass before each item commit.

## Status
- [ ] 1 Key patterns
- [ ] 2 agentic-guard inspect
- [ ] 3 agentic-usage secrets
- [ ] 4 agentic-llm doctor --context
- [ ] 5 Docs

## Results
None yet.

## Left for later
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
