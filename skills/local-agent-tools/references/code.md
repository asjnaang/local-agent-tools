# Code and diagnostic evidence

Start with project tests/configuration and scoped `git diff` (`--name-status`, then `git diff -- FILE`;
large, conflicted or CRLF diffs: `agentic-code diff`, below). Use `rg --files`,
`rg -n -F`, `rg -l` or `rg -q` for discovery. Exit 1 means no match; 2 means error.
Read selected ranges. Keep complete failure logs and their command exit codes.

For a Python declaration location, return the matching signature with its line number.
For behavior, return the body and inspect relevant callers. For example:

```sh
rg -n '^\s*(async\s+)?def parse_config\s*\(' src  # location; check every match
agentic-code outline src/app.py              # definitions with line ranges
agentic-code symbol parse_config src         # one definition, numbered, capped
agentic-code symbol Parser.parse src --max-lines 80
agentic-code refs parse_config src           # who calls it / where defined: defs + calls, capped
agentic-code search "retry a failed upload" src  # name unknown: ranked definitions + best line
agentic-code diff                            # every changed file with +/- counts; renames, binaries, deletions named
agentic-code diff src/app.py --hunk 2        # one file's diff, or one hunk; --staged, --rev REV
agentic-run -- npm test                      # full log on disk, bounded summary
agentic-run --shell './gradlew test 2>&1 | grep -v DEBUG'
git status --short --untracked-files=no      # count untracked separately if needed
```

For a small diff, `git diff --name-status` then `git diff -- FILE` is cheaper (248 vs 332 tokens on one
changed file). `agentic-code diff` pays off on a large diff, a conflict or CRLF/control characters: list
first, then ask for the file or hunk you need. Output over `--max-lines` (200) or `--limit` (100 files) says how much was left out and
how to get it; a renamed file is found by either name.

When you can describe the code but not name it, `agentic-code search "DESCRIPTION" PATH` ranks every
definition by the description's words (identifiers split, words stemmed, the name counting most) and prints
the top 5 with line ranges and the best matching line. On this repo's own commit subjects it finds a changed
function in its top 5 for 38 of 46, against none for `rg` on the same words read in path order, at about 320
tokens a query against about 18,000. It matches words, not meaning: a description that shares no word with the code ("which
destination means this computer" for `is_loopback`) finds nothing useful, and no result does not prove the
code is absent. A query that is exactly a name shows only that name's definitions; use `refs` for callers.

`agentic-code` uses Python's parser for `.py`, installed ast-grep syntax trees
for JS/TS, Kotlin, Swift, Go, Rust, Java, shell, Ruby and C/C++, and a labelled
approximate heuristic otherwise. Exit 0 found, 1 no match, 2 error. `symbol`
finds definitions. For "who calls X" or "where is X defined" use `refs X PATH`
(Python, JS/TS, Kotlin, Swift; needs ast-grep): one line per definition and call
with its enclosing function, without the strings, comments, imports and attributes
`rg -n -w` also returns, so hits need no `sed` read to confirm. Matches are by name, not
resolved: a same-name method or a shadowing local can appear, so check the enclosing class when it matters.
For a distinctive name with no look-alikes, `rg -n -w X` is cheaper (on this repo 39 vs 93 tokens for a
helper with one call); `refs` pays off when the name also appears in strings, comments or attributes,
or when you need the calling function. It counts the other
mentions and names files in languages it cannot parse; use `rg -n -w` for those. `agentic-run` returns the command's exit
status (124 on `--timeout`); read more of the log with `sed -n` or `rg` on the
printed path rather than rerunning the command. On failure it prints a failure
digest first (Gradle "What went wrong", pytest/xcodebuild/Maven summaries, failed
cases from JUnit XML written by the run), so a separate XML search is unnecessary.

When text matching cannot express a code shape, use structural search:

```sh
ast-grep run --lang python --pattern 'subprocess.run($$$ARGS)' bin
ruff check --no-cache --isolated --select F821,F822,F823 bin/changed.py
shellcheck --severity=error path/to/changed.sh
actionlint path/to/workflow.yml
```

Respect project lint settings; the isolated Ruff invocation is an ad hoc fallback.
AST matching is not type-aware reference analysis. Review all matches before
any rewrite; a language server can resolve types when the project provides one.
Static diagnostics supplement behavior tests. Run actionlint on actual GitHub
Actions workflows; it can also invoke installed ShellCheck/Python diagnostics.

## Removing dead code without changing behavior

- Lint deltas, not dumps: save `ruff check --output-format concise` before and after to files
  and `diff` them; never print a whole-repo lint run.
- `ruff --fix` for F401 also removes re-exports. Before keeping a removal, search all
  `from M import N`, `M.N` and `patch("pkg.M.N")`/`patch.object(M, "N")` uses; restore the
  file if any match. Mark a kept re-export or pytest-fixture import `# noqa: F401  (reason)`.
- Confirm with `ruff --select F821,F822,F823` (0 on both sides) and import every module.
- Prove "unchanged" differentially: add a `git worktree` of the base, run the same
  commands on copies of real data in both trees, normalize paths, and `diff -r`/`cmp` the
  outputs; compare the failing-test sets rather than pass counts.

For an authorized secrets audit, use Gitleaks with `--redact`, selected paths,
and a local JSON report. Confirm `gitleaks dir --help` for this installed version.
Exit 1 indicates findings, not a successful clean scan. Return locations and
rule IDs rather than matching secret values. Never send complete reports or
credential stores to a cloud agent. False positives require review; a clean scan
is not proof of no secrets. No hooks or external uploads are set up by this pack.

Keys that already reached a model: `agentic-usage secrets --since YYYY-MM-DD` reads what Claude Code, Codex and Grok
sessions sent (messages, tool inputs and results; default the last 30 days) and lists session, file, line and rule,
never the key. Exit 1 means a key went to a cloud model, or to one it cannot place as local: tell the user which keys to rotate at their provider. It
uses the same key patterns as `agentic-leaks`; a key split across lines or inside an image is missed.

A folder or repository someone sent you (a zip, a copied checkout, a take-home task): before running git, an agent
or a dev container in it, run `agentic-guard inspect DIR`. It lists git hooks and command-valued git settings in a
copied `.git`, agent settings hooks, MCP servers with a command, a devcontainer `initializeCommand`, hidden Unicode in
agent instruction files, and code that runs a payload it decodes first; it runs nothing from DIR. Exit 1: read each
finding with the user before going on. It does not check install scripts, `.envrc` or editor tasks, so read
`package.json` scripts and `setup.py` before installing.

Use the catalog's `install --profile code` preview only when this task needs a
missing capability. Tools on PATH are reused without upgrading them.
