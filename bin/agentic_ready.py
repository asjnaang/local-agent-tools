#!/usr/bin/env python3
"""Keep local-agent-tools ready after restarts, OS upgrades and repo updates.

    agentic-ready                 check everything, print one line per item
    agentic-ready --repair        also fix what is safe: reinstall stale or broken files from a
                                  clean repo checkout, restart the local LLM login agent
    agentic-ready --cached --quiet   for agent session-start hooks: print only problems and exit 0;
                                  a good status is reused for 6 hours, a failure is checked again

Also refreshes what this machine can run locally (machine_profile.py).
Never downloads models, installs new tools or edits rules; those are reported with the command
to run. Status: ~/.local/state/agentic-tools/ready.json. Stdlib only.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import plistlib
import shutil
import socket
import subprocess
import sys
import time
import urllib.parse
import urllib.request

sys.path.insert(0, str(Path(__file__).resolve().parent))
import harnesses  # noqa: E402
import llm_client  # noqa: E402
import python_floor  # noqa: E402
try:
    import machine_profile  # noqa: E402
except ImportError:  # an install older than the profile
    machine_profile = None

HOME = Path.home()
STATE = HOME / '.local/state/agentic-tools/ready.json'
BIN = Path(os.environ.get('AGENTIC_READY_BIN_DIR', HOME / '.local/bin'))
SKILLS_DIR = Path(os.environ.get('AGENTIC_READY_SKILLS_DIR', HOME / '.agents/skills'))
COMMANDS = ('agentic-media', 'agentic-tools', 'agentic-run', 'agentic-code', 'agentic-usage',
            'agent-setup', 'agentic-guard', 'agentic-ready',
            'agentic-ask', 'agentic-web-sweep', 'agentic-web-agent', 'agentic-ui-agent', 'agentic-long',
            'agentic-challenge')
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


def core_checks():
    """Probe the core tools without starting any models or services."""
    rows, rt = [], runtime()

    def add(item, ok, detail='', repair=None, status=None):
        rows.append({'item': item, 'ok': ok, 'detail': detail, 'repair': repair,
                     'status': status or ('ready' if ok else 'needs attention')})

    missing = [c for c in COMMANDS if not os.access(BIN / c, os.X_OK)]
    add('launchers', not missing, ', '.join(missing) and 'missing: ' + ', '.join(missing), 'install')
    media = shutil.which('agentic-media')
    if media and Path(media).resolve() == (BIN / 'agentic-media').resolve():
        add('shell PATH', True)
    else:
        add('shell PATH', True, f'Commands are not on PATH from {BIN}; use the full path or update PATH.',
            status='needs attention')
    if rt:
        code, out = sh([str(rt / '.venv/bin/python'), '-c', 'import PIL, pypdfium2'])
        add('media runtime', code == 0, '' if code == 0 else out[-200:], 'install')
    else:
        add('media runtime', False, 'not installed; run install.sh in local-agent-tools', None)
    if rt and os.access(rt / 'bin/native-vision', os.X_OK):
        add('native vision', True)
    else:
        add('native vision', True, ('Native OCR needs macOS 26 and its SDK.' if sys.platform == 'darwin' else
                                    'Native OCR is macOS only.') + ' Embedded PDF text still works.',
            status='unavailable')
    llm = Path(os.environ.get('AGENTIC_LLM_HOME', HOME / '.local/share/agentic-llm'))
    if (llm / '.venv/bin/python').is_file():
        add('on-device models', True, 'Runtime installed; check weights and memory when needed.', status='optional')
    else:
        add('on-device models', True, 'Model runtime is disabled; core tools need no weights.', status='optional')
    searxng = Path(os.environ.get('AGENTIC_SEARXNG_HOME', HOME / '.local/share/agentic-searxng'))
    if (searxng / '.venv/bin/python').is_file() and (searxng / 'bin/searxng_serve.py').is_file():
        add('web search', True, 'Local SearXNG installed; agentic-media websearch starts it on demand.', status='optional')
    else:
        add('web search', True, 'Not set up (optional): ./install.sh --with-websearch in local-agent-tools.',
            status='optional')
    return rows


def check():
    """Check the core and the configured harnesses and optional integrations."""
    rows, src = core_checks(), repo()

    def add(item, ok, detail='', repair=None, status=None):
        rows.append({'item': item, 'ok': ok, 'detail': detail, 'repair': repair,
                     'status': status or ('ready' if ok else 'needs attention')})

    stale = []
    if src:
        for skill in harnesses.SKILLS:
            mine, theirs = src / 'skills' / skill / 'SKILL.md', SKILLS_DIR / skill / 'SKILL.md'
            if mine.exists() and (not theirs.exists() or sha(mine) != sha(theirs)):
                stale.append(skill)
    # What this machine can run: refreshed on every full check, so --repair and OS updates are picked up.
    if machine_profile:
        profile = machine_profile.load(refresh=True)
        for item, ok, text in machine_profile.summary(profile)[2:]:
            rows.append({'item': item, 'ok': True, 'detail': text, 'repair': None,
                         'status': 'ready' if ok else 'unavailable'})
    add('skills current', not stale, stale and 'repo is newer: ' + ', '.join(stale), 'install')
    # The installer copies these scripts verbatim; a repo update leaves the copies behind until reinstalled.
    tools = []
    if src:
        for installed in sorted((runtime() / 'bin').glob('*.py')):
            mine = src / 'bin' / installed.name
            if mine.exists() and sha(mine) != sha(installed):
                tools.append(installed.name)
    add('tools current', not tools, tools and 'repo is newer: ' + ', '.join(tools), 'install')
    llm = Path(os.environ.get('AGENTIC_LLM_HOME', HOME / '.local/share/agentic-llm'))
    if src and (src / 'requirements-llm.lock').is_file() and (llm / '.venv/bin/python').is_file():
        old = python_floor.outdated(llm / '.venv', src / 'requirements-llm.lock')
        # A nudge, never a failure: --repair does not download a new model runtime.
        add('model runtime current', True, '' if not old else f"{len(old)} packages are missing or not the version in the repo's lock ({', '.join(old[:3])}"
            f"{', ...' if len(old) > 3 else ''}); set them right with ./install.sh --llm in local-agent-tools",
            status='optional' if old else None)
    if src and (src / 'benchmarks/record.py').exists():
        # A nudge, never a failure: results show where this machine's setup stands.
        saved = sorted((src / 'temp/benchmarks').glob('*.jsonl'), key=lambda f: f.stat().st_mtime)
        age = (time.time() - saved[-1].stat().st_mtime) / 86400 if saved else None
        if age is None or age > 14:
            rows.append({'item': 'benchmarks', 'ok': True, 'repair': None, 'status': 'suggested',
                         'detail': ('no results yet' if age is None else f'last run {age:.0f} days ago')
                         + '; run `python3 benchmarks/record.py efficiency` in the repo to see where this '
                         'setup stands, then open temp/benchmarks/report.html'})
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
        add('claude guard hook', True, '' if ok else 'off; the read guard is optional: agent-setup guard --apply',
            status=None if ok else 'optional')
    if (HOME / f'Library/LaunchAgents/{SIDEKICK}.plist').exists():
        try:
            urllib.request.urlopen('http://127.0.0.1:8080/v1/models', timeout=3).read(64)
            add('local LLM server', True)
        except OSError as error:
            add('local LLM server', False, f'not answering on :8080 ({error}); log '
                '~/Library/Logs/local-sidekick.log', 'sidekick')
        if bridge_entry() is not None or shutil.which('mlx-mcp-server'):  # the server is useful without it
            code, _ = sh(['mlx-mcp-server', '--help'], timeout=20)
            add('local-llm MCP bridge', code == 0, '' if code == 0 else
                'broken; run scripts/local-sidekick.sh bridge', None)
    rows += check_bridge()
    return rows


def refused(url):
    """Nothing listens on this local URL. A remote server, or one that wants a key, is not judged."""
    try:
        at = urllib.parse.urlsplit(url)
        if at.hostname not in ('127.0.0.1', 'localhost', '::1'):
            return False
        socket.create_connection((at.hostname, at.port or 80), timeout=3).close()
    except ConnectionRefusedError:
        return True
    except (OSError, ValueError):
        pass
    return False


def bridge_entry():
    """The local-llm entry Claude Code reads, or None."""
    try:
        return json.loads((HOME / '.claude.json').read_text())['mcpServers']['local-llm']
    except (OSError, ValueError, KeyError, TypeError):
        return None


def check_bridge():
    """The local-llm entry Claude Code reads: a URL or model the server does not have makes every call a 404."""
    try:
        env = bridge_entry().get('env') or {}
        base, model = env.get('MLX_BASE_URL', '').rstrip('/'), env.get('MLX_DEFAULT_MODEL', '')
    except AttributeError:
        return []
    fix = '; run scripts/local-sidekick.sh bridge, then restart Claude Code'

    def row(item, problem):
        return {'item': item, 'ok': not problem, 'detail': problem and problem + fix, 'repair': None,
                'status': 'needs attention' if problem else 'ready'}
    if not base:
        return []
    # The bridge appends /v1 itself.
    twice = base.endswith('/v1')
    rows = [row('local-llm MCP base URL', 'MLX_BASE_URL ends in /v1 (calls hit /v1/v1/...)' if twice else '')]
    served = None if twice or not model else llm_client.served_models(base + '/v1', timeout=3)
    # :8080 has its own line.
    if served is None and model and not twice and not base.endswith(':8080') and refused(base):
        rows.append(row('local-llm MCP model', 'nothing answers at its MLX_BASE_URL'))
    elif served is not None:
        rows.append(row('local-llm MCP model', '' if model in served else
                        f'asks for {model}, but the server has {", ".join(served[:3]) or "no model"}'))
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
                code, out = sh([sys.executable, str(src / 'bin/install_runtime.py'),
                                '--runtime', str(runtime()), '--bin-dir', str(BIN),
                                '--skills-dir', str(SKILLS_DIR)], timeout=900)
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
    """Recognize legacy jobs so uninstall can remove only those owned by the pack."""
    try:
        data = plistlib.loads(plist.read_bytes())
        return data.get('Label') == AGENT and (data.get('ProgramArguments') or [''])[0] == str(BIN / 'agentic-ready')
    except (OSError, ValueError, plistlib.InvalidFileException):
        return False


def checkup_tip():
    """One line nudging a checkup when none ran in the last 30 days, else ''."""
    source = repo()
    if not source:
        return ''
    # checkup-latest.json, not report.html: every record.py run rewrites the report, only a checkup writes this
    done = Path(os.environ.get('AGENTIC_BENCH_DIR') or source / 'temp/benchmarks') / 'checkup-latest.json'
    if done.exists() and time.time() - done.stat().st_mtime < 30 * 86400:
        return ''
    return ('tip: see where this setup stands and what to improve for its hardware: agentic-checkup '
            '(about a minute; the report stays on this machine)')


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('command', nargs='?', choices=['install-agent'])
    parser.add_argument('--repair', action='store_true')
    parser.add_argument('--quiet', action='store_true', help='print only problems')
    parser.add_argument('--cached', action='store_true', help='reuse a status under 6 hours old')
    parser.add_argument('--notify', action='store_true', help='macOS notification on problems')
    parser.add_argument('--core', action='store_true', help='check launcher and runtime basics without writing a cache')
    parser.add_argument('--json', action='store_true', help='emit the readiness rows as JSON')
    args = parser.parse_args()
    if args.command == 'install-agent':
        print('Automatic reinstall was removed. Run agentic-ready to check the tools.', file=sys.stderr)
        return 2
    rows, actions = None, []
    if args.core:
        rows = core_checks()
    elif args.cached and STATE.exists():
        try:
            status = json.loads(STATE.read_text())
            # a failure may be over by now, and a full check takes under a second
            if time.time() - status['checked'] < 6 * 3600 and all(r['ok'] for r in status['rows']):
                rows, actions = status['rows'], status.get('repairs', [])
        except (ValueError, KeyError, OSError):
            rows = None
    if rows is None:
        rows = check()
        # Older login jobs pass both flags. Scheduled checks must never repair.
        if args.repair and not args.notify and any(not r['ok'] for r in rows):
            actions = repair(rows)
            rows = check()
        save(rows, actions)
    bad = [r for r in rows if not r['ok']]
    if args.json:
        print(json.dumps({'rows': rows, 'repairs': actions}))
        return int(bool(bad))
    for r in rows if not args.quiet else bad:
        label = 'ok  ' if r['ok'] else 'FAIL'
        if r['ok'] and r.get('status', 'ready') != 'ready':
            label = 'note'
        print(f"{label} {r['item']}" + (f": {r['detail']}" if r['detail'] else ''))
    if bad and args.quiet:
        print('agentic-ready: local tools degraded; run `agentic-ready --repair` or tell the user.')
    for action in actions if not args.quiet else []:
        print('repair: ' + action)
    tip = '' if args.quiet else checkup_tip()
    if tip:
        print(tip)
    if bad and args.notify:
        sh(['osascript', '-e', f'display notification "{len(bad)} problem(s); run agentic-ready" '
            'with title "local-agent-tools"'])
    # a session-start hook that exits 1 shows the owner an empty error, and the agent never sees the lines above
    return 1 if bad and not (args.cached and args.quiet) else 0


if __name__ == '__main__':
    import python_floor
    python_floor.ensure()
    sys.exit(main())
