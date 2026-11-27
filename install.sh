#!/bin/bash
# local-agent-tools setup. Never overwrites your files: conflicts stop setup, edits are kept.
#
#   ./install.sh                 shows everything it will do and asks once: tools + skills, the
#                                helper tools (Homebrew/npm) and the rules block in each agent's
#                                rules file (backup first; symlinked/git-tracked files preview only)
#   ./install.sh --yes           the same without the question (no copyleft tools unless asked)
#   ./install.sh --plan          show everything it would do; change nothing
#   ./install.sh --interactive   ask before each step and show each rules change first
#   ./install.sh --uninstall     remove what setup installed (add --dry-run to preview)
#   ./install.sh --check         read-only prerequisite and conflict check
#
# Optional, never on by default:
#   --llm               on-device model runtime (Python packages only; no model weights)
#   --models            with --llm: also download the models this Mac's memory suits (text, agent, eyes, video)
#   --with-autorepair   login agent that checks and repairs the install every 4 hours
#   --copyleft-tools    also install the GPL/AGPL helper tools (ffmpeg, mupdf-tools, poppler)
#   --no-tools          skip the Homebrew/npm helper tools
#   --no-guard          do not add the read guard hook to Claude Code's settings
#   --no-rules          leave every agent rules file alone
#   --include-linked    also add the block to symlinked rules files or files in git checkouts
# Other options (--runtime, --bin-dir, --skills-dir) pass through to bin/install_runtime.py.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")" && pwd)"
command -v python3 >/dev/null || { echo 'Python 3 is required.' >&2; exit 1; }

MODE=install LLM=0 MODELS=0 AUTOREPAIR=0 RULES=1 TOOLS=ask COPYLEFT=0 GUARD=ask LINKED=() DRY=() ARGS=() APPROVED=() FAILED=() LOCKED=0
for ARG in "$@"; do
    case "$ARG" in
        --locked) LOCKED=1 ;;
        --no-terminal) TOOLS=0; GUARD=0; NOTERM=1 ;;  # internal: default run without a Terminal to ask in  # internal: this run already holds the install lock
        --expect-plan=*) APPROVED=(--expect-plan "${ARG#--expect-plan=}") ;;  # internal: the reviewed rules plan
        --plan) MODE=plan ;;
        --interactive) MODE=interactive ;;
        --uninstall) MODE=uninstall ;;
        --dry-run) DRY=(--dry-run) ;;
        --llm) LLM=1 ;;
        --models) LLM=1; MODELS=1 ;;
        --with-autorepair) AUTOREPAIR=1 ;;
        --no-rules) RULES=0 ;;
        --yes) [[ "$TOOLS" == 0 ]] || TOOLS=1; [[ "$GUARD" == 0 ]] || GUARD=1 ;;
        --guard) GUARD=1 ;;  # internal: the read guard was approved
        --no-guard) GUARD=0 ;;
        --tools) TOOLS=1 ;;  # internal: the helper tools were approved
        --no-tools) TOOLS=0 ;;
        --copyleft-tools) COPYLEFT=1 ;;
        --include-linked) LINKED=(--include-linked) ;;
        -h|--help) sed -n '2,21p' "$0"; exit 0 ;;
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

UI=(python3 "$ROOT/bin/setup_ui.py")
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
choose() {  # choose "question" -> prints y, a or n; same no-answer rule as ask
    local reply
    if ! read -r -p "   $1 [Y]es · [a]lso the copyleft tools · [n]o " reply </dev/tty; then
        echo >&2; echo "Setup stopped: no answer was typed. Nothing was changed." >&2; exit 1
    fi
    case "${reply:-y}" in [Aa]*) echo a ;; [Yy]*) echo y ;; *) echo n ;; esac
}
step() { echo; say header "Step $1 of 5 · $2"; }
TOOLBOX=(python3 "$ROOT/bin/toolbox.py" --data-dir "$ROOT/skills/local-agentic-tools/references")
tools_plan() { "${TOOLBOX[@]}" setup $([[ "$COPYLEFT" == 1 ]] && echo --copyleft); }
has_tty() { { : </dev/tty; } 2>/dev/null; }
ram_gb() { python3 -c "import sys; sys.path.insert(0, sys.argv[1]); from llm_roster import detect_ram_gb; print(detect_ram_gb())" "$ROOT/bin" 2>/dev/null || echo 0; }
NOARGS=()
for ARG in ${ARGS[@]+"${ARGS[@]}"}; do [[ "$ARG" == --check ]] || NOARGS+=("$ARG"); done

if [[ "$MODE" == check || "$MODE" == plan ]]; then
    if [[ "$MODE" == check ]]; then
        python3 "$ROOT/bin/install_runtime.py" --check ${NOARGS[@]+"${NOARGS[@]}"}
        [[ "$LLM" == 0 ]] || python3 "$ROOT/bin/install_llm.py" --check ${NOARGS[@]+"${NOARGS[@]}"}
        exit 0
    fi
    say header "What setup would do (preview only; nothing is changed)"
    echo; echo "Tools and skills:"
    python3 "$ROOT/bin/install_runtime.py" --check ${NOARGS[@]+"${NOARGS[@]}"} | "${UI[@]}" preflight \
        || say note "Setup would stop here. The message above names the file that is in the way."
    [[ "$LLM" == 0 ]] || python3 "$ROOT/bin/install_llm.py" --check ${NOARGS[@]+"${NOARGS[@]}"} || true
    echo; echo "Helper tools (Homebrew and npm):"
    tools_plan | "${UI[@]}" tools $([[ "$COPYLEFT" == 1 ]] && echo --copyleft)
    LINKS_JSON=$(python3 "$ROOT/bin/agent_setup.py" links-plan)
    if [[ $("${UI[@]}" links-count <<<"$LINKS_JSON") != 0 ]]; then
        echo; echo "Shared rules links:"; "${UI[@]}" links <<<"$LINKS_JSON"
    fi
    echo; echo "Agent instructions files:"
    python3 "$ROOT/bin/agent_setup.py" rules --json ${LINKED[@]+"${LINKED[@]}"} | "${UI[@]}" rules
    echo; echo "Read guard for Claude Code:"
    python3 "$ROOT/bin/agent_setup.py" guard --json | "${UI[@]}" guard
    echo; echo "Optional, only if you ask for them:"
    echo "   --llm               on-device model runtime (this Mac has $(ram_gb) GB memory; see README RAM tiers)"
    echo "   --models            with the runtime, download the models this Mac's memory suits"
    echo "   --with-autorepair   check and repair the tools every 4 hours"
    echo "   --copyleft-tools    also the GPL/AGPL helper tools (video frames, fast PDF text)"
    exit 0
fi

if [[ "$MODE" == interactive ]]; then
    if ! has_tty; then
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

Setup takes a few minutes in 5 short steps. Press Return to accept the suggested
answer (the capital letter). You can remove everything later with one command.
INTRO
    step 1 "Install the tools"
    echo "   Adds the agentic-* commands to ~/.local/bin and their skills to ~/.agents/skills."
    echo "   If a file you made is already at one of those paths, setup stops and keeps yours."
    ask "Install the tools?" y || { echo; echo "No problem. Nothing was installed. Run this again any time."; exit 0; }
    python3 "$ROOT/bin/install_runtime.py" --check ${ARGS[@]+"${ARGS[@]}"} >/dev/null  # stop now, not after 3 more questions
    echo "   Good: nothing is in the way. It installs after the last question."
fi
SETUP=(python3 "$ROOT/bin/agent_setup.py")

if [[ "$MODE" == interactive ]]; then
    step 2 "Helper tools"
    if [[ "$TOOLS" == 0 ]]; then
        echo "   Skipped: you chose --no-tools."
    else
        echo "   Small command-line programs the skills call, installed with Homebrew and npm."
        echo "   Each one lets an agent get a short answer here instead of reading a whole file:"
        echo
        PLAN=$(tools_plan); "${UI[@]}" tools <<<"$PLAN"
        TOOLS=0
        if [[ $("${UI[@]}" tools-count steps <<<"$PLAN") != 0 ]] && ask "Install them?" y; then TOOLS=1; fi
        if [[ "$COPYLEFT" == 0 && $("${UI[@]}" tools-count copyleft <<<"$PLAN") != 0 ]] \
            && ask "Also install the copyleft tools (GPL/AGPL)?" n; then TOOLS=1; COPYLEFT=1; fi
    fi

    step 3 "Let your agents know the tools exist"
    if [[ "$RULES" == 0 ]]; then
        echo "   Skipped: you chose --no-rules, so agent instructions files are left alone."
    else
        echo "   Agents only use tools they are told about. Setup can add a short note (about"
        echo "   20 lines, clearly marked) to each agent's instructions file. A backup of each"
        echo "   file is saved first, and the rest of the file is untouched."
        LINKS_JSON=$("${SETUP[@]}" links-plan)
        if [[ $("${UI[@]}" links-count <<<"$LINKS_JSON") != 0 ]]; then
            echo; echo "   You keep your own rules in one folder. Setup links each agent's rules file to it:"
            "${UI[@]}" links <<<"$LINKS_JSON"
        fi
        echo
        PLAN_JSON=$("${SETUP[@]}" rules --json ${LINKED[@]+"${LINKED[@]}"})
        APPROVED=(--expect-plan "$(python3 -c 'import json,sys; print(json.load(sys.stdin)["plan_id"])' <<<"$PLAN_JSON")")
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

    if [[ "$GUARD" != 0 ]]; then
        GUARD_JSON=$("${SETUP[@]}" guard --json); GUARD=0
        if [[ "$GUARD_JSON" == *'"action": "add"'* ]]; then
            echo; echo "   Claude Code can also be stopped before it reads a whole PDF, video or huge file:"
            "${UI[@]}" guard <<<"$GUARD_JSON"
            if ask "Add the read guard?" y; then GUARD=1; fi
        fi
    fi

    RAM=$(ram_gb); RAM=${RAM%%.*}; [[ "$RAM" =~ ^[0-9]+$ ]] || RAM=0
    if [[ "$RAM" -ge 16 ]]; then  # under 16 GB no local model is worth it: the step is not offered at all
        step 4 "On-device models (recommended)"
        echo "   Models on this Mac summarize text, drive UI tests and give agents eyes (screenshots"
        echo "   and video) instead of the cloud. Picked for this Mac's $RAM GB of memory:"
        python3 -c "import sys; sys.path.insert(0, sys.argv[1]); from llm_roster import load_roster, recommended_set
r = {m['hf_id']: m for m in load_roster()['models']}; picks = recommended_set(int(sys.argv[2]))
[print('     ' + m.split('/')[-1] + ' (' + str(r[m]['disk_gb']) + ' GB' + (', ' + r[m]['role'] if r[m].get('role') else '') + ')') for m in picks]
print('   About %d GB to download once, into the Hugging Face cache; nothing runs until a tool asks.' % round(sum(r[m]['disk_gb'] for m in picks)))" "$ROOT/bin" "$RAM"
        if ask "Install the model runtime and download these models?" y; then LLM=1; MODELS=1
        elif ask "Install only the model runtime (download models later)?" n; then LLM=1; fi
    fi

    step 5 "Automatic health check (optional)"
    echo "   Checks the tools every 4 hours and repairs them if an update breaks something."
    echo "   It runs as a small macOS login item; ./install.sh --uninstall removes it."
    if ask "Turn on the health check?" n; then AUTOREPAIR=1; fi
    # Every answer is in. Apply them all in one locked run, so an uninstall or repair can't
    # land between installing the tools and adding the note.
    CHOSEN=()
    [[ "$RULES" == 1 ]] || CHOSEN+=(--no-rules)
    [[ "$LLM" == 0 ]] || CHOSEN+=(--llm)
    [[ "$MODELS" == 0 ]] || CHOSEN+=(--models)
    [[ "$AUTOREPAIR" == 0 ]] || CHOSEN+=(--with-autorepair)
    [[ "$TOOLS" == 1 ]] && CHOSEN+=(--tools) || CHOSEN+=(--no-tools)
    [[ "$COPYLEFT" == 0 ]] || CHOSEN+=(--copyleft-tools)
    [[ "$GUARD" == 1 ]] && CHOSEN+=(--guard) || CHOSEN+=(--no-guard)
    [[ ${#APPROVED[@]} -eq 0 ]] || CHOSEN+=("--expect-plan=${APPROVED[1]}")
    exec python3 "$ROOT/bin/install_lock.py" run -- bash "$0" --locked ${CHOSEN[@]+"${CHOSEN[@]}"} \
        ${LINKED[@]+"${LINKED[@]}"} ${ARGS[@]+"${ARGS[@]}"}
fi

# Default run: show the whole plan once and ask one question, then apply it all in the locked turn.
if [[ "$LOCKED" == 0 && "$TOOLS" == ask ]]; then
    if has_tty; then
        python3 "$ROOT/bin/install_runtime.py" --check ${ARGS[@]+"${ARGS[@]}"} >/dev/null  # stop before asking
        echo; say header "local-agent-tools setup"
        echo "   Your agents hand bulky work (PDFs, screenshots, logs, code search) to tools on this Mac,"
        echo "   so less goes to the cloud model. This is everything setup will do:"
        echo; echo "Commands and skills:"
        echo "   • agentic-* commands in ~/.local/bin and their skills in ~/.agents/skills"
        echo "     $(say dim 'if a file of yours is already there, setup stops and keeps it')"
        echo; echo "Helper tools (Homebrew and npm):"
        PLAN=$(tools_plan); "${UI[@]}" tools <<<"$PLAN"
        LINKS_JSON=$("${SETUP[@]}" links-plan)
        if [[ "$RULES" == 1 && $("${UI[@]}" links-count <<<"$LINKS_JSON") != 0 ]]; then
            echo; echo "Shared rules links:"; "${UI[@]}" links <<<"$LINKS_JSON"
        fi
        if [[ "$RULES" == 1 ]]; then
            echo; echo "Agent instructions files (a short marked note; a backup is saved first):"
            PLAN_JSON=$("${SETUP[@]}" rules --json ${LINKED[@]+"${LINKED[@]}"})
            APPROVED=(--expect-plan "$(python3 -c 'import json,sys; print(json.load(sys.stdin)["plan_id"])' <<<"$PLAN_JSON")")
            "${UI[@]}" rules <<<"$PLAN_JSON"
        fi
        if [[ "$GUARD" != 0 ]]; then
            GUARD_JSON=$("${SETUP[@]}" guard --json)
            if [[ "$GUARD_JSON" == *'"action": "add"'* ]]; then
                echo; echo "Read guard for Claude Code:"; "${UI[@]}" guard <<<"$GUARD_JSON"
            fi
        fi
        echo; echo "$(say dim 'Not included (ask with a flag): --llm on-device models, --with-autorepair health check.')"
        echo "$(say dim 'Undo everything later: ./install.sh --uninstall. Step by step instead: ./install.sh --interactive')"
        echo
        if [[ $("${UI[@]}" tools-count copyleft <<<"$PLAN") == 0 || "$COPYLEFT" == 1 ]]; then
            ask "Go ahead?" y && ANSWER=y || ANSWER=n
        else
            ANSWER=$(choose "Go ahead?")
        fi
        case "$ANSWER" in
            a) TOOLS=1; COPYLEFT=1; [[ "$GUARD" == 0 ]] || GUARD=1 ;;
            y) TOOLS=1; [[ "$GUARD" == 0 ]] || GUARD=1 ;;
            *) echo; echo "No problem. Nothing was changed. Run this again any time."; exit 0 ;;
        esac
    else
        TOOLS=0; GUARD=0; NOTOOLS_REASON=terminal
    fi
    CHOSEN=(--tools)
    [[ "$TOOLS" == 1 ]] || CHOSEN=(--no-tools)
    [[ "$COPYLEFT" == 0 ]] || CHOSEN+=(--copyleft-tools)
    [[ ${#APPROVED[@]} -eq 0 ]] || CHOSEN+=("--expect-plan=${APPROVED[1]}")
    [[ "$GUARD" == 1 ]] && CHOSEN+=(--guard) || CHOSEN+=(--no-guard)
    [[ -z "${NOTOOLS_REASON:-}" ]] || CHOSEN+=(--no-terminal)
    exec python3 "$ROOT/bin/install_lock.py" run -- bash "$0" --locked "$@" ${CHOSEN[@]+"${CHOSEN[@]}"}
fi

# Install, rules, model runtime and health check run as one turn under the install lock.
[[ "$LOCKED" == 1 ]] || exec python3 "$ROOT/bin/install_lock.py" run -- bash "$0" --locked "$@"

# Preflight everything already requested before changing anything.
python3 "$ROOT/bin/install_runtime.py" --check ${ARGS[@]+"${ARGS[@]}"} >/dev/null
[[ "$LLM" == 0 ]] || python3 "$ROOT/bin/install_llm.py" --check ${ARGS[@]+"${ARGS[@]}"} >/dev/null
echo; say header "Installing local-agent-tools"
say dim "   Setting up the tools' Python environment (the first run can take a minute)..."
python3 "$ROOT/bin/install_runtime.py" ${ARGS[@]+"${ARGS[@]}"} | "${UI[@]}" installed

if [[ "$TOOLS" == 1 ]]; then
    say dim "   Installing the helper tools with Homebrew and npm (a few minutes the first time)..."
    if ! "${TOOLBOX[@]}" setup --apply $([[ "$COPYLEFT" == 1 ]] && echo --copyleft) | "${UI[@]}" tools-done; then
        FAILED+=("helper tools")
    fi
fi
if [[ "$RULES" == 1 && $("${UI[@]}" links-count <<<"$("${SETUP[@]}" links-plan)") != 0 ]]; then
    echo "Shared rules links:"
    if "${SETUP[@]}" install --skip-conflicts 2>&1 | sed "s|$HOME|~|g; s/^/   /"; then :; else FAILED+=("shared rules links"); fi
fi
if [[ "$RULES" == 1 ]]; then
    echo "Agent instructions files:"
    "${SETUP[@]}" rules --apply --json ${APPROVED[@]+"${APPROVED[@]}"} ${LINKED[@]+"${LINKED[@]}"} | "${UI[@]}" rules
fi
if [[ "$GUARD" == 1 ]]; then
    "${SETUP[@]}" guard --apply --json | "${UI[@]}" guard || FAILED+=("read guard")
fi
if [[ "$LLM" == 1 ]]; then
    python3 "$ROOT/bin/install_llm.py" --check ${ARGS[@]+"${ARGS[@]}"} >/dev/null
    if python3 "$ROOT/bin/install_llm.py" ${ARGS[@]+"${ARGS[@]}"} >/dev/null; then say ok "On-device model runtime installed."
    else say note "The on-device model runtime did not install (the message above says why)." >&2; FAILED+=("on-device model runtime"); MODELS=0; fi
fi
if [[ "$MODELS" == 1 ]]; then
    LLM_HOME="${AGENTIC_LLM_HOME:-$HOME/.local/share/agentic-llm}"
    say dim "   Downloading the models for this Mac (resumes if interrupted; already-present models are skipped)..."
    if "$LLM_HOME/.venv/bin/python" "$LLM_HOME/bin/llm.py" models --recommended --apply >/dev/null; then say ok "On-device models ready."
    else say note "The model download did not finish. Run it again with: agentic-llm models --recommended --apply" >&2; FAILED+=("model download"); fi
fi
if [[ "$AUTOREPAIR" == 1 ]]; then
    if "$HOME/.local/bin/agentic-ready" install-agent >/dev/null; then say ok "Health check turned on."
    else say note "The health check could not start. Try again later with: agentic-ready install-agent" >&2; FAILED+=("health check"); fi
fi
TILDE="~"
STATE_JSON=$(python3 "$ROOT/bin/agentic_usage.py" state --json)
STATE=$(python3 -c 'import json,sys; print(json.load(sys.stdin)["state_dir"])' <<<"$STATE_JSON")
RETROS=$(python3 -c 'import json,os,sys; print(os.path.dirname(json.load(sys.stdin)["retros"]))' <<<"$STATE_JSON")
echo
if [[ ${#FAILED[@]} -gt 0 ]]; then
    say note "Setup finished, except: $(IFS=,; echo "${FAILED[*]}" | sed 's/,/, /g'). Everything else above is in place."
    echo "   Fix the problem shown above, then run ./install.sh again; finished steps are skipped safely."
    exit 1
fi
say ok "All set."
[[ "${NOTERM:-0}" == 0 ]] || echo "   Helper tools were not installed (no Terminal to ask in). Add them: ./install.sh --yes"
echo "   Next: restart your agent sessions, then ask any of them \"Which local tools do you have?\""
echo "   Check the tools any time:  agentic-ready"
echo "   Remove everything:         ${ROOT/#$HOME/$TILDE}/install.sh --uninstall"
if [[ "$RETROS" == "$STATE" ]]; then
    echo "   Your notes (field reports, instincts, retros) are kept in: ${STATE/#$HOME/$TILDE}"
else
    echo "   Your notes (field reports, instincts) are kept in: ${STATE/#$HOME/$TILDE}"
    echo "   Session retros are kept in:                       ${RETROS/#$HOME/$TILDE}"
fi
