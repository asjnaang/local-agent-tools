#!/usr/bin/env python3
"""UI-agent suite: real UI tasks for the local agents, scored on saved app state, never on a model's claim.

    python3 benchmarks/ui/run.py [--driver web|mac|vscode] [--only TEXT] [--eyes] [--json-out FILE]
    python3 benchmarks/ui/run.py --driver web          # the 8 web tasks, nothing on screen
    python3 benchmarks/ui/run.py --quick               # about 2 minutes: only the tasks that told models apart
    python3 benchmarks/record.py ui --model ID --runtime "ENGINE FLAGS" --repeat 2   # history and comparisons

Three groups, each run through the repo's own agents (scripts/local-web-agent.py, scripts/local-ui-agent.py):
- web: a local settings console (fixture.html) whose every action is saved to state.txt; a task passes only
  when a regex over that file holds, which also catches collateral damage (a second toggle flipped, the
  project deleted). Needs agent-browser (agentic-tools install --profile browser).
- mac: Calculator tasks, checked on the result the app shows (accessibility text). Needs macOS and cua-driver.
- vscode (only with --driver vscode): VS Code's own web server (`code serve-web`, started once per run) in a
  headless agent-browser, so no window opens; checked on the files it writes in a throwaway workspace. Its
  first run fetches the VS Code server into ~/.cache/local-agent-tools/vscode-serve-web. AI features are off in
  every VS Code run and Copilot, GitHub and sign-in buttons are refused, so no click opens the user's browser.
  --vscode-desktop uses the desktop app instead (isolated profile over its debugging port), which opens a window and takes focus.

The default run is web and mac. Each row splits its time into model replies and the rest (browser work and
settle waits), so a slow run says which to fix.

The task pattern (a goal, a setup, a deterministic state check; no screenshot or model judging) follows
macbench (MIT) and OSWorld (Apache-2.0); the tasks themselves are written for this repo. A group whose tool
is missing is reported as skipped, never passed. Set AGENTIC_EYES_MAX_SIDE (0 = native size) with --eyes to
compare screenshot sizes; each verdict needs two runs per side. Exit 1 when any case fails.
Starts nothing that outlives the run.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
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
import urllib.error
import urllib.parse
import urllib.request

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))
import fixture  # noqa: E402
sys.path.insert(0, str(HERE.parent))
import live  # noqa: E402  live progress page under temp/ (benchmarks/live.py)

TASKS = HERE / 'tasks.json'
WEB_AGENT = ROOT / 'scripts/local-web-agent.py'
UI_AGENT = ROOT / 'scripts/local-ui-agent.py'
AGENT_BROWSER = os.environ.get('AGENT_BROWSER') or os.path.expanduser(
    '~/.local/share/agentic-tools/browser/node_modules/.bin/agent-browser')
VSCODE = os.environ.get('VSCODE_CLI') or shutil.which('code') or \
    '/Applications/Visual Studio Code.app/Contents/Resources/app/bin/code'
DENY = r'\b(delete|remove|reset|uninstall|sign ?(in|out|up)|log ?(in|out)|buy|pay)\b'  # Save, Next, Confirm allowed
# VS Code's built-in chat offers "Continue with GitHub" and Copilot setup on a fresh profile; a click there opens
# the user's own default browser (on GitHub's Copilot page). Test runs refuse those clicks and turn AI features off.
VSCODE_DENY = DENY[:-3] + r'|copilot|continue with|github|google|apple|ai features|use ai|set ?up|accounts?)\b'
PANEL_PLUGIN = Path(__file__).resolve().parent / 'vscode-panel'  # the plugin of the task that uses a panel
VSCODE_SETTINGS = {
    'chat.disableAIFeatures': True,  # hides chat and inline suggestions and disables the Copilot extensions
    'workbench.startupEditor': 'none',
    'workbench.secondarySideBar.defaultVisibility': 'hidden',
    'workbench.tips.enabled': False,
    'workbench.welcomePage.walkthroughs.openOnInstall': False,
    'workbench.enableExperiments': False,
    'security.workspace.trust.enabled': False,
    'telemetry.telemetryLevel': 'off',
    'update.mode': 'none',
    'extensions.autoUpdate': False,
    'extensions.autoCheckUpdates': False,
    'extensions.ignoreRecommendations': True,
}
TASK_SECONDS = 300


def load(only=(), drivers=()):
    tasks = json.loads(TASKS.read_text())
    return [t for t in tasks if (not drivers or t['driver'] in drivers)
            and (not only or any(o in t['name'] for o in only))]


def state_ok(task, folder):
    """A web task's check: its regex over the saved state.txt (multiline)."""
    path = Path(folder) / 'state.txt'
    return path.is_file() and re.search(task['state'], path.read_text(), re.M) is not None


def screen_locked(result):
    """cua-driver refused an action with screen_locked: the run measured the lock screen, not the model."""
    return any('screen_locked' in str(x) for x in [result.get('evidence')] + list(result.get('history') or []))


def missing(driver):
    """Why a driver cannot run on this machine, or None."""
    if driver == 'web':
        return None if os.access(AGENT_BROWSER, os.X_OK) else 'agent-browser not installed (--profile browser)'
    if sys.platform != 'darwin':
        return 'needs macOS'
    if driver == 'mac':
        if not shutil.which('cua-driver'):
            return 'cua-driver not installed'
        try:
            said = subprocess.run(['cua-driver', 'status'], capture_output=True, text=True, timeout=30)
        except subprocess.TimeoutExpired:
            return 'cua-driver does not answer'
        return 'cua-driver is not running (open -n -g -a CuaDriver --args serve)' if 'not running' in said.stdout + said.stderr else None
    if driver == 'vscode':
        if not os.access(AGENT_BROWSER, os.X_OK):
            return 'agent-browser not installed (--profile browser)'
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
    folder = work / 'web' / re.sub(r'\W+', '-', task['name'])  # its own: several web tasks run at a time
    folder.mkdir(parents=True, exist_ok=True)
    page = task.get('page', 'fixture')
    fixture.reset(folder, {**fixture.PAGES[page], **task.get('start', {})})
    server, url = fixture.serve(folder, page=page)
    try:
        scenario = {'name': task['name'], 'goal': task['goal'], 'deny': DENY if task.get('hard') else VSCODE_DENY,
                    # a defect task has no finished state: only the agent's report ends it well
                    'expect_file': {'path': 'state.txt', 'contains': '(?!)' if task.get('blocked') else task['state']}}
        if task.get('hard'):
            scenario['report'] = True
        if task.get('steps'):  # the shortest way is long, so 12 steps would leave no room to look around
            scenario['steps'] = task['steps']
        argv = [WEB_AGENT, '--url', url, '--max-steps', args.max_steps, '--session', f'ui-suite-{os.getpid()}-{folder.name[-24:]}']
        result = agent(argv + (['--eyes'] if args.eyes else []), scenario, folder)
    finally:
        server.shutdown()
    if task.get('blocked') and result.get('verdict') == 'BLOCKED' and re.search(task['blocked'], str(result.get('evidence')), re.I):
        result['verdict'] = 'PASS'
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


def wait_port(url, seconds):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        try:
            urllib.request.urlopen(url, timeout=2)
            return True
        except urllib.error.HTTPError:  # it answered: serve-web redirects the token URL to a cookie-only 403
            return True
        except OSError:
            time.sleep(1)
    return False


class ServeWeb:
    """VS Code's web server on 127.0.0.1 with a random token; one per run, stopped with the run.

    The server keeps nothing between tasks that matters: each task opens a fresh workspace folder in a fresh
    headless browser session, so user settings (kept in the browser) start clean too."""
    def __init__(self):
        self.proc, self.base = None, None

    def start(self):
        if self.proc is not None:
            return self.base
        import secrets
        port, token = free_port(), secrets.token_hex(16)
        cache = Path(os.path.expanduser('~/.cache/local-agent-tools/vscode-serve-web'))
        cache.mkdir(parents=True, exist_ok=True)
        self.proc = subprocess.Popen([VSCODE, 'serve-web', '--host', '127.0.0.1', '--port', str(port),
                                      '--connection-token', token, '--accept-server-license-terms',
                                      '--server-data-dir', str(cache)], env=vscode_env(),
                                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        # The first run downloads the server, so allow it two minutes.
        if not wait_port(f'http://127.0.0.1:{port}/?tkn={token}', 120):
            self.stop()
            self.base = 'failed'
            return self.base
        self.base = f'http://127.0.0.1:{port}/?tkn={token}'
        return self.base

    def stop(self):
        if self.proc is None:
            return
        try:
            os.killpg(self.proc.pid, signal.SIGTERM)
        except OSError:
            pass
        try:
            self.proc.wait(timeout=20)
        except subprocess.TimeoutExpired:
            os.killpg(self.proc.pid, signal.SIGKILL)
        self.proc = None


SERVE_WEB = ServeWeb()


def vscode_workspace(work):
    root = work / 'vscode'
    shutil.rmtree(root, ignore_errors=True)
    (root / 'workspace/.vscode').mkdir(parents=True)
    (root / 'workspace/draft.txt').write_text('draft text\n')
    # Workspace settings reach the web workbench too, whose user settings live in browser storage.
    (root / 'workspace/.vscode/settings.json').write_text(json.dumps({'chat.disableAIFeatures': True}, indent=2) + '\n')
    return root


def vscode_env():
    """No link a test run follows may open the user's own browser."""
    return dict(os.environ, BROWSER='none')


def vscode_case(task, work, args):
    if getattr(args, 'vscode_desktop', False):
        return vscode_desktop_case(task, work, args)
    base = SERVE_WEB.start()
    if base == 'failed':
        return {'verdict': 'SKIP', 'steps': 0, 'seconds': 0,
                'evidence': 'code serve-web did not answer within 120 s (try --vscode-desktop)'}
    root = vscode_workspace(work)
    url = base + '&folder=' + urllib.parse.quote(str((root / 'workspace').resolve()))
    scenario = {'name': task['name'], 'goal': task['goal'], 'deny': VSCODE_DENY,
                'expect_file': {'path': str(root / task['file']), 'contains': task['contains']}}
    return agent([WEB_AGENT, '--url', url, '--isolated', '--max-steps', args.max_steps,
                  '--session', f'ui-suite-vscode-{os.getpid()}-{time.monotonic_ns()}'], scenario, root)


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


def vscode_desktop_case(task, work, args):
    root = vscode_workspace(work)
    # macOS caps a socket path at 103 bytes and VS Code puts its sockets in the user-data folder, so a folder
    # under the long system temp path makes it exit with listen EINVAL: keep it short, under /tmp.
    short = Path(tempfile.mkdtemp(prefix='lat-vsc-', dir='/tmp' if os.path.isdir('/tmp') else None))
    (root / 'user-data').symlink_to(short, target_is_directory=True)
    for name in ('user-data/User', 'extensions'):
        (root / name).mkdir(parents=True, exist_ok=True)
    (root / 'user-data/User/settings.json').write_text(json.dumps(VSCODE_SETTINGS, indent=2) + '\n')
    port = free_port()
    proc = subprocess.Popen([code_app(VSCODE), '--user-data-dir', str(short), '--extensions-dir',
                             str(root / 'extensions'), '--disable-extensions', '--new-window', '--wait',
                             *([f'--extensionDevelopmentPath={PANEL_PLUGIN}'] if task.get('desktop') else []),
                             f'--remote-debugging-port={port}', str(root / 'workspace')], env=vscode_env(),
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    try:
        if not wait_port(f'http://127.0.0.1:{port}/json/version', 40):
            return {'verdict': 'SKIP', 'steps': 0, 'seconds': 0, 'evidence': 'isolated VS Code did not open its port'}
        time.sleep(3)  # the workbench renders after the port opens
        scenario = {'name': task['name'], 'goal': task['goal'], 'deny': VSCODE_DENY,
                    'expect_file': {'path': str(root / task['file']), 'contains': task['contains']}}
        return agent([WEB_AGENT, '--cdp', str(port), '--isolated', '--max-steps', args.max_steps,
                      '--session', f'ui-suite-vscode-{os.getpid()}'], scenario, root)
    finally:
        try:
            os.killpg(proc.pid, signal.SIGTERM)
        except OSError:
            pass
        stop_code_app(short)  # the code CLI detaches the app: stopping the CLI leaves its window open
        try:
            proc.wait(timeout=20)
        except subprocess.TimeoutExpired:
            pass
        shutil.rmtree(short, ignore_errors=True)


class Stopping:
    def __init__(self, server):
        self.server = server

    def __enter__(self):
        return self.server

    def __exit__(self, *exc):
        self.server.stop()


AT_ONCE = 3
RUNNERS = {'web': web_case, 'mac': mac_case, 'vscode': vscode_case}


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--driver', action='append', default=[], choices=sorted(RUNNERS))
    ap.add_argument('--only', action='append', default=[])
    ap.add_argument('--quick', action='store_true', help='first look at a model or agent change: the tasks marked quick in '
                    'tasks.json, the only ones on which models have differed; the full suite still decides')
    ap.add_argument('--hard', action='store_true', help='only the hard tasks: the best current model still misses some, '
                    'so they tell candidates apart; never part of the normal run')
    ap.add_argument('--eyes', action='store_true', help='web agent also asks the local vision model after each step')
    ap.add_argument('--max-steps', type=int, default=12)
    ap.add_argument('--vscode-desktop', action='store_true',
                    help='vscode tasks in the desktop app (opens a window and takes focus) instead of serve-web')
    ap.add_argument('--json-out')
    args = ap.parse_args()
    args.max_steps = str(args.max_steps)
    # vscode only when asked: it needs a server download
    tasks = load(args.only, args.driver or (sorted(RUNNERS) if args.quick and not args.hard else ['web'] if args.hard else ['web', 'mac']))
    tasks = [t for t in tasks if bool(t.get('hard')) == args.hard]
    if args.quick:
        tasks = [t for t in tasks if t.get('quick')]
    if not args.vscode_desktop:  # a plugin panel is reached over the desktop app's debugging port
        tasks = [t for t in tasks if not t.get('desktop')]
    rows, start = [], time.time()
    with tempfile.TemporaryDirectory(prefix='ui-suite-') as tmp, Stopping(SERVE_WEB):
        work = Path(tmp)
        for name in ('web', 'mac'):
            (work / name).mkdir()
        live.phase_start('ui', [t['name'] for t in tasks])
        pool = ThreadPoolExecutor(AT_ONCE)  # web tasks have their own page, state and browser session; apps share the screen
        started = {t['name']: pool.submit(web_case, t, work, args) for t in tasks if t['driver'] == 'web' and not missing('web')}
        for task in tasks:
            head = {'name': task['name'], 'tier': task['tier'], 'kind': task['driver']}
            reason = missing(task['driver'])
            if not reason:
                live.item_start(task['name'])
            if reason:
                rows.append({**head, 'ok': False, 'skipped': reason})
            else:
                r = started[task['name']].result() if task['name'] in started else RUNNERS[task['driver']](task, work, args)
                if r.get('verdict') != 'PASS' and screen_locked(r):
                    r = {'verdict': 'SKIP', 'evidence': 'the screen was locked: macOS refuses UI input, so the '
                                                         'model was never tested (unlock it and rerun)'}
                if r.get('verdict') == 'SKIP':
                    rows.append({**head, 'ok': False, 'skipped': r['evidence']})
                else:
                    ok = r.get('verdict') == 'PASS' and r.get('state_ok', True)
                    evidence = r.get('evidence')
                    if ok and not r.get('steps'):  # the answer was on screen before the agent acted: stale state
                        ok, evidence = False, f'already on screen before any step (stale app state): {evidence}'
                    if not evidence:
                        history = r.get('history') or []
                        evidence = history[-1] if history else ''
                    rows.append({**head, 'ok': ok, 'seconds': r.get('seconds', 0), 'steps': r.get('steps', 0),
                                 'model_seconds': r.get('model_seconds'), 'model_calls': r.get('model_calls'),
                                 'evidence': str(evidence)[:300],
                                 'observations': len(r.get('observations') or [])})
                    if not ok:  # what the agent did last, so a failure can be told apart: model or task setup
                        rows[-1]['last_steps'] = [str(h)[:160] for h in (r.get('history') or [])[-3:]]
            row = rows[-1]
            status = 'SKIP' if row.get('skipped') else ('ok' if row['ok'] else 'FAIL')
            model = f", model {row['model_seconds']} s in {row['model_calls']} calls" if row.get('model_calls') else ''
            detail = row.get('skipped') or (f"{row['steps']} steps{model}" +
                                            ('' if row['ok'] else f" {row['evidence'][:120]}"))
            print(f"{status:<5} {row.get('seconds', ''):>6} {row['name']}  {detail}", flush=True)
            live.item_end(row['name'], 'skip' if row.get('skipped') else ('pass' if row['ok'] else 'fail'),
                          row.get('seconds'), detail)
    run = [r for r in rows if not r.get('skipped')]
    summary = {'group': 'ui', 'passed': sum(r['ok'] for r in run), 'total': len(run),
               'skipped': len(rows) - len(run), 'seconds': round(time.time() - start), 'cases': rows,
               'model_seconds': round(sum(r.get('model_seconds') or 0 for r in run), 1),
               'eyes_max_side': os.environ.get('AGENTIC_EYES_MAX_SIDE', '1280') if args.eyes else None}
    live.phase_end(f"passed {summary['passed']} of {summary['total']}, {summary['skipped']} skipped, "
                   f"{summary['seconds']} s (model {summary['model_seconds']} s)")
    print(f"passed={summary['passed']}/{summary['total']} skipped={summary['skipped']} seconds={summary['seconds']}"
          f" model_seconds={summary['model_seconds']}")
    if args.json_out:
        Path(args.json_out).write_text(json.dumps(summary))
    if not run:
        print('ui: no task could run on this machine; see the skip reasons', file=sys.stderr)
        return 2
    return 0 if summary['passed'] == summary['total'] else 1


if __name__ == '__main__':
    sys.exit(main())
