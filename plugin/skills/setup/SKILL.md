---
name: setup
description: Install, update or repair local-agent-tools on this machine (the agentic-* commands and their skills for every coding agent). Use when the user asks to set up local-agent-tools, or the session-start note says its tools are not installed.
---
# Set up local-agent-tools

The plugin only gets you started: the tools themselves come from the project's own installer, which
previews every change, never overwrites edited files and can be undone with `./install.sh --uninstall`.

1. **Already installed?** Run `agentic-ready --core`.
   - All `ok`: say so, then offer `/local-agent-tools:checkup`. Stop here.
   - Problems: show them and offer `agentic-ready --repair`; run it only after the user says yes.
2. **Not installed.** Check the basics and tell the user what is missing: `uname -sm` (the full set needs
   an Apple Silicon Mac; on other machines say only the core tools are supported), `git --version`,
   `uv --version` (install from https://docs.astral.sh/uv/ if missing; don't install it yourself).
3. Ask where to keep the checkout; suggest `~/local-agent-tools`. The installed commands point back at
   it, so it should stay where it is. With the user's yes:
   ```sh
   git clone https://github.com/asjnaang/local-agent-tools.git DIR
   cd DIR && ./install.sh --plan
   ```
   Summarize the plan in a few lines (commands added, rules files it edits, nothing downloaded).
4. Only after the user approves the plan: `./install.sh`. Optional parts (`--llm`, `--models`,
   `--helpers`, `--guard`) download packages or models or change agent settings: offer them only if the
   user asks, and never add them yourself.
5. When it finishes, say that a restart of the agent picks up the new skills, then offer
   `/local-agent-tools:checkup`.

Updating later: `git -C DIR pull`, then `agentic-ready --repair` (it reinstalls tools older than the checkout).
