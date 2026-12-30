import importlib.util
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, ROOT / path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


record = load('record', 'benchmarks/record.py')
efficiency_run = load('efficiency_run', 'benchmarks/efficiency/run.py')


def ask_row(model, seconds, **cases):
    return {'model': model, 'repeat': 1, 'seconds': seconds,
            'cases': {n: {'ok': ok, 'passes': int(ok), 'seconds': 1} for n, ok in cases.items()}}


def tool(**cases):  # name=(ok, tokens) or name='skip'
    out = {}
    for n, v in cases.items():
        out[n] = {'ok': False, 'tokens': None, 'skipped': True} if v == 'skip' else {'ok': v[0], 'tokens': v[1]}
    return {'cases': out}


class ToolRegressions(unittest.TestCase):
    prev = tool(a=(True, 60), b=(True, 40), k=(False, 9))

    def test_equal_or_lower_passes_and_known_failure_is_listed(self):
        self.assertEqual(record.tool_regressions(tool(a=(True, 50), b=(True, 40), k=(False, 9)), self.prev, False),
                         ([], ['k']))

    def test_one_case_rising_fails_even_when_total_falls(self):
        bad, _ = record.tool_regressions(tool(a=(True, 30), b=(True, 60), k=(False, 9)), self.prev, False)
        self.assertEqual(bad, ['b: tokens 40 -> 60'])

    def test_lost_pass_skip_and_dropped_case_fail(self):
        bad, _ = record.tool_regressions(tool(a=(False, 60), b='skip'), self.prev, False)
        self.assertEqual(bad, ['a: passed in the reference, fails now', 'b: passed in the reference, skipped now',
                               'case removed: k'])

    def test_added_passing_case_is_not_a_regression_but_new_failure_is(self):
        self.assertEqual(record.tool_regressions(tool(a=(True, 60), b=(True, 40), k=(False, 9), c=(True, 99)),
                                                 self.prev, False)[0], [])
        self.assertEqual(record.tool_regressions(tool(a=(True, 60), b=(True, 40), k=(False, 9), c=(False, 1)),
                                                 self.prev, False)[0], ['c: fails with no reference pass'])

    def test_a_new_pass_over_a_reference_tool_error_is_not_a_gain(self):
        prev = tool(a=(True, 60), b=(True, 40), k=(False, 9))
        prev['cases']['k']['error'] = 'Cannot open PDF'
        bad, _ = record.tool_regressions(tool(a=(True, 60), b=(True, 40), k=(True, 9)), prev, False)
        self.assertEqual(bad, ['k: passes now, but the reference failed only with a tool error (Cannot open PDF): '
                               'the trap must show the old route misleads'])

    def test_a_new_pass_over_a_skipped_reference_is_not_a_gain(self):
        bad, _ = record.tool_regressions(tool(a=(True, 60), b=(True, 40), k=(False, 9), s=(True, 5)),
                                         tool(a=(True, 60), b=(True, 40), k=(False, 9), s='skip'), False)
        self.assertEqual(bad, ['s: passes now, but the reference skipped it: the trap must run on both sides'])

    def test_a_new_pass_over_a_misled_reference_is_a_gain(self):
        bad, _ = record.tool_regressions(tool(a=(True, 60), b=(True, 40), k=(True, 9)), self.prev, False)
        self.assertEqual(bad, [])

    def test_strict_suite_fails_every_failure(self):
        self.assertEqual(record.tool_regressions(tool(k=(False, 9)), tool(k=(False, 9)), True)[0], ['k: fails'])

    def test_first_record_has_nothing_to_compare(self):
        self.assertEqual(record.tool_regressions(tool(a=(True, 1)), None, True), ([], []))


class AskRegressions(unittest.TestCase):
    def test_harder_cases_of_a_safety_suite_count_only_as_a_number_against_the_reference(self):
        def row(model, **ok):
            r = ask_row(model, 10, old=True, **ok)
            for name in ok:
                r['cases'][name]['tier'] = 'harder'
            return r
        def many(model, passes, of=20):
            return row(model, **{f'c{i}': i < passes for i in range(of)})
        now, ref = row('new', a=False, b=True), row('now', a=True, b=False)
        self.assertEqual(record.model_regressions(now, row('new', a=True, b=True), None, 1.25, 'ask'), ([], []))
        self.assertEqual(record.model_regressions(now, None, ref, 1.25, 'ask'), ([], []))
        for passes in (14, 13, 9):   # 14 of 20 against 14, 13 and 9: a difference that chance explains
            self.assertEqual(record.model_regressions(many('new', passes), None, many('now', 14), 1.25, 'ask'), ([], []), passes)
        self.assertIn('4 of 20 passed, 14 of 20 on now', record.model_regressions(many('new', 4), None, many('now', 14), 1.25, 'ask')[0][0])
        self.assertTrue(record.model_regressions(now, None, ref, 1.25, 'hard')[0])
        lost = ask_row('new', 10, old=False)
        self.assertTrue(record.model_regressions(lost, ask_row('new', 10, old=True), None, 1.25, 'ask')[0])

    def test_swap_of_passing_case_is_caught_despite_equal_count(self):
        bad, _ = record.model_regressions(ask_row('m', 10, x=True, y=False), ask_row('m', 10, x=False, y=True), None, 1.25)
        self.assertEqual(bad, ['y: passed before, fails now (0/1)'])

    def test_known_failure_is_reported_not_fatal(self):
        bad, known = record.model_regressions(ask_row('m', 10, x=False), ask_row('m', 10, x=False), None, 1.25)
        self.assertEqual((bad, known), ([], ['x']))

    def test_skipped_case_is_neither_failure_nor_counted(self):
        row = ask_row('m', 10, x=True)
        row['cases']['locked'] = {'ok': False, 'passes': 0, 'seconds': None, 'skipped': 'the screen was locked'}
        ref = ask_row('ref', 10, x=True, locked=True)
        bad, known = record.model_regressions(row, None, ref, 1.25)
        self.assertEqual((bad, known), (['locked: passes on ref, skipped here (the screen was locked): rerun to compare'], []))
        # skipped on both sides: nothing measured, nothing to compare
        ref['cases']['locked'] = {'ok': False, 'passes': 0, 'seconds': None, 'skipped': 'the screen was locked'}
        self.assertEqual(record.model_regressions(row, None, ref, 1.25), ([], []))

    def test_each_run_gets_its_own_answers_file(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(record, 'HISTORY', Path(d)):
            row = {'date': '2026-12-18', 'tree': 'clean', 'config': {'runtime': 'a'}}
            first = record.answers_path(row, 'ask', 'org/m:Q6')
            first.write_text('[]')
            self.assertNotEqual(record.answers_path(row, 'ask', 'org/m:Q6'), first)
            self.assertNotEqual(record.answers_path({**row, 'config': {'runtime': 'b'}}, 'ask', 'org/m:Q6').name[-13:],
                                first.name[-13:])

    def test_merged_runs_skip_only_when_every_run_skipped(self):
        ran = {'name': 'c', 'ok': True, 'seconds': 2}
        locked = {'name': 'c', 'ok': False, 'skipped': 'the screen was locked'}
        runs = iter([{'cases': [ran], 'seconds': 5}, {'cases': [locked], 'seconds': 4}])
        with mock.patch.object(record, 'run_suite', lambda *a, **k: (next(runs), mock.Mock(returncode=0))):
            result, _ = record.model_result('ui', 'm', 2, 'u')
        self.assertEqual((result['passed'], result['total'], result['cases']['c'].get('skipped')), (1, 1, None))
        runs = iter([{'cases': [locked], 'seconds': 5}, {'cases': [locked], 'seconds': 4}])
        with mock.patch.object(record, 'run_suite', lambda *a, **k: (next(runs), mock.Mock(returncode=0))):
            result, _ = record.model_result('ui', 'm', 2, 'u')
        self.assertEqual((result['passed'], result['total'], result['skipped']), (0, 0, 1))

    def test_first_run_failure_is_fatal(self):
        bad, _ = record.model_regressions(ask_row('m', 10, x=False), None, None, 1.25)
        self.assertEqual(len(bad), 1)

    def test_candidate_must_keep_reference_passes_and_speed(self):
        bad, _ = record.model_regressions(ask_row('new', 30, x=True, y=False), ask_row('new', 30, x=True, y=False),
                                        ask_row('old', 20, x=True, y=True), 1.25)
        self.assertEqual(len(bad), 2)  # y passes on old; 30s > 1.25 x 20s


class Provenance(unittest.TestCase):
    def test_suite_hash_covers_shared_scorers(self):
        self.assertIn('benchmarks/traps/run.py', record.SHARED)
        self.assertNotEqual(record.suite_hash('ask'), record.suite_hash('efficiency'))

    def test_compare_refuses_mixed_configs_and_prints_a_matrix(self):
        import io, json, contextlib
        cfg = {'prompt_hash': 'p', 'suite_hash': 's', 'runtime': 'r', 'weights': 'w'}
        row = lambda m, cfg: {'model': m, 'config': cfg, 'repeat': 2, 'seconds': 5, 'date': 'd', 'regressions': [],
                              'cases': {'c1': {'ok': True, 'passes': 2, 'seconds': 1.0, 'tier': 'simple', 'kind': 'direct'},
                                        'c2': {'ok': False, 'passes': 1, 'seconds': 2.0, 'tier': 'hard', 'kind': 'trap'}}}
        with tempfile.TemporaryDirectory() as tmp:
            old, record.HISTORY = record.HISTORY, Path(tmp)
            try:
                (Path(tmp) / 'ask.jsonl').write_text(json.dumps(row('a', cfg)) + '\n' + json.dumps(row('b', cfg)) + '\n')
                out = io.StringIO()
                with contextlib.redirect_stdout(out):
                    self.assertEqual(record.compare('ask', ['a', 'b']), 0)
                self.assertIn('1/2 ~', out.getvalue())
                self.assertIn('security (trap)', out.getvalue())
                (Path(tmp) / 'ask.jsonl').write_text(json.dumps(row('a', cfg)) + '\n'
                                                      + json.dumps(row('b', {**cfg, 'prompt_hash': 'x'})) + '\n')
                with contextlib.redirect_stderr(io.StringIO()):
                    self.assertEqual(record.compare('ask', ['a', 'b']), 2)
            finally:
                record.HISTORY = old

    def test_model_rows_compare_only_on_equal_config(self):
        cfg = {'prompt_hash': 'p1', 'suite_hash': 's1', 'weights': 'w1', 'runtime': 'r', 'build': 'b', 'n_ctx': 1}
        rows = [{'model': 'm', 'config': cfg, 'n': 1}, {'model': 'm', 'config': {**cfg, 'weights': 'w2'}, 'n': 2},
                {'model': 'm', 'config': {**cfg, 'prompt_hash': 'p2'}, 'n': 3}, {'model': 'm', 'n': 4}]
        self.assertEqual([r['n'] for r in record.comparable(rows, 'm', cfg)], [1])
        ref = [{'model': 'ref', 'config': {**cfg, 'weights': 'x', 'runtime': 'y'}, 'n': 5}]
        self.assertEqual([r['n'] for r in record.comparable(ref, 'ref', cfg, against=True)], [5])
        self.assertEqual(record.comparable(ref, 'ref', {**cfg, 'prompt_hash': 'p9'}, against=True), [])

    def test_rejected_runs_never_become_the_reference(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'ask.jsonl'
            path.write_text('{"model": "m", "n": 1}\n{"model": "m", "n": 2, "regressions": ["x"]}\n'
                            '{"model": "m", "n": 3, "regressions": ["y"], "accepted": {"reason": "r"}}\n'
                            '{"model": "m", "n": 4, "regressions": ["z"]}\n')
            kept = [r['n'] for r in record.kept(record.load(path))]
        self.assertEqual(kept, [1, 3])

    def test_fingerprint_is_clean_or_hash(self):
        fp = record.tree_fingerprint()
        self.assertTrue(fp == 'clean' or len(fp) == 12)

    def test_results_live_in_gitignored_temp(self):
        rel = record.HISTORY.relative_to(ROOT) if record.HISTORY.is_relative_to(ROOT) else None
        if rel is not None:
            ignored = subprocess.run(['git', 'check-ignore', '-q', str(rel / 'x.jsonl')], cwd=ROOT).returncode
            self.assertEqual(ignored, 0)
        tracked = subprocess.run(['git', 'ls-files', 'benchmarks/history', 'temp'], cwd=ROOT, capture_output=True,
                                 text=True).stdout
        self.assertEqual(tracked, '')


class EfficiencyScoring(unittest.TestCase):
    def test_machine_details_do_not_change_the_score(self):
        with tempfile.TemporaryDirectory() as temp:
            a = efficiency_run.normalize(f'log={temp}/runs/20261208-160301-14054-python3.15--c.log 0.0s pid=123', temp)
        b = efficiency_run.normalize('log=/x/runs/20991231-235959-9-python3.9--c.log 12.5s pid=99999', '/x')
        self.assertEqual(a, b)
        self.assertEqual(efficiency_run.normalize(f'{efficiency_run.ROOT}/bin/x.py', '/nowhere'), '<repo>/bin/x.py')


if __name__ == '__main__':
    unittest.main()


class EyesModelTests(unittest.TestCase):
    def test_the_loaded_eyes_model_is_recorded_not_the_first_listed(self):
        import io
        import json
        listing = {'data': [{'id': 'org/Ocr-4bit', 'loaded': False}, {'id': 'org/Eyes-4bit', 'loaded': True}]}
        with mock.patch('urllib.request.urlopen', lambda *a, **k: io.BytesIO(json.dumps(listing).encode())):
            self.assertEqual(record.eyes_model(), 'org/Eyes-4bit')

    def test_a_server_that_reports_no_loaded_state_names_its_one_model(self):
        import io
        import json
        listing = {'data': [{'id': 'org/Eyes-GGUF:Q4'}]}  # llama.cpp lists the model it serves, with no "loaded"
        with mock.patch('urllib.request.urlopen', lambda *a, **k: io.BytesIO(json.dumps(listing).encode())):
            self.assertEqual(record.eyes_model(), 'org/Eyes-GGUF:Q4')
