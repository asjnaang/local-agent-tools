#!/bin/bash
# local-agent-tools setup. Never overwrites your files: conflicts stop setup, edits are kept.
#
#   ./install.sh                 one-click: tools + skills, and the rules block in each agent's
#                                rules file (backup first; symlinked/git-tracked files preview only)
#   ./install.sh --plan          show everything it would do; change nothing
#   ./install.sh --interactive   ask before each step and show each rules change first
#   ./install.sh --uninstall     remove what setup installed (add --dry-run to preview)
#   ./install.sh --check         read-only prerequisite and conflict check
#
# Optional, never on by default:
#   --llm               local LLM text runtime (Python packages only; no model weights)
#   --with-autorepair   login agent that checks and repairs the install every 4 hours
#   --no-rules          leave every agent rules file alone
#   --include-linked    also add the block to symlinked rules files or files in git checkouts
# Other options (--runtime, --bin-dir, --skills-dir) pass through to bin/install_runtime.py.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")" && pwd)"
command -v python3 >/dev/null || { echo 'Python 3 is required.' >&2; exit 1; }

MODE=install LLM=0 AUTOREPAIR=0 RULES=1 LINKED=() DRY=() ARGS=()
for ARG in "$@"; do
    case "$ARG" in
        --plan) MODE=plan ;;
        --interactive) MODE=interactive ;;
        --uninstall) MODE=uninstall ;;
        --dry-run) DRY=(--dry-run) ;;
        --llm) LLM=1 ;;
        --with-autorepair) AUTOREPAIR=1 ;;
        --no-rules) RULES=0 ;;
        --include-linked) LINKED=(--include-linked) ;;
        -h|--help) sed -n '2,16p' "$0"; exit 0 ;;
        *) ARGS+=("$ARG") ;;
    esac
done
for ARG in ${ARGS[@]+"${ARGS[@]}"}; do
    [[ "$ARG" == --check ]] && MODE=check
    if [[ "$LLM" == 1 && ( "$ARG" == --runtime || "$ARG" == --runtime=* ) ]]; then
        echo '--llm requires a separate runtime; use AGENTIC_LLM_HOME for its destination.' >&2; exit 1
    fi
done

if [[ "$MODE" == uninstall ]]; then
    exec python3 "$ROOT/bin/uninstall.py" ${DRY[@]+"${DRY[@]}"} ${LINKED[@]+"${LINKED[@]}"}
fi

ask() {  # ask "question" default(y|n) -> 0 for yes
    local reply hint="[y/N]"; [[ "$2" == y ]] && hint="[Y/n]"
    read -r -p "$1 $hint " reply </dev/tty || reply=""
    reply="${reply:-$2}"; [[ "$reply" =~ ^[Yy] ]]
}
ram_gb() { python3 -c "import sys; sys.path.insert(0, sys.argv[1]); from llm_roster import detect_ram_gb; print(detect_ram_gb())" "$ROOT/bin" 2>/dev/null || echo 0; }
NOARGS=()
for ARG in ${ARGS[@]+"${ARGS[@]}"}; do [[ "$ARG" == --check ]] || NOARGS+=("$ARG"); done

if [[ "$MODE" == check || "$MODE" == plan ]]; then
    if [[ "$MODE" == check ]]; then
        python3 "$ROOT/bin/install_runtime.py" --check ${NOARGS[@]+"${NOARGS[@]}"}
        [[ "$LLM" == 0 ]] || python3 "$ROOT/bin/install_llm.py" --check ${NOARGS[@]+"${NOARGS[@]}"}
        exit 0
    fi
    echo "Tools and skills:"
    python3 "$ROOT/bin/install_runtime.py" --check ${NOARGS[@]+"${NOARGS[@]}"} || echo "  -> setup would stop here; resolve the conflict above first."
    [[ "$LLM" == 0 ]] || python3 "$ROOT/bin/install_llm.py" --check ${NOARGS[@]+"${NOARGS[@]}"} || true
    echo; echo "Rules files (preview; nothing written):"
    python3 "$ROOT/bin/agent_setup.py" rules ${LINKED[@]+"${LINKED[@]}"}
    echo; echo "Not done unless asked: --llm (this Mac: $(ram_gb) GB unified memory; see README RAM tiers),"
    echo "--with-autorepair (login agent), tool profiles (agentic-tools install --profile NAME)."
    exit 0
fi

if [[ "$MODE" == interactive ]]; then
    echo "local-agent-tools setup. Nothing is changed without a yes; your files are never overwritten."
    ask "Install the core tools and skills (~/.local/bin, ~/.agents/skills)?" y || { echo "Nothing installed."; exit 0; }
fi

# Preflight everything already requested before changing anything.
python3 "$ROOT/bin/install_runtime.py" --check ${ARGS[@]+"${ARGS[@]}"} >/dev/null
[[ "$LLM" == 0 ]] || python3 "$ROOT/bin/install_llm.py" --check ${ARGS[@]+"${ARGS[@]}"} >/dev/null
python3 "$ROOT/bin/install_runtime.py" ${ARGS[@]+"${ARGS[@]}"}
SETUP=(python3 "$ROOT/bin/agent_setup.py")

if [[ "$MODE" == interactive ]]; then
    echo; echo "Each agent's global rules file can get one short block pointing at these tools:"
    "${SETUP[@]}" rules ${LINKED[@]+"${LINKED[@]}"}
    if ask "Show the block text?" n; then cat "$ROOT/rules/local-agent-tools.md"; fi
    if ask "Add it now (a backup of each file is kept)?" y; then RULES=1; else RULES=0; fi
    if [[ "$RULES" == 1 && ${#LINKED[@]} -eq 0 ]] && "${SETUP[@]}" rules | grep -q '^ *preview-' && \
            ask "Some rules files are symlinks or live in a git checkout. Change those too?" n; then
        LINKED=(--include-linked)
    fi
    echo; echo "This Mac has $(ram_gb) GB unified memory. Local models need 16 GB+; see README RAM tiers."
    if ask "Install the local LLM text runtime (Python packages only, no model download)?" n; then LLM=1; fi
    if ask "Add a login agent that checks and repairs this install every 4 hours?" n; then AUTOREPAIR=1; fi
fi

if [[ "$RULES" == 1 ]]; then "${SETUP[@]}" rules --apply ${LINKED[@]+"${LINKED[@]}"}; fi
if [[ "$LLM" == 1 ]]; then
    python3 "$ROOT/bin/install_llm.py" --check ${ARGS[@]+"${ARGS[@]}"} >/dev/null
    python3 "$ROOT/bin/install_llm.py" ${ARGS[@]+"${ARGS[@]}"}
fi
if [[ "$AUTOREPAIR" == 1 ]]; then
    "$HOME/.local/bin/agentic-ready" install-agent || echo 'login agent not loaded; run: agentic-ready install-agent' >&2
fi
STATE=$(python3 "$ROOT/bin/agentic_usage.py" state --json | python3 -c 'import json,sys; print(json.load(sys.stdin)["state_dir"])')
echo
echo "Done. Your records (retros, field reports) live in: $STATE"
echo "Status: agentic-ready    Undo: $ROOT/install.sh --uninstall    Restart agent sessions to load the skills."
