#!/bin/bash
# Fresh-developer check: install into a throwaway HOME that already has agent rules, verify the
# tools answer, uninstall, and require every pre-existing file to be byte-identical afterwards.
#   scripts/check-fresh-install.sh [--keep] [--like-new-mac] [--with-websearch]
# --with-websearch also sets up local web search, runs one live search (needs the internet) and checks the
# on-demand SearXNG exits when idle and uninstall removes it.
# Reuses this machine's uv package cache. --like-new-mac also hides every Python except macOS's own
# /usr/bin/python3 (3.9) and starts uv with no Python of its own, so uv must fetch 3.13 as on a new Mac.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
REAL_HOME="$HOME"
export UV_CACHE_DIR="${UV_CACHE_DIR:-$(uv cache dir)}"
[[ "${NEWMAC:-0}" == 1 ]] || export UV_PYTHON_INSTALL_DIR="${UV_PYTHON_INSTALL_DIR:-$(uv python dir)}"
# Version-manager shims (mise, asdf) read config from HOME; resolve real binaries first.
# Drop shim folders from PATH, as a new user without them would have.
PATH="$(tr ':' '\n' <<<"$PATH" | grep -vE '/(mise|asdf)/shims$|/\.asdf/shims$' | paste -sd: -)"; export PATH
KEEP=0 NEWMAC=0
for arg in "$@"; do case "$arg" in --keep) KEEP=1 ;; --like-new-mac) NEWMAC=1 ;; esac; done
T="$(cd "$(mktemp -d)" && pwd -P)"; [[ "$KEEP" == 1 ]] || trap 'rm -rf "$T"' EXIT
if [[ "$NEWMAC" == 1 ]]; then
    UV_DIR="$(dirname "$(command -v uv)")"
    mkdir -p "$T/.sysbin" && ln -s /usr/bin/python3 "$T/.sysbin/python3"
    export PATH="$T/.sysbin:/usr/bin:/bin:/usr/sbin:/sbin:$UV_DIR"
    export UV_PYTHON_INSTALL_DIR="$T/.uv-python" UV_PYTHON_PREFERENCE=only-managed
    echo "like a new Mac: python3 is $(python3 --version 2>&1); uv has no Python yet"
fi
export HOME="$T"
unset AGENTIC_SEARXNG_HOME AGENTIC_SEARXNG_URL AGENTIC_SEARXNG_PORT AGENTIC_MEDIA_HOME AGENTIC_LLM_HOME AGENTIC_STATE_DIR AGENTIC_USAGE_DIR CODEX_HOME GROK_HOME
mkdir -p "$T/.claude" "$T/.codex" "$T/.gemini"
printf '# My Claude rules\nKeep this line.\n' > "$T/.claude/CLAUDE.md"
printf '# Codex rules\r\nWindows line endings.\r\n' > "$T/.codex/AGENTS.md"
mkdir -p "$T/.agents/skills/my-own-skill"; echo "mine" > "$T/.agents/skills/my-own-skill/SKILL.md"
# A user's own byte-identical copy of a pack file, and a foreign login agent under our label: both must survive.
mkdir -p "$T/.agents/skills/changelog" "$T/Library/LaunchAgents"
cp "$ROOT/skills/changelog/changelog_render.py" "$T/.agents/skills/changelog/changelog_render.py"
printf '<?xml version="1.0"?><plist version="1.0"><dict><key>Label</key><string>com.local.agentic-ready</string><key>ProgramArguments</key><array><string>/opt/other/tool</string></array></dict></plist>\n' \
    > "$T/Library/LaunchAgents/com.local.agentic-ready.plist"
before="$(cd "$T" && find . -type f -exec shasum {} + | sort)"
fail() { echo "FAIL: $*" >&2; exit 1; }

"$ROOT/install.sh" > "$T/install.log" 2>&1 || { tail -20 "$T/install.log"; fail "install"; }
grep -q 'Sample passed' "$T/install.log" || fail "installed sample"
grep -q 'Commands are not on PATH' "$T/install.log" || fail "missing PATH was not explained"
grep -q 'Model runtime is disabled' "$T/install.log" || fail "core install did not report optional models"
[[ ! -e "$T/.local/share/agentic-llm" ]] || fail "plain setup installed the model runtime"
[[ ! -e "$T/.local/share/agentic-searxng" ]] || fail "plain setup installed web search"
grep -q 'with-websearch' "$T/install.log" || fail "plain setup did not mention web search"
grep -q 'local-agent-tools:begin' "$T/.claude/CLAUDE.md" || fail "rules block missing (claude)"
grep -q 'Keep this line.' "$T/.claude/CLAUDE.md" || fail "user rules lost (claude)"
grep -q $'\r$' "$T/.codex/AGENTS.md" || fail "CRLF not preserved (codex)"
[[ -f "$T/.gemini/GEMINI.md" ]] || fail "rules file not created for present harness (gemini)"
"$T/.local/bin/agentic-media" doctor > "$T/doctor.json" || fail "agentic-media doctor"
"$T/.local/bin/agentic-tools" list --query pdf --limit 1 > /dev/null || fail "agentic-tools"
"$T/.local/bin/agentic-run" -- true > /dev/null || fail "agentic-run"
"$T/.local/bin/agent-setup" rules | grep -q unchanged || fail "rules not idempotent"
"$T/.local/bin/agentic-usage" state > /dev/null || fail "agentic-usage state"
[[ -f "$T/.agents/skills/local-agent-tools/SKILL.md" ]] || fail "router skill missing"
[[ -f "$T/.claude/skills/local-agent-tools/SKILL.md" ]] || fail "claude skill mirror missing"
grep -q /opt/other/tool "$T/Library/LaunchAgents/com.local.agentic-ready.plist" || fail "foreign login agent changed"
"$ROOT/install.sh" > "$T/install2.log" 2>&1 || fail "repeat install"
if [[ " $* " == *' --with-websearch '* ]]; then
    "$ROOT/install.sh" --with-websearch > "$T/install3.log" 2>&1 || { tail -5 "$T/install3.log"; fail "web search install"; }
    "$T/.local/bin/agentic-ready" 2>&1 | grep -q 'starts it on demand' || fail "agentic-ready does not see web search"
    export AGENTIC_SEARXNG_PORT=$(python3 -c 'import socket; s=socket.socket(); s.bind(("127.0.0.1", 0)); print(s.getsockname()[1])')
    AGENTIC_SEARXNG_IDLE=15 "$T/.local/bin/agentic-media" websearch "python release notes" --limit 3 > "$T/websearch.json" \
        || { cat "$T/websearch.json"; fail "websearch"; }
    grep -q '"url"' "$T/websearch.json" || { cat "$T/websearch.json"; fail "websearch returned no results"; }
    sleep 25
    [[ ! -e "$T/.local/share/agentic-searxng/searxng.pid" ]] || fail "SearXNG still running after its idle time"
fi

"$ROOT/install.sh" --uninstall > "$T/uninstall.log" || fail "uninstall"
grep -q '^Removed local-agent-tools: ' "$T/uninstall.log" || { cat "$T/uninstall.log"; fail "uninstall does not say what it removed"; }
[[ ! -e "$T/.local/bin/agentic-media" ]] || fail "launcher left behind"
[[ ! -e "$T/.agents/skills/local-agent-tools" ]] || fail "skill left behind"
[[ ! -e "$T/.local/share/agentic-searxng" ]] || fail "web search left behind"
for f in .claude/CLAUDE.md .codex/AGENTS.md .agents/skills/my-own-skill/SKILL.md \
         .agents/skills/changelog/changelog_render.py Library/LaunchAgents/com.local.agentic-ready.plist; do
    after_line="$(cd "$T" && shasum "./$f")"
    grep -qF "$after_line" <<<"$before" || fail "$f not restored byte for byte"
done
echo "PASS fresh install, repeat, tools, rules block, uninstall restore ($T)"
