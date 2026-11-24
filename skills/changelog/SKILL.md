---
name: changelog
description: Use when a repository needs changelog.json, CHANGELOG.md, the recorded work between two versions, or a history gzip of any file. JSON is the default span. Use Markdown only when the user asks for Markdown.
---

# Changelog

Edit `changelog.json`. Run the program from the project root. It uses the standard library. A shell alias named `changelog` is a different program. Do not copy these modules into the project. `changelog-goal.md` is the requirements record, not the operating instructions.

Use the first program that exists: `agentic-changelog`, then `python3 ~/.agents/skills/changelog/changelog.py`, then `python3 skills/changelog/changelog.py` in a local-agentic-tools checkout. Pass `--root PATH` from another directory. `--help` lists every flag.

## Daily use

Commands print a path and counts. They do not print file bodies. Leave the file on disk and query it locally. Do not paste a report, an archive, or generated Markdown into the chat.

Recent work stays on git: `git status`, `git diff`, and `git log`. Use this skill when the repository has a ledger. `between` is the recorded span when both versions are known.

| Ask | Command |
| --- | --- |
| Render `CHANGELOG.md` | `agentic-changelog` |
| Validate the ledger | `agentic-changelog --check` |
| Short status | `agentic-changelog status` |
| Sync static versions | `agentic-changelog --sync-version` |
| Work between two versions | `agentic-changelog between OLDER NEWER` |
| That span as Markdown | `agentic-changelog between OLDER NEWER --format md` |
| Store any file | `agentic-changelog archive --dest history/NAME.gz PATH` |
| List stored files | `agentic-changelog archives` |
| Restore one stored file | `agentic-changelog extract history/NAME.gz --output PATH` |
| Move old entries into history | `agentic-changelog rotate --through VERSION` |
| First ledger | `agentic-changelog init --title "Project changelog"` |
| Line caps | `agentic-changelog bounds` |

`between` is inclusive and accepts either version order. It reads active entries and `history/*.gz` archives that contain an `entries` list. The default file is `outputs/changelog-OLDER-to-NEWER.json`. Use `--format md`, or an `.md` output path, only when the user asked for Markdown. Read `files` before opening code:

`jq -c '.files[] | {path, versions, actions}' outputs/changelog-OLDER-to-NEWER.json`

`archive` stores any file as deterministic gzip under `history/`. `archives` prints one line per archive: path, compressed bytes, uncompressed bytes, sha256, and `entries` or `file`. `extract` writes the original bytes and prints the size. Use those three for logs, notes, JSON, Markdown, and other files. `history` writes a full searchable dump. Run it only when that dump was requested.

`--dry-run` applies to `init`, `archive`, `rotate`, `history`, `between`, and `extract`. Add `--move` to `archive` only after the printed round-trip is the one you want.

## Ledger

Entries are newest-first `Major.Minor.Patch`. Explain every changed path outside `tests/`. Status is `retrospective`, `recorded`, or `proposed`. Proposed entries use `"commit": null`. `--check` must pass before the ledger is current. Do not edit between the generated-region markers in `CHANGELOG.md`. Do not overwrite `history/*.gz`. Do not treat a span file as a ledger edit. Do not guess a version bump for documentation-only edits unless that project versions them.

A repository with no ledger stays on git. Run `init` only when asked to start one.

Ignore `outputs/changelog-*.json`, `outputs/changelog-*.md`, and `outputs/changelog-history.md`.
