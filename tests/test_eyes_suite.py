import contextlib
import http.server
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import importlib.util
import unittest
from unittest.mock import patch

# Loaded under its own name: importing it as `run` would hide benchmarks/ui/run.py from the UI suite's tests.
_spec = importlib.util.spec_from_file_location(
    'eyes_suite', Path(__file__).resolve().parents[1] / 'benchmarks/eyes/run.py')
eyes_suite = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(eyes_suite)


def setUpModule():
    quiet = patch.dict(os.environ, BENCH_LIVE='0')  # these run whole suites: no live progress in the real results folder
    quiet.start()
    unittest.addModuleCleanup(quiet.stop)


class CaseTests(unittest.TestCase):
    def test_each_case_accepts_its_right_answer_and_rejects_the_likely_wrong_one(self):
        for seed in map(str, range(12)):
            for name, png, question, grade, rights, wrongs, _ in eyes_suite.build(seed):
                with self.subTest(seed=seed, case=name):
                    for right in rights:
                        self.assertTrue(grade(right), right)
                    for wrong in wrongs:
                        self.assertFalse(grade(wrong), wrong)
                    for one in png if isinstance(png, list) else [png]:
                        self.assertTrue(one.startswith(b'\x89PNG'))
                    self.assertTrue(question.strip())

    def test_same_seed_draws_the_same_screens_and_another_seed_changes_answers(self):
        first, again, other = eyes_suite.build('0'), eyes_suite.build('0'), eyes_suite.build('1')
        self.assertEqual([c[1] for c in first], [c[1] for c in again])
        self.assertNotEqual([c[4][0] for c in first], [c[4][0] for c in other])

    def test_case_names_are_unique(self):
        names = [c[0] for c in eyes_suite.build('0')]
        self.assertEqual(len(names), len(set(names)))


class _FakeVision(http.server.BaseHTTPRequestHandler):
    answers = {}

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        question = body['messages'][0]['content'][0]['text']
        self.server.seen_images += body['messages'][0]['content'][1]['image_url']['url'].startswith('data:image/png')
        reply = {'choices': [{'message': {'content': self.answers.get(question, 'no idea')}}]}
        data = json.dumps(reply).encode()
        self.send_response(200)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args):
        pass


class RunTests(unittest.TestCase):
    def serve(self, answers):
        _FakeVision.answers = answers
        server = http.server.HTTPServer(('127.0.0.1', 0), _FakeVision)
        server.seen_images = 0
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return server

    def run_suite(self, server, *args):
        out = Path(tempfile.mkdtemp()) / 'result.json'
        env = {'AGENTIC_EYES_URL': f'http://127.0.0.1:{server.server_port}/v1', 'ASK_MODEL': 'fake-eyes'}
        with patch.dict(os.environ, env), contextlib.redirect_stdout(io.StringIO()):
            code = eyes_suite.main(['--json-out', str(out), *args])
        return code, json.loads(out.read_text())

    def test_right_answers_pass_every_case_through_the_normal_entry_point(self):
        cases = eyes_suite.build('3')
        server = self.serve({c[2]: c[4][-1] for c in cases})
        code, result = self.run_suite(server, '--seed', '3')
        self.assertEqual((code, result['passed'], result['total']), (0, len(cases), len(cases)))
        self.assertEqual(server.seen_images, len(cases))

    def test_likely_wrong_answers_fail_every_case_and_the_run_exits_1(self):
        cases = eyes_suite.build('3')
        server = self.serve({c[2]: c[5][-1] for c in cases})
        code, result = self.run_suite(server, '--seed', '3')
        self.assertEqual((code, result['passed']), (1, 0))
        self.assertTrue(all(row['expected'] for row in result['cases']))

    def test_save_images_writes_screens_and_asks_nothing(self):
        folder = Path(tempfile.mkdtemp())
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(eyes_suite.main(['--save-images', str(folder), '--only', 'two_dialogs,dark_theme']), 0)
        self.assertEqual(sorted(p.name for p in folder.iterdir()), ['dark_theme.png', 'two_dialogs.png'])


if __name__ == '__main__':
    unittest.main()
