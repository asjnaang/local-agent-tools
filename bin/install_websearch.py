#!/usr/bin/env python3
"""Install the optional local SearXNG that agentic-media websearch starts when it needs it.

Everything lives in one folder (AGENTIC_SEARXNG_HOME, default ~/.local/share/agentic-searxng): SearXNG
at a pinned commit, its own Python 3.12 environment from requirements-searxng.lock, and a settings.yml
that listens on 127.0.0.1 only. Nothing starts at login; the server exits after 15 idle minutes."""
import argparse
import json
import os
from pathlib import Path
import secrets
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
REPO = 'https://github.com/searxng/searxng'
COMMIT = '7338ddb4683a620c534c4803b7c29dc091949131'
MARKER = 'agentic-searxng.json'
SETTINGS = '''# Local SearXNG for agentic-media websearch. Your edits are kept on reinstall.
use_default_settings: true
server:
  secret_key: "{secret}"
  bind_address: "127.0.0.1"
  port: 8888
  limiter: false
  public_instance: false
  image_proxy: false
search:
  formats: [html, json]
valkey:
  url: false
'''


def runtime_dir():
    return Path(os.environ.get('AGENTIC_SEARXNG_HOME') or Path.home() / '.local/share/agentic-searxng').expanduser().absolute()


def check(runtime):
    missing = [tool for tool in ('uv', 'git') if not shutil.which(tool)]
    if missing:
        raise SystemExit('Missing prerequisite ' + ' and '.join(missing) + ': run  brew install ' + ' '.join(missing))
    if runtime.is_symlink():
        raise SystemExit(f'Conflict: refusing symlink destination {runtime}')
    if runtime.exists() and any(runtime.iterdir()) and not (runtime / MARKER).is_file():
        raise SystemExit(f'Conflict: {runtime} exists and was not made by this setup; move it or set AGENTIC_SEARXNG_HOME')


def run(*command, cwd=None):
    subprocess.run(command, cwd=cwd, check=True, stdout=subprocess.DEVNULL)


def install(runtime):
    runtime.mkdir(parents=True, exist_ok=True)
    (runtime / MARKER).write_text(json.dumps({'commit': COMMIT, 'state': 'installing'}) + '\n')
    source = runtime / 'searxng'
    head = subprocess.run(['git', '-C', str(source), 'rev-parse', 'HEAD'], capture_output=True, text=True).stdout.strip() \
        if (source / '.git').is_dir() else ''
    if head != COMMIT:
        if source.exists():
            shutil.rmtree(source)
        source.mkdir()
        run('git', 'init', '-q', cwd=source)
        run('git', 'fetch', '-q', '--depth', '1', REPO, COMMIT, cwd=source)
        run('git', 'checkout', '-q', 'FETCH_HEAD', cwd=source)
    venv = runtime / '.venv'
    run('uv', 'venv', '--quiet', '--allow-existing', '--python', '3.12', str(venv))  # uv fetches 3.12 if needed
    run('uv', 'pip', 'sync', '--quiet', '--require-hashes', '--python', str(venv / 'bin/python'),
        str(ROOT / 'requirements-searxng.lock'))
    (runtime / 'bin').mkdir(exist_ok=True)
    shutil.copyfile(ROOT / 'bin/searxng_serve.py', runtime / 'bin/searxng_serve.py')
    settings = runtime / 'settings.yml'
    if not settings.exists():
        settings.write_text(SETTINGS.format(secret=secrets.token_hex(16)))
        settings.chmod(0o600)
    (runtime / MARKER).write_text(json.dumps({'commit': COMMIT, 'state': 'installed'}) + '\n')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--check', action='store_true', help='Read-only prerequisite and conflict check')
    args = parser.parse_args()
    runtime = runtime_dir()
    check(runtime)
    if args.check:
        print(json.dumps({'preflight': 'passed', 'runtime': str(runtime), 'mutated': False}))
        return
    install(runtime)
    print(json.dumps({'installed': 'searxng', 'runtime': str(runtime), 'commit': COMMIT[:9]}))


if __name__ == '__main__':
    sys.path.insert(0, str(ROOT / 'bin'))
    import install_lock  # one install, repair or uninstall at a time
    install_lock.run_locked(main, sys.argv[1:])
