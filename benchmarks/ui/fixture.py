"""The UI suite's local web app: a small settings console whose state is saved to disk on every action.

    python3 benchmarks/ui/fixture.py STATE_DIR    # serves on 127.0.0.1, prints the URL, runs until killed

Tasks are scored on that saved state, never on what the page or the model says. The state is written as
state.json and as state.txt (one key=value per line, sorted) so a single regex can check several keys.
Loopback only, two paths, no other files served. Stdlib only; Python 3.9 compatible.
"""
import http.server
import json
from pathlib import Path
import sys
import threading

HERE = Path(__file__).resolve().parent
DEFAULT = {'project_name': 'atlas-dev', 'environment': 'development', 'email_alerts': True, 'nightly_builds': False,
           'slack_digest': False, 'max_retries': 3, 'timeout_seconds': 30, 'closed': [], 'labels': {'104': ['bug']},
           'webhooks': [], 'deleted': False, 'run_mode': 'fresh', 'run_folder': 'runs/next', 'max_minutes': 30,
           'source_folders': [], 'loaded_config': ''}
# hard.html, a test tool like the ones real users drive: opening dialogs, short notices, look-alike rows and folders,
# results that arrive from the command line, and (when a task asks for it) a button that does the wrong thing.
HARD = {'trusted': True, 'app': '', 'minutes': 30, 'platform': 'android', 'folders': [], 'picker_at': 'work/clients/south',
        'loaded': '', 'exported': '', 'archived': [], 'undone': [], 'baseline': '0415-a', 'stopped': [], 'started': '',
        'saved': False, 'tour': False, 'flaky': False, 'cli': False, 'report_bug': False, 'sum_bug': False, 'resets': False}
# harder.html: look-alike names, lists that reorder, a save that drops a field, rules shown only after a refusal.
HARDER = {'build': 'fresh', 'limit': 30, 'build_saved': False, 'priority': {'backup': 7, 'export': 5, 'index': 6, 'mail': 3, 'sync': 4}, 'basket': [],
          'name': 'Sam Reed', 'phone': '555-0100', 'city': 'Oslo', 'phone_bug': True, 'profile_saves': 0, 'event': '', 'archived': [], 'moves': 0,
          'region': 'Asia', 'size': 'medium', 'ordered': '', 'plan': 'Pro', 'reason': ''}
PAGES = {'fixture': DEFAULT, 'hard': HARD, 'harder': HARDER}


def as_text(state):
    """One sorted key=value line per fact: lists comma-joined, labels per issue, one line per webhook."""
    lines = []
    for key, value in state.items():
        if key == 'labels':
            lines += [f'labels_{issue}={",".join(sorted(names))}' for issue, names in value.items()]
        elif key == 'webhooks':
            lines += [f'webhook={hook.get("url")} {",".join(hook.get("events", []))}' for hook in value]
        elif key == 'priority':
            lines += [f'priority_{job}={n}' for job, n in value.items()]
        elif isinstance(value, bool):
            lines.append(f'{key}={"true" if value else "false"}')
        elif isinstance(value, list):
            lines.append(f'{key}={",".join(map(str, value))}')
        else:
            lines.append(f'{key}={value}')
    return '\n'.join(sorted(lines)) + '\n'


def reset(folder, state=None):
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    state = json.loads(json.dumps(DEFAULT if state is None else state))
    (folder / 'state.json').write_text(json.dumps(state, sort_keys=True))
    (folder / 'state.txt').write_text(as_text(state))
    return state


def serve(folder, port=0, page='fixture'):
    """Start the app on 127.0.0.1 in a thread; returns (server, url). server.shutdown() stops it."""
    folder = Path(folder)
    if not (folder / 'state.json').exists():
        reset(folder, PAGES[page])
    known, html = PAGES[page], (HERE / f'{page}.html').read_bytes()

    class Handler(http.server.BaseHTTPRequestHandler):
        def reply(self, code, body, kind='application/json'):
            self.send_response(code)
            self.send_header('content-type', kind)
            self.send_header('cache-control', 'no-store')
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if self.path == '/':
                return self.reply(200, html, 'text/html; charset=utf-8')
            if self.path == '/api/state':
                return self.reply(200, (folder / 'state.json').read_bytes())
            self.reply(404, b'{}')

        def do_POST(self):
            if self.path != '/api/state':
                return self.reply(404, b'{}')
            try:
                state = json.loads(self.rfile.read(min(int(self.headers.get('content-length', 0)), 100_000)))
            except ValueError:
                return self.reply(400, b'{}')
            if not isinstance(state, dict) or set(state) - set(known):
                return self.reply(400, b'{}')
            reset(folder, {**known, **state})
            self.reply(200, b'{"ok":true}')

        def log_message(self, *args):
            pass

    server = http.server.ThreadingHTTPServer(('127.0.0.1', port), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, f'http://127.0.0.1:{server.server_address[1]}/'


if __name__ == '__main__':
    srv, url = serve(sys.argv[1] if len(sys.argv) > 1 else '.')
    print(url, flush=True)
    try:
        threading.Event().wait()
    except KeyboardInterrupt:
        srv.shutdown()
