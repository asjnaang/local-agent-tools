# Contributing

Thanks for helping agents do more work locally. Contributions from people and from AI agents
are equally welcome; the same rules apply to both.

## What fits

Anything that lets an agent finish a real task with fewer cloud tokens **at the same or better
quality**: a new local tool recipe, a bounded output mode, support for another agent harness
(`bin/harnesses.py`), a better parser, a fix from a field report, measurements from a Mac with
different RAM. Changes that shrink output by dropping errors, warnings, truncation notices or
evidence are regressions, whatever the token number says.

## Setup and checks

```bash
uv venv --python 3.13 .venv                          # uv fetches Python 3.13 if you don't have it
uv pip sync --require-hashes --python .venv/bin/python requirements.lock
.venv/bin/python -m unittest discover -s tests          # all tests
python3 benchmarks/record.py efficiency --base origin/main   # every change: paired run, no case may lose a fact or cost more tokens
python3 benchmarks/record.py traps --base origin/main        # every change: files built to fool agents; no trap that passed may fail
python3 benchmarks/record.py ask --model ID --repeat 3 --against DEFAULT_ID          # model/server/prompt changes
python3 benchmarks/record.py traps-model --model ID --repeat 3 --against DEFAULT_ID  # model/server/prompt changes
python3 bin/agentic_leaks.py install-hooks              # once per clone: blocks commits that leak local details
scripts/check-fresh-install.sh --like-new-mac           # installer changes: as a new Mac (system Python 3.9, no uv Python)
.venv/bin/python scripts/check-licenses.py              # dependency changes
(cd ui-checks && npm ci --ignore-scripts && node check.cjs)   # browser fixture (uses your Chrome)
```

Tests that need the compiled OCR adapter or a local model skip with a reason when those are
missing; CI runs everything that a hosted macOS runner can. All code runs on
Python 3.13 or newer; use what it offers. Programs that somebody may start with an older `python3` (installers,
uninstall, `agent-setup`, `agentic-ready`, `agentic-leaks`, `toolbox.py`) call `python_floor.ensure()` first, which
restarts them on a newer Python. Keep the syntax of those files readable by Python 3.9, because that Python parses
them before the restart; `tests/test_python_floor.py` checks it.

## Rules for a PR

0. **No change without a measured gain.** Efficiency, correctness, safety or a needed capability,
   shown with evidence. A change that only matches other work, ports a pending branch or tidies up
   is declined, however small (see AGENTS.md).
1. **Say what it improves and show the measurement**: the test, benchmark case or retro
   numbers before and after. The PR template asks for this.
2. **No personal or machine data, anywhere in git** (files, commit messages, branch names):
   no home paths, usernames, emails, hostnames, serial numbers, Mac model identifiers, chip or
   RAM of your machine (say "the 48 GB tier", not "my M-series Mac"), project names, model
   answers, benchmark rows, logs or screenshots of your desktop. Benchmark results stay in
   `temp/benchmarks/` (gitignored); write measurements in a PR as before/after numbers only.
   `python3 bin/agentic_leaks.py install-hooks` installs `pre-commit` and `commit-msg` hooks that
   check the staged diff and the message (the `leak-check` skill; `agentic-leaks` once installed): it derives your username, home,
   hostname, serial, Mac model, chip and git email on the fly (nothing about you is stored in
   the repo) and adds `~/.config/local-agent-tools/private-terms.txt` (one regex per line, never
   committed). `tests/test_public_hygiene.py` checks tracked files the same way in CI. Field
   reports and retros stay in `agentic-usage state`; quote only a reviewed, de-identified case.
   If something slipped into a commit, say so in the PR before it merges: history rewrites are
   the maintainer's call.
3. **Licences**: this project is MIT. By contributing you agree your contribution is licensed
   under MIT (inbound = outbound) and that you have the right to submit it: sign off each
   commit (`git commit -s`, [Developer Certificate of Origin](https://developercertificate.org/)).
   New dependencies must be permissively licensed (MIT, BSD, Apache-2.0, ISC, PSF, MPL-2.0 is
   reviewed case by case; no GPL/AGPL in the default install), pinned with hashes in
   `requirements.lock`, and pass `scripts/check-licenses.py`. Don't copy code you don't own.
4. **Safety**: installers never overwrite user files, never start services, never download
   weights, never change agent permissions by default. Local-model calls stay on loopback.
   Nothing executes model output.
5. **Docs**: update the README or the skill a user would read, and add your changelog
   entry as its own file, `changelog.d/<topic>.md` (see `changelog.d/README.md`).

## Improving the tools from real use

`IMPROVE.md` is the loop: pick one item (a broken tool from your field reports, the command
with the largest share of re-read tokens in `agentic-usage tools`, a job repeated across
sessions), write its check first, make the smallest change, keep it only if the tests and the
benchmark agree. `scripts/improve.sh` runs one pass headless on a local branch; you review it
and open the PR.
