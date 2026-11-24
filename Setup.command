#!/bin/bash
# Finder entrypoint: only the same reviewed local installer is executed.
set -euo pipefail
export PATH="$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:$PATH"
ROOT="$(cd "$(dirname "$0")" && pwd)"
finish() {
    local task_exit=$?
    if [ "$task_exit" -ne 0 ]; then
        echo >&2
        echo "Setup stopped before it finished (code $task_exit). The message above says why;" >&2
        echo "README.md lists what is needed under Prerequisites. Once that is fixed, it is safe to run setup again." >&2
    fi
    if [ -t 0 ]; then
        read -r -p "Press Return to close this window."  _reply || true
    fi
}
trap finish EXIT
# One-click defaults: never overwrites your files; see README.md "What the one-click install does".
"$ROOT/install.sh" "$@"
if [ "$#" -eq 0 ]; then
    echo; echo "Checking that everything works:"
    "$HOME/.local/bin/agentic-ready" || true
fi
