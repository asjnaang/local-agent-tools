import importlib.util
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
HERE = ROOT / 'benchmarks/search'


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


bench = load('search_bench', HERE / 'run.py')


def stems(text):
    return {w[:5] for w in re.findall(r'[a-z]{3,}', text.lower()) if w not in bench.STOP}


class SearchBench(unittest.TestCase):
    def test_meaning_traps_share_no_word_stem_with_their_target(self):
        traps = json.loads((HERE / 'traps.json').read_text())['cases']
        meaning = [t for t in traps if t['id'].startswith('meaning')]
        self.assertGreaterEqual(len(meaning), 3)
        for trap in meaning:
            for target in trap['targets']:
                path, name = target.split('::')
                start, end = next((s, e) for n, s, e in bench.defs_of(path) if n == name)
                body = '\n'.join((ROOT / path).read_text().splitlines()[start - 1:end])
                shared = {s for s in stems(trap['query']) if s in body.lower()}
                self.assertFalse(shared, f"{trap['id']} shares {shared} with {target}")

    def test_every_target_exists_in_this_tree(self):
        for case in bench.load_cases():
            self.assertTrue(any(bench.exists(t) for t in case['targets']), case['name'])

    def test_a_vanished_target_is_skipped_not_passed(self):
        case = {'name': 'gone', 'query': 'anything', 'targets': ['bin/agentic_code.py::no_such_function'], 'rank': 5}
        result = bench.score(case, 'rg')
        self.assertTrue(result['skipped'])
        self.assertFalse(result['ok'])

    def test_targets_match_by_path_and_name_not_name_alone(self):
        case = {'name': 'two', 'query': 'x', 'targets': ['bin/a.py::load'], 'rank': 5}
        with mock.patch.object(bench, 'exists', return_value=True), \
                mock.patch.object(bench, 'rg_route', return_value=(['bin/b.py::load'], 'text')):
            self.assertFalse(bench.score(case, 'rg')['ok'])
        with mock.patch.object(bench, 'exists', return_value=True), \
                mock.patch.object(bench, 'rg_route', return_value=(['bin/b.py::load', 'bin/a.py::load'], 'text')):
            result = bench.score(case, 'rg')
            self.assertTrue(result['ok'])
            self.assertEqual(result['rank'], 2)

    def test_rank_limit_is_per_case(self):
        case = {'name': 'exact', 'query': 'x', 'targets': ['bin/a.py::f'], 'rank': 1}
        with mock.patch.object(bench, 'exists', return_value=True), \
                mock.patch.object(bench, 'rg_route', return_value=(['bin/a.py::g', 'bin/a.py::f'], 'text')):
            self.assertFalse(bench.score(case, 'rg')['ok'])

    def test_rg_route_lists_distinct_enclosing_functions_in_output_order(self):
        found, text = bench.rg_route('check_endpoint')
        self.assertIn('bin/llm_client.py::check_endpoint', found)
        self.assertEqual(len(found), len(set(found)))
        self.assertIn('check_endpoint', text)

    def test_a_shrunken_run_fails_min_cases(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / 'r.json'
            proc = subprocess.run([sys.executable, str(HERE / 'run.py'), '--route', 'rg', '--json-out', str(out),
                                   '--min-cases', '1000'], capture_output=True, text=True, cwd=ROOT)
            self.assertEqual(proc.returncode, 1)
            self.assertIn('expected at least 1000', proc.stderr)
            data = json.loads(out.read_text())
            self.assertEqual(data['route'], 'rg')
            self.assertEqual({'name', 'ok', 'tokens', 'rank'} - set(data['cases'][0]), set())

    def test_case_file_is_reproducible_from_history(self):
        data = json.loads((HERE / 'cases.json').read_text())
        if subprocess.run(['git', '-C', str(ROOT), 'cat-file', '-e', data['generated_at']],
                          capture_output=True).returncode:
            self.skipTest('history not available (shallow clone)')
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / 'cases.json'
            subprocess.run([sys.executable, str(HERE / 'make_cases.py'), '--rev', data['generated_at'],
                            '--out', str(out)], check=True, capture_output=True)
            self.assertEqual(json.loads(out.read_text()), data)



class FakeEmbeddings(BaseHTTPRequestHandler):
    """Bag-of-words vectors: enough to exercise the plumbing, not a model."""
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        rows = []
        for i, text in enumerate(body['input']):
            vector = [0.0] * 64
            for word in re.findall(r'[a-z]+', text.lower()):
                vector[sum(map(ord, word)) % 64] += 1.0
            rows.append({'index': i, 'embedding': vector})
        data = json.dumps({'data': list(reversed(rows))}).encode()  # out of order on purpose
        self.send_response(200)
        self.send_header('Content-Type', 'application/json')
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args):
        pass


class EmbedEval(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        sys.path.insert(0, str(HERE))
        cls.ev = load('embed_eval', HERE / 'embed_eval.py')

    def test_fusion_rewards_agreement_and_first_places(self):
        self.assertEqual(self.ev.fuse(['a', 'b', 'c'], ['b', 'a', 'd'])[:2], ['a', 'b'])
        self.assertEqual(self.ev.fuse(['x', 'y'], ['z', 'y'])[0], 'y')  # second in both beats first in one
        self.assertEqual(self.ev.fuse([], ['q']), ['q'])

    def test_keyword_route_matches_the_shipped_command(self):
        server = HTTPServer(('127.0.0.1', 0), FakeEmbeddings)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / 'e.json'
            proc = subprocess.run([sys.executable, str(HERE / 'embed_eval.py'), '--url',
                                   f'http://127.0.0.1:{server.server_port}/v1', '--json-out', str(out)],
                                  capture_output=True, text=True, cwd=ROOT, timeout=600)
            self.assertEqual(proc.returncode, 0, proc.stderr[-800:])
            self.assertIn('run 1: keyword history', proc.stdout)
            rows = json.loads(out.read_text())['runs'][0]
        cases = {c['name']: c for c in bench.load_cases()}
        for row in rows:
            found, _ = bench.search_route(cases[row['name']]['query'], 10)
            want = any(t in found[:cases[row['name']]['rank']] for t in cases[row['name']]['targets'])
            self.assertEqual(row['keyword'], want, row['name'])

    def test_remote_server_is_refused_and_a_dead_one_fails_clearly(self):
        proc = subprocess.run([sys.executable, str(HERE / 'embed_eval.py'), '--url', 'http://10.1.2.3:8090/v1'],
                              capture_output=True, text=True, cwd=ROOT, env={**__import__('os').environ,
                                                                             'LOCAL_LLM_ALLOW_REMOTE': ''})
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn('refusing non-local', proc.stderr)
        proc = subprocess.run([sys.executable, str(HERE / 'embed_eval.py'), '--url', 'http://127.0.0.1:9/v1'],
                              capture_output=True, text=True, cwd=ROOT)
        self.assertEqual(proc.returncode, 2)
        self.assertIn('embedding server', proc.stderr)
        self.assertNotIn('Traceback', proc.stderr)


if __name__ == '__main__':
    unittest.main()
