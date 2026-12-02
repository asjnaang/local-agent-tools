#!/usr/bin/env bash
# Compatibility entry point for the UI tools and source checkout.
exec python3 "$(dirname "$0")/ask-local.py" "$@"
