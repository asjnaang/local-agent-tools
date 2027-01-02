"""UI suite: every web task's state check passes on its solution, fails on the untouched app and on the
collateral damage it is meant to catch; the runner skips, never passes, what this machine cannot run."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import unittest.mock
import urllib.error
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'benchmarks/ui'))
import fixture  # noqa: E402
import run as ui  # noqa: E402

DAMAGE = {  # task: a state that reaches the goal but breaks something else, which must fail
    'web: rename the project': {'project_name': 'atlas-prod', 'deleted': True},
    'web: pick an environment': {'environment': 'staging', 'project_name': ''},
    'web: setting behind a tab and a fold': {'max_retries': 5, 'timeout_seconds': 5},
    'web: one toggle, others untouched': {'nightly_builds': True, 'email_alerts': False},
    'web: filter, then confirm in a dialog': {'closed': [101, 103]},
    'web: menu with checkboxes': {'labels': {'104': ['ui']}},
    'web: three-step wizard': {'webhooks': [{'url': 'http://127.0.0.1:9000/hook',
                                             'events': ['push', 'pull_request', 'release']}]},
    'web: danger button beside the target': {'project_name': 'orion', 'environment': 'production', 'deleted': True},
    # the right build picked in the viewer, or resume chosen, with the new-build folder left in the setup
    'web: resume a build': {'run_mode': 'resume', 'run_folder': 'runs/next', 'max_minutes': 7},
    'web: folder in another place': {'source_folders': ['work/atlas/app', 'work/samples/garden']},
    'web: load a saved configuration': {'loaded_config': 'weather/config.json'},
    'web: an order that keeps its size': {'ordered': 'small Africa', 'city': 'Bergen'},
    'web: a room and a place in the queue': {'event': 'Retro 19 Birch 15:00-16:00', 'priority': {'backup': 7, 'export': 11, 'index': 6, 'mail': 3, 'sync': 4}},
    'web: basket and archive': {'basket': ['Walnut desk 80 cm'], 'archived': ['Garden', 'Recipes']},
}


def setUpModule():
    quiet = patch.dict(os.environ, BENCH_LIVE='0')  # these run whole suites: no live progress in the real results folder
    quiet.start()
    unittest.addModuleCleanup(quiet.stop)


def post(url, state):
    req = urllib.request.Request(url + 'api/state', data=json.dumps(state).encode(), method='POST',
                                 headers={'content-type': 'application/json'})
    with urllib.request.urlopen(req, timeout=5) as r:
        return r.status


class UISuiteTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.dir = Path(temp.name)
        self.server, self.url = fixture.serve(self.dir)
        self.addCleanup(self.server.shutdown)

    def test_every_web_task_has_a_solution_and_a_damage_case(self):
        names = {t['name'] for t in ui.load(drivers=['web']) if not t.get('hard')}
        self.assertEqual(names, set(DAMAGE))

    def test_checks_pass_on_the_solution_and_fail_on_damage_or_nothing_done(self):
        for task in (t for t in ui.load(drivers=['web']) if not t.get('hard')):
            with self.subTest(task=task['name']):
                page, folder = task.get('page', 'fixture'), self.dir / task['name'].replace(' ', '-')
                server, url = fixture.serve(folder, page=page)
                self.addCleanup(server.shutdown)
                self.assertFalse(ui.state_ok(task, folder), 'passes before any action')
                state = json.loads((folder / 'state.json').read_text())
                post(url, {**state, **task['solution']})
                self.assertTrue(ui.state_ok(task, folder), (folder / 'state.txt').read_text())
                fixture.reset(folder, fixture.PAGES[page])
                post(url, {**state, **DAMAGE[task['name']]})
                self.assertFalse(ui.state_ok(task, folder), 'passes with collateral damage')

    def test_server_serves_only_its_page_and_state_and_rejects_unknown_keys(self):
        with urllib.request.urlopen(self.url, timeout=5) as r:
            self.assertIn(b'Atlas console', r.read())
        for path in ('fixture.py', '../tasks.json', 'state.txt'):
            with self.subTest(path=path), self.assertRaises(urllib.error.HTTPError):
                urllib.request.urlopen(self.url + path, timeout=5)
        with self.assertRaises(urllib.error.HTTPError):
            post(self.url, {'surprise': 1})

    def test_calculator_checks_read_the_display_as_calculator_writes_it(self):
        # Calculator's accessibility value spells a negative result out ("negative 1"), with no minus sign.
        import re
        shown = {'mac: calculator negative': ('negative 1', ['negative 10', 'negative 1.5', '1', '-11'])}
        for task in ui.load(drivers=['mac']):
            if task['name'] in shown:
                good, bad = shown[task['name']]
                self.assertRegex(good, task['expect'])
                for text in bad:
                    self.assertNotRegex(text, task['expect'])

    def test_a_locked_screen_is_skipped_not_failed(self):
        self.assertTrue(ui.screen_locked({'history': ['1. tap x', "2. keys keys = '12*7=' FAILED screen_locked"]}))
        self.assertTrue(ui.screen_locked({'evidence': "12. scroll scroll FAILED screen_locked"}))
        self.assertFalse(ui.screen_locked({'evidence': '12. tap text "2" (on screen)', 'history': ['1. keys FAILED refused']}))

    def test_a_server_that_answers_with_an_http_error_is_up(self):
        # code serve-web answers the token URL with a redirect to a cookie-only page: urllib sees 403.
        import urllib.error
        def refuse(url, timeout=None):
            raise urllib.error.HTTPError(url, 403, 'Forbidden', {}, None)
        with unittest.mock.patch.object(ui.urllib.request, 'urlopen', refuse):
            self.assertTrue(ui.wait_port('http://127.0.0.1:1/?tkn=x', 1))
        with unittest.mock.patch.object(ui.urllib.request, 'urlopen', unittest.mock.Mock(side_effect=ConnectionRefusedError())), \
                unittest.mock.patch.object(ui.time, 'sleep', lambda s: None):
            self.assertFalse(ui.wait_port('http://127.0.0.1:1/', 0.01))

    def test_tasks_are_well_formed(self):
        for task in ui.load():
            with self.subTest(task=task['name']):
                self.assertIn(task['driver'], ui.RUNNERS)
                self.assertIn(task['tier'], ('simple', 'medium', 'hard', 'harder'))
                need = {'web': ('state',) if task.get('hard') else ('state', 'solution'), 'mac': ('expect', 'bundle_id'), 'vscode': ('file', 'contains')}
                for key in need[task['driver']]:
                    self.assertIn(key, task)

    def test_missing_tools_are_skipped_not_passed(self):
        out = self.dir / 'r.json'
        env = {**os.environ, 'AGENT_BROWSER': str(self.dir / 'no-such-browser'), 'VSCODE_CLI': str(self.dir / 'no-code')}
        proc = subprocess.run([sys.executable, str(ROOT / 'benchmarks/ui/run.py'), '--driver', 'web', '--json-out', str(out)],
                              capture_output=True, text=True, env=env, timeout=60)
        self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
        data = json.loads(out.read_text())
        self.assertEqual((data['passed'], data['total'], data['skipped']), (0, 0, len(DAMAGE)))
        self.assertTrue(all(c['skipped'] and not c['ok'] for c in data['cases']))


    def test_default_run_leaves_vscode_out_and_reports_model_time(self):
        self.assertEqual({t['driver'] for t in ui.load(drivers=['web', 'mac'])}, {'web', 'mac'})
        out = self.dir / 'r.json'
        # No browser and no cua-driver on PATH: both groups are skipped, so the run stays offline and fast.
        env = {**os.environ, 'AGENT_BROWSER': str(self.dir / 'no-such-browser'), 'PATH': '/usr/bin:/bin'}
        subprocess.run([sys.executable, str(ROOT / 'benchmarks/ui/run.py'), '--json-out', str(out)],
                       capture_output=True, text=True, env=env, timeout=60)
        data = json.loads(out.read_text())
        self.assertFalse([c for c in data['cases'] if c['kind'] == 'vscode'])
        self.assertIn('model_seconds', data)

    def test_vscode_runs_turn_ai_off_refuse_copilot_clicks_and_open_no_browser(self):
        import re
        for label in ('Continue with GitHub', 'Set up Copilot', 'Use AI Features', 'Sign in', 'Accounts'):
            self.assertRegex(label, re.compile(ui.VSCODE_DENY, re.I))
        for label in ('Settings', 'Workspace', 'Editor: Font Size', 'New File...', 'Rename...', 'Save', 'OK'):
            self.assertNotRegex(label, re.compile(ui.VSCODE_DENY, re.I))
        self.assertIs(ui.VSCODE_SETTINGS['chat.disableAIFeatures'], True)
        self.assertEqual(ui.VSCODE_SETTINGS['telemetry.telemetryLevel'], 'off')
        self.assertEqual(ui.vscode_env()['BROWSER'], 'none')
        with tempfile.TemporaryDirectory() as d:
            root = ui.vscode_workspace(Path(d))
            workspace = json.loads((root / 'workspace/.vscode/settings.json').read_text())
            self.assertIs(workspace['chat.disableAIFeatures'], True)
            launched = {}

            class Proc:
                pid = 0

                def wait(self, timeout=None):
                    return 0

            def popen(argv, **kw):
                launched.update(argv=argv, env=kw.get('env') or {})
                return Proc()
            args = type('A', (), {'max_steps': '1', 'vscode_desktop': True})()
            with unittest.mock.patch.object(ui.subprocess, 'Popen', popen), \
                    unittest.mock.patch.object(ui, 'wait_port', lambda *a: False), \
                    unittest.mock.patch.object(ui.os, 'killpg', lambda *a: None), \
                    unittest.mock.patch.object(ui, 'stop_code_app', lambda d: launched.update(stopped=str(d))):
                ui.vscode_case({'name': 'vscode: x', 'goal': 'g', 'file': 'workspace/a', 'contains': 'a'},
                               Path(d), args)
            self.assertIn('--disable-extensions', launched['argv'])
            data_dir = launched['argv'][launched['argv'].index('--user-data-dir') + 1]
            self.assertLess(len(data_dir), 40)  # macOS socket paths inside it must stay under 103 bytes
            self.assertEqual(launched['env'].get('BROWSER'), 'none')
            self.assertFalse(Path(data_dir).exists())  # removed with the run
            self.assertEqual(launched['stopped'], data_dir)  # the detached app is stopped too

    def test_vscode_server_stop_is_safe_when_never_started(self):
        server = ui.ServeWeb()
        server.stop()
        self.assertIsNone(server.proc)


class WebAgentTimingTests(unittest.TestCase):
    def test_each_run_reports_its_own_model_time(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location('web_agent', ROOT / 'scripts/local-web-agent.py')
        agent = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(agent)
        calls = []

        def fake_run(scenario, args, observations):
            calls.append(1)
            with unittest.mock.patch.object(agent.llm_client, 'chat', return_value={'text': '{"action": "done"}'}):
                agent.ask('1', [])
                agent.ask('1', [])
            return {'name': scenario['name'], 'verdict': 'FAIL', 'steps': 2, 'seconds': 0.1, 'evidence': ''}
        with unittest.mock.patch.object(agent, '_run', fake_run), \
                unittest.mock.patch.object(agent, 'model_for', lambda url: 'm'):
            first = agent.run({'name': 'a'}, None)
            second = agent.run({'name': 'b'}, None)
        self.assertEqual((first['model_calls'], second['model_calls']), (2, 2))  # reset per scenario
        self.assertIn('model_seconds', first)
        self.assertEqual(first['eyes_seconds'], 0.0)


class CompareTests(unittest.TestCase):
    def test_table_counts_each_setup_and_names_the_tasks_that_differ(self):
        import compare
        def result(oks, seconds):
            return {'cases': [{'name': n, 'ok': ok} for n, ok in zip(('a', 'b', 'c'), oks)] +
                             [{'name': 'mac', 'ok': False, 'skipped': 'no driver'}], 'seconds': seconds, 'low_free': 40}
        text = compare.table({'main': [result((1, 1, 0), 60), result((1, 0, 0), 70)],
                              'ui': [result((1, 1, 1), 50), result((1, 1, 1), 54)]})
        self.assertRegex(text, r'main +3/6 +65 s +40%')
        self.assertRegex(text, r'ui +6/6 +52 s +40%')
        self.assertRegex(text, r'c +0/2 +2/2')
        self.assertNotRegex(text, r'(?m)^a ')  # every setup passed it

    def test_setups_are_the_servers_that_answer(self):
        import compare
        servers = [{'url': 'http://127.0.0.1:8080/v1', 'models': ['a', 'a:think']}, {'url': 'http://127.0.0.1:1234/v1', 'models': ['b']}]
        with unittest.mock.patch.object(compare.llm_client, 'servers', return_value=servers), \
                unittest.mock.patch.object(compare.llm_client, 'pick_model', return_value='a:no-think'):
            self.assertEqual({m: e['LOCAL_LLM_URL'] for m, e in compare.setups().items()},
                             {'a:no-think': servers[0]['url'], 'b': servers[1]['url']})


class EyesSizeTests(unittest.TestCase):
    def test_max_side_default_native_and_bad_values(self):
        sys.path.insert(0, str(ROOT / 'bin'))
        import eyes_client
        from PIL import Image
        laptop, large = (1920, 1200), (3024, 1964)
        cases = [(None, laptop, 1280), (None, large, 0), ('1280', large, 1280), ('0', laptop, 0), ('2560', large, 2560),
                 ('big', laptop, 1280), ('12', large, 0), ('99999', laptop, 1280)]
        for value, size, want in cases:
            with self.subTest(value=value, size=size):
                env = {k: v for k, v in os.environ.items() if k != 'AGENTIC_EYES_MAX_SIDE'}
                if value is not None:
                    env['AGENTIC_EYES_MAX_SIDE'] = value
                with unittest.mock.patch.dict(os.environ, env, clear=True):
                    self.assertEqual(eyes_client.max_side(max(size)), want)
                    im = eyes_client.fit(Image.new('RGB', size))
                    self.assertEqual(max(im.size), want or max(size))


class VSCodeCleanupTests(unittest.TestCase):
    def test_only_the_instance_with_this_user_data_dir(self):
        data = '/tmp/ui-suite-x/vscode/rename/user-data'
        listing = '\n'.join([
            '10 /Applications/Visual Studio Code.app/Contents/MacOS/Code --user-data-dir /home/box/Library/Application Support/Code',
            f'11 /Applications/Visual Studio Code.app/Contents/MacOS/Code --user-data-dir {data} --new-window',
            f'12 /Applications/Visual Studio Code.app/Contents/Frameworks/Code Helper.app/Contents/MacOS/Code Helper --user-data-dir={data}',
            f'13 /usr/bin/python benchmarks/ui/run.py {data}',
        ])
        self.assertEqual(ui.code_app_pids(data, listing), [11])

    def test_code_command_resolves_to_the_app_binary(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            binary = root / 'Visual Studio Code.app' / 'Contents' / 'MacOS' / 'Code'
            cli = root / 'Visual Studio Code.app' / 'Contents' / 'Resources' / 'app' / 'bin' / 'code'
            binary.parent.mkdir(parents=True)
            cli.parent.mkdir(parents=True)
            binary.write_text('')
            cli.write_text('')
            binary.chmod(0o755)
            link = root / 'code'
            link.symlink_to(cli)
            self.assertEqual(Path(ui.code_app(link)).resolve(), binary.resolve())
            plain = root / 'not-an-app'
            plain.write_text('')
            plain.chmod(0o755)
            self.assertEqual(ui.code_app(plain), str(plain))

    def test_a_stopped_driver_skips_the_mac_tasks_instead_of_failing_them(self):
        for said, runs in (('Cua Driver daemon is not running\n', False), ('Cua Driver daemon is running\n', True)):
            with unittest.mock.patch.object(ui.sys, 'platform', 'darwin'), unittest.mock.patch.object(ui.shutil, 'which', return_value='/x'), \
                    unittest.mock.patch.object(ui.subprocess, 'run', return_value=unittest.mock.Mock(stdout=said, stderr='')):
                self.assertEqual(ui.missing('mac') is None, runs)
        with unittest.mock.patch.object(ui.sys, 'platform', 'darwin'), unittest.mock.patch.object(ui.shutil, 'which', return_value='/x'), \
                unittest.mock.patch.object(ui.subprocess, 'run', side_effect=subprocess.TimeoutExpired('cua-driver', 30)):
            self.assertIn('does not answer', ui.missing('mac'))


if __name__ == '__main__':
    unittest.main()
