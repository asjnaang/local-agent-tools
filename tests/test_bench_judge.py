import importlib.util
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'bin'))


def load(history):
    os.environ['AGENTIC_BENCH_DIR'] = str(history)
    spec = importlib.util.spec_from_file_location('judge_under_test', ROOT / 'benchmarks' / 'judge.py')
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def fake_chat(labels):
    """A judge that answers from a {case name: label} map, read from the evidence it is sent."""
    def chat(messages, model, url=None, **kw):
        evidence = messages[-1]['content']
        for name, label in labels.items():
            if f'"case": "{name}"' in evidence:
                return {'text': json.dumps({'label': label, 'reason': 'fake', 'quote': ''})}
        return {'text': 'no idea'}
    return chat


class JudgeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.history = Path(self.tmp.name)
        (self.history / 'answers').mkdir()
        self.j = load(self.history)

    def tearDown(self):
        os.environ.pop('AGENTIC_BENCH_DIR', None)
        self.tmp.cleanup()

    def test_rules_catch_the_past_setup_and_harness_mistakes(self):
        cal = json.loads(self.j.CALIBRATION.read_text())['cases']
        r = self.j.calibrate(fixtures=self.j.CALIBRATION)
        by_rule = {row['id']: row['got'] for row in r['cases'] if row['by'] == 'rules'}
        self.assertEqual(by_rule['context-too-small'], 'setup')
        self.assertEqual(by_rule['server-killed-mid-suite'], 'setup')
        self.assertEqual(by_rule['keys-never-arrived'], 'harness')
        self.assertEqual(by_rule['agent-took-no-steps'], 'harness')
        self.assertFalse(r['blamed_model_wrongly'])  # rules never blame the model
        self.assertFalse(r['trust'])  # rules alone leave the model cases open
        self.assertEqual(len(r['cases']), len(cal))

    def test_calibration_trusts_a_judge_that_agrees_and_rejects_one_that_blames_the_model(self):
        cal = json.loads(self.j.CALIBRATION.read_text())['cases']
        want = {next(iter(self.j.failing(c['runs']))): c['label'] for c in cal}
        good = self.j.calibrate('gpt-oss-20b', judge_only=True, chat=fake_chat(want))
        self.assertTrue(good['trust'])
        self.assertEqual(good['kappa'], 1.0)
        blamer = self.j.calibrate('gpt-oss-20b', judge_only=True, chat=fake_chat({k: 'model' for k in want}))
        self.assertFalse(blamer['trust'])
        self.assertIn('scorer-misread-timeline', blamer['blamed_model_wrongly'])

    def test_unusable_reply_is_unsure_not_model(self):
        entry = {'case': {'name': 'x', 'ok': False}, 'failed': 1, 'runs': 1}
        label, reason, _ = self.j.judge_label('ui', 'x', entry, [], 'gpt-oss-20b', chat=lambda *a, **k: {'text': 'hmm'})
        self.assertEqual(label, 'unsure')

    def test_same_family_judge_is_refused(self):
        self.assertEqual(self.j.family('mlx-community/Holo4-27B-4bit'), 'qwen')
        self.assertEqual(self.j.family('unsloth/Qwen4-35B-A3B-GGUF:UD-Q6_K_XL'), 'qwen')
        self.assertEqual(self.j.family('nvidia/Qwen3-Nemotron-32B-GenRM'), 'qwen')  # Qwen base wins over the tuner
        with self.assertRaises(SystemExit):
            self.j.check_family('unsloth/Qwen4-35B-A3B-GGUF', 'mlx-community/Qwen3.6-35B-A3B-OptiQ-4bit', False)
        self.j.check_family('ggml-org/gpt-oss-20b-GGUF', 'mlx-community/Qwen3.6-35B-A3B-OptiQ-4bit', False)
        self.j.check_family('unsloth/Qwen4-35B-A3B-GGUF', 'mlx-community/Qwen3.6-35B-A3B-OptiQ-4bit', True)

    def test_judge_file_labels_failures_saves_beside_answers_and_never_overwrites(self):
        name = '2026-12-18-101010-ui-some_model-clean-abcd1234.json'
        runs = [{'cases': [{'name': 'web: ok', 'kind': 'web', 'ok': True, 'seconds': 3, 'steps': 2},
                           {'name': 'web: wizard', 'kind': 'web', 'ok': False, 'seconds': 15, 'steps': 12,
                            'evidence': 'checks not met'},
                           {'name': 'mac: calc', 'kind': 'mac', 'ok': False, 'skipped': 'screen locked'}]},
                {'cases': [{'name': 'web: ok', 'kind': 'web', 'ok': True, 'seconds': 3, 'steps': 2},
                           {'name': 'web: wizard', 'kind': 'web', 'ok': True, 'seconds': 14, 'steps': 8},
                           {'name': 'mac: calc', 'kind': 'mac', 'ok': False, 'skipped': 'screen locked'}]}]
        path = self.history / 'answers' / name
        path.write_text(json.dumps(runs))
        (self.history / 'ui.jsonl').write_text(json.dumps({'suite': 'ui', 'model': 'mlx-community/Qwen3.6-35B',
                                                           'answers': f'temp/benchmarks/answers/{name}'}) + '\n')
        r = self.j.judge_file(path, 'gpt-oss-20b', chat=fake_chat({'web: wizard': 'model'}))
        self.assertEqual(r['candidate'], 'mlx-community/Qwen3.6-35B')
        self.assertEqual(set(r['cases']), {'web: wizard'})  # skipped cases are not failures
        self.assertEqual(r['cases']['web: wizard']['label'], 'model')
        self.assertEqual(r['cases']['web: wizard']['failed'], '1 of 2')
        second = self.j.judge_file(path)  # rules only
        self.assertNotEqual(r['saved'], second['saved'])
        self.assertEqual(second['cases']['web: wizard']['label'], 'unsure')
        self.assertEqual(self.j.latest('ui'), path)
        with self.assertRaises(SystemExit):  # Qwen judge on a Qwen candidate
            self.j.judge_file(path, 'unsloth/Qwen4-35B-A3B-GGUF', save=False)

    def test_log_errors_fold_repeats_and_skip_warnings(self):
        log = self.history / 'server.log'
        log.write_text('warn: something odd\nerror: request (52480 tokens) exceeds the available context size\n'
                       'error: request (52490 tokens) exceeds the available context size\nall good\n')
        errs = self.j.log_errors([log])
        self.assertEqual(len(errs), 1)
        self.assertIn('exceeds the available context', errs[0])

    def test_report_shows_the_judge_label_beside_the_miss(self):
        name = '2026-12-18-101010-ask-some_model-clean-abcd1234.json'
        (self.history / 'answers' / name).write_text(json.dumps(
            [{'cases': [{'name': 'doc: extract', 'ok': False, 'answer': 'not named', 'missing': ['run.py']}]}]))
        (self.history / 'answers' / (name[:-5] + '.judge.json')).write_text(json.dumps(
            {'cases': {'doc: extract': {'label': 'model', 'reason': 'missed a stated fact', 'by': 'gpt-oss-20b'}}}))
        spec = importlib.util.spec_from_file_location('report_under_test', ROOT / 'benchmarks' / 'report.py')
        report = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(report)
        report.HISTORY = self.history
        d = report.answer_details({'answers': name})
        self.assertEqual(d['doc: extract']['verdict']['label'], 'model')


if __name__ == '__main__':
    unittest.main()
