#!/usr/bin/env bash
# SessionStart hook: prints at most one line, and only when something needs the user, because
# whatever it prints is added to the agent's context. Silent when the tools work and a checkup
# ran in the last 30 days. The checkup reminder repeats at most once a week.
set -u
DATA="${CLAUDE_PLUGIN_DATA:-${TMPDIR:-/tmp}}"
if ! command -v agentic-ready >/dev/null 2>&1; then
  echo "local-agent-tools plugin: its tools are not installed on this machine yet. Offer the user /local-agent-tools:setup once; install nothing without their yes."
  exit 0
fi
problems=$(agentic-ready --cached --quiet 2>/dev/null | head -3 | tr '\n' ' ')
if [ -n "$problems" ]; then
  echo "local-agent-tools: ${problems:0:300}"
  exit 0
fi
src=$(cat "${AGENTIC_MEDIA_HOME:-$HOME/.local/share/agentic-media}/source-repo" 2>/dev/null)
[ -n "$src" ] || exit 0
report="${AGENTIC_BENCH_DIR:-$src/temp/benchmarks}/report.html"
stamp="$DATA/checkup-nudged"
if [ -f "$report" ] && [ -z "$(find "$report" -mtime +30 2>/dev/null)" ]; then exit 0; fi
if [ -f "$stamp" ] && [ -z "$(find "$stamp" -mtime +6 2>/dev/null)" ]; then exit 0; fi
mkdir -p "$DATA" 2>/dev/null && touch "$stamp" 2>/dev/null
echo "local-agent-tools: no checkup on this machine in the last 30 days. Offer the user /local-agent-tools:checkup once (about a minute; shows what to improve for this hardware)."
