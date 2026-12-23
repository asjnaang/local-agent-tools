"""Live progress for benchmark runs, written under temp/ (gitignored) while a run goes.

    open temp/benchmarks/report.html          # any browser, straight from disk, no server (live/index.html sends you there)

record.py opens a session (one per command) and plans its phases (base run, this tree, run 1 of 2, ...); each
suite script reports its items as they start and finish. The page reloads the data file every two seconds and
shows the planned items, the one running now, how many are left, and each finished item's result and time.

Files in temp/benchmarks/live/ (or BENCH_LIVE_DIR): state.json (the record), live.js (the same data for the
page, since a page opened from disk cannot fetch JSON), panel.js (draws it), index.html. A report page of your
own at temp/report.html (or BENCH_REPORT_HTML) gets one script line so it shows the same panel at the top.

A crashed run is shown as stopped, not running forever: each writer marks its open items stopped on exit or
SIGTERM, and a heartbeat every few seconds lets the page call a run stopped when the beat goes quiet (a kill -9
or a power cut). BENCH_LIVE=0 turns it off. Nothing here may break a benchmark: every write is best-effort.
Python 3.9 compatible.
"""
import atexit
import datetime
import json
import os
from pathlib import Path
import signal
import sys
import threading
import time

ROOT = Path(__file__).resolve().parents[1]
BEAT_SECONDS = 5
KEEP_PREVIOUS = 8
_OWN = {'session': False, 'phase': None, 'beat': None, 'hooked': False}
_LOCK = threading.Lock()


def enabled():
    return os.environ.get('BENCH_LIVE', '1') != '0'


def folder():
    return Path(os.environ.get('BENCH_LIVE_DIR') or Path(os.environ.get('AGENTIC_BENCH_DIR') or ROOT / 'temp/benchmarks') / 'live')


def now():
    return datetime.datetime.now().astimezone().isoformat(timespec='seconds')


def _read():
    try:
        return json.loads((folder() / 'state.json').read_text())
    except (OSError, ValueError):
        return {}


def _write(state):
    d = folder()
    d.mkdir(parents=True, exist_ok=True)
    state['beat'] = now()
    data = json.dumps(state, indent=1)
    for name, text in (('state.json', data), ('live.js', 'window.BENCH_LIVE = ' + data + ';\n')):
        tmp = d / (name + f'.{os.getpid()}.tmp')
        tmp.write_text(text)
        os.replace(tmp, d / name)


def _update(change):
    """Read, change and write the state under a file lock (record.py and a suite script may both write)."""
    if not enabled():
        return
    try:
        with _LOCK:
            d = folder()
            d.mkdir(parents=True, exist_ok=True)
            with open(d / 'state.lock', 'w') as lock:
                try:
                    import fcntl
                    fcntl.flock(lock, fcntl.LOCK_EX)
                except ImportError:  # not on macOS or Linux: one writer at a time is still the usual case
                    pass
                state = _read()
                if change(state) is not False:
                    _write(state)
    except Exception as error:  # noqa: BLE001  progress is a convenience; the benchmark must go on
        print(f'live progress: {error}', file=sys.stderr)


def _phase(state, label=None):
    label = label or _OWN['phase']
    for p in state.get('phases', []):
        if p['label'] == label:
            return p
    return None


def _start_beat():
    if _OWN['beat']:
        return
    def beat():
        while True:
            time.sleep(BEAT_SECONDS)
            _update(lambda s: None if s.get('status') == 'running' else False)
    t = threading.Thread(target=beat, name='bench-live-beat', daemon=True)
    t.start()
    _OWN['beat'] = t
    if not _OWN['hooked']:
        _OWN['hooked'] = True
        atexit.register(_on_exit)
        for sig in (signal.SIGTERM, signal.SIGHUP):
            try:
                if signal.getsignal(sig) in (signal.SIG_DFL, None):
                    signal.signal(sig, lambda n, f: sys.exit(128 + n))
            except (ValueError, OSError):  # not the main thread
                pass


def _on_exit():
    """Whatever this process left open is stopped, not running forever."""
    def stop(state):
        changed = False
        p = _phase(state)
        if p is not None and p['status'] == 'running':
            _close_phase(p, 'stopped')
            changed = True
        if _OWN['session'] and state.get('status') == 'running':
            state['status'], state['ended'] = 'stopped', now()
            state['result'] = state.get('result') or 'stopped before it finished'
            for q in state.get('phases', []):
                if q['status'] in ('running', 'queued'):
                    _close_phase(q, 'stopped' if q['status'] == 'running' else 'not run')
            changed = True
        return changed
    if _OWN['session'] or _OWN['phase']:
        _update(stop)


def _close_phase(p, status, summary=None):
    p['status'], p['ended'] = status, now()
    if summary:
        p['summary'] = summary
    for item in p['items']:
        if item['status'] == 'running':
            item.update(status='stopped' if status != 'done' else 'unknown', ended=now())
        elif item['status'] == 'queued':
            item['status'] = 'not run'


def shown_command(argv):
    """The command as a reader can rerun it from the repo: no home folder, no temp file paths."""
    out, skip = [], False
    root, home = str(ROOT) + os.sep, os.path.expanduser('~')
    for arg in argv:
        if skip:
            skip = False
            continue
        if arg in ('--json-out', '--out'):
            skip = True
            continue
        if arg == sys.executable or os.path.basename(arg).startswith('python'):
            arg = 'python3'
        arg = arg.replace(root, '')
        if home and len(home) > 1:
            arg = arg.replace(home, '~')
        out.append(arg)
    return ' '.join(out)


def _new_session(state, title, command, meta=None):
    old = ({k: state.get(k) for k in ('title', 'status', 'started', 'ended', 'result', 'meta')}
           if state.get('started') else None)
    previous = ([old] if old else []) + state.get('previous', [])
    state.clear()
    state.update(id=f'{int(time.time())}-{os.getpid()}', title=title, command=command, status='running',
                 started=now(), ended=None, pid=os.getpid(), beat_seconds=BEAT_SECONDS, phases=[], result=None,
                 meta=meta or {}, previous=previous[:KEEP_PREVIOUS])


def session_start(title, phases=(), command=None, meta=None):
    """record.py: one session per command, with its planned phases as {label, suite, items}; meta names the
    suite, model, runtime and repeat so the page can say what is being measured."""
    if not enabled():
        return
    install_page()
    def start(state):
        _new_session(state, title, command or shown_command(sys.argv), meta)
        for ph in phases:
            state['phases'].append(_queued_phase(ph['label'], ph['suite'], ph.get('items') or []))
    _update(start)
    os.environ['BENCH_LIVE_SESSION'] = '1'
    _OWN['session'] = True
    _start_beat()


def _queued_phase(label, suite, names):
    return {'label': label, 'suite': suite, 'status': 'queued', 'started': None, 'ended': None, 'summary': None,
            'auto_next': False, 'items': [{'name': n, 'status': 'queued'} for n in names]}


def session_end(result, status='done'):
    if not _OWN['session']:
        return
    def end(state):
        state['status'], state['ended'], state['result'] = status, now(), result
        for p in state.get('phases', []):
            if p['status'] in ('running', 'queued'):
                _close_phase(p, 'stopped' if p['status'] == 'running' else 'not run')
    _update(end)
    _OWN['session'] = False


def phase_start(suite, names=None, auto_next=False):
    """A suite script: its items in order (names), or none known yet. With auto_next the suite reports only
    finished items, so the next planned item counts as running; the label comes from record.py's BENCH_LIVE_PHASE."""
    if not enabled():
        return
    label = os.environ.get('BENCH_LIVE_PHASE') or suite
    standalone = not os.environ.get('BENCH_LIVE_SESSION')
    if names is None and standalone:
        names = _history_names(suite) or None
    if standalone:
        install_page()
    def start(state):
        if standalone or state.get('status') != 'running':
            _new_session(state, f'{suite} (run directly)', shown_command(sys.argv), {'suite': suite})
        p = _phase(state, label)
        if p is None:
            p = _queued_phase(label, suite, [])
            state['phases'].append(p)
        if names is not None:
            p['items'] = [{'name': n, 'status': 'queued'} for n in names]
        p.update(status='running', started=now(), auto_next=auto_next)
        if auto_next and p['items']:
            p['items'][0].update(status='running', started=now())
    _update(start)
    _OWN['phase'] = label
    if standalone:
        _OWN['session'] = True
    _start_beat()


def _history_names(suite):
    path = Path(os.environ.get('AGENTIC_BENCH_DIR') or ROOT / 'temp/benchmarks') / f'{suite}.jsonl'
    try:
        rows = [json.loads(line) for line in path.read_text().splitlines() if line.strip()]
    except (OSError, ValueError):
        return []
    return planned_names(rows)


def item_start(name):
    def start(state):
        p = _phase(state)
        if p is None:
            return False
        item = _item(p, name)
        item.update(status='running', started=now())
    if _OWN['phase']:
        _update(start)


def _item(p, name):
    for item in p['items']:
        if item['name'] == name:
            return item
    item = {'name': name, 'status': 'queued'}
    p['items'].append(item)
    return item


def item_end(name, status, seconds=None, detail=''):
    """status: pass, fail, skip or error."""
    def end(state):
        p = _phase(state)
        if p is None:
            return False
        if p.get('auto_next'):  # whatever was marked running was this item (planned names can drift)
            for other in p['items']:
                if other['status'] == 'running' and other['name'] != name:
                    other['status'] = 'queued'
        item = _item(p, name)
        item.update(status=status, ended=now(), detail=str(detail or '')[:200])
        if seconds is not None:
            item['seconds'] = round(float(seconds), 1)
        elif item.get('started'):
            started = datetime.datetime.fromisoformat(item['started'])
            item['seconds'] = round((datetime.datetime.now().astimezone() - started).total_seconds(), 1)
        if p.get('auto_next'):
            nxt = next((i for i in p['items'] if i['status'] == 'queued'), None)
            if nxt:
                nxt.update(status='running', started=now())
    if _OWN['phase']:
        _update(end)


def phase_end(summary=None, status='done'):
    label = _OWN['phase']
    if not label:
        return
    def end(state):
        p = _phase(state, label)
        if p is None:
            return False
        _close_phase(p, status, summary)
        if _OWN['session']:  # run directly: the suite is the whole session
            state['status'], state['ended'], state['result'] = status, now(), summary
    _update(end)
    _OWN['phase'] = None
    if _OWN['session'] and not os.environ.get('BENCH_LIVE_SESSION'):
        _OWN['session'] = False


def planned_names(history_rows):
    """The item names of the last saved run, in order: the plan for suites that find their cases as they go."""
    for row in reversed(history_rows or []):
        cases = row.get('cases')
        if isinstance(cases, dict) and cases:
            return list(cases)
    return []


HOOK = '<script src="{src}" data-bench-live></script>'


def _install_report(bench):
    """The full report page (benchmarks/report_page/report.html) shows this run live. Copy it fresh each run so
    code updates reach it; write its facts once when none exist yet (record.py rewrites them after each run)."""
    try:
        here = Path(__file__).resolve().parent
        (bench / 'report.html').write_text((here / 'report_page' / 'report.html').read_text())
        if not (bench / 'report-data.js').is_file():
            sys.path.insert(0, str(here))
            import report
            report.write()
    except Exception as error:  # noqa: BLE001  progress must never stop a benchmark
        print(f'benchmark report page: {error}', file=sys.stderr)


def install_page():
    """Write the page and its script (each run, so code updates reach it); add the panel to the report page."""
    if not enabled():
        return
    try:
        d = folder()
        d.mkdir(parents=True, exist_ok=True)
        here = Path(__file__).resolve().parent / 'live_page'
        for name in ('panel.js', 'index.html'):
            (d / name).write_text((here / name).read_text())
        if not os.environ.get('BENCH_LIVE_DIR'):  # a custom live folder has no report beside it
            _install_report(d.parent)
        report = Path(os.environ.get('BENCH_REPORT_HTML') or ROOT / 'temp/report.html')
        if report.is_file():
            text = report.read_text()
            if 'data-bench-live' not in text and '</body>' in text:
                src = os.path.relpath(d / 'panel.js', report.parent).replace(os.sep, '/')
                at = text.rfind('</body>')
                report.write_text(text[:at] + HOOK.format(src=src) + '\n' + text[at:])
    except Exception as error:  # noqa: BLE001
        print(f'live progress page: {error}', file=sys.stderr)
