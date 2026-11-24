#!/usr/bin/env bash
# Token-lean web UI testing: agent-browser does the driving, the local model reads the big pages.
#   scripts/ui-web.sh SESSION open URL          start or reuse an isolated Chrome session
#   scripts/ui-web.sh SESSION snap [REGEX]      save the full interactive snapshot locally; print its path,
#                                               size and the matching lines (default: controls, no table cells)
#   scripts/ui-web.sh SESSION text [CSS]        visible text of CSS (default: visible <section>s holding an h1)
#   scripts/ui-web.sh SESSION status            visible [role=status]/[role=alert]/[aria-live] messages
#   scripts/ui-web.sh SESSION ask "question"    ask the local model (scripts/ask-local.sh) about the last
#                                               snapshot and page text, so neither enters the agent context
#   scripts/ui-web.sh SESSION wait REGEX [SEC]  poll status+text until REGEX matches (default 120 s)
#   scripts/ui-web.sh SESSION close             close the session
#   scripts/ui-web.sh SESSION <agent-browser args...>   pass-through (click @e1, fill @e2 text, select ...)
# Env: UI_WEB_DIR (default ${TMPDIR:-/tmp}/ui-web), UI_WEB_MAX (60 printed lines), UI_WEB_TIMEOUT (60 s per call). Refs (@eN) die on
# page changes: snap again after each action that re-renders. Output is filtered of browser-update
# banners only; exit status is agent-browser's.
set -uo pipefail
[ $# -ge 2 ] || { sed -n 2,15p "$0"; exit 2; }
session=$1; cmd=$2; shift 2
here=$(cd "$(dirname "$0")" && pwd)
AB=${AGENT_BROWSER:-$HOME/.local/share/agentic-tools/browser/node_modules/.bin/agent-browser}
[ -x "$AB" ] || AB=$(command -v agent-browser) || { echo "agent-browser missing: agentic-tools install --profile browser" >&2; exit 127; }
dir=${UI_WEB_DIR:-${TMPDIR:-/tmp}/ui-web}; mkdir -p "$dir"
max=${UI_WEB_MAX:-60}
tmo=${UI_WEB_TIMEOUT:-60}  # seconds per agent-browser call; a hung call returns 124 instead of blocking the agent
ab() { timeout "$tmo" "$AB" --session "$session" "$@" 2> >(grep -v -E 'CVE-|agent-browser install|behind the current stable' >&2) \
       | grep -v -E 'CVE-|agent-browser install|behind the current stable'; return "${PIPESTATUS[0]}"; }
evaljs() { ab eval "$1" | python3 -c 'import json,signal,sys
signal.signal(signal.SIGPIPE,signal.SIG_DFL)
raw=sys.stdin.read().strip()
try: v=json.loads(raw)
except ValueError: v=raw
print(v if isinstance(v,str) else json.dumps(v))'; }
page_text() {
  local css=${1:-}
  if [ -n "$css" ]; then evaljs "(()=>{const e=document.querySelector($(printf %s "$css" | python3 -c 'import json,sys;print(json.dumps(sys.stdin.read()))'));return e?e.innerText:'(no element matches)'})()"
  else evaljs "[...document.querySelectorAll('section')].filter(s=>s.offsetParent&&s.querySelector('h1')).map(s=>s.innerText).join('\n')||document.body.innerText"; fi
}
status_text() { evaljs "[...document.querySelectorAll('[role=status],[role=alert],[aria-live]')].filter(e=>e.offsetParent&&e.innerText.trim()).map(e=>e.innerText.trim()).join('\n')"; }
case $cmd in
  snap)
    n=$(ls "$dir"/"$session"-*.snap 2>/dev/null | wc -l | tr -d ' '); out=$dir/$session-$((n+1)).snap
    ab snapshot -i > "$out"; rc=$?
    echo "# $out ($(wc -l < "$out" | tr -d ' ') lines)"
    if [ $# -ge 1 ]; then grep -n -E "$1" "$out" | head -"$max"
    else grep -n -v -E '^\s*- (cell|columnheader|row) ' "$out" | grep -v -E 'option "#[0-9]' | head -"$max"; fi
    exit $rc ;;
  text) page_text "${1:-}" | head -"$max" ;;
  status) status_text ;;
  ask)
    [ $# -ge 1 ] || { echo "ask needs a question" >&2; exit 2; }
    last=$(ls -t "$dir"/"$session"-*.snap 2>/dev/null | head -1)
    txt=$dir/$session-page.txt; { echo "== visible text =="; page_text; echo "== status =="; status_text; } > "$txt"
    exec "$here/ask-local.sh" "$1" "$txt" ${last:+"$last"} ;;
  wait)
    [ $# -ge 1 ] || { echo "wait needs a REGEX" >&2; exit 2; }
    end=$(( $(date +%s) + ${2:-120} ))
    while :; do
      hit=$( { status_text; page_text; } | grep -m3 -E "$1")
      [ -n "$hit" ] && { echo "$hit"; exit 0; }
      [ "$(date +%s)" -ge "$end" ] && { echo "timeout waiting for /$1/" >&2; status_text >&2; exit 1; }
      sleep 3
    done ;;
  open)  # the first call of a session starts its daemon, which inherits this call's stdout/stderr: give it /dev/null
    # so no pipe stays open forever, then confirm the page from a normal call
    timeout "${UI_WEB_OPEN_TIMEOUT:-30}" "$AB" --session "$session" open "$@" >/dev/null 2>&1; rc=$?
    ab get url; exit $rc ;;
  *) ab "$cmd" "$@" ;;
esac
