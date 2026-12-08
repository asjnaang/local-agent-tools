#!/bin/sh
# Install local pre-commit and commit-msg hooks that run scripts/check-leaks.py.
# Never overwrites a hook it did not write; rerun any time. Remove with --uninstall.
set -eu
root=$(git rev-parse --show-toplevel)
hooks=$(git rev-parse --git-path hooks)
case "$hooks" in /*) ;; *) hooks="$root/$hooks" ;; esac
mkdir -p "$hooks"
marker='# local-agent-tools leak hook'
for hook in pre-commit commit-msg; do
  path="$hooks/$hook"
  if [ "${1:-}" = "--uninstall" ]; then
    if [ -f "$path" ] && grep -q "$marker" "$path"; then rm "$path"; echo "removed $hook"; fi
    continue
  fi
  if [ -f "$path" ] && ! grep -q "$marker" "$path"; then
    echo "skip $hook: a hook already exists at $path; call scripts/check-leaks.py from it yourself" >&2
    continue
  fi
  if [ "$hook" = pre-commit ]; then args='--staged'; else args='--message "$1"'; fi
  cat > "$path" <<EOF
#!/bin/sh
$marker
exec python3 "\$(git rev-parse --show-toplevel)/scripts/check-leaks.py" $args
EOF
  chmod +x "$path"
  echo "installed $hook"
done
