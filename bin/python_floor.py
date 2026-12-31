"""Python 3.13 or newer for every tool, and the small shell launchers that start it.

ensure() is the first call of a program that somebody may start with macOS's own Python 3.9: a git hook
written by an older version, `agentic-ready --repair` after a `git pull`, or a command typed in a checkout.
It restarts the program on a newer Python, or says in one line what to do. Keep the syntax of this file,
and of every file that calls ensure(), readable by Python 3.9: that Python has to parse it first.
"""
import os
import re
import shlex
import shutil
import subprocess
import sys

FLOOR = (3, 13)
WANTED = '>=3.13'
# Git clients and apps started from the Dock run with a short PATH that misses uv.
UV_FOLDERS = ('~/.local/bin', '/opt/homebrew/bin', '/usr/local/bin', '~/.cargo/bin')
FIX = 'uv python install 3.13'


def find_uv():
    path = os.pathsep.join([os.environ.get('PATH', ''), *map(os.path.expanduser, UV_FOLDERS)])
    return shutil.which('uv', path=path)


def new_enough(python):
    if not python or not os.access(python, os.X_OK):
        return False
    test = f'import sys; sys.exit(sys.version_info < {FLOOR})'
    return subprocess.run([python, '-c', test], capture_output=True).returncode == 0


def find_python():
    """A Python 3.13 or newer already on this machine, else None. Never downloads one, and never picks
    the environment of the project it happens to run in."""
    home = os.environ.get('AGENTIC_MEDIA_HOME') or os.path.expanduser('~/.local/share/agentic-media')
    managed = os.path.join(home, '.venv/bin/python')
    if new_enough(managed):
        return managed
    uv = find_uv()
    if uv:
        found = subprocess.run([uv, 'python', 'find', '--system', '--no-python-downloads', WANTED],
                               capture_output=True, text=True).stdout.strip()
        if new_enough(found):
            return found
    return None


def ensure():
    if sys.version_info >= FLOOR:
        return
    python = find_python()
    if python and os.path.isfile(sys.argv[0]):
        os.execv(python, [python, *sys.argv])
    raise SystemExit(f'{os.path.basename(sys.argv[0])} needs Python 3.13 or newer; this is '
                     f'{sys.version_info[0]}.{sys.version_info[1]}. Run  {FIX}  and try again.')


def launcher(python, argv, env=(), options=(), stdlib=False):
    """A /bin/sh launcher for argv. Python starts once, where a Python launcher would start it twice.
    stdlib: the tool needs no package, so with its environment gone any new enough Python may run it.
    Every value is quoted, so a path never becomes a shell command."""
    lines = ['#!/bin/sh', f'py={shlex.quote(str(python))}']
    if stdlib:
        folders = ':'.join(f.replace('~', '$HOME') for f in UV_FOLDERS)
        lines.append(f'[ -x "$py" ] || py=$(PATH="$PATH:{folders}"; '
                     f'uv python find --system --no-python-downloads "{WANTED}" 2>/dev/null)')
    lines.append('[ -x "$py" ] || { echo "${0##*/}: its Python environment is missing; '
                 'run ./install.sh in the local-agent-tools checkout again" >&2; exit 1; }')
    for name, value, keep in env:  # keep: a value the user already set wins
        lines.append(f'd={shlex.quote(str(value))}')
        lines.append(f'{name}="${{{name}:-$d}}"; export {name}' if keep else f'{name}="$d"; export {name}')
    lines.append(' '.join(['exec "$py"', *options, *(shlex.quote(str(a)) for a in argv), '"$@"']))
    return ('\n'.join(lines) + '\n').encode()


def recover_env(venv):
    """Undo a switch to a new Python that was killed halfway, so the environment and its extras are found again."""
    staged, old = venv.with_name('.venv-new'), venv.with_name('.venv-old')
    if old.exists() and not venv.exists():
        old.rename(venv)
    for leftover in (staged, old):
        shutil.rmtree(leftover, ignore_errors=True)


def build_env(venv, locks):
    """A Python 3.13 environment at venv with exactly the packages of locks. An environment on another
    Python version is replaced only once its successor is complete, so a failed download changes nothing."""
    recover_env(venv)

    def uv(*args):
        subprocess.run(['uv', *map(str, args)], check=True)

    def sync(target):
        uv('pip', 'sync', '--quiet', '--require-hashes', '--python', target / 'bin/python', *locks)

    version = subprocess.run([str(venv / 'bin/python'), '-c', 'import sys; print(*sys.version_info[:2])'],
                             capture_output=True, text=True).stdout.split() if (venv / 'bin/python').exists() else []
    if version == ['3', '13'] or not venv.exists():
        uv('venv', '--quiet', '--allow-existing', '--python', '3.13', venv)
        return sync(venv)
    staged, old = venv.with_name('.venv-new'), venv.with_name('.venv-old')
    try:
        uv('venv', '--quiet', '--relocatable', '--python', '3.13', staged)
        sync(staged)
    except BaseException:
        shutil.rmtree(staged, ignore_errors=True)
        raise
    venv.rename(old)
    staged.rename(venv)
    shutil.rmtree(old, ignore_errors=True)
    print(f'Moved {venv.parent.name} to Python 3.13. If a server from it is running, restart it.')


def outdated(venv, lock):
    """The packages the lock pins that venv lacks or has in another version. Read from the folder names, so it starts
    nothing. A pin for other machines only (`; sys_platform == ...`) may be missing."""
    def plain(name):
        return re.sub('[-_.]+', '-', name).lower()
    folders = [folder.name[:-len('.dist-info')].rpartition('-') for folder in venv.glob('lib/python3*/site-packages/*.dist-info')]
    found = {plain(name): version for name, _, version in folders}
    with open(str(lock)) as stream:
        pins = re.findall(r'^([\w.-]+)(?:\[[^\]]*\])?==([^\s;\\]+)[ \t]*(;?)', stream.read(), re.M)
    return sorted(plain(name) for name, version, marker in pins if found.get(plain(name), version if marker else None) != version)
