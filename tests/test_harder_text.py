import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'benchmarks'))
import harder_text as h  # noqa: E402


class HarderText(unittest.TestCase):
    def cases(self):
        for suite in h.KINDS:
            for seed in range(120):
                for c in h.build(suite, seed):
                    yield f'{suite} {seed} {c["name"]}', c

    def test_two_methods_agree_and_the_grader_takes_only_the_key(self):
        for where, c in self.cases():
            self.assertEqual(c['right'], c['second'](), where)
            self.assertTrue(h.graded(f'Some work.\n\nANSWER: {c["right"]}', c['right']), where)
            self.assertTrue(h.graded(f'**ANSWER:** `{c["right"]}`.', c['right']), where)
            self.assertFalse(h.graded(c['right'], c['right']), where)
            for wrong in c['wrong']:
                self.assertNotEqual(wrong, c['right'], where)
                self.assertFalse(h.graded(f'ANSWER: {wrong}', c['right']), f'{where}: {wrong}')

    def test_every_kind_has_a_look_alike_and_varies(self):
        for suite in h.KINDS:
            for name, trap, fn in h.KINDS[suite]:
                drawn = [c for seed in range(40) for c in h.build(suite, seed) if c['name'].startswith(f'harder: {name} ')]
                self.assertTrue(all(c['wrong'] for c in drawn), name)
                self.assertTrue(name == 'nearly there' or len({c['right'] for c in drawn}) > 3 or name == 'since which version', name)

    def test_the_last_answer_line_counts(self):
        self.assertTrue(h.graded('ANSWER: 4\nNo, one more.\nANSWER: 5', '5'))
        self.assertTrue(h.graded('ANSWER: 1,250 seconds', '1250'))
        self.assertTrue(h.graded('ANSWER: line 31', '31'))
        for said in ('ANSWER: 5 or 6', 'ANSWER: 15', 'ANSWER:', 'ANSWER: 5.5'):
            self.assertFalse(h.graded(said, '5'), said)


if __name__ == '__main__':
    unittest.main()
