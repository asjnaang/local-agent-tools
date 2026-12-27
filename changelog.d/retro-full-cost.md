- `agentic-usage retro` accounts for the whole session: tokens sent, new and written, sub-agents, where the input went, time, and
  the most expensive messages, with the share no finding explains and what a large context sent beyond a fresh start. It now also finds cloud sub-agents, many small file reads,
  look-ups sent one per request, expired caches, long waits and corrections by the user, and lists all of them by cost.
- `agentic-usage retro` reads Gemini CLI sessions, Grok context sizes, and any other agent through a small neutral log (`--log`).
  `--since DATE` reviews the costliest sessions together. A sub-agent's log is no longer taken for the latest session.
- New `agentic-usage lessons`: the mistakes agents make on this machine, each kept once for all agents. `retro --learn` records a
  confirmed finding; the same mistake in another session raises its count, and one that comes back after it was noted asks for a guard instead of another note.
- `agentic-usage retro --ask-local` without a local model now says so and tells the agent to ask you first whether a cheaper cloud model
  may read your messages (`--packet`, `--corrections`). The tool sends nothing itself. What a large context cost is counted past 60% of
  the window of the model in use, whichever model that is.
