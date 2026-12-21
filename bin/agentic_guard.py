#!/usr/bin/env python3
"""Keep routine large reads out of agent context with local-tool guidance.

Supported inputs are Claude-format Read, Gemini BeforeTool read_file, and
Codex PreToolUse view_image and plain Bash cat. The hook never runs a command
from its input. Bounded text reads and small image crops remain available.
Set AGENTIC_GUARD=off to opt out. Stdlib only, no network.

    agentic-guard inspect DIR [--json]

lists what a folder you were sent would execute with no install step: git hooks and command-valued git config in a
copied or zipped .git, agent settings hooks and MCP servers, a devcontainer initializeCommand, hidden Unicode in agent
instruction files, and code that runs a decoded payload. It reads files only; nothing in DIR is run, imported or
sourced, and symlinks out of DIR are not followed. Exit 1 when it finds something, 0 when clean, 2 on a usage error.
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
OFFICE_HINT = ('This is a {kind} file, a zip of XML: a raw read shows compressed bytes and misses text hidden '
               'in the document. Use `agentic-media search "words" --file FILE` (it indexes the text first).')
BINARY_HINT = ('This {suffix} file is really {kind}: a raw read dumps binary into context. {route}')
ROUTES = {'a PNG image': 'Use the image-efficient skill: `agentic-media info FILE`, then `agentic-media text FILE`.',
          'a JPEG image': 'Use the image-efficient skill: `agentic-media info FILE`, then `agentic-media text FILE`.',
          'a GIF image': 'Use the image-efficient skill: `agentic-media info FILE`.',
          'a WebP image': 'Use the image-efficient skill: `agentic-media info FILE`.',
          'a zip archive': 'List it with `unzip -l FILE` and read one member with `unzip -p FILE NAME | head`.',
          'gzip data': 'Read it with `gzip -dc FILE | head -n 60` or `rg -z PATTERN FILE`.',
          'binary data': 'Check it with `file FILE`; read text parts with `strings FILE | rg PATTERN`.'}
OFFICE = {'.docx': 'Word', '.pptx': 'PowerPoint', '.xlsx': 'Excel', '.epub': 'EPUB'}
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


def sniff(path):
    """What the first bytes say the file is: 'pdf', 'zip', an image or binary kind, or None for text."""
    try:
        with open(path, 'rb') as handle:
            head = handle.read(4096)
    except OSError:
        return None
    if head.startswith(b'%PDF-'):
        return 'pdf'
    if head.startswith(b'PK\x03\x04'):
        return 'zip'
    for magic, kind in ((b'\x89PNG\r\n\x1a\n', 'a PNG image'), (b'\xff\xd8\xff', 'a JPEG image'),
                        (b'GIF8', 'a GIF image'), (b'\x1f\x8b', 'gzip data')):
        if head.startswith(magic):
            return kind
    if head[:4] == b'RIFF' and head[8:12] == b'WEBP':
        return 'a WebP image'
    if b'\0' in head and not head.startswith((b'\xff\xfe', b'\xfe\xff')):  # UTF-16 text has NULs too
        return 'binary data'
    return None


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
    kind = sniff(path) if path.is_file() else None  # the name can lie; the first bytes do not
    if kind == 'pdf':
        return PDF_HINT
    if kind == 'zip' and suffix in OFFICE:
        return OFFICE_HINT.format(kind=OFFICE[suffix])
    if kind:
        kind = 'a zip archive' if kind == 'zip' else kind
        return BINARY_HINT.format(suffix=suffix or 'unnamed', kind=kind, route=ROUTES[kind])
    if size > TEXT_LIMIT and not ranged:
        return TEXT_HINT.format(size=size // 1000, lines=TEXT_LINES)
    return None


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if argv:  # installed hooks pass no arguments; anything on the command line is the CLI
        if argv[0] == 'inspect':
            from folder_inspect import inspect_command  # loaded only for the CLI: the hook stays as fast as before
            return inspect_command(argv[1:])
        print(__doc__ if argv[0] in ('-h', '--help') else 'usage: agentic-guard inspect DIR [--json]',
              file=sys.stdout if argv[0] in ('-h', '--help') else sys.stderr)
        return 0 if argv[0] in ('-h', '--help') else 2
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
