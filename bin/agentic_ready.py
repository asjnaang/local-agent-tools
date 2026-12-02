#!/usr/bin/env python3
"""Keep local agentic tools ready after restarts, OS upgrades and repo updates.

    agentic-ready                 check everything, print one line per item
    agentic-ready --repair        also fix what is safe: reinstall stale or broken files from a
                                  clean repo checkout, restart the local LLM login agent
    agentic-ready --cached --quiet   for agent session-start hooks: print only problems, from
                                  the last status (rechecks when it is over 6 hours old)
    agentic-ready install-agent   run --repair --notify at every login and every 4 hours

Never downloads models, installs new tools or edits rules; those are reported with the command
to run. Status: ~/.local/state/agentic-tools/ready.json. Stdlib only.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import plistlib
import subprocess
import sys
import time
import urllib.request

sys.path.insert(0, str(Path(__file__).resolve().parent))
import harnesses  # noqa: E402

HOME = Path.home()
STATE = HOME / '.local/state/agentic-tools/ready.json'
BIN = HOME / '.local/bin'
COMMANDS = ('agentic-media', 'agentic-tools', 'agentic-run', 'agentic-code', 'agentic-usage',
            'agent-setup', 'agentic-guard', 'agentic-changelog', 'agentic-ready',
            'agentic-ask', 'agentic-web-sweep', 'agentic-web-agent', 'agentic-ui-agent')
SIDEKICK = 'com.local.sidekick'
AGENT = 'com.local.agentic-ready'
UID = os.getuid()


def sh(argv, timeout=30):
    try:
        r = subprocess.run(argv, capture_output=True, text=True, timeout=timeout)
        return r.returncode, (r.stdout + r.stderr).strip()
    except (OSError, subprocess.TimeoutExpired) as error:
        return 1, str(error)


def runtime():
    path = Path(os.environ.get('AGENTIC_MEDIA_HOME') or HOME / '.local/share/agentic-media')
    return path if (path / 'installed-files.json').exists() else None


def repo():
    rt = runtime()
    source = rt and rt / 'source-repo'
    path = Path(source.read_text().strip()) if source and source.exists() else None
    return path if path and (path / 'bin/install_runtime.py').exists() else None


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def check():
    """Return a list of {item, ok, detail, repair} rows."""
    rows, rt, src = [], runtime(), repo()

    def add(item, ok, detail='', repair=None):
        rows.append({'item': item, 'ok': ok, 'detail': detail, 'repair': repair})

    missing = [c for c in COMMANDS if not os.access(BIN / c, os.X_OK)]
    add('launchers', not missing, ', '.join(missing) and 'missing: ' + ', '.join(missing), 'install')
    if rt:
        code, out = sh([str(rt / '.venv/bin/python'), '-c', 'import PIL, pypdfium2'])
        add('media runtime', code == 0, '' if code == 0 else out[-200:], 'install')
        add('native vision', os.access(rt / 'bin/native-vision', os.X_OK), '', 'install')
    else:
        add('media runtime', False, 'not installed; run install.sh in local-agent-tools', None)
    stale = []
    if src:
        canonical = HOME / '.agents/skills'
        for skill in harnesses.SKILLS:
            mine, theirs = src / 'skills' / skill / 'SKILL.md', canonical / skill / 'SKILL.md'
            if mine.exists() and (not theirs.exists() or sha(mine) != sha(theirs)):
                stale.append(skill)
    add('skills current', not stale, stale and 'repo is newer: ' + ', '.join(stale), 'install')
    _, failures = harnesses.report(HOME)
    add('skills visible to every agent', not failures, '; '.join(failures), 'install')
    broken = [e['name'] for e in harnesses.present(HOME) if e.get('rules')
              and not (harnesses.harness_home(e, HOME) / e['rules']).exists()]
    add('shared rules linked', not broken, broken and 'missing for: ' + ', '.join(broken)
        + '; run agent-setup install', None)
    settings = HOME / '.claude/settings.json'
    if settings.exists():
        text = settings.read_text()
        ok = 'agentic-guard' in text
        add('claude guard hook', ok, '' if ok else 'agentic-guard not in ~/.claude/settings.json', None)
    if (HOME / f'Library/LaunchAgents/{SIDEKICK}.plist').exists():
        try:
            urllib.request.urlopen('http://127.0.0.1:8080/v1/models', timeout=3).read(64)
            add('local LLM server', True)
        except OSError as error:
            add('local LLM server', False, f'not answering on :8080 ({error}); log '
                '~/Library/Logs/local-sidekick.log', 'sidekick')
        code, _ = sh(['mlx-mcp-server', '--help'], timeout=20)
        add('local-llm MCP bridge', code == 0, '' if code == 0 else
            'broken; run scripts/local-sidekick.sh bridge', None)
        # The bridge appends /v1 itself; a base URL ending in /v1 makes every call 404 (/v1/v1/models).
        try:
            entry = json.loads((HOME / '.claude.json').read_text()).get('mcpServers', {}).get('local-llm', {})
        except (OSError, ValueError):
            entry = {}
        base = (entry.get('env') or {}).get('MLX_BASE_URL', '')
        if base:
            good = not base.rstrip('/').endswith('/v1')
            add('local-llm MCP base URL', good, '' if good else
                f'{base} ends in /v1 (calls hit /v1/v1/...); run scripts/local-sidekick.sh bridge', None)
    return rows


def repair(rows):
    done, src = [], repo()
    if any(not r['ok'] and r['repair'] == 'install' for r in rows):
        if not src:
            done.append('reinstall skipped: repo location unknown; run install.sh')
        else:
            code, dirty = sh(['git', '-C', str(src), 'status', '--porcelain', '--', 'bin', 'skills'])
            _, branch = sh(['git', '-C', str(src), 'branch', '--show-current'])
            if branch != 'main':
                done.append(f'reinstall skipped: repo is on {branch or "a detached HEAD"}, not main')
            elif code or dirty:
                done.append('reinstall skipped: repo has uncommitted bin/ or skills/ changes')
            else:
                code, out = sh([sys.executable, str(src / 'bin/install_runtime.py')], timeout=900)
                done.append('reinstalled' if code == 0 else 'reinstall failed: ' + out[-300:])
    if any(not r['ok'] and r['repair'] == 'sidekick' for r in rows):
        plist = HOME / f'Library/LaunchAgents/{SIDEKICK}.plist'
        if sh(['launchctl', 'bootstrap', f'gui/{UID}', str(plist)])[0]:
            sh(['launchctl', 'kickstart', '-k', f'gui/{UID}/{SIDEKICK}'])
        done.append('restarted local LLM server (model load can take a minute)')
    return done


def save(rows, actions):
    STATE.parent.mkdir(parents=True, exist_ok=True)
    STATE.write_text(json.dumps({'checked': time.time(), 'rows': rows, 'repairs': actions}, indent=1))


def owns_agent_plist(plist):
    """True only for a plist this tool wrote: our label running our launcher."""
    try:
        data = plistlib.loads(plist.read_bytes())
        return data.get('Label') == AGENT and (data.get('ProgramArguments') or [''])[0] == str(BIN / 'agentic-ready')
    except (OSError, ValueError, plistlib.InvalidFileException):
        return False


def install_agent():
    plist = HOME / f'Library/LaunchAgents/{AGENT}.plist'
    if plist.exists() and not owns_agent_plist(plist):
        print(f'refusing to replace {plist}: not written by agentic-ready; move it aside first')
        return 1
    log = HOME / 'Library/Logs/agentic-ready.log'
    data = {'Label': AGENT, 'ProgramArguments': [str(BIN / 'agentic-ready'), '--repair', '--notify'],
            'RunAtLoad': True, 'StartInterval': 4 * 3600, 'StandardOutPath': str(log),
            'StandardErrorPath': str(log), 'EnvironmentVariables': {
                'PATH': f'{BIN}:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin'}}
    plist.parent.mkdir(parents=True, exist_ok=True)
    plist.write_bytes(plistlib.dumps(data))
    sh(['launchctl', 'bootout', f'gui/{UID}/{AGENT}'])
    code, out = sh(['launchctl', 'bootstrap', f'gui/{UID}', str(plist)])
    print(f'login agent {plist}: ' + ('loaded' if code == 0 else 'load failed: ' + out))
    return code


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('command', nargs='?', choices=['install-agent'])
    parser.add_argument('--repair', action='store_true')
    parser.add_argument('--quiet', action='store_true', help='print only problems')
    parser.add_argument('--cached', action='store_true', help='reuse a status under 6 hours old')
    parser.add_argument('--notify', action='store_true', help='macOS notification on problems')
    args = parser.parse_args()
    if args.command == 'install-agent':
        return install_agent()
    rows, actions = None, []
    if args.cached and STATE.exists():
        try:
            status = json.loads(STATE.read_text())
            if time.time() - status['checked'] < 6 * 3600:
                rows, actions = status['rows'], status.get('repairs', [])
        except (ValueError, KeyError, OSError):
            rows = None
    if rows is None:
        rows = check()
        if args.repair and any(not r['ok'] for r in rows):
            actions = repair(rows)
            rows = check()
        save(rows, actions)
    bad = [r for r in rows if not r['ok']]
    for r in rows if not args.quiet else bad:
        print(f"{'ok  ' if r['ok'] else 'FAIL'} {r['item']}" + (f": {r['detail']}" if r['detail'] else ''))
    if bad and args.quiet:
        print('agentic-ready: local tools degraded; run `agentic-ready --repair` or tell the user.')
    for action in actions if not args.quiet else []:
        print('repair: ' + action)
    if bad and args.notify:
        sh(['osascript', '-e', f'display notification "{len(bad)} problem(s); run agentic-ready" '
            'with title "local-agent-tools"'])
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main())
