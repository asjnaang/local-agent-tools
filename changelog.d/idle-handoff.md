- `agent-setup handoff --apply` (opt-in): a large Claude Code session left idle for 45 minutes writes a handoff while its prompt
  cache is still warm, and a message to a large Claude Code or Codex session whose cache has expired is held once, with the
  command to start fresh (`agentic-handoff open`). In 45 days of real logs, 166 such cold resumes stored 35M tokens again.
- `agent-setup handoff` sets up the Codex folder in `CODEX_HOME` when that is set, as the rest of `agent-setup` does.
