#!/usr/bin/env python3
"""PreToolUse guard: stop agents loading whole PDFs, videos, large images or large text files into context.

Reads a Claude Code style hook event on stdin ({"tool_name": "Read", "tool_input": {"file_path": ...}})
and, for a PDF or an image over the size limit, exits 2 with the cheaper local route on stderr,
which the harness shows to the agent. A large text file read with no line range is blocked the
same way: unbounded Reads of big files were the largest measured re-read cost (64% on 2026-11-22).
An explicit offset or limit, even one covering the whole file, passes as a deliberate choice, and a
partial Read is enough for a later Edit. Everything else passes untouched (exit 0). Small images
(crops, thumbnails) pass so the image-efficient workflow can still look at its own crops.
Set AGENTIC_GUARD=off for one session to disable it. Stdlib only, no network.
"""
import json
import os
from pathlib import Path
import sys

IMAGE_LIMIT = int(os.environ.get('AGENTIC_GUARD_IMAGE_BYTES', 300_000))
TEXT_LIMIT = int(os.environ.get('AGENTIC_GUARD_TEXT_BYTES', 50_000))
IMAGES = {'.png', '.jpg', '.jpeg', '.gif', '.webp', '.heic', '.tif', '.tiff', '.bmp'}
VIDEOS = {'.mov', '.mp4', '.m4v', '.mkv', '.webm', '.avi'}
PDF_HINT = ('Whole PDFs are expensive in context. Use the pdf-efficient skill: '
            '`agentic-media index FILE`, then `agentic-media search "words" --file FILE` or '
            '`agentic-media pages FILE 2,5 --chars 6000`. Render one page only when pixels matter.')
IMAGE_HINT = ('This image is {size} KB. Use the image-efficient skill: `agentic-media info FILE`, '
              '`agentic-media crop FILE /tmp/crop.png --box l,t,r,b`, `agentic-media text FILE`; '
              'then Read the small crop. Set AGENTIC_GUARD=off only if the full image is required.')
VIDEO_HINT = ('Videos cannot be read directly; work on them like text. Overview: `agentic-media frames '
              'FILE NEWDIR` (distinct screens + one numbered sheet.png; `--even 5` or `--at 2:30` for fixed '
              'times, `--start/--end` to zoom in). Find a moment: `agentic-media index FILE`, then '
              '`agentic-media search "words" --file FILE`.')
TEXT_HINT = ('This file is {size} KB (~{tokens}K tokens) and the Read has no line range; it would stay '
             'in context for the rest of the session. Read only what the task needs: '
             '`agentic-code outline FILE` then `agentic-code symbol NAME FILE`, or `rg -n PATTERN FILE` '
             'then Read with offset and limit. If the whole file really is needed, Read again with an '
             'explicit offset and limit.')


def verdict(event):
    """Return a block message, or None to allow."""
    if os.environ.get('AGENTIC_GUARD', '').lower() == 'off' or event.get('tool_name') != 'Read':
        return None
    tool_input = event.get('tool_input') or {}
    path = Path(str(tool_input.get('file_path') or ''))
    suffix = path.suffix.lower()
    if suffix == '.pdf':
        return PDF_HINT
    if suffix in VIDEOS:
        return VIDEO_HINT
    try:
        size = path.stat().st_size
    except OSError:
        return None  # let the tool report a missing file itself
    if suffix in IMAGES:
        return IMAGE_HINT.format(size=size // 1000) if size > IMAGE_LIMIT else None
    ranged = tool_input.get('offset') is not None or tool_input.get('limit') is not None
    if size > TEXT_LIMIT and not ranged:
        return TEXT_HINT.format(size=size // 1000, tokens=size // 4000)
    return None


def main():
    try:
        event = json.load(sys.stdin)
    except (ValueError, OSError):
        return 0  # never break the agent on an unexpected payload
    message = verdict(event if isinstance(event, dict) else {})
    if message:
        print(message, file=sys.stderr)
        return 2
    return 0


if __name__ == '__main__':
    sys.exit(main())
