- `agentic-ready` fails, and shows the fix, when the `local-llm` bridge asks for a model the local server does not
  have. Before, it said ok while every call failed.
- `scripts/local-sidekick.sh bridge` registers the bridge where Claude Code reads it, and stops with an error when
  the running server does not serve that model. It no longer installs the bridge's old slash commands.
