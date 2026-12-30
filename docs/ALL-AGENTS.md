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

Point the agent at `~/.agents/skills/local-agent-tools/SKILL.md` through whatever rules
mechanism it has, or paste the block from `rules/local-agent-tools.md`. An agent without a
skill registry can read that file and its relative links directly. A cloud chat or remote
container cannot reach your Mac; it needs its own installation.

## Keeping agents efficient without per-session prompting

- `bin/harnesses.py` is the one table of where each agent reads rules and skills. Add a row to
  support a new agent; `agent-setup check` then reports it. Please send it as a PR.
- `agentic-guard` provides local alternatives when it blocks bulky direct reads.
  Its coverage depends on the entry point and the registered hook. See
  [Register and check the read guard](#register-and-check-the-read-guard).
- The token-retro skill (`agentic-usage retro`) lets any agent measure its own avoidable
  cost after a session and record what would have helped (`agentic-usage state` shows where).
- `agentic-usage lessons` prints the few mistakes agents on this machine keep making. All agents share the list.
- `agentic-ready --core` checks the installed commands and runtime. `agentic-ready` also
  checks agent connections. Re-run `./install.sh` to update.

Restart or refresh agent sessions after setup and check that the skills and block are
loaded. A file existing on disk does not prove the model reads it; ask the agent which local
tools it has, or watch whether it uses `agentic-media` on the next PDF.

### Review a session of an agent the retro cannot read

`agentic-usage retro` reads the logs of Claude Code, Codex, Grok and Gemini CLI. The Gemini reader follows that CLI's published
log format and was tested on made-up sessions only. For any other agent, turn its log into JSON lines,
in the order things happened, and run `agentic-usage retro --log FILE`:

```json
{"type": "session", "id": "a1", "cwd": "/path", "start": "2026-01-02T10:00:00Z"}
{"type": "user", "text": "what the person typed", "time": "2026-01-02T10:00:00Z"}
{"type": "request", "sent": 41000, "cached": 38000, "written": 350, "model": "name", "time": "2026-01-02T10:00:05Z"}
{"type": "tool", "name": "shell", "args": {"command": "ls"}, "output": "...", "seconds": 2, "time": "2026-01-02T10:00:06Z"}
{"type": "sub_agent", "id": "b2", "model": "name", "requests": 4, "sent": 90000, "cached": 60000, "written": 900}
{"type": "compacted"}
```

`sent` is the whole input of a request, `cached` the part of it read from the provider's cache. Leave out what the log does not
have: the retro says which figures are missing. The file stays on your machine, and message text is never printed.

### Register and check the read guard

Add one handler to the matching settings location and preserve any existing handlers.
For Claude Code, `agent-setup guard --apply` adds this hook for you (backup first; `./install.sh --guard`
or `--interactive` offers it, and uninstall removes it). For other harnesses, or by hand:
use the absolute path to your installed `agentic-guard`, or its path on the harness's PATH.
Review the hook and trust it in the harness if prompted.

| Harness | Event and matcher | Covered actions |
| --- | --- | --- |
| Claude Code | `PreToolUse`, `^Read$` in user settings | Direct PDF, video, large image, and unbounded large text reads |
| Grok Build | Claude-compatible `PreToolUse`, `^Read$` where imported/supported | The same `Read` payloads. Check `grok inspect` before adding a duplicate. |
| Codex | `PreToolUse`, `^(Bash\|view_image)$` in `~/.codex/hooks.json` | Plain `cat FILE` through Bash and local `view_image` payloads that reach the hook |
| Gemini CLI | `BeforeTool`, `^read_file$` in `~/.gemini/settings.json` | Direct reads, with an explicit JSON denial |

Use a command handler with `"type": "command"` and the installed guard as its
`"command"`. For example, the Codex JSON object is:

```json
{
  "hooks": {
    "PreToolUse": [
      {
        "matcher": "^(Bash|view_image)$",
        "hooks": [{"type": "command", "command": "agentic-guard"}]
      }
    ]
  }
}
```

For direct reads of text files over 50 KB, request a limit from 1 to 60 lines.
An offset alone does not bound the read.

Restart or reload as the harness requires. In a disposable project, try one PDF
read, one bounded text read, and one small image crop. Verify the blocked call
never ran and the local alternative returned usable evidence. For Codex, use a
plain `cat` call for the PDF check and inspect the hooks registered for the
session. [Codex hooks](https://learn.chatgpt.com/docs/hooks) and
[Gemini hooks](https://geminicli.com/docs/hooks/reference/) document their formats.

The guard covers recognized local hook payloads. Shell scripts, complex shell
commands, other tool paths, hosted tools and harnesses without hooks have their
own coverage. For those paths, use the rules and recipes above. This tool does not
control model selection, provider quota, or the harness's instruction priority.
The operator can set `AGENTIC_GUARD=off` for a session that needs full reads.

## Idle sessions: hand over before the prompt cache expires

A provider keeps a session's context cached for a limited time (Claude Code: an hour after the last use). A message sent later
stores the whole context again at the full price. `agent-setup handoff` previews the hooks; `--apply` adds them, `--remove` takes
them out. Only sessions of 100,000 tokens or more are touched.

| Agent | While you are away | When you come back after the cache expired |
| --- | --- | --- |
| Claude Code | After 45 idle minutes it is woken once and replies with a handoff, which is saved | Your message is held once, with the command for a fresh session. Send it again to go on in the old one |
| Codex | Nothing: its hooks cannot wake a session | The same, with a draft copied from its log. Codex asks you to trust the new hook at its next start |
| Others | Nothing | Put a line in your shared rules: write the handoff before a pause of an hour |

The command shown is `agentic-handoff open ID`; `--open TEMPLATE` changes what it runs, for example to open a terminal tab. `agentic-handoff draft LOG` prints the draft for any
Claude Code or Codex log. No model runs on this computer for it, and handoffs stay in `~/.local/state/local-agent-tools/handoffs`
for 30 days. No hook can act while an agent waits at a permission or question dialog.
