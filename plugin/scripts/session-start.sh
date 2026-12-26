#!/usr/bin/env bash
# SessionStart hook: prints at most one line, and only when something needs the user, because
# whatever it prints is added to the agent's context. Silent when the tools work and a checkup
# ran in the last 30 days. Each offer (setup, checkup) repeats at most once a week.
set -u
DATA="${CLAUDE_PLUGIN_DATA:-${TMPDIR:-/tmp}}"
offered_this_week() {  # NAME: true when this offer was made in the last week, else records it as made now
  if [ -f "$DATA/$1" ] && [ -z "$(find "$DATA/$1" -mtime +6 2>/dev/null)" ]; then return 0; fi
  mkdir -p "$DATA" 2>/dev/null && touch "$DATA/$1" 2>/dev/null
  return 1
}
# The installed command first: an app started from the Dock may not have its folder on PATH, and a project may put its own first.
ready="${AGENTIC_BIN_DIR:-$HOME/.local/bin}/agentic-ready"
[ -x "$ready" ] || ready=$(command -v agentic-ready 2>/dev/null)
if [ -z "$ready" ]; then
  offered_this_week setup-nudged && exit 0
  echo "local-agent-tools plugin: its tools are not installed on this machine yet. Offer the user /local-agent-tools:setup once; install nothing without their yes."
  exit 0
fi
# Names only: a detail can hold a private path or a server address, and this text goes to the model.
if ! out=$("$ready" --cached --quiet 2>/dev/null) && [ -z "$out" ]; then
  echo "local-agent-tools: agentic-ready does not start. Offer the user to run ./install.sh in the local-agent-tools checkout again."
  exit 0
fi
problems=$(printf '%s\n' "$out" | sed -n 's/^FAIL \([^:]*\).*/\1/p' | paste -sd, - | sed 's/,/, /g')
if [ -n "$problems" ]; then
  echo "local-agent-tools: needs attention: ${problems:0:200}. Run agentic-ready to see why; agentic-ready --repair fixes most of it."
  exit 0
fi
src=$(cat "${AGENTIC_MEDIA_HOME:-$HOME/.local/share/agentic-media}/source-repo" 2>/dev/null)
[ -n "$src" ] || exit 0
# checkup-latest.json, not report.html: every benchmark run rewrites the report, only a checkup writes this
report="${AGENTIC_BENCH_DIR:-$src/temp/benchmarks}/checkup-latest.json"
if [ -f "$report" ] && [ -z "$(find "$report" -mtime +30 2>/dev/null)" ]; then exit 0; fi
offered_this_week checkup-nudged && exit 0
echo "local-agent-tools: no checkup on this machine in the last 30 days. Offer the user /local-agent-tools:checkup once (about a minute; shows what to improve for this hardware)."
