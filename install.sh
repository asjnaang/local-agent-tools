#!/bin/bash
# local-agent-tools setup. Never overwrites your files: conflicts stop setup, edits are kept.
#
#   ./install.sh                 one-click: tools + skills, and the rules block in each agent's
#                                rules file (backup first; symlinked/git-tracked files preview only)
#   ./install.sh --plan          show everything it would do; change nothing
#   ./install.sh --interactive   ask before each step and show each rules change first
#   ./install.sh --uninstall     remove what setup installed (add --dry-run to preview, --json for details)
#   ./install.sh --check         read-only prerequisite and conflict check
#
# Optional, never on by default:
#   --llm               on-device model runtime (Python packages only; no model weights)
#   --models            with --llm: also download the models this Mac's memory suits (text, agent, eyes, video)
#   --guard             add the read guard hook to Claude Code's settings (interactive setup asks)
#   --helpers           install the PDF OCR helpers (OCRmyPDF, Tesseract) with Homebrew
#   --copyleft          with --helpers: also ffmpeg for video (LGPL/GPL licensed)
#   --with-websearch    local web search: SearXNG in its own folder, started on demand (needs uv and git)
#   --no-rules          leave every agent rules file alone
#   --include-linked    also add the block to symlinked rules files or files in git checkouts
# Other options (--runtime, --bin-dir, --skills-dir) pass through to bin/install_runtime.py.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")" && pwd)"

MODE=install LLM=0 MODELS=0 WEBSEARCH=0 RULES=1 LINKS="" GUARD=0 HELPERS=0 COPYLEFT=0 LINKED=() DRY=() JSON=() ARGS=() APPROVED=() FAILED=() LOCKED=0
for ARG in "$@"; do
    case "$ARG" in
        --locked) LOCKED=1 ;;  # internal: this run already holds the install lock
        --expect-plan=*) APPROVED=(--expect-plan "${ARG#--expect-plan=}") ;;  # internal: the reviewed rules plan
        --links=[01]) LINKS="${ARG#--links=}" ;;  # internal: the answer about shared rules links
        --plan) MODE=plan ;;
        --interactive) MODE=interactive ;;
        --uninstall) MODE=uninstall ;;
        --dry-run) DRY=(--dry-run) ;;
        --json) JSON=(--json); ARGS+=("$ARG") ;;  # only uninstall has it; the installers refuse it
        --llm) LLM=1 ;;
        --models) LLM=1; MODELS=1 ;;
        --with-autorepair)
            echo 'Automatic reinstall was removed. Use agentic-ready to check, then ./install.sh to update.' >&2
            exit 2 ;;
        --no-rules) RULES=0 ;;
        --guard) GUARD=1 ;;
        --no-guard) GUARD=0 ;;
        --helpers) HELPERS=1 ;;
        --copyleft) HELPERS=1; COPYLEFT=1 ;;
        --include-linked) LINKED=(--include-linked) ;;
        --with-websearch) WEBSEARCH=1 ;;
        -h|--help) sed -n '2,20p' "$0"; exit 0 ;;
        *) ARGS+=("$ARG") ;;
    esac
done
for ARG in ${ARGS[@]+"${ARGS[@]}"}; do
    [[ "$ARG" == --check ]] && MODE=check
    if [[ "$LLM" == 1 && ( "$ARG" == --runtime || "$ARG" == --runtime=* ) ]]; then
        echo '--llm requires a separate runtime; use AGENTIC_LLM_HOME for its destination.' >&2; exit 1
    fi
done

# The tools need Python 3.13 or newer. uv finds one on this machine, or fetches its own copy into
# ~/.local/share/uv; macOS's Python is never used or changed.
find_python() {
    PY="$(uv python find --system --no-python-downloads '>=3.13' 2>/dev/null)" && [[ -x "$PY" ]] && return
    for PY in python3 "${AGENTIC_MEDIA_HOME:-$HOME/.local/share/agentic-media}/.venv/bin/python"; do
        PY="$(command -v "$PY")" && "$PY" -c 'import sys; sys.exit(sys.version_info < (3, 13))' 2>/dev/null && return
    done
    PY=""; return 1
}
if ! find_python; then
    case "$MODE" in
        uninstall)
            echo 'Uninstall needs Python 3.13 or newer, and this machine has none now. Run  uv python install 3.13  and try again.' >&2
            exit 1 ;;
        plan|check)
            if command -v uv >/dev/null; then
                echo 'Nothing is changed. Setup would first have uv download Python 3.13 into its own folder; the system Python stays as it is.'
                echo "For the full preview, run  uv python install 3.13  and then this command again."
                [[ "$MODE" == plan ]]; exit
            fi ;;
    esac
    if ! command -v uv >/dev/null; then
        echo 'Missing prerequisites:' >&2
        [[ "$(uname -s)" != Darwin ]] || xcode-select -p >/dev/null 2>&1 \
            || echo "  Apple Command Line Tools: run  xcode-select --install  (Apple's installer opens)" >&2
        if [[ "$(uname -s)" == Darwin ]]; then echo '  uv: run  brew install uv  (or see https://docs.astral.sh/uv/getting-started/installation/)' >&2
        else echo '  uv: run  curl -LsSf https://astral.sh/uv/install.sh | sh  (or see https://docs.astral.sh/uv/getting-started/installation/)' >&2; fi
        echo 'Install them, then run setup again.' >&2
        exit 1
    fi
    echo "Fetching Python 3.13 with uv (once), into uv's own folder. The tools are not installed yet..."
    uv python install --quiet 3.13 && find_python || { echo 'uv could not provide Python 3.13. Check the internet connection and run setup again; none of the tools were installed.' >&2; exit 1; }
fi

if [[ "$MODE" == uninstall ]]; then
    exec "$PY" "$ROOT/bin/uninstall.py" ${DRY[@]+"${DRY[@]}"} ${JSON[@]+"${JSON[@]}"} ${LINKED[@]+"${LINKED[@]}"}
fi

UI=("$PY" "$ROOT/bin/setup_ui.py")
say() { "${UI[@]}" style "$@"; }
ask() {  # ask "question" default(y|n) -> 0 for yes
    local reply hint="[y/N]"; [[ "$2" == y ]] && hint="[Y/n]"
    # Only a typed answer counts. No terminal or end of input stops setup; it never means yes.
    if ! read -r -p "   $1 $hint " reply </dev/tty; then
        echo; echo "Setup stopped: no answer was typed. Steps already finished above stay in place;" >&2
        echo "run ./install.sh --interactive again in a Terminal window to continue." >&2
        exit 1
    fi
    reply="${reply:-$2}"; [[ "$reply" =~ ^[Yy] ]]
}
step() { echo; say header "Step $1 of 3 · $2"; }
ram_gb() { "$PY" -c "import sys; sys.path.insert(0, sys.argv[1]); from llm_roster import detect_ram_gb; print(detect_ram_gb())" "$ROOT/bin" 2>/dev/null || echo 0; }
searxng_set_up() { [[ -f "${AGENTIC_SEARXNG_HOME:-$HOME/.local/share/agentic-searxng}/agentic-searxng.json" ]]; }
NOARGS=()
for ARG in ${ARGS[@]+"${ARGS[@]}"}; do [[ "$ARG" == --check ]] || NOARGS+=("$ARG"); done

if [[ "$MODE" == check || "$MODE" == plan ]]; then
    if [[ "$MODE" == check ]]; then
        "$PY" "$ROOT/bin/install_runtime.py" --check ${NOARGS[@]+"${NOARGS[@]}"}
        [[ "$LLM" == 0 ]] || "$PY" "$ROOT/bin/install_llm.py" --check ${NOARGS[@]+"${NOARGS[@]}"}
        [[ "$WEBSEARCH" == 0 ]] || "$PY" "$ROOT/bin/install_websearch.py" --check
        exit 0
    fi
    say header "What setup would do (preview only; nothing is changed)"
    echo; echo "Tools and skills:"
    "$PY" "$ROOT/bin/install_runtime.py" --check ${NOARGS[@]+"${NOARGS[@]}"} | "${UI[@]}" preflight \
        || say note "Setup would stop here. The message above names the file that is in the way."
    [[ "$LLM" == 0 ]] || "$PY" "$ROOT/bin/install_llm.py" --check ${NOARGS[@]+"${NOARGS[@]}"} || true
    [[ "$WEBSEARCH" == 0 ]] || "$PY" "$ROOT/bin/install_websearch.py" --check || true
    LINKS_JSON=$("$PY" "$ROOT/bin/agent_setup.py" links-plan)
    if [[ $("${UI[@]}" links-count <<<"$LINKS_JSON") != 0 ]]; then
        echo; echo "Shared rules links:"; "${UI[@]}" links <<<"$LINKS_JSON"
    fi
    echo; echo "Agent instructions files:"
    "$PY" "$ROOT/bin/agent_setup.py" rules --json ${LINKED[@]+"${LINKED[@]}"} | "${UI[@]}" rules
    echo; echo "Read guard for Claude Code (stops whole-PDF, video and huge-file reads; --guard adds it):"
    echo "   $("$PY" "$ROOT/bin/agent_setup.py" guard)"
    if [[ "$(uname -s)" == Darwin ]]; then
        echo; echo "Optional, only if you ask for them:"
        echo "   --llm               on-device model runtime, without weights"
        echo "                       $("${UI[@]}" memory "$(ram_gb)")"
        echo "   --models            with the runtime, download the models this Mac's memory suits"
        echo "   --with-websearch    local web search (SearXNG, ~120 MB, started only when a search needs it)"
    else
        echo; echo "On Linux the core tools install; on-device OCR and the MLX model runtime are Mac-only."
        echo "   To use a model server you already run (llama.cpp, Ollama, LM Studio), set LOCAL_LLM_URL."
    fi
    exit 0
fi

if [[ "$MODE" == interactive ]]; then
    if ! { : </dev/tty; } 2>/dev/null; then
        echo "Interactive setup needs a Terminal window to ask its questions; nothing was changed." >&2
        echo "Run ./install.sh --interactive in Terminal, or ./install.sh --plan to preview." >&2
        exit 1
    fi
    echo
    say header "local-agent-tools setup"
    cat <<'INTRO'

Your coding agents (Claude Code, Codex, Gemini and others) will hand bulky work,
like reading PDFs, screenshots and long logs or searching code, to small tools that
run here on your Mac. Less is sent to the cloud model, so sessions use fewer tokens
and those files stay on this machine.

Setup takes about a minute in up to 3 short steps. Press Return to accept the suggested
answer (the capital letter). You can remove everything later with one command.
INTRO
    step 1 "Install the tools"
    echo "   Adds the agentic-* commands to ~/.local/bin and their skills to ~/.agents/skills."
    echo "   If a file you made is already at one of those paths, setup stops and keeps yours."
    ask "Install the tools?" y || { echo; echo "No problem. None of the tools were installed. Run this again any time."; exit 0; }
    "$PY" "$ROOT/bin/install_runtime.py" --check ${ARGS[@]+"${ARGS[@]}"} >/dev/null  # stop now, not after 3 more questions
    echo "   Good: nothing is in the way. It installs after the last question."
fi
SETUP=("$PY" "$ROOT/bin/agent_setup.py")
LINKS="${LINKS:-$RULES}"  # apart from RULES: the note can be up to date while links are missing

if [[ "$MODE" == interactive ]]; then
    step 2 "Let your agents know the tools exist"
    if [[ "$RULES" == 0 ]]; then
        echo "   Skipped: you chose --no-rules, so agent instructions files are left alone."
    else
        echo "   Agents only use tools they are told about. Setup can add a short note (about"
        echo "   20 lines, clearly marked) to each agent's instructions file. A backup of each"
        echo "   file is saved first, and the rest of the file is untouched."
        LINKS_JSON=$("${SETUP[@]}" links-plan)
        if [[ $("${UI[@]}" links-count <<<"$LINKS_JSON") != 0 ]]; then
            echo; echo "   You keep your own rules in one folder. Setup can link each agent's rules file to it:"
            "${UI[@]}" links <<<"$LINKS_JSON"
            if ask "Make these links?" y; then LINKS=1; else LINKS=0; fi
        fi
        echo
        PLAN_JSON=$("${SETUP[@]}" rules --json ${LINKED[@]+"${LINKED[@]}"})
        APPROVED=(--expect-plan "$("$PY" -c 'import json,sys; print(json.load(sys.stdin)["plan_id"])' <<<"$PLAN_JSON")")
        "${UI[@]}" rules <<<"$PLAN_JSON"
        if [[ $("${UI[@]}" rules-count direct <<<"$PLAN_JSON") == 0 && $("${UI[@]}" rules-count linked <<<"$PLAN_JSON") == 0 ]]; then
            RULES=0; echo; echo "   Nothing to add here."
        else
            if ask "Read the note first?" n; then
                echo; sed 's/^/     │ /' "$ROOT/rules/local-agent-tools.md"; echo
            fi
            if ask "Add the note?" y; then RULES=1; else RULES=0; fi
            if [[ "$RULES" == 1 && ${#LINKED[@]} -eq 0 && $("${UI[@]}" rules-count linked <<<"$PLAN_JSON") != 0 ]]; then
                echo
                echo "   Files marked 'shared' are links to another file or live in a git repository,"
                echo "   so a change there may reach other machines or projects. They are left alone"
                echo "   unless you say so."
                if ask "Add the note to the shared files too?" n; then LINKED=(--include-linked); fi
            fi
        fi
    fi

    if [[ $("$PY" "$ROOT/bin/agent_setup.py" guard --json) == *'"action": "add"'* ]]; then
        echo
        echo "   Claude Code can also be stopped before it reads a whole PDF, video or huge file and"
        echo "   pointed to the local tool instead (a Read hook in ~/.claude/settings.json; backup first)."
        if ask "Add the read guard?" y; then GUARD=1; fi
    fi

    HELPERS_JSON=$("$PY" "$ROOT/bin/toolbox.py" install --profile media 2>/dev/null || true)
    if command -v brew >/dev/null && [[ "$HELPERS_JSON" == *ocrmypdf* || "$HELPERS_JSON" == *ffmpeg* ]]; then
        echo
        echo "   Scanned PDFs need OCRmyPDF and Tesseract; screen recordings need ffmpeg. Homebrew can add them."
        if [[ "$HELPERS_JSON" == *homebrew/core/ocrmypdf* ]] && ask "Install OCRmyPDF and Tesseract?" y; then HELPERS=1; fi
        if [[ "$HELPERS_JSON" == *'ffmpeg (LGPL/GPL'* ]] && ask "Install ffmpeg for video (LGPL/GPL licensed)?" n; then HELPERS=1; COPYLEFT=1; fi
    fi

    if [[ "$WEBSEARCH" == 0 ]] && ! searxng_set_up; then
        echo
        echo "   Agents can search the web without a cloud search tool through a local SearXNG (~120 MB,"
        echo "   needs uv and git). It starts only when a search needs it and stops after 15 idle minutes."
        if ask "Set up local web search?" n; then WEBSEARCH=1; fi
    fi

    RAM=$(ram_gb); RAM=${RAM%%.*}; [[ "$RAM" =~ ^[0-9]+$ ]] || RAM=0
    if [[ "$RAM" -ge 16 && "$(uname -s)" == Darwin ]]; then  # the MLX runtime is Mac-only
        step 3 "Optional on-device text"
        echo "   The core tools work without models. If you want local summaries or structured extraction,"
        echo "   start with the text model. $("${UI[@]}" memory "$RAM")"
        "$PY" -c "import sys; sys.path.insert(0, sys.argv[1]); from llm_roster import load_roster, recommend
roster = load_roster()
pick = recommend(int(sys.argv[2]), 'compact', roster)['recommended']
model = next(m for m in roster['models'] if m['hf_id'] == pick)
print('     %s (%.1f GB)' % (pick, model['disk_gb']))
print('   After installing the runtime, preview with: agentic-llm models --id ' + pick)
print('   Add --apply to that command when you want to download the weights.')" "$ROOT/bin" "$RAM"
        if ask "Install the model runtime (without weights)?" n; then LLM=1; fi
    fi

    # Every answer is in. Apply them all in one locked run, so an uninstall or repair can't
    # land between installing the tools and adding the note.
    CHOSEN=()
    [[ "$RULES" == 1 ]] || CHOSEN+=(--no-rules)
    CHOSEN+=("--links=$LINKS")
    [[ "$GUARD" == 0 ]] || CHOSEN+=(--guard)
    [[ "$HELPERS" == 0 ]] || CHOSEN+=(--helpers)
    [[ "$COPYLEFT" == 0 ]] || CHOSEN+=(--copyleft)
    [[ "$LLM" == 0 ]] || CHOSEN+=(--llm)
    [[ "$MODELS" == 0 ]] || CHOSEN+=(--models)
    [[ "$WEBSEARCH" == 0 ]] || CHOSEN+=(--with-websearch)
    [[ ${#APPROVED[@]} -eq 0 ]] || CHOSEN+=("--expect-plan=${APPROVED[1]}")
    exec "$PY" "$ROOT/bin/install_lock.py" run -- bash "$0" --locked ${CHOSEN[@]+"${CHOSEN[@]}"} \
        ${LINKED[@]+"${LINKED[@]}"} ${ARGS[@]+"${ARGS[@]}"}
fi

# Install, rules and model runtime run as one turn under the install lock.
[[ "$LOCKED" == 1 ]] || exec "$PY" "$ROOT/bin/install_lock.py" run -- bash "$0" --locked "$@"

# Preflight everything already requested before changing anything.
"$PY" "$ROOT/bin/install_runtime.py" --check ${ARGS[@]+"${ARGS[@]}"} >/dev/null
[[ "$LLM" == 0 ]] || "$PY" "$ROOT/bin/install_llm.py" --check ${ARGS[@]+"${ARGS[@]}"} >/dev/null
[[ "$WEBSEARCH" == 0 ]] || "$PY" "$ROOT/bin/install_websearch.py" --check >/dev/null
echo; say header "Installing local-agent-tools"
say dim "   Setting up the tools' Python environment (the first run can take a minute)..."
INSTALL_JSON=$("$PY" "$ROOT/bin/install_runtime.py" ${ARGS[@]+"${ARGS[@]}"})
"${UI[@]}" installed <<<"$INSTALL_JSON"

if [[ "$LINKS" == 1 && $("${UI[@]}" links-count <<<"$("${SETUP[@]}" links-plan)") != 0 ]]; then
    echo "Shared rules links:"
    if "${SETUP[@]}" install --skip-conflicts 2>&1 | sed "s|$HOME|~|g; s/^/   /"; then :; else FAILED+=("shared rules links"); fi
fi
if [[ "$RULES" == 1 ]]; then
    echo "Agent instructions files:"
    "${SETUP[@]}" rules --apply --json ${APPROVED[@]+"${APPROVED[@]}"} ${LINKED[@]+"${LINKED[@]}"} | "${UI[@]}" rules
fi
# Unknown guard status never stops setup: it only means no guard step.
GUARD_ACTION=$("${SETUP[@]}" guard --json 2>/dev/null | "$PY" -c 'import json,sys
try: print(json.load(sys.stdin).get("action", ""))
except Exception: print("")' 2>/dev/null) || GUARD_ACTION=""
if [[ "$GUARD" == 1 && "$GUARD_ACTION" == add ]]; then
    if "${SETUP[@]}" guard --apply >/dev/null; then say ok "Read guard added to Claude Code (backup kept)."
    else FAILED+=("read guard"); fi
elif [[ "$GUARD_ACTION" == add ]]; then
    say dim "   Tip: stop Claude Code from reading whole PDFs, videos and huge files: agent-setup guard --apply"
fi
if [[ "$HELPERS" == 1 ]]; then
    HELPER_ARGS=(install --profile media --apply); [[ "$COPYLEFT" == 0 ]] || HELPER_ARGS+=(--copyleft)
    say dim "   Installing helper tools with Homebrew (can take a few minutes)..."
    if "$PY" "$ROOT/bin/toolbox.py" "${HELPER_ARGS[@]}" >/dev/null; then say ok "Helper tools installed."
    else say note "A helper tool did not install; agentic-tools install --profile media --apply shows why." >&2; FAILED+=("helper tools"); fi
else
    HELPERS_JSON=$("$PY" "$ROOT/bin/toolbox.py" install --profile media 2>/dev/null || true)
    [[ "$HELPERS_JSON" != *homebrew/core/ocrmypdf* ]] || say dim "   Tip: OCR for scanned PDFs: ./install.sh --helpers (adds OCRmyPDF and Tesseract)"
fi
if [[ "$LLM" == 1 ]]; then
    "$PY" "$ROOT/bin/install_llm.py" --check ${ARGS[@]+"${ARGS[@]}"} >/dev/null
    if "$PY" "$ROOT/bin/install_llm.py" ${ARGS[@]+"${ARGS[@]}"} >/dev/null; then say ok "On-device model runtime installed."
    else say note "The on-device model runtime did not install (the message above says why)." >&2; FAILED+=("on-device model runtime"); MODELS=0; fi
elif [[ -x "${AGENTIC_LLM_HOME:-$HOME/.local/share/agentic-llm}/.venv/bin/python" ]]; then
    OLD=$("$PY" -c 'import sys; from pathlib import Path; sys.path.insert(0, sys.argv[1] + "/bin"); import python_floor
print(len(python_floor.outdated(Path(sys.argv[2]) / ".venv", sys.argv[1] + "/requirements-llm.lock")))' \
        "$ROOT" "${AGENTIC_LLM_HOME:-$HOME/.local/share/agentic-llm}" 2>/dev/null) || OLD=0
    [[ "$OLD" == 0 ]] || say note "The on-device model runtime does not match this version (packages missing or different: $OLD). Set it right with: ./install.sh --llm"
fi
if [[ "$MODELS" == 1 ]]; then
    LLM_HOME="${AGENTIC_LLM_HOME:-$HOME/.local/share/agentic-llm}"
    say dim "   Downloading the models for this Mac (resumes if interrupted; already-present models are skipped)..."
    if "$LLM_HOME/.venv/bin/python" "$LLM_HOME/bin/llm.py" models --recommended --apply >/dev/null; then say ok "On-device models ready."
    else say note "The model download did not finish. Run it again with: agentic-llm models --recommended --apply" >&2; FAILED+=("model download"); fi
fi
if [[ "$WEBSEARCH" == 1 ]]; then
    say dim "   Setting up local web search (SearXNG; the first run downloads about 120 MB)..."
    if "$PY" "$ROOT/bin/install_websearch.py" >/dev/null; then say ok "Local web search ready: agentic-media websearch starts it when needed."
    else say note "Local web search did not install (the message above says why)." >&2; FAILED+=("local web search"); fi
elif ! searxng_set_up; then
    say dim "   Tip: local web search for agents: ./install.sh --with-websearch"
fi
TILDE="~"
if ! "${UI[@]}" receipt <<<"$INSTALL_JSON"; then FAILED+=("installed command check"); fi
say dim "   What this machine can run locally (agentic-ready rechecks it):"
"$PY" "$ROOT/bin/machine_profile.py" --refresh | sed 's/^/   /' || say note "Machine check did not finish; agentic-ready retries it." >&2
STATE_JSON=$("$PY" "$ROOT/bin/agentic_usage.py" state --json)
STATE=$("$PY" -c 'import json,sys; print(json.load(sys.stdin)["state_dir"])' <<<"$STATE_JSON")
RETROS=$("$PY" -c 'import json,os,sys; print(os.path.dirname(json.load(sys.stdin)["retros"]))' <<<"$STATE_JSON")
echo
if [[ ${#FAILED[@]} -gt 0 ]]; then
    say note "Setup finished, except: $(IFS=,; echo "${FAILED[*]}" | sed 's/,/, /g'). Everything else above is in place."
    echo "   Fix the problem shown above, then run ./install.sh again; finished steps are skipped safely."
    exit 1
fi
say ok "All set."
echo "   See where this setup stands: agentic-checkup   (about a minute; runs the benchmarks and opens a"
echo "                                report with tips for this machine's memory, models and tools)"
echo "   Remove everything:         ${ROOT/#$HOME/$TILDE}/install.sh --uninstall"
if [[ "$RETROS" == "$STATE" ]]; then
    echo "   Your notes (field reports, instincts, retros) are kept in: ${STATE/#$HOME/$TILDE}"
else
    echo "   Your notes (field reports, instincts) are kept in: ${STATE/#$HOME/$TILDE}"
    echo "   Session retros are kept in:                       ${RETROS/#$HOME/$TILDE}"
fi
