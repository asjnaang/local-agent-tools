#!/usr/bin/env python3
"""Keep routine large reads out of agent context with local-tool guidance.

Supported inputs are Claude-format Read, Gemini BeforeTool read_file, and
Codex PreToolUse view_image and plain Bash cat. The hook never runs a command
from its input. Bounded text reads and small image crops remain available.
Set AGENTIC_GUARD=off to opt out. Stdlib only, no network.
"""
import json
import os
from pathlib import Path
import shlex
import sys

IMAGE_LIMIT = int(os.environ.get('AGENTIC_GUARD_IMAGE_BYTES', 300_000))
TEXT_LIMIT = int(os.environ.get('AGENTIC_GUARD_TEXT_BYTES', 50_000))
TEXT_LINES = 60
IMAGES = {'.png', '.jpg', '.jpeg', '.gif', '.webp', '.heic', '.tif', '.tiff', '.bmp'}
VIDEOS = {'.mov', '.mp4', '.m4v', '.mkv', '.webm', '.avi'}
PDF_HINT = ('Whole PDFs are expensive in context. Use the pdf-efficient skill: '
            '`agentic-media index FILE`, then `agentic-media search "words" --file FILE` or '
            '`agentic-media pages FILE 2,5 --chars 6000`. Render one page only when pixels matter.')
IMAGE_HINT = ('This image is {size} KB. Use the image-efficient skill: `agentic-media info FILE`, '
              '`agentic-media crop FILE /tmp/crop.png --box l,t,r,b`, `agentic-media text FILE`; '
              'then Read the small crop.')
VIDEO_HINT = ('Videos cannot be read directly; work on them like text. Overview: `agentic-media frames '
              'FILE NEWDIR` (distinct screens + one numbered sheet.png; `--even 5` or `--at 2:30` for fixed '
              'times, `--start/--end` to zoom in). Find a moment: `agentic-media index FILE`, then '
              '`agentic-media search "words" --file FILE`.')
TEXT_HINT = ('This file is {size} KB. Use `agentic-code outline FILE`, '
             '`agentic-code symbol NAME FILE` or scoped `rg -n PATTERN FILE`. '
             'For a direct read, use an explicit offset and limit of at most {lines} lines.')


def cat_paths(command):
    """Recognize only a plain cat with literal filenames and no redirection."""
    if not isinstance(command, str) or any(char in command for char in "\n\r;&|<>`$*?[]{}"):
        return ()
    try:
        words = shlex.split(command)
    except ValueError:
        return ()
    if not words or words[0] not in ('cat', '/bin/cat'):
        return ()
    paths = words[2:] if words[1:2] == ['--'] else words[1:]
    return paths if all(path and not path.startswith(('-', '~')) for path in paths) else ()


def verdict(event):
    """Return a block message, or None to allow."""
    if os.environ.get('AGENTIC_GUARD', '').lower() == 'off':
        return None
    tool = event.get('tool_name')
    inputs = event.get('tool_input')
    if not isinstance(inputs, dict):
        return None
    cwd = event.get('cwd')
    base = Path(cwd) if isinstance(cwd, str) and Path(cwd).is_absolute() else Path.cwd()
    if tool == 'Bash' and event.get('hook_event_name') == 'PreToolUse':
        for name in cat_paths(inputs.get('command')):
            if message := check_read(base / name, ranged=False):
                return message
        return None
    if tool in ('Read', 'read_file'):
        name = inputs.get('file_path')
    elif tool == 'view_image' and event.get('hook_event_name') == 'PreToolUse':
        name = inputs.get('path')
    else:
        return None
    if not isinstance(name, str) or not name or '\0' in name:
        return None
    limit = inputs.get('limit')
    ranged = type(limit) is int and 1 <= limit <= TEXT_LINES
    return check_read(base / name, ranged)


def check_read(path, ranged):
    suffix = path.suffix.lower()
    if suffix == '.pdf':
        return PDF_HINT
    if suffix in VIDEOS:
        return VIDEO_HINT
    try:
        size = path.stat().st_size
    except (OSError, ValueError):
        return None  # let the tool report a missing file itself
    if suffix in IMAGES:
        return IMAGE_HINT.format(size=size // 1000) if size > IMAGE_LIMIT else None
    if size > TEXT_LIMIT and not ranged:
        return TEXT_HINT.format(size=size // 1000, lines=TEXT_LINES)
    return None


def main():
    try:
        event = json.load(sys.stdin)
    except (ValueError, OSError):
        return 0  # never break the agent on an unexpected payload
    message = verdict(event if isinstance(event, dict) else {})
    if message and event.get('hook_event_name') == 'BeforeTool':
        print(json.dumps({'decision': 'deny', 'reason': message}))
        return 0
    if message:
        print(message, file=sys.stderr)
        return 2
    return 0


if __name__ == '__main__':
    sys.exit(main())
