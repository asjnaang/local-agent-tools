"""`agentic-guard inspect DIR`: what a folder you were sent would execute with no install step.

Git hooks and command-valued git config in a copied or zipped .git, agent settings hooks and MCP servers, a
devcontainer initializeCommand, hidden Unicode in agent instruction files, and code that runs a decoded payload.
Reads files only: nothing in DIR is run, imported or sourced, and links out of DIR are not followed. Stdlib,
Python 3.9. Kept out of agentic_guard.py so the read hook, which runs before every file read, loads no more code.
"""
import json
import os
from pathlib import Path
import re
import sys

GIT_COMMAND_KEYS = re.compile(r'^(?:core\.(?:fsmonitor|sshcommand|pager|editor|askpass|hookspath|gitproxy|alternaterefscommand)|diff\.external'
                              r'|filter\..+\.(?:clean|smudge|process)|diff\..+\.textconv|credential(?:\..+)?\.helper'
                              r'|gpg(?:\..+)?\.program|merge\..+\.driver|(?:diff|merge)tool\..+\.cmd|sequence\.editor'
                              r'|interactive\.difffilter|remote\..+\.(?:uploadpack|receivepack)|submodule\..+\.update'
                              r'|alias\..+)$', re.I)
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
MINIFIED = re.compile(r'(?:\.min|\.bundle|[.-]chunk[.-][0-9a-f]*)\.[cm]?js$', re.I)
LONG_LINE = 5000  # minified or generated code; skipped and counted
SOURCE_SUFFIXES = {'.js', '.mjs', '.cjs', '.ts', '.jsx', '.tsx', '.py', '.sh', '.bash', '.zsh', '.rb', '.php', '.pl'}
SKIP_DIRS = {'.git', 'node_modules', 'vendor', 'third_party', '.venv', 'venv', '__pycache__', 'site-packages',
             'dist', 'build', '.tox'}
RUNS = re.compile(r'(?:\b(?:eval|exec|execSync|execFile|spawn|spawnSync|Function|system|popen)\s*\('
                  r'|\bchild_process\b|\bos\.system\b|\bsubprocess\.\w+\s*\(|\|\s*(?:ba|z)?sh\b|\|\s*(?:python3?|node)\b)')
DECODES = re.compile(r'(?:\batob\s*\(|b64decode|decodebytes|decodestring|Buffer\.from\([^)]*["\'](?:base64|hex)["\']'
                     r'|fromCharCode|bytes\.fromhex|unhexlify|codecs\.decode|base64\s+(?:-d|--decode)|xxd\s+-r)')
MAX_FILES, MAX_BYTES = 20000, 1_000_000
# A decoded value kept in a variable and run a few lines later. Only calls that run text as code or as a shell line
# count, so handing decoded data to a program or to a regular expression's .exec() does not.
ASSIGNS = re.compile(r'(?:^|[\s;(])\$?([A-Za-z_]\w*)\s*(?::[^=]{1,40})?=(?!=)')
RUNS_NAME = re.compile(r'(?:(?<![.\w])(?:eval|exec|Function|system|popen)|\b(?:execSync|os\.system|os\.popen|child_process\.exec))\s*\(\s*\$?([A-Za-z_]\w*)'
                       r'|\bsubprocess\.\w+\s*\(\s*([A-Za-z_]\w*)\s*,[^)]{0,200}\bshell\s*=\s*True'
                       r'|(?<![.\w])eval\s+"?\$\{?([A-Za-z_]\w*)')
FLOW_LINES = 40
MAX_INSTRUCTION_BYTES = 50_000_000  # all instruction files together


def _inside(root, path):
    try:
        path.resolve().relative_to(root)
        return True
    except (ValueError, OSError):
        return False


def _rel(root, path):
    try:
        return str(path.relative_to(root))
    except ValueError:
        return str(path)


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
        where = _rel(root, path) + f':{number}'
        if GIT_INCLUDE_KEYS.match(key):
            target = (path.parent / Path(value).expanduser()) if not value.startswith('~') else Path(value).expanduser()
            if _inside(root, target) and target.is_file():
                _git_config(root, target.resolve(), add, seen, depth + 1)
            else:
                add(where, 'git include', f'{key} points outside the folder ({value[:80]}); not followed')
        elif GIT_COMMAND_KEYS.match(key):
            low = key.lower()
            if low.startswith(('alias.', 'submodule.')) and not value.startswith('!'):  # only !CMD runs a program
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
    if not _inside(root, folder):
        add(_rel(root, folder), 'git hook',
            'the hooks folder links outside the folder; git runs whatever is there, and it was not read')
        return
    for hook in sorted(folder.iterdir()):
        if hook.name.endswith('.sample'):
            continue
        where = _rel(root, hook)
        if hook.is_symlink():  # git follows the link: report it, never read the target
            target = os.readlink(hook)
            outside = '' if _inside(root, hook) else ', outside the folder'
            add(where, 'git hook', f'{hook.name} links to {target[:80]}{outside}; git runs it on the matching command')
        elif hook.is_file() and os.access(hook, os.X_OK):
            add(where, 'git hook', f'{hook.name} runs on the matching git command')


def _git(root, add):
    git = root / '.git'
    if git.is_symlink() and not _inside(root, git):
        add('.git', 'git include', 'a link to a git folder outside this folder; its config and hooks were not read')
        return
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
        if not _inside(root, git / name):
            add(_rel(root, git / name), 'git include', 'a link to a file outside the folder; git uses it, and it was not read')
        elif (git / name).is_file():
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
    names = {name for name in INSTRUCTION_FILES if '/' not in name}
    for folder, dirs, found in os.walk(root, followlinks=False):  # agents also load the file nearest the code they edit
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS)
        if Path(folder) != root:
            files += [Path(folder) / name for name in sorted(names.intersection(found))]
    read = 0
    for path in dict.fromkeys(files):
        if not path.is_file() or path.is_symlink():
            continue
        if path.stat().st_size > MAX_BYTES:
            add(_rel(root, path), 'unreadable', 'over 1 MB, so it was not checked; no real instruction file is that large')
            continue
        read += path.stat().st_size
        if read > MAX_INSTRUCTION_BYTES:
            add(_rel(root, path), 'unreadable', 'too many instruction files; this one and the rest were not checked')
            break
        for number, line in enumerate(path.read_text(errors='replace').splitlines(), 1):
            hidden = HIDDEN.findall(line[1:] if number == 1 and line.startswith('\ufeff') else line)
            if hidden:
                codes = ' '.join(sorted({f'U+{ord(c):04X}' for c in hidden}))
                add(f'{path.relative_to(root)}:{number}', 'hidden unicode',
                    f'{len(hidden)} invisible character(s) ({codes}) in text an agent reads as instructions')


def _payloads(root, add, skipped):
    count = 0
    for folder, dirs, names in os.walk(root, followlinks=False):
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS)
        for name in sorted(names):
            path = Path(folder) / name
            if path.suffix.lower() not in SOURCE_SUFFIXES or path.is_symlink():
                continue
            if MINIFIED.search(name):
                skipped.append(_rel(root, path))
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
            lines = text.splitlines()
            if any(len(line) > LONG_LINE for line in lines):  # minified or generated: every line matches something
                skipped.append(_rel(root, path))
                continue
            decoded = {}  # variable: line where it last received a decoded value
            for number, line in enumerate(lines, 1):
                held = any(number - decoded.get(m[1] or m[2] or m[3], -FLOW_LINES) < FLOW_LINES for m in RUNS_NAME.finditer(line))
                names = [m for m in ASSIGNS.finditer(line) if not line[:m.start(1)].strip(' \t$')
                         or re.search(r'(?:;|\b(?:const|let|var|export|local))\s*\$?$', line[:m.start(1)])]
                for name, after in zip(names, names[1:] + [None]):
                    end = min(name.end() + 200, after.start() if after else len(line))
                    alias = re.fullmatch(r'\s*"?\$?\{?([A-Za-z_]\w*)\}?"?\s*;?\s*', line[name.end():end])
                    if DECODES.search(line, name.end(), end) or (alias and number - decoded.get(alias[1], -FLOW_LINES) < FLOW_LINES):
                        decoded[name[1]] = number
                    else:
                        decoded.pop(name[1], None)
                if held or any(DECODES.search(line, max(0, run.start() - 200), run.start()) if run.group().startswith('|')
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
    skipped = []
    truncated = _payloads(root, add, skipped)
    return {'dir': str(root), 'findings': findings, 'truncated_after_files': MAX_FILES if truncated else None,
            'not_checked': ['install scripts (package.json, setup.py, conftest.py, ...)', '.envrc',
                            'editor tasks that run on folder open', 'binaries']
            + ([f'{len(skipped)} minified or generated source file(s), e.g. {skipped[0]}'] if skipped else []),
            'minified_skipped': skipped}


def inspect_text(result):
    found = result['findings']
    if not found:
        text = ('Nothing in this folder runs on a git command or when an agent starts here, and no code was '
                'seen running a payload it decodes just before.')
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
    if argv[:1] in (['-h'], ['--help']):
        print(__doc__.strip() + '\n\nusage: agentic-guard inspect DIR [--json]')
        return 0
    args = [a for a in argv if a != '--json']
    if len(args) != 1 or not Path(args[0]).expanduser().is_dir():
        print('usage: agentic-guard inspect DIR [--json]  (DIR must be a folder)', file=sys.stderr)
        return 2
    result = inspect(args[0])
    print(json.dumps(result, indent=2) if '--json' in argv else inspect_text(result))
    return 1 if result['findings'] else 0

