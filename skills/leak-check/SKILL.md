---
name: leak-check
description: Use before any commit, push, release or publish (open-source repos especially), when writing docs, notes, logs, changelogs or commit messages, when an agent wrote files about your machine or people, or when asked to scan for or clean up leaked personal or machine details in a git repository.
---
# Leak check

Agents write fast and quote what they see: home paths, your name, account, hostname, serial
number, Mac model, chip, folder layout, emails, tokens, screenshots and logs. Keep all of it out of
git with `agentic-leaks`, in any repository. It runs locally, prints `file:line: rule` and never
the matched text.

## Every repo, once
```sh
agentic-leaks install-hooks      # pre-commit (staged changes) + commit-msg; never overwrites your hooks
```
If a hook already exists, it is skipped and the line to add to it is printed.

## When
| Moment | Command |
| --- | --- |
| Before a commit (the hook does it) | `agentic-leaks` |
| Before a push, release or making a repo public | `agentic-leaks --files` and `agentic-leaks --history` |
| An agent wrote notes, docs or rules about people or machines | `agentic-leaks --files` |

## What it checks
- Public patterns: home paths (`/Users/<you>/`, `/home/<you>/`), emails, private keys, common tokens.
- This machine, derived at run time: home folder, full name, account name (unless a common
  word), hostnames, serial number, Mac model identifier, chip, git email (unless noreply).
- Your private terms: one regex per line in `~/.config/local-agent-tools/private-terms.txt`
  (or `$PRIVATE_TERMS_FILE`), for names, accounts, other project names, folder layout. Never commit it.
- Staged binaries (screenshots, captures, builds) unless a folder is allowed with
  `git config --add agentic-leaks.allow DIR`; anything under `temp/`, `outputs/`, `artifacts/`
  (add more with `git config --add agentic-leaks.localonly DIR`).

## Private repos with required lines
A notes repo whose logs must keep a `Where:` line can allow exactly those lines, per clone and
never committed: `git config --add agentic-leaks.ignoreline '^- ?Where: '`.

A private repo may also name itself: `git config --add agentic-leaks.allowterm TERM` allows one
private term there only. Paths under generic service accounts (`/home/box/`, `/home/runner/`) pass.

## Secrets in depth
`agentic-leaks` checks only a few common token formats. For credentials, also run `gitleaks`
(`agentic-tools show gitleaks`); the two are complementary.

## Fix a finding
Replace the detail, do not hide it: `~/...` for home paths, "the owner" for a person, a RAM tier
("the 48 GB tier") for hardware, a generic kind ("an Android launcher") for a private project.
Benchmark rows, logs and answers belong in a gitignored folder. Bypass with `--no-verify` only for
a confirmed false positive, and fix the pattern or the term list, never the rule.

## Files it cannot read
`agentic-leaks` does not read inside PDFs, scans, images or Office files. `M` is `~/.local/bin/agentic-media`: it does, on this machine, so do
not open such a file yourself to look for a name. Put the terms in a file outside the folder, one `term` or `term => replacement` per line.
- `M find-all PATH --terms-file FILE` checks text, page pictures, metadata, file names and Git history. Only status `clean` proves a detail is gone.
- `M redact FILE NEW --terms-file FILE` writes a new file with the terms covered and checks it. Keep a backup of the original.

## Already pushed
Removing it needs a history rewrite and a force-push: the owner decides. Report commit, file and
line; bundle a backup (`git bundle create BACKUP --all`); rewrite with `git filter-repo
--replace-text` or `--mailmap`; verify with `agentic-leaks --history`; then every other clone must
reset to the rewritten branch, or it pushes the old history back.
