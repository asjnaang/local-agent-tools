#!/usr/bin/env bash
# Local LLM sidekick for coding agents on Apple Silicon (MLX).
#
#   scripts/local-sidekick.sh setup   # download models, install the server as a login agent, wire the MCP bridge
#   scripts/local-sidekick.sh bench   # one timed request; paste the last line back to the agent
#   scripts/local-sidekick.sh status | stop | start | bridge
#
# Design (Apple Silicon; see README for RAM tiers):
#  - Engine: `optiq serve` from mlx-optiq (pinned, own uv tool env), a drop-in for mlx_lm.server with
#    OpenAI + Anthropic APIs and native MTP (multi-token prediction) on 127.0.0.1:8080.
#  - Memory: bin/llm_on_demand.py holds the port, starts the server with the first request and stops it after
#    SIDEKICK_IDLE seconds without one (default 900; 0 keeps the model loaded, as before).
#  - Queue: with SIDEKICK_AT_ONCE=N that port hands the server N requests at a time and drops a waiting one whose client has
#    left. Default 1 for optiq, which answers the 35B model one at a time anyway; 0, no limit, for the other engines.
#    SIDEKICK_CACHE_GB (default 4) caps saved prompts.
#  - Model: mlx-community/Qwen3.6-35B-A3B-OptiQ-4bit (~23 GB): MoE with ~3B active parameters per token and a
#    bundled MTP head (optiq/mtp.safetensors); its card reports ~1.4x decode with --mtp. ":no-think" disables
#    reasoning tokens for low-latency summarize/extract/classify.
#  - Bridge: mlx-mcp-server (pinned) gives the cloud agent a tool to hand bulk reading work to the local model.
#  - Option: SIDEKICK_ENGINE=splash serves one model for ask-local, the UI agents and long tasks (llm-roster.json,
#    engine "splash"), each with its own settings. Put it in the per-user settings file to keep it. 64 GB.
#  - Fallback: SIDEKICK_ENGINE=mlx_lm uses the existing mlx-lm 0.32 venv without MTP (upstream PR #990 unmerged),
#    e.g. SIDEKICK_MODEL=mlx-community/Qwen3-14B-4bit
#    SIDEKICK_EXTRA="--draft-model mlx-community/Qwen3-0.6B-4bit --num-draft-tokens 3".
set -euo pipefail

# Optional per-user settings (e.g. HF_HUB_CACHE for a shared model folder); see config.example.toml.
# Read first, so a SIDEKICK_ENGINE kept there applies; one given on the command line wins.
engine_asked="${SIDEKICK_ENGINE:-}"
ENV_FILE="${LOCAL_AGENT_TOOLS_ENV:-$HOME/.config/local-agent-tools/env}"
[ -f "$ENV_FILE" ] && . "$ENV_FILE"
[ -z "$engine_asked" ] || SIDEKICK_ENGINE="$engine_asked"

VENV="${SIDEKICK_VENV:-$HOME/.local/share/agentic-llm/.venv}"   # existing mlx-lm 0.32 venv
ENGINE="${SIDEKICK_ENGINE:-optiq}"
BIN="$(cd "$(dirname "$0")/../bin" && pwd)"
# Default model by unified memory (bin/llm_roster.py): the agent model at 36 GB+, else a smaller text model.
MODEL="${SIDEKICK_MODEL:-$(python3 -c 'import sys; sys.path.insert(0, sys.argv[1]); from llm_roster import detect_ram_gb, recommend; print(recommend(detect_ram_gb(), "agent")["recommended"])' "$BIN")}"
roster() { python3 -c 'import sys; sys.path.insert(0, sys.argv[1]); import llm_roster as r; e = r.splash_entry()
'"$1" "$BIN" "${@:2}"; }
[ "$ENGINE" = splash ] && MODEL="$(roster 'print(e["served_id"])')"
case "$MODEL:$ENGINE" in *OptiQ*|*:splash) ;; *) ENGINE="${SIDEKICK_ENGINE:-mlx_lm}" ;; esac   # optiq serves OptiQ builds
OPTIQ_VERSION="0.8.4"
HUB_VERSION="2.4.0"   # huggingface_hub, for the splash download
PORT="${SIDEKICK_PORT:-8080}"
EXTRA="${SIDEKICK_EXTRA:-}"
IDLE="${SIDEKICK_IDLE:-900}"
AT_ONCE="${SIDEKICK_AT_ONCE:-}"
CACHE_BYTES=$(( ${SIDEKICK_CACHE_GB:-4} * 1024 * 1024 * 1024 ))
FRONT="$HOME/.local/share/agentic-llm/bin/llm_on_demand.py"   # a copy, so moving this checkout breaks nothing
SERVED="$MODEL"; [ "$ENGINE" = optiq ] && SERVED="$MODEL:no-think"
BRIDGE_VERSION="0.7.0"
LABEL="com.local.sidekick"
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
LOG="$HOME/Library/Logs/local-sidekick.log"
export HF_HUB_CACHE="${HF_HUB_CACHE:-${HF_HOME:-${XDG_CACHE_HOME:-$HOME/.cache}/huggingface}/hub}"

# Splash is installed by the user, never from here: `brew install incoai/tap/splash` on an M3 or newer; an M1 or M2
# needs the unofficial build at github.com/paperniuk/splash (command splash-m1).
splash_bin() { command -v "${SIDEKICK_SPLASH:-splash-m1}" || command -v splash || {
  echo "Splash is not installed. M3 or newer: brew install incoai/tap/splash. M1/M2: the unofficial build at" \
       "https://github.com/paperniuk/splash/releases (read its notes first)." >&2; return 1; }; }

splash_download() {
  uv run -q --no-project --with "huggingface_hub==$HUB_VERSION" python - "$BIN" <<'PY'
import sys
sys.path.insert(0, sys.argv[1])
from huggingface_hub import snapshot_download
import llm_roster
e = llm_roster.splash_entry()
if llm_roster.detect_ram_gb() < e["min_ram_gb"]:
    print(f"warning: tested on {e['min_ram_gb']} GB of memory only; with less, watch free memory", file=sys.stderr)
print("ready:", snapshot_download(e["hf_id"], revision=e["revision"], allow_patterns=[*e["files"], *([e["mmproj"]] if e.get("mmproj") else [])]))
print("ready:", snapshot_download(e["draft"]["hf_id"], revision=e["draft"]["revision"]))
PY
}

download() {
  "$VENV/bin/python" - "$@" <<'PY'
import sys
from huggingface_hub import snapshot_download
for repo in sys.argv[1:]:
    print("ready:", snapshot_download(repo))
PY
}

write_agent() {
  mkdir -p "$(dirname "$PLIST")" "$(dirname "$LOG")"
  local listen="$PORT"; [ "$IDLE" = 0 ] || listen="{port}"
  # shellcheck disable=SC2086
  if [ "$ENGINE" = optiq ]; then
    OPTIQ="$(command -v optiq)"
    MTP=""; "$OPTIQ" serve --help 2>&1 | grep -q -- '--mtp' && MTP="--mtp"
    [ -n "$MTP" ] || echo "warning: this optiq build has no --mtp; serving without MTP" >&2
    set -- "$OPTIQ" serve --model "$MODEL" --host 127.0.0.1 --port "$listen" $MTP \
      --prompt-cache-bytes "$CACHE_BYTES" $EXTRA
  elif [ "$ENGINE" = splash ]; then
    local splash lines; splash="$(splash_bin)" || return 1
    lines="$(roster 'print("\n".join(r.splash_command(e, sys.argv[2], sys.argv[3], sys.argv[4])))' "$HF_HUB_CACHE" "$splash" "$listen")" || return 1
    set --; while IFS= read -r arg; do set -- "$@" "$arg"; done <<<"$lines"
  else
    set -- "$VENV/bin/python" -m mlx_lm.server --model "$MODEL" --host 127.0.0.1 --port "$listen" \
      --prompt-cache-bytes "$CACHE_BYTES" $EXTRA
  fi
  if [ "$IDLE" != 0 ]; then
    mkdir -p "$(dirname "$FRONT")"; cp "$BIN/llm_on_demand.py" "$FRONT"
    # The server's own Python: a version manager's python3 shim may not run in a login agent.
    local py="$VENV/bin/python"
    [ "$ENGINE" = optiq ] && py="$(sed -n '1s/^#! *//p' "$OPTIQ")"
    [ -x "$py" ] || py=/usr/bin/python3
    [ -n "$AT_ONCE" ] || { [ "$ENGINE" = optiq ] && AT_ONCE=1 || AT_ONCE=0; }
    set -- "$py" "$FRONT" --port "$PORT" --idle "$IDLE" --at-once "$AT_ONCE" -- "$@"
  fi
  {
    echo '<?xml version="1.0" encoding="UTF-8"?>'
    echo '<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">'
    echo "<plist version=\"1.0\"><dict><key>Label</key><string>$LABEL</string><key>ProgramArguments</key><array>"
    for arg in "$@"; do echo "<string>$arg</string>"; done
    echo "</array><key>EnvironmentVariables</key><dict><key>HF_HUB_CACHE</key><string>$HF_HUB_CACHE</string>"
    echo "<key>HF_HUB_OFFLINE</key><string>1</string></dict>"
    echo "<key>RunAtLoad</key><true/><key>KeepAlive</key><true/>"
    echo "<key>StandardOutPath</key><string>$LOG</string><key>StandardErrorPath</key><string>$LOG</string></dict></plist>"
  } > "$PLIST"
}

# Unload first: launchd keeps the old command of a loaded agent, so a restart alone would ignore the new plist.
start() {
  stop
  for _ in $(seq 1 40); do   # bootout returns before the old job is gone, and bootstrap fails until then
    launchctl bootstrap "gui/$(id -u)" "$PLIST" 2>/dev/null && return 0
    sleep 0.5
  done
  echo "launchd did not accept $PLIST" >&2; return 1
}
stop() { launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null || true; }

wait_ready() {
  for _ in $(seq 1 120); do
    curl -sf "http://127.0.0.1:$PORT/v1/models" >/dev/null && return 0
    sleep 2
  done
  echo "server not ready; see $LOG" >&2; return 1
}

bench() {
  wait_ready
  python3 - "$PORT" "$SERVED" <<'PY'
import json, sys, time, urllib.request
port, model = sys.argv[1], sys.argv[2]
body = {"model": model, "max_tokens": 200, "temperature": 0,
        "messages": [{"role": "user", "content": "List five facts about Apple Silicon unified memory, one line each."}]}
req = urllib.request.Request(f"http://127.0.0.1:{port}/v1/chat/completions", json.dumps(body).encode(),
                             {"Content-Type": "application/json"})
urllib.request.urlopen(req, timeout=600).read()   # warm-up: the first request compiles kernels
t = time.time(); out = json.load(urllib.request.urlopen(req, timeout=600)); dt = time.time() - t
n = out.get("usage", {}).get("completion_tokens", 0)
print(f"SIDEKICK model={model} tokens={n} seconds={dt:.1f} tok_per_s={n/dt:.1f}")
PY
}

bridge() {
  # mlx-mcp-server 0.7.0 imports mcp.server.fastmcp, which mcp 2.x removed; keep it on mcp 1.x.
  uv tool install --force "mlx-mcp-server==$BRIDGE_VERSION" --with "mcp[cli]<2"
  mlx-mcp-server --help >/dev/null 2>&1 || { echo "mlx-mcp-server does not start; see: mlx-mcp-server --help" >&2; return 1; }
  # Root URL: mlx-mcp-server appends /v1/... itself (a /v1 here made every call hit /v1/v1/... and 404).
  local url="http://127.0.0.1:$PORT" listed
  # Not `mlx-mcp-server install --claude-code`: it writes ~/.claude/settings.json, where Claude Code reads no MCP servers.
  if command -v claude >/dev/null; then
    claude mcp remove --scope user local-llm >/dev/null 2>&1 || true   # rerunnable
    claude mcp add --scope user local-llm -e MLX_BASE_URL="$url" -e MLX_DEFAULT_MODEL="$SERVED" \
      -e MLX_TIMEOUT=600 -- mlx-mcp-server
  else
    echo "Claude Code not found. For another agent, add the MCP command mlx-mcp-server with" \
         "MLX_BASE_URL=$url MLX_DEFAULT_MODEL=$SERVED MLX_TIMEOUT=600"
  fi
  listed="$(curl -s -m 5 "$url/v1/models" || true)"
  case "$listed" in
    ''|*"\"$SERVED\""*) ;;
    *) echo "The server on :$PORT does not serve $SERVED, so calls will fail. Set SIDEKICK_ENGINE and SIDEKICK_MODEL in" \
            "$ENV_FILE to what should run, then: local-sidekick.sh start, and bridge again. It lists: ${listed:0:300}" >&2
       return 1 ;;
  esac
}

case "${1:-}" in
  setup)
    [ "$ENGINE" = optiq ] && uv tool install --force "mlx-optiq==$OPTIQ_VERSION"
    if [ "$ENGINE" = splash ]; then splash_bin >/dev/null; splash_download; else download "$MODEL"; fi
    write_agent; start; bridge; bench ;;
  start) write_agent; start; wait_ready && echo "up on :$PORT" ;;
  bridge) bridge ;;
  stop) stop; echo stopped ;;
  status) curl -s "http://127.0.0.1:$PORT/v1/models" || echo "down (log: $LOG)" ;;
  bench) bench ;;
  *) sed -n '2,7p' "$0"; exit 2 ;;
esac
