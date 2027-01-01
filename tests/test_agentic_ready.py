"""agentic-ready reports problems, stays silent when told to, and reuses a fresh status."""
import json
import os
import shutil
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer

SCRIPT = Path(__file__).resolve().parents[1] / 'bin/agentic_ready.py'


class ReadyTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)

    def run_ready(self, *args):
        """A stand-in osascript first on PATH: a test must never post a real macOS notification."""
        fake = self.home / 'fake-bin'
        fake.mkdir(parents=True, exist_ok=True)
        (fake / 'osascript').write_text(f"#!/bin/sh\nprintf '%s\\n' \"$2\" >> \"{fake}/notified\"\n")
        (fake / 'osascript').chmod(0o755)
        return subprocess.run([sys.executable, str(SCRIPT), *args], capture_output=True, text=True,
                              env={**os.environ, 'HOME': str(self.home),
                                   'PATH': f"{fake}{os.pathsep}{os.environ['PATH']}"}, timeout=60)

    def test_empty_machine_fails_with_actionable_lines_and_saves_status(self):
        result = self.run_ready()
        self.assertEqual(result.returncode, 1)
        self.assertIn('FAIL launchers: missing: agentic-media', result.stdout)
        self.assertIn('run install.sh', result.stdout)
        status = json.loads((self.home / '.local/state/agentic-tools/ready.json').read_text())
        self.assertTrue(any(not row['ok'] for row in status['rows']))

    def test_quiet_prints_only_problems_and_cached_reuses_status(self):
        self.run_ready()
        state = self.home / '.local/state/agentic-tools/ready.json'
        status = json.loads(state.read_text())
        status['rows'] = [{'item': 'x', 'ok': True, 'detail': '', 'repair': None}]
        state.write_text(json.dumps(status))
        result = self.run_ready('--cached', '--quiet')
        self.assertEqual((result.returncode, result.stdout), (0, ''))  # healthy: zero tokens

    def test_cached_checks_a_saved_failure_again(self):
        self.run_ready()
        state = self.home / '.local/state/agentic-tools/ready.json'
        status = json.loads(state.read_text())
        status['rows'] = [{'item': 'over long ago', 'ok': False, 'detail': '', 'repair': None}]
        state.write_text(json.dumps(status))
        result = self.run_ready('--cached', '--quiet')
        self.assertNotIn('over long ago', result.stdout)
        self.assertIn('FAIL launchers', result.stdout)  # what is wrong now

    def test_session_start_form_exits_0_so_that_the_agent_gets_the_message(self):
        result = self.run_ready('--cached', '--quiet')
        self.assertIn('FAIL launchers', result.stdout)
        self.assertEqual(result.returncode, 0)
        for other in (['--quiet'], ['--cached'], ['--cached', '--quiet', '--json']):
            self.assertEqual(self.run_ready(*other).returncode, 1, other)

    def test_core_json_reports_optional_features_without_counting_them_as_failures(self):
        result = self.run_ready('--core', '--json')
        self.assertEqual(result.returncode, 1)
        report = json.loads(result.stdout)
        rows = {row['item']: row for row in report['rows']}
        self.assertFalse(rows['launchers']['ok'])
        self.assertTrue(rows['native vision']['ok'])
        self.assertEqual(rows['native vision']['status'], 'unavailable')
        self.assertTrue(rows['on-device models']['ok'])
        self.assertEqual(rows['on-device models']['status'], 'optional')
        self.assertFalse((self.home / '.local/state/agentic-tools/ready.json').exists())

    def test_repair_never_installs_from_a_branch_other_than_main(self):
        src = self.home / 'repo'
        (src / 'bin').mkdir(parents=True)
        (src / 'bin/install_runtime.py').write_text('raise SystemExit("must not run")\n')
        git = ['git', '-C', str(src), '-c', 'user.name=t', '-c', 'user.email=t@t']
        subprocess.run(['git', '-C', str(src), 'init', '-q', '-b', 'feature'], check=True)
        subprocess.run(git + ['add', '.'], check=True)
        subprocess.run(git + ['commit', '-qm', 'x'], check=True)
        runtime = self.home / '.local/share/agentic-media'
        runtime.mkdir(parents=True)
        (runtime / 'installed-files.json').write_text('{}')
        (runtime / 'source-repo').write_text(str(src))
        result = self.run_ready('--repair')
        self.assertIn('reinstall skipped: repo is on feature, not main', result.stdout)

    def test_an_installed_tool_older_than_the_repo_is_reported_for_repair(self):
        src = self.home / 'repo'
        (src / 'bin').mkdir(parents=True)
        (src / 'bin/install_runtime.py').write_text('# installer\n')
        (src / 'bin/agentic_leaks.py').write_text('new = 1\n')
        runtime = self.home / '.local/share/agentic-media'
        (runtime / 'bin').mkdir(parents=True)
        (runtime / 'installed-files.json').write_text('{}')
        (runtime / 'source-repo').write_text(str(src))
        (runtime / 'bin/agentic_leaks.py').write_text('old = 1\n')
        (runtime / 'bin/only_installed.py').write_text('x = 1\n')  # no repo copy: nothing to compare
        rows = {r['item']: r for r in json.loads(self.run_ready('--json').stdout)['rows']}
        self.assertFalse(rows['tools current']['ok'])
        self.assertEqual(rows['tools current']['detail'], 'repo is newer: agentic_leaks.py')
        self.assertEqual(rows['tools current']['repair'], 'install')
        (runtime / 'bin/agentic_leaks.py').write_text('new = 1\n')
        rows = {r['item']: r for r in json.loads(self.run_ready('--json').stdout)['rows']}
        self.assertTrue(rows['tools current']['ok'])

    def test_a_model_runtime_behind_its_lock_is_a_tip_and_not_a_failure(self):
        src, llm = self.home / 'repo', self.home / '.local/share/agentic-llm'
        (src / 'bin').mkdir(parents=True)
        (src / 'bin/install_runtime.py').write_text('# installer\n')
        (src / 'requirements-llm.lock').write_text('mlx-lm==2.0 \\\n    --hash=sha256:0\nnumpy==1.5 ; sys_platform == "darwin" \\\n'
                                                   '    --hash=sha256:0\nnew-one==1.0\n')
        runtime = self.home / '.local/share/agentic-media'
        (runtime / 'bin').mkdir(parents=True)
        (runtime / 'installed-files.json').write_text('{}')
        (runtime / 'source-repo').write_text(str(src))
        row = lambda: {r['item']: r for r in json.loads(self.run_ready('--json').stdout)['rows']}.get('model runtime current')
        self.assertIsNone(row())  # no model runtime: nothing to say
        packages = llm / '.venv/lib/python3.13/site-packages'
        packages.mkdir(parents=True)
        (llm / '.venv/bin').mkdir()
        (llm / '.venv/bin/python').write_text('')
        self.assertIn('(mlx-lm, new-one)', row()['detail'])  # an install that was stopped: no packages yet
        for name in ('mlx_lm-1.9', 'numpy-1.5', 'added_by_hand-1.0', 'new_one-1.0'):
            (packages / f'{name}.dist-info').mkdir()
        self.assertEqual((row()['ok'], row()['status']), (True, 'optional'))
        self.assertIn('(mlx-lm)', row()['detail'])
        self.assertIn('./install.sh --llm', row()['detail'])
        (packages / 'mlx_lm-1.9.dist-info').rename(packages / 'mlx_lm-2.0.dist-info')
        self.assertEqual((row()['status'], row()['detail']), ('ready', ''))

    def test_legacy_scheduled_check_cannot_repair_or_install_a_login_agent(self):
        result = self.run_ready('--repair', '--notify')
        self.assertEqual(result.returncode, 1)
        self.assertIn('problem(s); run agentic-ready', (self.home / 'fake-bin/notified').read_text())
        status = json.loads((self.home / '.local/state/agentic-tools/ready.json').read_text())
        self.assertEqual(status['repairs'], [])
        self.assertNotEqual(self.run_ready('install-agent').returncode, 0)
        self.assertFalse((self.home / 'Library/LaunchAgents').exists())

    @unittest.skipUnless(shutil.which('osacompile'), 'macOS only')
    def bridge_rows(self, served, model, path='', code=200):
        """The local-llm lines when Claude Code is set to MODEL and a real local server lists SERVED."""
        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                found = self.path == '/v1/models'
                self.send_response(code if found else 404)
                self.end_headers()
                self.wfile.write(json.dumps({'data': [{'id': m} for m in served]}).encode() if found else b'{}')

            def log_message(self, *args):
                pass
        server = HTTPServer(('127.0.0.1', 0), Handler)
        self.addCleanup(server.server_close)
        if served is not None:
            threading.Thread(target=server.serve_forever, daemon=True).start()
            self.addCleanup(server.shutdown)
        else:
            server.server_close()
        env = {'MLX_BASE_URL': f'http://127.0.0.1:{server.server_port}{path}'}
        if model:
            env['MLX_DEFAULT_MODEL'] = model
        (self.home / '.claude.json').write_text(json.dumps({'mcpServers': {'local-llm': {'env': env}}}))
        rows = json.loads(self.run_ready('--json').stdout)['rows']
        return {r['item'].removeprefix('local-llm MCP '): r for r in rows if r['item'].startswith('local-llm')}

    def test_a_configured_model_the_server_does_not_have_fails_with_the_fix(self):
        row = self.bridge_rows(['org/new'], 'org/old')['model']
        self.assertFalse(row['ok'])
        for part in ('org/old', 'org/new', 'local-sidekick.sh bridge'):
            self.assertIn(part, row['detail'])
        self.assertFalse(self.bridge_rows(['org/new:no-think'], 'org/new')['model']['ok'], 'the name must match exactly')

    def test_a_served_model_passes_and_no_model_means_the_bridge_picks_one(self):
        self.assertTrue(self.bridge_rows(['org/a', 'org/new'], 'org/new')['model']['ok'])
        self.assertNotIn('model', self.bridge_rows(['org/new'], None))

    def test_a_base_url_nobody_answers_or_ending_in_v1_fails(self):
        self.assertFalse(self.bridge_rows(None, 'org/new')['model']['ok'])
        self.assertFalse(self.bridge_rows(['org/new'], 'org/new', path='/v1')['base URL']['ok'])

    def test_a_bridge_nobody_set_up_is_not_a_failure(self):
        agent = self.home / 'Library/LaunchAgents/com.local.sidekick.plist'
        agent.parent.mkdir(parents=True, exist_ok=True)
        agent.touch()
        path = os.environ['PATH']
        self.addCleanup(os.environ.__setitem__, 'PATH', path)
        os.environ['PATH'] = '/usr/bin:/bin'  # this machine may have the bridge

        def rows():
            return {r['item']: r for r in json.loads(self.run_ready('--json').stdout)['rows']}
        self.assertIn('local LLM server', rows())
        self.assertNotIn('local-llm MCP bridge', rows())
        (self.home / '.claude.json').write_text('{"mcpServers": {"local-llm": {}}}')
        row = rows()['local-llm MCP bridge']  # set up, and its program is gone
        self.assertFalse(row['ok'])
        self.assertIn('local-sidekick.sh bridge', row['detail'])

    def test_a_server_that_wants_a_key_is_not_judged(self):
        self.assertNotIn('model', self.bridge_rows(['org/new'], 'org/new', code=401))

    def test_the_notification_script_compiles(self):
        """The stand-in keeps the suite from posting; osacompile checks the AppleScript without running it."""
        self.run_ready('--notify')
        script = (self.home / 'fake-bin/notified').read_text().strip()
        compiled = subprocess.run(['osacompile', '-e', script, '-o', str(self.home / 'notify.scpt')],
                                  capture_output=True, text=True, timeout=30)
        self.assertEqual(compiled.returncode, 0, compiled.stderr)


if __name__ == '__main__':
    unittest.main()
