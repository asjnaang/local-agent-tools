"""The benchmark tests its own setup: each model runs with its own config, the run records what really
served it and what every request sent, and a run whose setup does not match gives no verdict."""
import datetime
import importlib.util
import json
import os
from pathlib import Path
import socket
import stat
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'benchmarks'))
sys.path.insert(0, str(ROOT / 'bin'))
import recipe  # noqa: E402
import llm_client  # noqa: E402

TODAY = datetime.date(2026, 12, 18)

# A stand-in llama-server: lists one model, answers /props like llama.cpp, and saves every request body.
FAKE = r'''#!{python}
import json, sys
from http.server import BaseHTTPRequestHandler, HTTPServer
port, log = int(sys.argv[sys.argv.index('--port') + 1]), sys.argv[sys.argv.index('--log') + 1]
class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def send(self, obj):
        data = json.dumps(obj).encode()
        self.send_response(200); self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(data))); self.end_headers(); self.wfile.write(data)
    def do_GET(self):
        if self.path == '/props':
            self.send({{'build_info': 'b9999-test', 'model_path': '/models/fake.gguf', 'chat_template': '{{{{ x }}}}',
                       'default_generation_settings': {{'n_ctx': 4096, 'params': {{'temperature': 0.8, 'top_k': 40}}}}}})
        else:
            self.send({{'data': [{{'id': 'fake/Model-GGUF:Q4'}}]}})
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        with open(log, 'a') as f: f.write(json.dumps(body) + '\n')
        self.send({{'choices': [{{'message': {{'content': 'unknown'}}, 'finish_reason': 'stop'}}], 'usage': {{}}}})
HTTPServer(('127.0.0.1', port), H).serve_forever()
'''


def free_port():
    with socket.socket() as s:
        s.bind(('127.0.0.1', 0))
        return s.getsockname()[1]


def good_recipe(**over):
    r = {'model': 'fake/Model-GGUF', 'served_ids': ['fake/Model-GGUF:Q4'], 'engine': 'llama.cpp',
         'checked': '2026-12-18', 'sources': ['https://example.org/card'], 'engine_min': 'b9000',
         'server_flags': ['--jinja'], 'request': {'temperature': 0.7, 'top_k': 20,
                                                  'chat_template_kwargs': {'enable_thinking': False}}}
    r.update(over)
    return r


class FakeServer(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp())
        exe = cls.tmp / 'llama-server'
        exe.write_text(FAKE.format(python=sys.executable))
        exe.chmod(exe.stat().st_mode | stat.S_IEXEC)
        cls.port, cls.bodies = free_port(), cls.tmp / 'bodies.jsonl'
        cls.proc = subprocess.Popen([str(exe), '--jinja', '-c', '4096', '--port', str(cls.port),
                                     '--log', str(cls.bodies)])
        cls.url = f'http://127.0.0.1:{cls.port}/v1'
        for _ in range(50):
            if recipe.get_json(cls.url + '/models', timeout=0.2):
                break
            time.sleep(0.1)

    @classmethod
    def tearDownClass(cls):
        cls.proc.terminate()
        cls.proc.wait()

    def last_body(self):
        return json.loads(self.bodies.read_text().splitlines()[-1])

    def test_probe_reads_the_real_server_not_a_label(self):
        launch = recipe.probe(self.url)
        self.assertEqual(launch['engine'], 'llama.cpp')
        self.assertEqual(launch['version'], 'b9999-test')
        self.assertIn('--jinja', launch['cmdline'].split())
        self.assertEqual(launch['server_settings']['temperature'], 0.8)
        self.assertTrue(launch['chat_template'])
        self.assertEqual(recipe.verify(good_recipe(), launch, 'fake/Model-GGUF:Q4', TODAY), [])

    def test_probe_reads_the_server_behind_the_on_demand_front(self):
        front = ('/env/bin/python /x/llm_on_demand.py --port 8080 --idle 900 -- /no/such/optiq serve --model m '
                 '--port {port} --mtp')
        with mock.patch.object(recipe, 'listener', return_value=('1', front)):
            launch = recipe.probe(self.url)
        self.assertEqual(launch['engine'], 'optiq')
        self.assertEqual(launch['cmdline'], '/no/such/optiq serve --model m --port {port} --mtp')

    def test_a_request_temperature_replaces_the_servers_so_server_sampling_never_applied(self):
        # The audit's first finding, measured: with no config the tools send their own temperature 0,
        # so a server started with temperature 0.8 (or "qwen sampling t0.7") still ran greedy.
        with mock.patch.dict(os.environ, {'LOCAL_LLM_REQUEST': '', 'LOCAL_LLM_REQUEST_LOG': ''}):
            llm_client.chat([{'role': 'user', 'content': 'hi'}], 'fake/Model-GGUF:Q4', url=self.url)
        body = self.last_body()
        self.assertEqual(body['temperature'], 0)
        self.assertEqual(body['chat_template_kwargs'], {'enable_thinking': False})

    def test_the_models_config_is_what_the_server_receives_and_every_request_is_logged(self):
        log = self.tmp / 'sent.jsonl'
        rec = good_recipe(request={'temperature': 0.7, 'top_p': 0.8, 'max_tokens': 8192,
                                   'chat_template_kwargs': {'reasoning_effort': 'high'}})
        with mock.patch.dict(os.environ, recipe.request_env(rec, log)):
            llm_client.chat([{'role': 'user', 'content': 'secret prompt'}], 'fake/Model-GGUF:Q4', url=self.url,
                            max_tokens=120)
        body = self.last_body()
        self.assertEqual((body['temperature'], body['top_p'], body['max_tokens']), (0.7, 0.8, 8192))
        # Qwen4's template raises "Conflicting thinking settings" when both arrive (500 on every request,
        # 2026-12-18): a config that names its reasoning effort replaces the tool's enable_thinking.
        self.assertEqual(body['chat_template_kwargs'], {'reasoning_effort': 'high'})
        sent = recipe.sent(log)
        self.assertEqual(recipe.request_faults(rec, sent), [])
        self.assertNotIn('secret prompt', log.read_text())  # prompts never reach the log

    def test_a_run_against_the_server_records_the_launch_and_verifies_it(self):
        bench = self.tmp / 'bench'
        cfg = self.tmp / 'fake.json'
        cfg.write_text(json.dumps(good_recipe(checked=datetime.date.today().isoformat())))
        env = {**os.environ, 'LOCAL_LLM_URL': self.url, 'AGENTIC_BENCH_DIR': str(bench), 'BENCH_NO_REPORT': '1',
               'BENCH_LIVE_DIR': str(self.tmp / 'live')}
        run = subprocess.run([sys.executable, str(ROOT / 'benchmarks/record.py'), 'ask', '--model',
                              'fake/Model-GGUF:Q4', '--runtime', 'fake', '--recipe', str(cfg), '--accept', 'canary reference'],
                             cwd=ROOT, env=env, capture_output=True, text=True, timeout=300)
        self.assertEqual(run.returncode, 0, run.stderr[-500:])
        row = json.loads((bench / 'ask.jsonl').read_text().splitlines()[-1])
        self.assertTrue(row['verified'], row.get('unverified'))
        self.assertEqual(row['config']['engine'], 'llama.cpp')
        self.assertEqual(row['config']['engine_version'], 'b9999-test')
        self.assertIn('--jinja', row['config']['server_cmd'])
        self.assertTrue(row['sent'] and all(s['temperature'] == 0.7 and s['top_k'] == 20 for s in row['sent']),
                        row['sent'])
        # Known-bad canary: the same server under a config that demands a flag it was not started with.
        cfg.write_text(json.dumps(good_recipe(checked=datetime.date.today().isoformat(),
                                              server_flags=['--jinja', '--mtp'])))
        run = subprocess.run([sys.executable, str(ROOT / 'benchmarks/record.py'), 'ask', '--model',
                              'fake/Model-GGUF:Q4', '--runtime', 'fake', '--recipe', str(cfg), '--no-save',
                              '--against', 'fake/Model-GGUF:Q4'], cwd=ROOT, env=env, capture_output=True,
                             text=True, timeout=300)
        self.assertIn('server was started without --mtp', run.stderr)
        self.assertEqual(run.returncode, 2, run.stderr[-500:])


class Verify(unittest.TestCase):
    launch = {'engine': 'llama.cpp', 'version': 'b9999-x', 'cmdline': 'llama-server --jinja -c 4096'}

    def reasons(self, rec, launch=None, model='fake/Model-GGUF:Q4'):
        return recipe.verify(rec, launch or self.launch, model, TODAY)

    def test_each_wrong_setup_is_named(self):
        self.assertEqual(self.reasons(good_recipe()), [])
        self.assertIn('no recipe', self.reasons(None)[0])
        self.assertIn('the server is llama.cpp', self.reasons(good_recipe(engine='optiq'))[0])
        self.assertIn('without --mtp', self.reasons(good_recipe(server_flags=['--mtp']))[0])
        self.assertIn('over 30 days ago', self.reasons(good_recipe(checked='2026-10-01'))[0])
        self.assertIn('names no source', self.reasons(good_recipe(sources=['the card']))[0])
        self.assertIn('older than b10000', self.reasons(good_recipe(engine_min='b10000'))[0])
        self.assertIn('recipe is for other/Model', self.reasons(good_recipe(model='other/Model'))[0])
        self.assertIn('could not read which engine',
                      self.reasons(good_recipe(), {'engine': None, 'version': None, 'cmdline': None})[0])

    def test_a_request_that_strays_from_the_config_is_caught(self):
        rec = good_recipe()
        ok = {'temperature': 0.7, 'top_k': 20, 'chat_template_kwargs': {'enable_thinking': False}}
        self.assertEqual(recipe.request_faults(rec, [ok]), [])
        stray = {**ok, 'temperature': 0}  # one tool that bypassed the config
        self.assertIn('temperature', recipe.request_faults(rec, [ok, stray])[0])
        self.assertIn('no request', recipe.request_faults(rec, [])[0])

    def test_a_run_whose_server_rejected_most_requests_is_not_verified(self):
        import io
        import urllib.error
        import llm_client
        with tempfile.TemporaryDirectory() as d:
            log = Path(d) / 'requests.jsonl'
            rejected = urllib.error.HTTPError('u', 400, 'Conflicting thinking settings', {}, io.BytesIO(b''))
            replies = [rejected, rejected, {'choices': [{'message': {'content': 'ok'}}]}]

            def fake(*a, **k):
                r = replies.pop(0)
                if isinstance(r, Exception):
                    raise r
                return r
            with mock.patch.dict(os.environ, {'LOCAL_LLM_REQUEST_LOG': str(log)}), \
                    mock.patch.object(llm_client, '_request', fake), \
                    mock.patch.object(llm_client, 'check_endpoint', lambda *a: None):
                for _ in range(3):
                    try:
                        llm_client.chat([{'role': 'user', 'content': 'q'}], 'm', url='http://127.0.0.1:1/v1')
                    except urllib.error.HTTPError:
                        pass
            self.assertEqual(len(recipe.sent(log)), 1)  # a failure line is not a request setting
            why = recipe.failure_faults(log)
            self.assertEqual(len(why), 1)
            self.assertIn('2 of 3 requests failed', why[0])
            self.assertIn('HTTP 400', why[0])
            log.write_text(log.read_text() + json.dumps({'messages': 1}) + '\n')
            log.write_text(log.read_text() + json.dumps({'messages': 1}) + '\n')
            self.assertEqual(recipe.failure_faults(log), [])  # 2 of 5 failed: not most, still verified
        self.assertEqual(recipe.failure_faults(Path(d) / 'missing.jsonl'), [])

    def test_picture_requests_carry_the_models_own_settings(self):
        """clicks, eyes and video once sent 40 greedy tokens to a model that must reason, and scored its cut-off as misses."""
        import io
        import eyes_client
        spec = importlib.util.spec_from_file_location('eyes_run', ROOT / 'benchmarks/eyes/run.py')
        eyes_run = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(eyes_run)
        paths = {'clicks and video': lambda: eyes_client.chat('http://127.0.0.1:1/v1', 'q', 40),
                 'eyes': lambda: eyes_run.ask('http://127.0.0.1:1/v1', 'm', b'png', 'q')}
        reasons = {'temperature': 1.0, 'max_tokens': 8000, 'chat_template_kwargs': {'reasoning_effort': 'low'}}
        plain = {'temperature': 0, 'enable_thinking': False}
        for name, ask in paths.items():
            sent = []

            def fake(request, timeout=None):
                sent.append(json.loads(request.data))
                return io.BytesIO(b'{"choices": [{"message": {"content": "ok"}}]}')
            with mock.patch('urllib.request.urlopen', fake), mock.patch.object(eyes_client, 'model', lambda base: 'm'):
                for own in ('', json.dumps(plain), json.dumps(reasons)):
                    with mock.patch.dict(os.environ, {'LOCAL_LLM_REQUEST': own, 'LOCAL_LLM_REQUEST_LOG': ''}):
                        ask()
            with self.subTest(name):
                self.assertEqual(sent[0], sent[1])  # a recipe that says what the tool sends changes nothing
                self.assertEqual({k: sent[2].get(k) for k in reasons}, reasons)
                self.assertNotIn('enable_thinking', sent[2])  # one thinking setting, the model's own

    def test_engine_names_come_from_the_command_line(self):
        for cmd, engine in (('/x/bin/optiq serve --model m --mtp', 'optiq'),
                            ('python -m mlx_lm.server --model m', 'mlx-lm'),
                            ('python -m mlx_vlm.server --model m', 'mlx-vlm'),
                            ('omlx serve m', 'omlx'), ('llama-server -m m.gguf', 'llama.cpp'), ('nginx', None)):
            self.assertEqual(recipe.engine_of(cmd), engine, cmd)

    def test_splash_is_named_with_its_version(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / 'splash-1.9.1'
            root.mkdir()
            (root / 'release.json').write_text('{"version": "1.9.1-m1.1"}')
            cmd = f'{root}/python/bin/python3 -u -P -m server.server /x/Application Support/Splash/models/m'
            self.assertEqual(recipe.engine_of(cmd), 'splash')
            self.assertEqual(recipe.splash_version(cmd), '1.9.1-m1.1')
            self.assertIsNone(recipe.splash_version('/opt/homebrew/bin/splash-not-there serve'))
            for name in ('splash-m1', 'splash-1.9.1'):  # started through a command: ask the command itself
                command = Path(tmp) / 'bin' / name
                command.parent.mkdir(exist_ok=True)
                command.write_text('#!/bin/sh\n[ "$1" = --version ] && echo "Splash 1.9.1-m1.1"\n')
                command.chmod(0o755)
                self.assertEqual(recipe.splash_version(f'{command} serve --model x'), '1.9.1-m1.1', name)

    def test_splash_configs_send_what_the_tools_send(self):
        models = json.loads((ROOT / 'skills/local-agent-tools/references/llm-roster.json').read_text())['models']
        jobs = next(m for m in models if m.get('served_id') == 'unsloth/Qwen4-35B-A3B-GGUF:UD-Q4_K_XL')['jobs']
        self.assertEqual(jobs['think']['thinking_token_budget'], 2048)  # low effort alone does not end thinking
        for job in ('ask', 'think', 'ui', 'long'):
            self.assertEqual(recipe.load(ROOT / f'benchmarks/models/qwen4-35b-a3b-splash-{job}.json')['request'], jobs[job])


class ModelConfigs(unittest.TestCase):
    def test_every_model_has_its_own_complete_config(self):
        files = sorted(recipe.MODELS.glob('*.json'))
        self.assertGreaterEqual(len(files), 5)
        known = {'temperature', 'top_p', 'top_k', 'min_p', 'presence_penalty', 'repetition_penalty', 'max_tokens', 'thinking_token_budget',
                 'enable_thinking', 'chat_template_kwargs'}
        for path in files:
            rec = recipe.load(path)
            self.assertIn(rec['engine'], recipe.ENGINES, path.name)
            self.assertTrue(all(s.startswith('https://') for s in rec['sources']), path.name)
            self.assertLessEqual(set(rec['request']), known, path.name)

    def test_no_two_configs_of_one_setup_claim_the_same_suite(self):
        claimed = [s for p in recipe.MODELS.glob('*splash*.json') for s in recipe.load(p)['suites']]
        self.assertEqual(len(claimed), len(set(claimed)))
        self.assertIn('hard', recipe.load(recipe.MODELS / 'qwen4-35b-a3b-splash-think.json')['suites'])  # it asks with --think

    def test_served_ids_point_to_one_config_each(self):
        for model, name in (('mlx-community/Qwen3.6-35B-A3B-OptiQ-4bit:no-think', 'qwen3.6-35b-a3b-optiq-4bit.json'),
                            ('unsloth/Qwen4-35B-A3B-GGUF:UD-Q6_K_XL', 'qwen4-35b-a3b-gguf-off.json'),
                            ('ggml-org/gpt-oss-20b-GGUF:MXFP4', 'gpt-oss-20b-gguf.json')):
            self.assertEqual(recipe.find(model)[0].name, name)
        self.assertEqual(recipe.find('nobody/none'), (None, None))

    def test_the_default_is_recorded_as_it_runs_today(self):
        # The default's settings change only after a candidate wins; its config sends nothing new.
        rec = recipe.load(recipe.MODELS / 'qwen3.6-35b-a3b-optiq-4bit.json')
        self.assertEqual(rec['request'], {})
        self.assertEqual(rec['server_flags'], ['--mtp'])
        sidekick = (ROOT / 'scripts/local-sidekick.sh').read_text()
        self.assertIn('OPTIQ_VERSION="0.8.4"', sidekick)
        self.assertIn(rec['engine_min'], sidekick)


class Verdicts(unittest.TestCase):
    def setUp(self):
        spec = importlib.util.spec_from_file_location('report', ROOT / 'benchmarks/report.py')
        self.report = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.report)

    def rows(self, verified):
        out = []
        for i, (model, passed) in enumerate((('d', 13), ('d', 13), ('c', 13), ('c', 13))):
            r = {'model': model, 'repeat': 2, 'passed': passed, 'total': 13, 'seconds': 100 - 30 * (model == 'c'),
                 'suite_hash': 's', 'config': {'prompt_hash': 'p', 'runtime': model}, 'date': '2026-12-18',
                 'cases': {'a': {'ok': True, 'passes': 2}}}
            if verified:
                r['verified'] = True
            out.append(self.report.norm_row(i, r))
        return out

    def test_an_unchecked_run_gives_no_verdict(self):
        v = self.report.verdict('ui', self.rows(False), 'd', 'c')
        self.assertEqual(v['verdict'], 'unverified')
        self.assertFalse(v['checks'][0]['ok'])

    def test_checked_runs_reach_the_usual_checks(self):
        v = self.report.verdict('ui', self.rows(True), 'd', 'c')
        self.assertNotEqual(v['verdict'], 'unverified')
        self.assertTrue(v['checks'][0]['ok'])


if __name__ == '__main__':
    unittest.main()
