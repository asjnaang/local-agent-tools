#!/usr/bin/env bash
# Compatibility entry point for the UI tools and source checkout.
py="$(dirname "$0")/../.venv/bin/python"; [[ -x "$py" ]] || py=python3
exec "$py" "$(dirname "$0")/ask-local.py" "$@"
