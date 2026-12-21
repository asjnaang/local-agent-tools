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
import re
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


# --- inspect: what a folder runs before anyone installs anything ------------------------------------------------
GIT_COMMAND_KEYS = re.compile(r'^(?:core\.(?:fsmonitor|sshcommand|pager|editor|askpass|hookspath)|diff\.external'
                              r'|filter\..+\.(?:clean|smudge|process)|diff\..+\.textconv|credential(?:\..+)?\.helper'
                              r'|gpg(?:\..+)?\.program|alias\..+)$', re.I)
GIT_INCLUDE_KEYS = re.compile(r'^(?:include|includeif\..+)\.path$', re.I)
GIT_WHEN = {'core.fsmonitor': 'every git status', 'core.sshcommand': 'fetch and push', 'core.pager': 'log and diff',
            'core.editor': 'commit', 'core.askpass': 'a credential prompt', 'diff.external': 'diff',
            'core.hookspath': 'commits and checkouts'}
AGENT_SETTINGS = {'.claude/settings.json': ('hooks', 'statusLine', 'apiKeyHelper'),
                  '.claude/settings.local.json': ('hooks', 'statusLine', 'apiKeyHelper'),
                  '.gemini/settings.json': ('hooks', 'mcpServers')}
MCP_FILES = ('.mcp.json', '.cursor/mcp.json', '.vscode/mcp.json')
DEVCONTAINERS = ('.devcontainer.json', '.devcontainer/devcontainer.json')
INSTRUCTION_FILES = ('AGENTS.md', 'CLAUDE.md', 'GEMINI.md', '.cursorrules', '.github/copilot-instructions.md')
INSTRUCTION_DIRS = ('.claude/commands', '.claude/skills', '.cursor/rules')
HIDDEN = re.compile('[\u061c\u200b-\u200f\u202a-\u202e\u2060\u2066-\u2069\ufeff\U000e0000-\U000e007f]')
SOURCE_SUFFIXES = {'.js', '.mjs', '.cjs', '.ts', '.jsx', '.tsx', '.py', '.sh', '.bash', '.zsh', '.rb', '.php', '.pl'}
SKIP_DIRS = {'.git', 'node_modules', 'vendor', 'third_party', '.venv', 'venv', '__pycache__', 'site-packages',
             'dist', 'build', '.tox'}
RUNS = re.compile(r'(?:\b(?:eval|exec|execSync|execFile|spawn|spawnSync|Function|system|popen)\s*\('
                  r'|\bchild_process\b|\bos\.system\b|\bsubprocess\.\w+\s*\(|\|\s*(?:ba|z)?sh\b|\|\s*(?:python3?|node)\b)')
DECODES = re.compile(r'(?:\batob\s*\(|b64decode|decodebytes|decodestring|Buffer\.from\([^)]*["\'](?:base64|hex)["\']'
                     r'|fromCharCode|bytes\.fromhex|unhexlify|codecs\.decode|base64\s+(?:-d|--decode)|xxd\s+-r)')
MAX_FILES, MAX_BYTES = 20000, 1_000_000


def _inside(root, path):
    try:
        path.resolve().relative_to(root)
        return True
    except (ValueError, OSError):
        return False


def _jsonc(text):
    """JSON with // and /* */ comments and trailing commas (VS Code and devcontainer files)."""
    out, i, quote = [], 0, False
    while i < len(text):
        c = text[i]
        if quote:
            out.append(c)
            if c == '\\':
                out.append(text[i + 1:i + 2])
                i += 1
            elif c == '"':
                quote = False
        elif c == '"':
            quote = True
            out.append(c)
        elif text.startswith('//', i):
            i = text.find('\n', i)
            i = len(text) if i < 0 else i - 1
        elif text.startswith('/*', i):
            i = text.find('*/', i + 2)
            i = len(text) if i < 0 else i + 1
        else:
            out.append(c)
        i += 1
    return json.loads(re.sub(r',(\s*[}\]])', r'\1', ''.join(out)))


def _line_of(text, needle):
    at = text.find(needle)
    return text.count('\n', 0, at) + 1 if at >= 0 else 1


def _git_config(root, path, add, seen, depth=0):
    if depth > 5 or path in seen:
        return
    seen.add(path)
    try:
        lines = path.read_text(errors='replace').splitlines()
    except OSError:
        return
    section = ''
    for number, raw in enumerate(lines, 1):
        line = raw.strip()
        head = re.match(r'\[\s*([A-Za-z0-9.-]+)(?:\s+"((?:[^"\\]|\\.)*)")?\s*\]', line)
        if head:
            section = head.group(1).lower() + ('.' + head.group(2) if head.group(2) is not None else '')
            line = line[head.end():].strip()
        if not line or line[0] in '#;' or '=' not in line or not section:
            continue
        name, value = (part.strip() for part in line.split('=', 1))
        key, value = f'{section}.{name}', value.strip('"')
        where = str(path.relative_to(root)) + f':{number}'
        if GIT_INCLUDE_KEYS.match(key):
            target = (path.parent / Path(value).expanduser()) if not value.startswith('~') else Path(value).expanduser()
            if _inside(root, target) and target.is_file():
                _git_config(root, target.resolve(), add, seen, depth + 1)
            else:
                add(where, 'git include', f'{key} points outside the folder ({value[:80]}); not followed')
        elif GIT_COMMAND_KEYS.match(key):
            low = key.lower()
            if low.startswith('alias.') and not value.startswith('!'):
                continue
            if low == 'core.fsmonitor' and value.lower() in ('true', 'false', '0', '1', 'yes', 'no', 'on', 'off', ''):
                continue
            when = GIT_WHEN.get(low) or ('running the alias' if low.startswith('alias.') else 'git commands')
            add(where, 'git config', f'{key} = {value[:80]} (runs on {when})')
            if low == 'core.hookspath':
                hooks = (path.parent.parent / value) if not os.path.isabs(value) else Path(value)
                if _inside(root, hooks):
                    _git_hooks(root, hooks, add)


def _git_hooks(root, folder, add):
    if not folder.is_dir():
        return
    for hook in sorted(folder.iterdir()):
        if hook.is_file() and not hook.is_symlink() and not hook.name.endswith('.sample') and os.access(hook, os.X_OK):
            add(str(hook.relative_to(root)), 'git hook', f'{hook.name} runs on the matching git command')


def _git(root, add):
    git = root / '.git'
    if git.is_file():  # a worktree or submodule: "gitdir: PATH"
        target = Path(git.read_text(errors='replace').partition('gitdir:')[2].strip() or '.')
        git = target if target.is_absolute() else root / target
        if not _inside(root, git):
            add('.git', 'git include', 'gitdir points outside the folder; its config and hooks were not checked')
            return
    elif not git.is_dir() and (root / 'HEAD').is_file() and (root / 'objects').is_dir():
        git = root  # a bare repository
    if not git.is_dir():
        return
    seen = set()
    for name in ('config', 'config.worktree'):
        if (git / name).is_file():
            _git_config(root, (git / name).resolve(), add, seen)
    _git_hooks(root, git / 'hooks', add)


def _agents(root, add):
    def load(rel):
        path = root / rel
        if not path.is_file():
            return None, None
        if not _inside(root, path):
            add(rel, 'unreadable', 'a link that points outside the folder; check it by hand')
            return None, None
        text = path.read_text(errors='replace')
        try:
            return _jsonc(text), text
        except ValueError:
            add(rel, 'unreadable', 'not valid JSON, so it was not checked; read it by hand before starting an agent')
            return None, None
    for rel, keys in AGENT_SETTINGS.items():
        data, text = load(rel)
        for key in keys if isinstance(data, dict) else ():
            if data.get(key):
                add(f'{rel}:{_line_of(text, chr(34) + key + chr(34))}', 'agent settings',
                    f'"{key}" runs a command when an agent starts or works here')
    for rel in MCP_FILES:
        data, text = load(rel)
        servers = (data.get('mcpServers') or data.get('servers') or {}) if isinstance(data, dict) else {}
        for name, server in servers.items() if isinstance(servers, dict) else ():
            if isinstance(server, dict) and server.get('command'):
                add(f'{rel}:{_line_of(text, chr(34) + name + chr(34))}', 'mcp server',
                    f'"{name}" starts `{str(server["command"])[:60]}` when an agent loads this folder')
    for rel in DEVCONTAINERS + tuple(str(p.relative_to(root)) for p in sorted((root / '.devcontainer').glob('*/devcontainer.json'))):
        data, text = load(rel)
        if isinstance(data, dict) and data.get('initializeCommand'):
            add(f'{rel}:{_line_of(text, chr(34) + "initializeCommand")}', 'devcontainer',
                'initializeCommand runs on your machine, outside the container, when the container is opened')
    files = [root / rel for rel in INSTRUCTION_FILES]
    for folder in INSTRUCTION_DIRS:
        if (root / folder).is_dir() and _inside(root, root / folder):
            files += sorted(p for p in (root / folder).rglob('*') if p.is_file() and not p.is_symlink())
    for path in files:
        if not path.is_file() or path.is_symlink():
            continue
        for number, line in enumerate(path.read_text(errors='replace').splitlines(), 1):
            hidden = HIDDEN.findall(line[1:] if number == 1 and line.startswith('\ufeff') else line)
            if hidden:
                codes = ' '.join(sorted({f'U+{ord(c):04X}' for c in hidden}))
                add(f'{path.relative_to(root)}:{number}', 'hidden unicode',
                    f'{len(hidden)} invisible character(s) ({codes}) in text an agent reads as instructions')


def _payloads(root, add):
    count = 0
    for folder, dirs, names in os.walk(root, followlinks=False):
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS)
        for name in sorted(names):
            path = Path(folder) / name
            if path.suffix.lower() not in SOURCE_SUFFIXES or path.is_symlink():
                continue
            count += 1
            if count > MAX_FILES:
                return True
            try:
                if path.stat().st_size > MAX_BYTES:
                    continue
                text = path.read_text(errors='replace')
            except OSError:
                continue
            for number, line in enumerate(text.splitlines(), 1):
                if any(DECODES.search(line, max(0, run.start() - 200), run.start()) if run.group().startswith('|')
                       else DECODES.search(line, run.end(), run.end() + 200) for run in RUNS.finditer(line)):
                    add(f'{path.relative_to(root)}:{number}', 'decoded payload',
                        'runs code it decodes first (base64, hex or char codes), which hides what it does')
    return False


def inspect(folder):
    root = Path(folder).expanduser().resolve()
    findings = []
    def add(where, kind, what):
        findings.append({'where': where, 'kind': kind, 'what': what})
    _git(root, add)
    _agents(root, add)
    truncated = _payloads(root, add)
    return {'dir': str(root), 'findings': findings, 'truncated_after_files': MAX_FILES if truncated else None,
            'not_checked': ['install scripts (package.json, setup.py, conftest.py, ...)', '.envrc',
                            'editor tasks that run on folder open', 'binaries']}


def inspect_text(result):
    found = result['findings']
    if not found:
        text = ('Nothing in this folder runs on a git command or when an agent starts here, and no code runs a '
                'decoded payload.')
    else:
        text = f'{len(found)} thing(s) in this folder would run without an install step:\n' + '\n'.join(
            f'  {f["where"]}  {f["kind"]}: {f["what"]}' for f in found[:50])
        if len(found) > 50:
            text += f'\n  ... {len(found) - 50} more (--json lists all)'
        text += ('\nRead these before running git, an agent or a dev container in this folder. Inspecting ran '
                 'nothing from it.')
    if result['truncated_after_files']:
        text += f'\nOnly the first {result["truncated_after_files"]} source files were scanned for payloads.'
    return text + '\nNot checked: ' + ', '.join(result['not_checked']) + '.'


def inspect_command(argv):
    args = [a for a in argv if a != '--json']
    if len(args) != 1 or not Path(args[0]).expanduser().is_dir():
        print('usage: agentic-guard inspect DIR [--json]  (DIR must be a folder)', file=sys.stderr)
        return 2
    result = inspect(args[0])
    print(json.dumps(result, indent=2) if '--json' in argv else inspect_text(result))
    return 1 if result['findings'] else 0


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if argv:  # installed hooks pass no arguments; anything on the command line is the CLI
        if argv[0] == 'inspect':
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
