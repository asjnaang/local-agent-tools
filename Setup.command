#!/bin/bash
# Finder entrypoint: only the same reviewed local installer is executed.
set -euo pipefail
export PATH="$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:$PATH"
ROOT="$(cd "$(dirname "$0")" && pwd)"
finish() {
    local task_exit=$?
    if [ "$task_exit" -ne 0 ]; then
        echo "Setup stopped (exit $task_exit). Review the error above and README.md prerequisites." >&2
    fi
    if [ -t 0 ]; then
        read -r -p "Press Return to close this window. " _reply || true
    fi
}
trap finish EXIT
# One-click defaults: never overwrites your files; see README.md "What the one-click install does".
"$ROOT/install.sh" "$@"
if [ "$#" -eq 0 ]; then
    "$HOME/.local/bin/agentic-ready" || true
    echo "Setup complete. Restart your agent sessions; ask an agent which local tools it has."
fi
