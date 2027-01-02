"""The on-demand front of the local model server, run as a real process against a stand-in server."""
import http.client
import json
import os
import plistlib
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
STAND_IN = r'''
import http.server, json, os, signal, socketserver, sys, threading, time
open(sys.argv[2], 'a').write(f'{os.getpid()}\n')
class H(http.server.BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'
    def log_message(self, *a): pass
    def send(self, body):
        self.send_response(200); self.send_header('Content-Length', str(len(body))); self.end_headers(); self.wfile.write(body)
    def do_GET(self): self.send(b'{"data": [{"id": "m:no-think"}]}')
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        open(sys.argv[2] + '.asked', 'a').write(f"{body.get('name')}\n")
        if body.get('die'): os._exit(3)
        if body.get('stream'):
            self.send_response(200); self.send_header('Transfer-Encoding', 'chunked'); self.end_headers()
            for w in (b'one', b'two'):
                self.wfile.write(b'%x\r\n%s\r\n' % (len(w), w)); self.wfile.flush(); time.sleep(0.6)
            self.wfile.write(b'0\r\n\r\n'); return
        time.sleep(body.get('sleep', 0)); self.send(json.dumps({'echo': body, 'auth': self.headers.get('Authorization')}).encode())
http.server.HTTPServer.server_bind = socketserver.TCPServer.server_bind  # no name lookup: slow on CI runners
server = http.server.ThreadingHTTPServer(('127.0.0.1', int(sys.argv[1])), H)
def leave(*_):  # a big model: the port closes first, the process ends later
    server.socket.close(); threading.Thread(target=lambda: (time.sleep(1.5), os._exit(0))).start()
if 'slow-exit' in sys.argv: signal.signal(signal.SIGTERM, leave)
try: server.serve_forever()
except (OSError, ValueError): time.sleep(9)
'''


def alive(pid):
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False


class OnDemand(unittest.TestCase):
    IDLE, FRONT = 1.0, ()

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        (self.dir / 'server.py').write_text(STAND_IN)
        self.starts = self.dir / 'starts'
        with socket.socket() as s:
            s.bind(('127.0.0.1', 0))
            self.port = s.getsockname()[1]
        self.launch()

    def launch(self, *extra):
        self.front = subprocess.Popen(
            [sys.executable, str(ROOT / 'bin/llm_on_demand.py'), '--port', str(self.port), '--idle', str(self.IDLE), *self.FRONT,
             '--state', str(self.dir / 'state.json'), '--', sys.executable, str(self.dir / 'server.py'), '{port}',
             str(self.starts), *extra], stderr=subprocess.DEVNULL)
        self.addCleanup(self.front.wait)
        self.addCleanup(self.front.terminate)
        for _ in range(100):
            try:
                socket.create_connection(('127.0.0.1', self.port), 1).close()
                return
            except OSError:
                time.sleep(0.05)
        self.fail('the front never listened')

    def call(self, method, path, body=None, headers=None):
        c = http.client.HTTPConnection('127.0.0.1', self.port, timeout=20)
        self.addCleanup(c.close)
        c.request(method, path, json.dumps(body) if body is not None else None, headers or {})
        r = c.getresponse()
        return r.status, r.read()

    def pids(self):
        return [int(x) for x in self.starts.read_text().split()] if self.starts.exists() else []

    def gone(self, pid, within):
        end = time.time() + within
        while time.time() < end:
            if not alive(pid):
                return True
            time.sleep(0.05)
        return False

    def asked(self):
        file = self.dir / 'starts.asked'
        return [name for name in file.read_text().split() if name != 'None'] if file.exists() else []

    def post(self, **body):
        """A connection whose request is sent and whose answer nobody has read yet."""
        c = http.client.HTTPConnection('127.0.0.1', self.port, timeout=20)
        self.addCleanup(c.close)
        c.request('POST', '/v1/chat/completions', json.dumps(body))
        return c

    def until(self, names, within=10):
        end = time.time() + within
        while self.asked() != names and time.time() < end:
            time.sleep(0.05)
        self.assertEqual(self.asked(), names)

    def test_starts_on_a_post_stops_when_idle_and_starts_again(self):
        self.assertEqual(self.pids(), [])
        status, body = self.call('POST', '/v1/chat/completions', {'n': 1}, {'Authorization': 'Bearer k'})
        self.assertEqual((status, json.loads(body)), (200, {'echo': {'n': 1}, 'auth': 'Bearer k'}))
        first = self.pids()[0]
        self.assertTrue(self.gone(first, 5), 'still running after the idle time')
        self.assertEqual(self.call('POST', '/v1/chat/completions', {'n': 2})[0], 200)
        self.assertEqual(len(self.pids()), 2)

    def test_looking_never_starts_or_keeps_the_server(self):
        self.assertEqual(self.call('GET', '/props')[0], 503)
        self.assertEqual(self.pids(), [])
        self.call('POST', '/v1/chat/completions', {})
        pid, end = self.pids()[0], time.time() + 6
        while alive(pid) and time.time() < end:
            self.assertEqual(self.call('GET', '/v1/models')[0], 200)  # a poller, more often than the idle time
            time.sleep(0.1)
        self.assertFalse(alive(pid), 'polling /v1/models kept the model loaded')
        self.assertEqual(json.loads(self.call('GET', '/v1/models')[1])['data'][0]['id'], 'm:no-think')
        self.assertEqual(len(self.pids()), 1)

    def test_the_model_list_is_answered_while_the_server_is_stopping(self):
        self.front.terminate()
        self.front.wait()
        self.launch('slow-exit')
        self.call('POST', '/v1/chat/completions', {})
        pid, answers = self.pids()[-1], []
        end = time.time() + 8
        while alive(pid) and time.time() < end:
            answers.append(self.call('GET', '/v1/models')[0])
            time.sleep(0.1)
        self.assertFalse(alive(pid))
        self.assertEqual(set(answers), {200})

    def test_a_request_longer_than_the_idle_time_finishes(self):
        self.assertEqual(self.call('POST', '/v1/x', {'sleep': 2.5})[0], 200)
        self.assertEqual(len(self.pids()), 1)

    def test_requests_at_once_share_one_server(self):
        seen = []
        threads = [threading.Thread(target=lambda: seen.append(self.call('POST', '/v1/x', {})[0])) for _ in range(8)]
        [t.start() for t in threads]
        [t.join() for t in threads]
        self.assertEqual((seen, len(self.pids())), ([200] * 8, 1))

    def test_streamed_tokens_arrive_as_they_are_made(self):
        self.call('POST', '/v1/x', {})
        c = http.client.HTTPConnection('127.0.0.1', self.port, timeout=20)
        self.addCleanup(c.close)
        began = time.time()
        c.request('POST', '/v1/x', '{"stream": true}')
        r = c.getresponse()
        self.assertEqual(r.read1(100), b'one')
        self.assertLess(time.time() - began, 0.5)
        self.assertEqual(r.read(), b'two')

    def test_listens_at_once_when_name_lookup_is_slow(self):
        with socket.socket() as s:
            s.bind(('127.0.0.1', 0))
            port = s.getsockname()[1]
        slow = ("import runpy, socket, sys, time; socket.getfqdn = lambda *a: time.sleep(30); sys.argv = sys.argv[1:]; "
                "runpy.run_path(sys.argv[0], run_name='__main__')")
        front = subprocess.Popen([sys.executable, '-c', slow, str(ROOT / 'bin/llm_on_demand.py'), '--port', str(port),
                                  '--state', str(self.dir / 'other.json'), '--', 'true', '{port}'],
                                 stderr=subprocess.DEVNULL)
        self.addCleanup(front.wait)
        self.addCleanup(front.terminate)
        end = time.time() + 15
        while time.time() < end:
            try:
                return socket.create_connection(('127.0.0.1', port), 1).close()
            except OSError:
                time.sleep(0.1)
        self.fail('not listening while the name lookup hangs')

    def test_a_crash_is_an_error_and_the_next_request_recovers(self):
        self.assertEqual(self.call('POST', '/v1/x', {'die': 1})[0], 502)
        self.assertEqual(self.call('POST', '/v1/x', {})[0], 200)

    def test_another_command_does_not_get_the_old_model_list(self):
        self.call('GET', '/v1/models')
        self.front.terminate()
        self.front.wait()
        self.assertTrue(self.gone(self.pids()[0], 5), 'stopping the front left the server running')
        self.launch('--other-model')
        self.assertEqual(self.call('GET', '/v1/models')[0], 200)
        self.assertEqual(len(self.pids()), 2)

    def test_a_client_that_leaves_while_the_server_starts_is_dropped(self):
        (self.dir / 'server.py').write_text('import time; time.sleep(1.5)\n' + STAND_IN)
        self.post(name='gone').close()
        time.sleep(0.3)
        self.assertEqual(self.post(name='stays').getresponse().status, 200)
        self.assertEqual(self.asked(), ['stays'])


class Queue(OnDemand):
    """One request at a time, the others wait in the front. The tests above must hold too."""
    FRONT = ('--at-once', '1')

    def test_a_request_whose_client_left_the_queue_never_reaches_the_server(self):
        first = self.post(name='first', sleep=2.5)
        self.until(['first'])
        gone = self.post(name='gone')
        time.sleep(0.2)
        last = self.post(name='last')
        time.sleep(0.2)
        self.assertEqual(self.asked(), ['first'], 'the others wait in the front')
        gone.close()
        self.assertEqual(first.getresponse().status, 200)
        self.assertEqual(json.loads(last.getresponse().read())['echo']['name'], 'last')
        self.assertEqual(self.asked(), ['first', 'last'])

    def test_waiting_requests_are_answered_in_order(self):
        waiting = [self.post(name='0', sleep=1)]
        self.until(['0'])
        for name in '123':
            waiting.append(self.post(name=name))
            time.sleep(0.15)
        self.assertEqual([c.getresponse().status for c in waiting], [200] * 4)
        self.assertEqual(self.asked(), list('0123'))

    def test_a_failed_request_gives_its_turn_back(self):
        self.assertEqual(self.post(name='a', die=1).getresponse().status, 502)
        self.assertEqual(self.post(name='b').getresponse().status, 200)


class Start(unittest.TestCase):
    def test_start_unloads_the_old_agent_so_new_settings_apply(self):
        # launchd keeps a loaded agent's old command: bootstrap fails and a restart runs the old settings.
        with tempfile.TemporaryDirectory() as tmp:
            home, fake = Path(tmp) / 'home', Path(tmp) / 'bin'
            home.mkdir()
            fake.mkdir()
            (fake / 'curl').write_text('#!/bin/sh\nexit 0\n')
            (fake / 'launchctl').write_text(
                f'#!/bin/sh\necho "$1" >> {tmp}/calls\n'
                f'case "$1" in bootout) touch {tmp}/out;; bootstrap) test -e {tmp}/out;; esac\n')
            for tool in fake.iterdir():
                tool.chmod(0o755)
            env = {**os.environ, 'HOME': str(home), 'PATH': f'{fake}:/usr/bin:/bin', 'SIDEKICK_MODEL': 'org/m',
                   'SIDEKICK_ENGINE': 'mlx_lm', 'LOCAL_AGENT_TOOLS_ENV': str(home / 'none')}
            run = subprocess.run(['bash', str(ROOT / 'scripts/local-sidekick.sh'), 'start'], env=env,
                                 capture_output=True, text=True, timeout=30)
            self.assertEqual(run.returncode, 0, run.stderr)
            self.assertEqual((Path(tmp) / 'calls').read_text().split(), ['bootout', 'bootstrap'])


class Bridge(unittest.TestCase):
    """local-sidekick.sh bridge, with stand-ins that write down how they were called."""
    def bridge(self, listed='{"data":[{"id":"org/m"}]}', tools=('claude',)):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        fake = Path(tmp.name) / 'bin'
        fake.mkdir()
        for tool in ('uv', 'mlx-mcp-server', *tools):
            (fake / tool).write_text(f'#!/bin/sh\necho "{tool} $*" >> {tmp.name}/calls\n')
        (fake / 'curl').write_text(f"#!/bin/sh\nprintf '%s' '{listed}'\n")
        for tool in fake.iterdir():
            tool.chmod(0o755)
        clean = {k: v for k, v in os.environ.items() if not k.startswith('SIDEKICK_')}
        run = subprocess.run(['bash', str(ROOT / 'scripts/local-sidekick.sh'), 'bridge'], capture_output=True, text=True,
                             timeout=30, env={**clean, 'HOME': tmp.name, 'PATH': f'{fake}:/usr/bin:/bin',
                                              'SIDEKICK_MODEL': 'org/m', 'SIDEKICK_ENGINE': 'mlx_lm',
                                              'LOCAL_AGENT_TOOLS_ENV': str(fake / 'none')})
        return run, (Path(tmp.name) / 'calls').read_text()

    def test_the_entry_goes_where_claude_code_reads_it(self):
        run, calls = self.bridge()
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertIn('claude mcp add --scope user local-llm -e MLX_BASE_URL=http://127.0.0.1:8080 '
                      '-e MLX_DEFAULT_MODEL=org/m', calls)
        self.assertNotIn('mlx-mcp-server install', calls)  # it writes settings.json, which holds no MCP servers

    def test_a_running_server_without_that_model_is_an_error(self):
        run, _ = self.bridge('{"data":[{"id":"org/m-old"}]}')
        self.assertEqual(run.returncode, 1)
        self.assertIn('does not serve org/m', run.stderr)

    def test_a_stopped_server_or_no_claude_code_is_not_an_error(self):
        self.assertEqual(self.bridge(listed='')[0].returncode, 0)
        run, _ = self.bridge(tools=())
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertIn('MLX_DEFAULT_MODEL=org/m', run.stdout)


class SplashEngine(unittest.TestCase):
    """SIDEKICK_ENGINE=splash scripts/local-sidekick.sh start, with stand-ins for launchctl, curl and splash."""
    def start(self, tools=('splash',), downloaded=True, settings='', **env):
        sys.path.insert(0, str(ROOT / 'bin'))
        import llm_roster
        entry = llm_roster.splash_entry()
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        home, fake = Path(tmp.name) / 'home', Path(tmp.name) / 'bin'
        home.mkdir()
        fake.mkdir()
        (home / 'env').write_text(settings)
        for repo, names in ((entry, entry['files']), (entry['draft'], ['model.safetensors'])) if downloaded else ():
            snap = home / 'hub' / ('models--' + repo['hf_id'].replace('/', '--')) / 'snapshots' / repo['revision']
            for name in names:
                (snap / name).parent.mkdir(parents=True, exist_ok=True)
                (snap / name).write_text('')
        for tool in ('curl', 'launchctl', *tools):
            (fake / tool).write_text('#!/bin/sh\nexit 0\n')
            (fake / tool).chmod(0o755)
        clean = {k: v for k, v in os.environ.items() if not k.startswith('SIDEKICK_')}
        run = subprocess.run(['bash', str(ROOT / 'scripts/local-sidekick.sh'), 'start'], capture_output=True, text=True,
                             timeout=30, env={**clean, 'HOME': str(home), 'PATH': f'{fake}:/usr/bin:/bin',
                                              'HF_HUB_CACHE': str(home / 'hub'), 'SIDEKICK_VENV': str(home / 'venv'),
                                              'LOCAL_AGENT_TOOLS_ENV': str(home / 'env'), **env})
        plist = home / 'Library/LaunchAgents/com.local.sidekick.plist'
        return run, plistlib.loads(plist.read_bytes())['ProgramArguments'] if plist.exists() else None, entry

    def test_the_model_is_served_as_tested_behind_the_on_demand_front(self):
        run, args, entry = self.start(SIDEKICK_ENGINE='splash')
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(args[args.index('--port') + 1], '8080')
        self.assertEqual(args[args.index('--at-once') + 1], '0')
        server = args[args.index('--') + 1:]
        self.assertTrue(server[0].endswith('/splash'))
        self.assertEqual(server[server.index('--model') + 1], entry['served_id'])
        self.assertTrue(server[server.index('--model-dir') + 1].endswith(entry['files'][0]))
        self.assertEqual(server[server.index('--port') + 1], '{port}')
        self.assertEqual(server[server.index('--host') + 1], '127.0.0.1')
        self.assertEqual(server[server.index('--default-reasoning-effort') + 1], 'none')

    def test_the_settings_file_can_choose_it_and_the_command_line_wins(self):
        _, args, _ = self.start(settings='SIDEKICK_ENGINE=splash\n')
        self.assertIn('--draft-model', args)
        _, args, _ = self.start(settings='SIDEKICK_ENGINE=splash\n', SIDEKICK_ENGINE='mlx_lm', SIDEKICK_MODEL='org/m')
        self.assertIn('mlx_lm.server', args)

    def test_it_says_what_is_missing_and_changes_nothing(self):
        for case, needle in (({'tools': ()}, 'Splash is not installed'), ({'downloaded': False}, 'not downloaded')):
            run, args, _ = self.start(SIDEKICK_ENGINE='splash', **case)
            self.assertNotEqual(run.returncode, 0, case)
            self.assertIn(needle, run.stderr, case)
            self.assertIsNone(args, case)


if __name__ == '__main__':
    unittest.main()
