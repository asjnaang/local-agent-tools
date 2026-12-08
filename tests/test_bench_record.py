import importlib.util
from pathlib import Path
import sys
import tempfile
import unittest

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


class EfficiencyRegressions(unittest.TestCase):
    prev = {'score_tokens': 100, 'cases': {'a': 60, 'b': 40}}

    def test_equal_or_lower_passes(self):
        self.assertEqual(record.efficiency_regressions({'score_tokens': 90, 'cases': {'a': 50, 'b': 40}}, self.prev), [])

    def test_one_case_rising_fails_even_when_total_falls(self):
        bad = record.efficiency_regressions({'score_tokens': 90, 'cases': {'a': 30, 'b': 60}}, self.prev)
        self.assertEqual(bad, ['b: tokens 40 -> 60'])

    def test_added_case_is_not_a_regression(self):
        self.assertEqual(record.efficiency_regressions({'score_tokens': 150, 'cases': {'a': 60, 'b': 40, 'c': 50}}, self.prev), [])

    def test_dropped_case_fails(self):
        self.assertIn('case removed: b', record.efficiency_regressions({'score_tokens': 60, 'cases': {'a': 60}}, self.prev))

    def test_first_record_has_nothing_to_compare(self):
        self.assertEqual(record.efficiency_regressions({'score_tokens': 1, 'cases': {}}, None), [])


class AskRegressions(unittest.TestCase):
    def test_swap_of_passing_case_is_caught_despite_equal_count(self):
        bad, _ = record.ask_regressions(ask_row('m', 10, x=True, y=False), ask_row('m', 10, x=False, y=True), None, 1.25)
        self.assertEqual(bad, ['y: passed before, fails now (0/1)'])

    def test_known_failure_is_reported_not_fatal(self):
        bad, known = record.ask_regressions(ask_row('m', 10, x=False), ask_row('m', 10, x=False), None, 1.25)
        self.assertEqual((bad, known), ([], ['x']))

    def test_first_run_failure_is_fatal(self):
        bad, _ = record.ask_regressions(ask_row('m', 10, x=False), None, None, 1.25)
        self.assertEqual(len(bad), 1)

    def test_candidate_must_keep_reference_passes_and_speed(self):
        bad, _ = record.ask_regressions(ask_row('new', 30, x=True, y=False), ask_row('new', 30, x=True, y=False),
                                        ask_row('old', 20, x=True, y=True), 1.25)
        self.assertEqual(len(bad), 2)  # y passes on old; 30s > 1.25 x 20s


class Provenance(unittest.TestCase):
    def test_fingerprint_is_clean_or_hash(self):
        fp = record.tree_fingerprint()
        self.assertTrue(fp == 'clean' or len(fp) == 12)

    def test_tracked_history_rows_have_cases(self):
        rows = record.load(record.TRACKED)
        self.assertTrue(rows)
        self.assertTrue(all(r['suite'] == 'efficiency' and r['cases'] and r['tree'] for r in rows))


class EfficiencyScoring(unittest.TestCase):
    def test_machine_details_do_not_change_the_score(self):
        with tempfile.TemporaryDirectory() as temp:
            a = efficiency_run.normalize(f'log={temp}/runs/20261208-160301-14054-python3.15--c.log 0.0s pid=123', temp)
        b = efficiency_run.normalize('log=/x/runs/20991231-235959-9-python3.9--c.log 12.5s pid=99999', '/x')
        self.assertEqual(a, b)


if __name__ == '__main__':
    unittest.main()
