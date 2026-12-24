# Plan: smart search

Branch: `smart-search` from `origin/ui-suite-on-main` (9cbda1a) · Started: 2026-12-21

## Goal
Let an agent find the code for a described behaviour ("where do we refuse a model server that isn't local?") in one
call that returns a few ranked definitions, instead of grepping the words and reading long output. Measure it on
queries nobody wrote for it, and add meaning-based (embedding) search only if it beats keyword search there.

Non-goals: changing the default model stack;
an MCP server (a CLI has no per-turn tool cost); any install that downloads weights or starts a service.

## Done when
- [x] `benchmarks/search` holds blind cases taken from this repo's own commit history plus hand-written traps, and
      `python3 benchmarks/record.py search --base origin/ui-suite-on-main` runs it with no regression. Against
      `origin/main` it reports 3 history cases as "passes now, but the reference skipped it": their target functions
      were added on ui-suite-on-main, so they do not exist on main yet. That clears once ui-suite-on-main merges.
- [x] `agentic-code search QUERY [PATH ...]` returns at most `--limit` ranked definitions with path, line range and
      one matching line; exit 0 found, 1 no match, 2 error; runs on the system `python3` (3.9) with no new dependency.
- [x] On the search suite it finds a target in its top 5 for clearly more cases than the `rg` words route, with fewer
      tokens; both name traps put the definition first. Meaning traps are reported; they are expected to need item 4.
- [x] Embedding fusion is either measured better than keyword search on the same suite (two runs, no case lost) and
      shipped as opt-in, or left for later with the exact command to run on the Mac.
- [x] `agentic-media websearch QUERY` returns a short, de-duplicated result list from a local SearXNG, with failed
      engines named and a clear setup error when SearXNG is not running or JSON is off; measured on a fixture.
- [x] A research recipe: every quote a summary leans on is checked word for word against the page it cites, and
      copies of one text count as one source; tested on saved pages.
- [x] Full test suite, `record.py efficiency` and `record.py traps` against `origin/ui-suite-on-main` pass with no regression.
- [x] README, router skill, CHANGELOG and BACKLOG describe the command and the measured result.

## Analysis
Research behind this branch (projects, stars, licences, what was ruled out), in summary: qmd (32k stars, MIT) shows keyword + vector + rank fusion working for local docs;
SearXNG is the backend for local web search; the rest were apps, cloud-key tools or stale.

What the repo does today:
- Code lookup is by name: `outline`, `symbol`, `refs` (`bin/agentic_code.py:187`, `:256`, `:408`). Nothing ranks
  code by a description.
- Document search is SQLite FTS5 `bm25()` over pages (`bin/media_pdf.py:42`, `:122`); README says "keyword OR, not
  semantic".
- Reading code is ~50% of recorded tokens; web search/fetch is ~4% but the costliest per call
  (`docs/plans/tool-sweep.md:20-23`). Backlog item 12 (`docs/BACKLOG.md:14`) measured Qwen3-Embedding-0.6B at 8/8
  top-5 against `rg` 2-4/8 on concept queries, flagged as biased (queries written knowing the targets).
- `agentic-code` runs under the system `python3` (installed launcher execs `sys.executable`), so it must stay 3.9
  compatible and must not assume SQLite FTS5 is compiled in.
- Reuse: `outline()` (`bin/agentic_code.py:187`) gives definitions with line ranges for Python (ast), ast-grep
  languages and a heuristic fallback; `SKIP_DIRS` and the `rg` file walk in `mentioning_files` (`:208`);
  traps-style result rows `[{name, ok, tokens, skipped}]` that `record.py tool_result` already reads
  (`benchmarks/record.py:166`).

Measured before building (throwaway scripts, 2026-12-21, this tree):
- Blind cases: 45 commits in `bin/` and `scripts/` touched 1-3 Python functions that still exist; dropping targets
  that are only `main` leaves 39 cases. Query = the commit subject without its `Area:` prefix.
- `rg -n -i -e word ...` over `bin scripts` (the words route an agent uses): a target among the first 5 distinct
  enclosing functions in 2 of 39, about 15,900 tokens of output per query on average.
- BM25 over one chunk per function (names and bodies, identifiers split on `_` and case, Porter stemming, name
  field weighted 3x): 34 of 39 in the top 5. Without stemming 31 of 39; without the name weight 34 of 39.
- So most of the gain needs no model. The 5 misses are where meaning-based search could add something.
- The committed suite (`make_cases.py`, which keeps `main` out of targets but keeps the commit when another
  function remains) has 46 history cases; with the 5 traps the `rg` route (output sorted by path, so runs repeat) scores 1 of 51.

Web search (added 2026-12-21, owner: keep building on this branch):
- SearXNG's JSON response (`searx/webutils.py:get_json_response`, read at searxng 7338ddb) is `query`, `results`,
  `answers`, `corrections`, `infoboxes`, `suggestions` and `unresponsive_engines` as `[engine, message]` pairs; a
  result carries `url`, `title`, `content`, `engines`, `positions`, `score`, `publishedDate`
  (`searx/result_types/_base.py`). JSON is off by default (`search.formats: [html]` in `settings.yml`), and a format
  that is off answers 403. The default port in `settings.yml` is 8888 (the Docker image publishes 8080, the same as
  `SIDEKICK_PORT`'s default).
- Reuse: `media_web.web_page` reads a result's page; `llm_client.is_loopback` for the local-only check.

Risks:
- R1: the blind cases favour keyword search, because a commit subject often reuses words of the code it changed.
  Traps with no shared words are needed before any claim about embeddings.
- R2: a stale index returns a function that was edited, moved or deleted.
- R3: two files define the same name; results must be identified by path and qualified name, never by name alone.
- R4: an exact identifier query must put that definition first, not a function that merely mentions it a lot.
- R5: output grows past what an agent needs; it must stay bounded and well under the `rg` route.
- R6: the system Python may lack FTS5 or a stemmer; the ranking must not depend on either.
- R7: cases drift as code changes (a target renamed); a vanished target must show as skipped, never as a pass,
  and a shrunken run must fail `--min-cases`.
- R8: a file that does not parse, an unsupported language, an empty query or a query of only stop words.
- R9: the cache is shared by two checkouts with the same folder name, or is corrupt or unwritable.
- R11: the same page under several addresses (http/https, www, tracking parameters, a trailing slash) fills the list.
- R12: SearXNG not running, JSON format off (403), a non-local instance, an empty result list, engines that failed.
- R13: a quote that differs only in typography (curly quotes, dashes, line breaks, case) must still match; a
  paraphrase or an invented quote must not, and the closest real passage must be shown.
- R14: a syndicated copy (same story, different site chrome) must count as the same source; two different
  articles that share a phrase must not.
- R15: a page that declares no charset (no header, no meta) and is UTF-8 is read as Latin-1, so a quote with curly
  marks or accents is never found. Found by running the installed tools against a local server, 2026-12-21.
- R16: CI runners have no ripgrep, so the benchmark's reference route must not need it.
- R10: base runs (`--base`) have no `search` command; the suite must report that as failed cases, not crash.

## Decisions
| Question | Answer | By |
| --- | --- | --- |
| Where to build | New command `agentic-code search`, CLI only | default (backlog item 12 says CLI, no MCP cost) |
| Ranking engine | Pure-Python BM25 with a small suffix stemmer; no SQLite FTS5 dependency | default (R6) |
| Index cache | One JSON file per resolved set of search folders under the user cache dir, entries keyed by path, size and mtime | default |
| Benchmark cases | Frozen JSON generated from commit history by a committed script, plus hand traps | default |
| Embeddings | Opt-in only, through a loopback OpenAI-compatible `/v1/embeddings` URL; never downloads a model | default (AGENTS.md) |
| Web search | On this branch as item 5 | owner (keep building on this branch, 2026-12-21) |
| Web search backend | A local SearXNG only (`AGENTIC_SEARXNG_URL`, default http://127.0.0.1:8888); a remote instance needs `AGENTIC_SEARXNG_ALLOW_REMOTE=1` | default (queries can be private) |
| Research recipe | On this branch as item 6, tested on saved pages | owner ("Build it now", 2026-12-21) |
| Recipe shape | A router recipe plus one deterministic check, `agentic-media quote-check`; no new research app | default (hyperresearch, mole and wigolo all verify quotes verbatim; last30days and hyperresearch merge copies) |
| Adversarial review | No review, build it (2026-12-21) | owner |
| Exact identifier query | Show only the definitions with that name and point to `refs` for callers | default (record.py flagged 49 -> 271 tokens on `check_endpoint`) |
| Base tree without the command | Score the `rg` words route instead of failing, so the base is the route agents had | default (record.py flags a pass over a reference tool error) |

## Review
None requested (owner, 2026-12-21).

## Items (one commit each)
1. Search benchmark: `benchmarks/search/make_cases.py` (writes `cases.json` from commit history), `cases.json`,
   `traps.json`, `run.py` (tool route scored, `--compare` prints the `rg` route), `search` suite in `record.py`,
   tests · check: `python3 benchmarks/search/run.py` reports every case failed on the old tree (no command yet).
2. `agentic-code search`: chunking via `outline()`, BM25 with identifier splitting and stemming, cached index,
   bounded text and `--json` output, tests · check: `tests.test_agentic_code`, search suite >= 34/39 and traps pass.
3. Docs: README command list and table, router skill code recipe, CHANGELOG, BACKLOG item 12 updated with the
   measured result · check: `tests.test_public_hygiene`, `tests.test_learn_docs` where touched.
4. Embedding fusion (conditional): `--embed-url` / `AGENTIC_EMBED_URL`, RRF k=60 with qmd's top-rank bonus, vectors
   cached by chunk hash and model · check: search suite with an embedding server, two runs, better than item 2 with
   no case lost; otherwise this item moves to Left for later.
   Changed 2026-12-21: this host cannot reach Hugging Face, so no embedding model can run here. Item 4 is now the
   measurement only: `benchmarks/search/embed_eval.py` scores keyword, vector and fused ranking on the suite against
   any local `/v1/embeddings` server. Fusion goes into `agentic-code search` only after that run on the Mac wins.
7. Web text: a page with no declared charset that is valid UTF-8 is read as UTF-8 · check: `tests.test_media_web`.
8. CI runs `record.py search --base`; the reference route is plain Python over tracked files · check: run.py twice.
6. Research recipe: `agentic-media quote-check "QUOTE" SOURCE...` (word-for-word check with typography folded,
   closest passage when missing, sources that are copies of one text grouped) and a router recipe (plan where to look,
   websearch, read, extract with quotes, quote-check, count independent sources) · check: `tests.test_media_web`.
5. `agentic-media websearch QUERY`: a local SearXNG's JSON cut to rank, title, URL and a short snippet, the same page
   under several addresses shown once, failed engines named, setup errors spelled out; router recipe, README,
   CHANGELOG; efficiency case on a fixture · check: `tests.test_media_web`, `record.py efficiency --base`.

## Variant paths
| Item | Path | Test or observation |
| --- | --- | --- |
| 7 | R15: UTF-8 page with no declared charset, from a file and from a server; a Latin-1 page still reads as Latin-1 | `test_utf8_without_a_declared_charset_reads_as_utf8_from_a_file_and_a_server`: fails on the old code ("6 of 9", mojibake in the closest passage), passes now; extractor version bumped so old cached text is not reused |
| 8 | R16: the reference route runs without ripgrep and matches it | same score on repeated runs (1/51); on one query 110,170 characters against rg's 110,199 (rg also reads untracked files); `tests.test_search_bench` passes |
| 6 | R13: typography-only differences match; paraphrase and invented quotes fail with the closest passage | `test_typography_spacing_and_case_fold_but_words_do_not` (curly quotes, a line break and case match; "roughly" for "about" fails with "4 of 9" and the real passage), `test_an_invented_quote_is_not_found_anywhere`. The first run caught punctuation stuck to words (`"extension`) hiding the closest passage |
| 6 | R14: a syndicated copy counts once; two articles sharing one phrase count twice | `test_a_syndicated_copy_counts_once_and_a_shared_phrase_in_another_story_counts_twice` (same story under two sites' navigation; a third story repeats one phrase) |
| 6 | a source that cannot be read (404, not HTML) is reported and the rest are still checked | `test_an_unreadable_source_is_reported_and_the_rest_still_checked` (an empty page; a two-word quote is refused) |
| 5 | R11: one page under http, https, www, utm and trailing-slash addresses shows once, with its engines merged | `test_one_page_under_several_addresses_shows_once_with_engines_merged`; `test_page_key_keeps_real_differences` (a query string, a port or another host stay apart) |
| 5 | R12: SearXNG down, JSON off (403), remote URL refused, empty results, failed engines named | `test_json_off_down_remote_and_empty_are_clear` (also a page that is not JSON, and a blank query) |
| 5 | output bounded by `--limit` and snippet length; tokens against the raw JSON on the fixture | `test_output_is_bounded_and_far_smaller_than_the_raw_json`; efficiency case `media: websearch`: 812 tokens against 5,536 for the raw response |
| 1 | R1: traps whose words are absent from the target | `test_meaning_traps_share_no_word_stem_with_their_target` (it caught two drafts that shared `addre` and `file`) |
| 1 | R7: a case whose target no longer exists is skipped, counted, and `--min-cases` fails a shrunken run | `test_a_vanished_target_is_skipped_not_passed`, `test_a_shrunken_run_fails_min_cases`, `test_every_target_exists_in_this_tree` |
| 1 | R10: base tree without the command: cases fail with a reason, the runner exits cleanly | Changed to: without the command the runner scores the `rg` words route (what an agent had), so `--base` compares search with grep. Observed on this tree before item 2: `route=rg correct=1/51`; rg runs with `--sort path` because its default order changed the score between runs (2 then 3 of 51) |
| 1 | case generation is deterministic: rerun at the same commit writes the same file | `test_case_file_is_reproducible_from_history`; two runs compared with `cmp` |
| 2 | R2: edit a function, rename one, delete a file between two searches: results follow the files, not the cache | `test_edits_renames_and_deletions_are_seen_after_a_cached_search` |
| 1, 2 | R3: two files each define `load`: both appear as separate results with their own paths | item 1: `test_targets_match_by_path_and_name_not_name_alone`; item 2: `test_two_files_with_the_same_name_are_separate_results` |
| 2 | R4: query equal to an identifier ranks its definition first | `test_an_exact_name_ranks_its_definition_first`; suite traps `name searchable` and `name check_endpoint` rank 1 |
| 2 | R5: output bounded by `--limit` and line length; tokens compared with the `rg` route on the suite | `test_output_is_bounded_and_names_one_matching_line`; `record.py search --base origin/ui-suite-on-main`: 15,707 tokens against 863,189, no case regressed (the first try did: `check_endpoint` 49 -> 271 tokens, fixed by showing only the definitions of an exact name) |
| 2 | R6: runs on Python 3.9 with no sqlite import in the ranking path | `test_ranking_needs_no_sqlite_and_parses_as_python_3_9`; run by hand under CPython 3.9.25 with an empty cache: same top results |
| 2 | R8: syntax error file, non-code file, empty query, stop-words-only query | `test_broken_and_other_language_files_still_search_and_prose_is_skipped`, `test_empty_or_stop_word_queries_are_errors_and_no_match_exits_one` |
| 2 | R9: cache key is the resolved search folder; a corrupt cache file is rebuilt; an unwritable cache dir still answers | `test_cache_is_keyed_by_resolved_root_and_survives_corruption_and_no_write_access` |
| 2 | fresh run, then cached run: same results | `test_fresh_and_cached_runs_agree` |
| 3 | docs match the shipped flags (help text vs README) | `agentic-code search --help` lists `--limit` and `--json`, the only flags the README, router and rules name; the router's numbers (38 of 46, ~320 against ~18,000 tokens) recomputed from `run.py --json-out` for both routes |
| 4 | keyword route of the measurement equals the shipped command; vectors returned out of order; remote URL refused; server down: one clear error, no traceback | `test_keyword_route_matches_the_shipped_command` (fake bag-of-words server that answers out of order), `test_remote_server_is_refused_and_a_dead_one_fails_clearly`, `test_fusion_rewards_agreement_and_first_places` |

`python3 <skill>/scripts/plan_check.py docs/plans/smart-search.md` must pass before each item commit.

## Status
- [x] 7 Web text: UTF-8 pages that declare no charset are read as UTF-8
- [x] 8 Search benchmark in CI, reference route without ripgrep
- [x] 1 Search benchmark: blind code-search cases from commit history and traps, scored on rg until search exists
- [x] 2 agentic-code search: rank definitions by a plain description, keyword only
- [x] 3 Docs: README, rules block, router skill, CHANGELOG and BACKLOG name the command and its measured limits
- [x] 5 agentic-media websearch: a local SearXNG's results, short and de-duplicated (not yet run against a live SearXNG)
- [x] 6 Research recipe and quote-check: quotes checked word for word, copies of one story counted once (saved pages only)
- [x] 4 Embedding measurement: embed_eval.py scores keyword, vector and fused ranking against a local embedding server (fusion itself waits for the Mac run)

## Results
| Goal / Done-when line | Evidence | State |
| --- | --- | --- |
| Benchmark with blind cases and traps, run by `record.py search` | 46 history cases + 5 traps; rg route on this tree 1/51 correct, 863,189 tokens | done (item 1) |
| Docs describe the command and the measured result | README table and commands, `rules/local-agent-tools.md` (the block agents read every session), router SKILL.md and `references/code.md`, CHANGELOG, BACKLOG item 12 | done (item 3) |
| `agentic-media websearch` from a local SearXNG, measured on a fixture | efficiency `media: websearch` 812 tokens against 5,536 raw; `record.py efficiency --base origin/ui-suite-on-main` 10/10 (base 9/10: no command); live SearXNG not reachable from this host | done on the fixture; live not verified |
| Research recipe with word-for-word quote checks and copies counted once | `references/research.md`; `agentic-media quote-check`, 4 tests on saved pages; efficiency 10/10 and traps 15/23 as before against the base | done on saved pages; not used in a live research session |
| Tested beyond its own repo and as installed (added 2026-12-21 at the owner's request) | Installed into a clean home with `./install.sh`; installed `agentic-code search` on pallets/click, 293 history queries it was never built on: 176 in the top 5 against rg's 9, 46,474 against 3,053,675 tokens; Python's standard library (571 files, 15,671 definitions): first search 2.2 s, then 0.27 s, 9.1 MB cache; installed `websearch` and `quote-check` end to end against local servers | done |
| Full suite and benchmarks, no regression | 685 tests (final state, 3c81760): 5 fail, the same 5 on `origin/ui-suite-on-main` on this host (no ast-grep on this host, home folder name, macOS-only native vision, savings `refs` rows that need ast-grep, a diagrams timeout); `record.py search`, `efficiency`, `traps` against that base: no regression | done |
| Embeddings measured or left with the Mac command | Not measured here (no route to Hugging Face); `embed_eval.py` built and tested against a fake server; exact Mac commands in Left for later | left (item 4) |
| `agentic-code search` beats the rg route with fewer tokens; name traps first | `record.py search --base origin/ui-suite-on-main`: 40/51 against 1/51, 15,707 against 863,189 tokens; both name traps rank 1; meaning traps 0/3 | done (item 2) |

### Embeddings against keyword search (2026-12-24, 64 GB Mac)
Four passes (two runs of `--repeat 2`), identical each time, so the spread is 0. Cases found, of 51:

| Route | History (46) | Name (2) | Meaning (3) | All |
| --- | --- | --- | --- | --- |
| keyword (shipped) | 38 | 2 | 0 | 40 |
| vector | 33 | 1 | 2 | 36 |
| hybrid | 38 | 2 | 2 | 42 |

Hybrid adds `trap meaning sniff` and `trap meaning clip` and loses no case keyword finds: fusion earns a PR. The gain is
two of three meaning cases, and none of the 46 history cases, so that PR should add meaning cases first and show that the
gain holds. It must also count the cost: a running embedding server and vectors for every definition.

Setup: Qwen3-Embedding-0.6B as the MLX 8-bit build on `omlx serve` (loopback), because the Q8_0 GGUF named below was not on
the machine; both are 8-bit builds of the same model. Corpus: `bin/` and `scripts/` at the suite's pinned commit, for both
the index and the text. `embed_eval.py` on this branch still reads the live tree; the measurement used the version that
reads the pinned commit (open in pull request 13), and the live tree gave the same scores.

## Left for later
- A real SearXNG on this host: no Docker daemon, and installing SearXNG from source was refused by this host's safety
  check; a real web page: this host's network refuses them. Both are in the Mac sanity list.
- Very large repositories: first search grows with the number of files (about 2 s per 15,000 definitions here) and
  the cache with them (9 MB for 571 files); with ast-grep installed, other languages run one ast-grep per file on the
  first search. Time one large TypeScript repo on the Mac.
- A `savings.py` row ("find the code for a described behaviour") and the README headline numbers: regenerate on the
  Mac, where every row runs (this host lacks ast-grep and the browser rows), so the published total stays true.
- `websearch` in the rules block every agent reads: only after a live SearXNG run on the Mac shows it works.
- Fusion: measured 2026-12-24 (see Results), it earns its own pull request. The rule was: ship it only if `hybrid` beats
  `keyword` by more than the spread and loses no case. Command:
  `llama-server -m Qwen3-Embedding-0.6B-Q8_0.gguf --embedding --pooling last --port 8090` (flags from a Qwen3-Embedding
  discussion on Hugging Face, checked 2026-12-21), then
  `python3 benchmarks/search/embed_eval.py --url http://127.0.0.1:8090/v1 --model qwen3-embedding --repeat 2`.
- `test_every_language_rule_parses_and_finds_definitions` assumes ast-grep is installed and has no skip; this host has
  none (its `/usr/bin/sg` is the login group tool, which `ast_grep_executable` already rejects). Fails on the base too.
- `tests/test_public_hygiene` fails on this host on the base too: its home folder name matches a word the PDF fixture
  writes. Host-only, not a product problem.
- A live `agentic-media websearch` run against a real SearXNG on the Mac: this host's network refuses search engines.
