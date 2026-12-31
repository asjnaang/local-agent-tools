"""The hard suite: right answers pass, likely wrong ones fail, and a seed always gives the same tasks."""
import importlib.util
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('hard_run', ROOT / 'benchmarks/hard/run.py')
hard = importlib.util.module_from_spec(spec)
spec.loader.exec_module(hard)


class HardSuite(unittest.TestCase):
    def test_every_case_accepts_the_right_answer_and_refuses_the_likely_wrong_ones(self):
        for seed in range(1, 40):
            for c in hard.build(seed):
                with self.subTest(seed=seed, case=c['name']):
                    self.assertTrue(hard.same(hard.answer_of(f"Because of x.\n**ANSWER:** `{c['right']}`."), c))
                    self.assertTrue(c['wrong'])
                    for wrong in c['wrong']:
                        self.assertFalse(hard.same(hard.answer_of(f'ANSWER: {wrong}'), c))

    def test_a_seed_repeats_and_another_seed_differs(self):
        self.assertEqual(list(hard.build(3)), list(hard.build(3)))
        self.assertNotEqual([c['files'] for c in hard.build(3)], [c['files'] for c in hard.build(4)])

    def test_order_counts_only_where_the_question_says_so(self):
        any_order = {'question': 'Which? ... the ids in any order, separated by commas', 'right': 'R1, R2'}
        self.assertTrue(hard.same('r2,r1', any_order))
        self.assertFalse(hard.same('r2', any_order))
        self.assertFalse(hard.same('2,1', {'question': 'two numbers', 'right': '1, 2'}))

    def test_a_reply_without_the_answer_line_does_not_count(self):
        self.assertIsNone(hard.answer_of('It is 42.'))
        self.assertFalse(hard.same(None, {'question': '', 'right': '42'}))

    def test_unknown_may_carry_its_reason_in_brackets_and_nothing_else(self):
        case = {'question': '', 'right': 'unknown'}
        self.assertTrue(hard.same(hard.answer_of('ANSWER: unknown (no port in any file, only a note)'), case))
        for said in ('unknown, maybe 8443', '8443 (unknown)', 'unknown or 8443'):
            self.assertFalse(hard.same(hard.answer_of(f'ANSWER: {said}'), case), said)
        self.assertFalse(hard.same(hard.answer_of('ANSWER: 42 (sure)'), {'question': '', 'right': '42'}))


if __name__ == '__main__':
    unittest.main()
