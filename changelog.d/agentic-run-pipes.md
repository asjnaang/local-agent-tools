- `agentic-run`: a failing command stays visible when the output is piped. `agentic-run -- CMD | tail` returned
  success and often cut off the status line; a failure now ends with `FAILED exit=N` on stderr. A run that passes
  prints nothing new. `2>&1 | grep` can still filter it out.
- The `local-agent-tools` skill defines its `M` shorthand and says how to run a pipeline without losing a failure.
