#!/usr/bin/env bash
# One unattended pass of IMPROVE.md by a headless agent, in a separate git worktree. Never pushes.
#
#   scripts/improve.sh [--if-needed] [--dry-run] [claude|codex] [max-turns]   default: claude 40
#   scripts/improve.sh --install-weekly     run --if-needed every Sunday 10:00 (login agent)
#
# --if-needed skips the run (no tokens spent) when the field reports (`agentic-usage state`) have
# no open Broken:/Gap: line. Work happens on branch improve/auto-YYYYMMDD in ../.<checkout>-improve,
# so the main checkout and any session using it are untouched. Review and merge the branch yourself.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
LABEL="com.local.agentic-improve"
IF_NEEDED=0; DRY=0
while [[ "${1:-}" == --* ]]; do
    case "$1" in
        --if-needed) IF_NEEDED=1 ;;
        --dry-run) DRY=1 ;;
        --install-weekly)
            PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
            LOG="$HOME/Library/Logs/agentic-improve.log"
            cat > "$PLIST" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
<key>Label</key><string>$LABEL</string>
<key>ProgramArguments</key><array><string>$ROOT/scripts/improve.sh</string><string>--if-needed</string></array>
<key>StartCalendarInterval</key><dict><key>Weekday</key><integer>0</integer><key>Hour</key><integer>10</integer><key>Minute</key><integer>0</integer></dict>
<key>EnvironmentVariables</key><dict><key>PATH</key><string>$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin</string></dict>
<key>StandardOutPath</key><string>$LOG</string><key>StandardErrorPath</key><string>$LOG</string>
</dict></plist>
EOF
            launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null || true
            launchctl bootstrap "gui/$(id -u)" "$PLIST" && echo "weekly improvement pass scheduled: $PLIST"
            exit 0 ;;
        *) echo "improve: unknown option $1" >&2; exit 2 ;;
    esac
    shift
done
AGENT="${1:-claude}"
TURNS="${2:-40}"
cd "$ROOT"
STATE_JSON=$(python3 bin/agentic_usage.py state --json)
state() { python3 -c 'import json,sys; print(json.load(sys.stdin)[sys.argv[1]])' "$1" <<<"$STATE_JSON"; }
REPORTS=$(state field_reports); LOG_TSV=$(state improvements)
echo "improve: field reports $REPORTS"
OPEN=$(grep -E '^(Broken|Gap):' "$REPORTS" 2>/dev/null | grep -v '<' | grep -vc 'fixed:' || true)
echo "$(date '+%F %T') improve: $OPEN open field-report item(s)"
if [[ "$IF_NEEDED" == 1 && "$OPEN" == 0 ]]; then
    echo 'improve: nothing open; skipped (no tokens spent)'
    exit 0
fi
[[ "$DRY" == 1 ]] && { echo "improve: dry run; would start $AGENT for one item"; exit 0; }
WORK="$(dirname "$ROOT")/.$(basename "$ROOT")-improve"
BRANCH="improve/auto-$(date +%Y%m%d)"
BASE=main   # always start from main, never from an earlier pass's unmerged branch
[[ -d "$WORK" ]] || git worktree add -q --detach "$WORK" "$BASE"
cd "$WORK"
[[ -z "$(git status --porcelain)" ]] || { echo "improve: $WORK has uncommitted changes; review it first" >&2; exit 1; }
if git show-ref -q --verify "refs/heads/$BRANCH"; then git switch -q "$BRANCH"; else git switch -q -c "$BRANCH" "$BASE"; fi
PROMPT="Follow IMPROVE.md in this repository for exactly one item, end to end (keep or discard,
log it in $LOG_TSV, commit on this branch). Field reports: $REPORTS. Do not push, download, add dependencies, run install.sh or edit
rules outside this repository. Finish with three lines: item, status, score_tokens before -> after."
case "$AGENT" in
    # Headless runs cannot answer permission prompts: allow edits in this worktree and the
    # commands IMPROVE.md needs. `git push` is denied, but python3 can run anything: a fence
    # against mistakes, not a sandbox. The work stays on a local branch for human review.
    claude) claude -p "$PROMPT" --max-turns "$TURNS" --permission-mode acceptEdits \
        --allowedTools 'Edit(./**)' 'Write(./**)' "Edit($(dirname "$LOG_TSV")/**)" "Write($(dirname "$LOG_TSV")/**)" 'Bash(git *)' 'Bash(python3 *)' "Bash($HOME/.local/share/*)" \
            'Bash(agentic-* *)' 'Bash(rg *)' 'Bash(sed *)' 'Bash(ls *)' 'Bash(cat *)' \
        --disallowedTools 'Bash(git push)' 'Bash(git push *)' ;;
    codex) codex exec "$PROMPT" ;;
    *) echo "improve: unknown agent $AGENT (claude|codex)" >&2; exit 2 ;;
esac
RESULT=$(tail -1 "$LOG_TSV" | cut -f3,5,6)
echo "improve: $RESULT (branch $BRANCH in $WORK)"
osascript -e "display notification \"$(echo "$RESULT" | tr -d '"' | cut -c1-120)\" with title \"Tool improvement pass\"" 2>/dev/null || true
