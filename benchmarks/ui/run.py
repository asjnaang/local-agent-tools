#!/usr/bin/env python3
"""UI-agent suite: real UI tasks for the local agents, scored on saved app state, never on a model's claim.

    python3 benchmarks/ui/run.py [--driver web|mac|vscode] [--only TEXT] [--eyes] [--json-out FILE]
    python3 benchmarks/record.py ui --model ID --runtime "ENGINE FLAGS" --repeat 2   # history and comparisons

Three groups, each run through the repo's own agents (scripts/local-web-agent.py, scripts/local-ui-agent.py):
- web: a local settings console (fixture.html) whose every action is saved to state.txt; a task passes only
  when a regex over that file holds, which also catches collateral damage (a second toggle flipped, the
  project deleted). Needs agent-browser (agentic-tools install --profile browser).
- mac: Calculator tasks, checked on the result the app shows (accessibility text). Needs macOS and cua-driver.
- vscode: an isolated VS Code (throwaway user-data, extensions and workspace folders) attached over its
  debugging port; checked on files it writes. Needs macOS and the VS Code app.

The task pattern (a goal, a setup, a deterministic state check; no screenshot or model judging) follows
macbench (MIT) and OSWorld (Apache-2.0); the tasks themselves are written for this repo. A group whose tool
is missing is reported as skipped, never passed. Set AGENTIC_EYES_MAX_SIDE (0 = native size) with --eyes to
compare screenshot sizes; each verdict needs two runs per side. Exit 1 when any case fails.
Python 3.9 compatible; starts nothing that outlives the run.
"""
import argparse
import json
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import urllib.request

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))
import fixture  # noqa: E402

TASKS = HERE / 'tasks.json'
WEB_AGENT = ROOT / 'scripts/local-web-agent.py'
UI_AGENT = ROOT / 'scripts/local-ui-agent.py'
AGENT_BROWSER = os.environ.get('AGENT_BROWSER') or os.path.expanduser(
    '~/.local/share/agentic-tools/browser/node_modules/.bin/agent-browser')
VSCODE = os.environ.get('VSCODE_CLI') or shutil.which('code') or \
    '/Applications/Visual Studio Code.app/Contents/Resources/app/bin/code'
DENY = r'\b(delete|remove|reset|uninstall|sign ?(in|out|up)|log ?(in|out)|buy|pay)\b'  # Save, Next, Confirm allowed
TASK_SECONDS = 300


def load(only=(), drivers=()):
    tasks = json.loads(TASKS.read_text())
    return [t for t in tasks if (not drivers or t['driver'] in drivers)
            and (not only or any(o in t['name'] for o in only))]


def state_ok(task, folder):
    """A web task's check: its regex over the saved state.txt (multiline)."""
    path = Path(folder) / 'state.txt'
    return path.is_file() and re.search(task['state'], path.read_text(), re.M) is not None


def missing(driver):
    """Why a driver cannot run on this machine, or None."""
    if driver == 'web':
        return None if os.access(AGENT_BROWSER, os.X_OK) else 'agent-browser not installed (--profile browser)'
    if sys.platform != 'darwin':
        return 'needs macOS'
    if driver == 'mac':
        return None if shutil.which('cua-driver') else 'cua-driver not installed'
    if driver == 'vscode':
        return None if os.access(VSCODE, os.X_OK) else 'VS Code not found (set VSCODE_CLI)'
    return f'unknown driver {driver}'


def agent(argv, scenario, folder, timeout=TASK_SECONDS):
    """Run one scenario through an agent script; returns its result dict (verdict, steps, seconds, evidence)."""
    folder = Path(folder)
    (folder / 'scenario.json').write_text(json.dumps([scenario]))
    out = folder / 'result.json'
    out.unlink(missing_ok=True)
    started = time.monotonic()
    try:
        proc = subprocess.run([sys.executable, *map(str, argv), '--scenarios', str(folder / 'scenario.json'),
                               '--json', str(out)], cwd=folder, capture_output=True, text=True, timeout=timeout)
        log = (proc.stdout + proc.stderr)[-1500:]
    except subprocess.TimeoutExpired:
        return {'verdict': 'ERROR', 'steps': 0, 'seconds': timeout, 'evidence': f'timed out after {timeout} s'}
    if not out.is_file():
        return {'verdict': 'ERROR', 'steps': 0, 'seconds': round(time.monotonic() - started, 1),
                'evidence': 'agent wrote no result: ' + log[-300:]}
    results = json.loads(out.read_text())
    return results[0] if results else {'verdict': 'ERROR', 'steps': 0, 'seconds': 0, 'evidence': 'empty result'}


def web_case(task, work, args):
    folder = work / 'web'
    fixture.reset(folder)
    server, url = fixture.serve(folder)
    try:
        scenario = {'name': task['name'], 'goal': task['goal'], 'deny': DENY,
                    'expect_file': {'path': 'state.txt', 'contains': task['state']}}
        argv = [WEB_AGENT, '--url', url, '--max-steps', args.max_steps, '--session', f'ui-suite-{os.getpid()}']
        result = agent(argv + (['--eyes'] if args.eyes else []), scenario, folder)
    finally:
        server.shutdown()
    result['state_ok'] = state_ok(task, folder)  # re-read after the run: a later action may have undone it
    return result


def mac_case(task, work, args):
    scenario = {k: task[k] for k in ('name', 'goal', 'expect', 'bundle_id', 'fresh') if k in task}
    return agent([UI_AGENT, 'mac', '--bundle-id', task['bundle_id'], '--max-steps', args.max_steps],
                 scenario, work / 'mac')


def free_port():
    import socket
    with socket.socket() as s:
        s.bind(('127.0.0.1', 0))
        return s.getsockname()[1]


def code_app(cli):
    """The VS Code application binary for a `code` command path.

    The `code` command is a node wrapper. It finds a running editor and can sit there for the
    whole wait without starting the isolated app, so the debug port never opens. The binary
    starts that app directly.
    """
    real = Path(cli).resolve()
    parts = real.parts
    if 'Contents' in parts:
        app = Path(*parts[:parts.index('Contents') + 1]) / 'MacOS' / 'Code'
        if os.access(app, os.X_OK):
            return str(app)
    return str(cli)


def code_app_pids(user_data, listing):
    """PIDs of the VS Code app (not its helpers) launched with this user-data dir.

    The `code` CLI detaches the app, so the app is not in the CLI's process group. Match the
    directory this task created; a normal editor uses a different one and is left alone.
    """
    marker = str(user_data)
    pids = []
    for line in listing.splitlines():
        pid, _, cmd = line.strip().partition(' ')
        if marker not in cmd or 'Code Helper' in cmd or '/MacOS/Code' not in cmd:
            continue
        try:
            pids.append(int(pid))
        except ValueError:
            continue
    return pids


def stop_code_app(user_data):
    """Stop the detached VS Code instance for this task so it cannot lock the tree or stay open."""
    def listing():
        try:
            return subprocess.run(['ps', '-ax', '-o', 'pid=,command='], capture_output=True,
                                  text=True, timeout=10).stdout
        except (OSError, subprocess.TimeoutExpired):
            return ''

    pids = code_app_pids(user_data, listing())
    for pid in pids:
        try:
            os.kill(pid, signal.SIGTERM)
        except OSError:
            pass
    deadline = time.monotonic() + 8
    while time.monotonic() < deadline and code_app_pids(user_data, listing()):
        time.sleep(0.3)
    for pid in code_app_pids(user_data, listing()):
        try:
            os.kill(pid, signal.SIGKILL)
        except OSError:
            pass


def fresh_user_data():
    """A user-data directory whose IPC socket path fits macOS's 103-byte limit.

    The suite's temp directory plus a task name makes ``.../user-data/1.14-main.sock`` longer
    than that. The app then exits with ``listen EINVAL`` and the debug port never stays open.
    ``/tmp`` stays short even when the system temp directory does not.
    """
    path = Path(tempfile.mkdtemp(prefix='uis-', dir='/tmp'))
    (path / 'User').mkdir()
    return path


def vscode_case(task, work, args):
    # One folder per task. Reusing work/vscode crashed the suite: the previous app still held
    # user-data/User, rmtree ignored that, and mkdir then raised FileExistsError.
    slug = re.sub(r'[^A-Za-z0-9]+', '-', task['name']).strip('-')[:48] or 'task'
    root = work / 'vscode' / slug
    for name in ('workspace', 'extensions'):
        (root / name).mkdir(parents=True)
    (root / 'workspace/draft.txt').write_text('draft text\n')
    user_data = fresh_user_data()
    (user_data / 'User' / 'settings.json').write_text('{\n  "workbench.startupEditor": "none",\n'
                                                      '  "security.workspace.trust.enabled": false\n}\n')
    port = free_port()
    err_path = root / 'cli-stderr.txt'
    err_fh = open(err_path, 'w')
    exe = code_app(VSCODE)
    cmd = [exe, '--user-data-dir', str(user_data), '--extensions-dir',
           str(root / 'extensions'), '--disable-extensions', '--new-window',
           f'--remote-debugging-port={port}', str(root / 'workspace')]
    if exe == VSCODE:  # still the CLI; it needs --wait to stay attached to the window
        cmd.insert(-1, '--wait')
    proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=err_fh, start_new_session=True)
    try:
        deadline = time.monotonic() + 40
        while time.monotonic() < deadline:
            try:
                urllib.request.urlopen(f'http://127.0.0.1:{port}/json/version', timeout=2)
                break
            except OSError:
                time.sleep(1)
        else:
            err_fh.flush()
            text = err_path.read_text(errors='replace')[-240:].strip().replace('\n', ' ')
            evidence = 'isolated VS Code did not open its port'
            if text:
                evidence += ': ' + text
            return {'verdict': 'SKIP', 'steps': 0, 'seconds': 0, 'evidence': evidence}
        time.sleep(3)  # the workbench renders after the port opens
        scenario = {'name': task['name'], 'goal': task['goal'], 'deny': DENY,
                    'expect_file': {'path': str(root / task['file']), 'contains': task['contains']}}
        return agent([WEB_AGENT, '--cdp', str(port), '--isolated', '--max-steps', args.max_steps,
                      '--session', f'ui-suite-vscode-{os.getpid()}'], scenario, root)
    finally:
        # The CLI detaches the app. Kill both, and never let a stuck CLI abort the rest of the suite.
        err_fh.close()
        try:
            os.killpg(proc.pid, signal.SIGTERM)
        except OSError:
            pass
        stop_code_app(user_data)
        try:
            proc.wait(timeout=5)
        except (OSError, subprocess.TimeoutExpired):
            pass
        shutil.rmtree(user_data, ignore_errors=True)


RUNNERS = {'web': web_case, 'mac': mac_case, 'vscode': vscode_case}


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--driver', action='append', default=[], choices=sorted(RUNNERS))
    ap.add_argument('--only', action='append', default=[])
    ap.add_argument('--eyes', action='store_true', help='web agent also asks the local vision model after each step')
    ap.add_argument('--max-steps', type=int, default=12)
    ap.add_argument('--json-out')
    args = ap.parse_args()
    args.max_steps = str(args.max_steps)
    tasks = load(args.only, args.driver)
    rows, start = [], time.time()
    with tempfile.TemporaryDirectory(prefix='ui-suite-') as tmp:
        work = Path(tmp)
        for name in ('web', 'mac'):
            (work / name).mkdir()
        for task in tasks:
            head = {'name': task['name'], 'tier': task['tier'], 'kind': task['driver']}
            reason = missing(task['driver'])
            if reason:
                rows.append({**head, 'ok': False, 'skipped': reason})
            else:
                r = RUNNERS[task['driver']](task, work, args)
                if r.get('verdict') == 'SKIP':
                    rows.append({**head, 'ok': False, 'skipped': r['evidence']})
                else:
                    ok = r.get('verdict') == 'PASS' and r.get('state_ok', True)
                    evidence = r.get('evidence')
                    if not evidence:
                        history = r.get('history') or []
                        evidence = history[-1] if history else ''
                    rows.append({**head, 'ok': ok, 'seconds': r.get('seconds', 0), 'steps': r.get('steps', 0),
                                 'evidence': str(evidence)[:300],
                                 'observations': len(r.get('observations') or [])})
            row = rows[-1]
            status = 'SKIP' if row.get('skipped') else ('ok' if row['ok'] else 'FAIL')
            detail = row.get('skipped') or (f"{row['steps']} steps" + ('' if row['ok'] else f" {row['evidence'][:120]}"))
            print(f"{status:<5} {row.get('seconds', ''):>6} {row['name']}  {detail}", flush=True)
    run = [r for r in rows if not r.get('skipped')]
    summary = {'group': 'ui', 'passed': sum(r['ok'] for r in run), 'total': len(run),
               'skipped': len(rows) - len(run), 'seconds': round(time.time() - start), 'cases': rows,
               'eyes_max_side': os.environ.get('AGENTIC_EYES_MAX_SIDE', '1280') if args.eyes else None}
    print(f"passed={summary['passed']}/{summary['total']} skipped={summary['skipped']} seconds={summary['seconds']}")
    if args.json_out:
        Path(args.json_out).write_text(json.dumps(summary))
    if not run:
        print('ui: no task could run on this machine; see the skip reasons', file=sys.stderr)
        return 2
    return 0 if summary['passed'] == summary['total'] else 1


if __name__ == '__main__':
    sys.exit(main())
