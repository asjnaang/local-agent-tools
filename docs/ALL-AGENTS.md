# Connect your agents

local-agent-tools works with any agent that can run shell commands on your Mac: Claude Code,
Codex, Gemini CLI, Grok, OpenCode, Copilot CLI, Cursor, Windsurf and others. Two things
connect an agent to the tools:

1. **Skills**: installed to `~/.agents/skills` (the Agent Skills convention), and copied into
   the skill folder of any installed agent that does not read that folder (for example
   `~/.claude/skills`). An agent loads a skill's one-line description at session start and the
   body only when a task matches.
2. **A short rules block**: the routing table from [`rules/local-agent-tools.md`](../rules/local-agent-tools.md),
   added to each agent's global rules file, so the agent reaches for the tools without being
   asked. Skill discovery alone is not reliable enough for that.

## The rules block

`./install.sh` runs `agent-setup rules --apply`. For every agent whose home folder exists,
it looks at that agent's global rules file:

| Agent | Rules file |
| --- | --- |
| Codex | `$CODEX_HOME/AGENTS.md` (default `~/.codex/AGENTS.md`) |
| Claude Code | `~/.claude/CLAUDE.md` |
| Gemini CLI | `~/.gemini/GEMINI.md` |
| Grok | `$GROK_HOME/rules/global-agents.md` |
| OpenCode | `~/.config/opencode/AGENTS.md` |
| Copilot CLI | `~/.copilot/copilot-instructions.md` |

What it does with each file:

| Situation | Action |
| --- | --- |
| No file yet | creates it with just the block |
| Your own file | appends the block after a blank line, after saving `FILE.bak-<time>` |
| Block already there, unchanged | nothing |
| Older version of the block | replaces it |
| You edited the block | leaves it alone and says so |
| The file already points at the router skill | leaves it alone |
| The file is a symlink or lives in a git checkout (a rules repo) | preview only; `--include-linked` to change it, then review the diff in that repo |
| Several agents share one file (symlinks) | one block, once |

The block is plain Markdown between two HTML comments, so every agent reads it the same
way. It records the blank lines it added, so `agent-setup rules --remove --apply`
(or `./install.sh --uninstall`) restores your file byte for byte. Preview any time with
`agent-setup rules`; `--harness NAME` limits it to one agent.

## If you keep your own rules repository

`agent-setup install --source DIR` links `DIR/AGENTS.md` into every agent's rules location
instead (it refuses to replace an existing file). `--link-dir NAME` also links `~/NAME` to
`DIR/NAME` for folders your rules refer to. Add the block to `DIR/AGENTS.md` once with
`agent-setup rules --include-linked --apply`, then commit it in that repo. `agent-setup check`
verifies the links, warns about rules loaded twice, and lists which skills each agent can see.

## Agents without skills or global rules

Point the agent at `~/.agents/skills/local-agentic-tools/SKILL.md` through whatever rules
mechanism it has, or paste the block from `rules/local-agent-tools.md`. An agent without a
skill registry can read that file and its relative links directly. A cloud chat or remote
container cannot reach your Mac; it needs its own installation.

## Keeping agents efficient without per-session prompting

- `bin/harnesses.py` is the one table of where each agent reads rules and skills. Add a row to
  support a new agent; `agent-setup check` then reports it. Please send it as a PR.
- `agentic-guard` is a PreToolUse hook (Claude Code format) that blocks whole-PDF and
  large-image reads and unbounded reads of text files over 50 KB, and names the local tool
  to use instead. Register it in your agent's hook settings; `AGENTIC_GUARD=off` disables it
  for a session that truly needs the original file.
- The token-retro skill (`agentic-usage retro`) lets any agent measure its own avoidable
  cost after a session and record what would have helped (`agentic-usage state` shows where).
- `agentic-ready` prints install status and repairs a stale install; `./install.sh
  --with-autorepair` runs it at login and every 4 hours (opt-in).

Restart or refresh agent sessions after setup and check that the skills and block are
loaded. A file existing on disk does not prove the model reads it; ask the agent which local
tools it has, or watch whether it uses `agentic-media` on the next PDF.
