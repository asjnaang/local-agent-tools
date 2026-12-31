"""Clicks, clips and the quick set: every case can be solved from what the model receives, and the quick set never judges
a model it could not reach."""
import contextlib
import importlib.util
import io
import json
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
EYES = ROOT / 'benchmarks/eyes'


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# clicks.py and video.py import the screens as `run`; another suite's `run` may already be loaded in this process.
_before = sys.modules.pop('run', None)
sys.path.insert(0, str(EYES))
clicks, video = load('clicks_suite', EYES / 'clicks.py'), load('video_suite', EYES / 'video.py')
sys.path.remove(str(EYES))
sys.modules.pop('run', None)
if _before:
    sys.modules['run'] = _before
quick = load('quick_set', ROOT / 'benchmarks/quick.py')


def changes(what, times):
    """The states in order, without repeats."""
    out = []
    for t in times:
        if not out or what(t) != out[-1]:
            out.append(what(t))
    return out[:-1] if out[-1] in ('', ('', '')) else out  # how long the end stays empty does not matter


class Clicks(unittest.TestCase):
    def test_52_targets_inside_the_screen_that_do_not_overlap(self):
        for seed in range(6):
            cases = list(clicks.build(seed))
            self.assertEqual((len(cases), len({c['name'] for c in cases})), (52, 52))
            for c in cases:
                if c['box']:
                    x0, y0, x1, y1 = c['box']
                    self.assertTrue(0 <= x0 < x1 <= c['image'].width and 0 <= y0 < y1 <= c['image'].height, c['name'])
                    self.assertTrue(c['grade']({'found': True, 'x': (x0 + x1) / 2, 'y': (y0 + y1) / 2}))
                    self.assertFalse(c['grade']({'found': True, 'x': x0 - 1, 'y': y0}))
                    self.assertFalse(c['grade']({'found': False}))
                else:
                    self.assertTrue(c['grade']({'found': False}))
                    self.assertFalse(c['grade']({'found': True, 'x': 5, 'y': 5}))
                self.assertFalse(c['grade'](''))
            for group in {c['group'] for c in cases} - {'row by rule', 'ranked row'}:  # two rules may lead to the same button
                boxes = {c['target']: c['box'] for c in cases if c['group'] == group and c['screen'] == 1 and c['box']}
                self.assertEqual(len(set(boxes.values())), len(boxes), group)

    def test_neither_always_there_nor_never_there_pays(self):
        asked = [c['box'] is None for c in clicks.build(3) if c['group'] == 'twin names']
        self.assertEqual((sum(asked), len(asked)), (4, 8))


class Clips(unittest.TestCase):
    def test_right_answers_pass_and_likely_wrong_ones_fail(self):
        for seed in range(30):
            for c in video.build(seed):
                with self.subTest(seed=seed, clip=c['name']):
                    self.assertTrue(all(c['grade'](a) for a in c['rights']))
                    self.assertFalse(any(c['grade'](a) for a in c['wrongs']))
                    self.assertFalse(c['grade'](''))

    def test_two_frames_a_second_hold_the_answer_wherever_the_sampling_starts(self):
        for seed in range(12):
            for c in video.build(seed):
                if c['name'] in ('typed text', 'nothing wrong'):  # letters appear faster than the sampling; the whole words stay
                    continue
                every = changes(c['what'], [i / video.FPS for i in range(int(c['seconds'] * video.FPS))])
                for shift in (0, .1, .2, .3, .4):
                    seen = changes(c['what'], [shift + i / 2 for i in range(int((c['seconds'] - shift) * 2))])
                    self.assertEqual(seen, every, (seed, c['name'], shift))

    def test_both_typed_words_stay_for_two_frames(self):
        for seed in range(12):
            c = next(c for c in video.build(seed) if c['name'] == 'typed text')
            first, last = c['right'].removeprefix('First ').split(', then ')
            shown = [c['what'](i / 2) for i in range(20)]
            self.assertTrue(shown.count(first) >= 2 and shown.count(last) >= 2, shown)

    def test_the_longest_loading_panel_is_longest_by_two_seconds_and_does_not_finish_last(self):
        for seed in range(12):
            c = next(c for c in video.build(seed) if c['name'] == 'longest loading')
            on = [[i / 10 for i in range(110) if c['what'](i / 10)[p]] for p in range(3)]
            spans = sorted((round(x[-1] - x[0], 1) for x in on))
            longest = max(range(3), key=lambda p: len(on[p]))
            self.assertEqual(c['right'], ['Orders', 'Visits', 'Stock'][longest])
            self.assertNotEqual(max(range(3), key=lambda p: on[p][-1]), longest)
            self.assertGreaterEqual(spans[2] - spans[1], 2)


class Quick(unittest.TestCase):
    def test_its_cases_exist(self):
        hard = load('hard_for_quick', ROOT / 'benchmarks/hard/run.py')
        tasks = json.loads((ROOT / 'benchmarks/ui/tasks.json').read_text())
        found = {'clicks': sum(c['name'] in clicks.QUICK for c in clicks.build(1)), 'video': sum(c['name'] in video.QUICK for c in video.build(1)),
                 'hard': sum(c['name'] in hard.more_cases.QUICK for c in hard.build(1)),
                 'ui-hard': sum('harder:' in t['name'] for t in tasks), 'eyes': 13}
        self.assertEqual(found, {name: n for name, _, n in quick.SUITES})

    def judge(self, answer, *args, ready=None):
        """The exit status when each suite's result is ANSWER(name, count)."""
        counts = {name: n for name, _, n in quick.SUITES}
        with patch.object(quick, 'not_ready', return_value=ready), contextlib.redirect_stdout(io.StringIO()) as out, \
                patch.object(quick, 'run', side_effect=lambda name, *_: answer(name, counts[name])), contextlib.redirect_stderr(io.StringIO()):
            return quick.main(list(args)), out.getvalue()

    @staticmethod
    def cases(ok, n, **extra):
        return {'seconds': 1, 'cases': [{'name': f'c{i}', 'ok': ok, **extra} for i in range(n)]}

    def test_a_good_model_passes_and_a_weak_one_is_rejected_early(self):
        self.assertEqual(self.judge(lambda _, n: self.cases(True, n))[0], 0)
        status, text = self.judge(lambda _, n: self.cases(False, n))
        self.assertEqual(status, 1)
        self.assertIn('of 16 cases run', text)

    def test_no_verdict_when_the_model_was_not_really_asked(self):
        self.assertEqual(self.judge(lambda _, n: self.cases(True, n), ready='no server')[0], 2)
        self.assertEqual(self.judge(lambda _, n: self.cases(False, n, error='HTTP 503'))[0], 2)
        self.assertEqual(self.judge(lambda _, n: None)[0], 2)
        self.assertEqual(self.judge(lambda _, n: self.cases(True, n - 1))[0], 2)

    def test_a_server_that_is_down_is_named(self):
        gone = {'LOCAL_LLM_URL': 'http://127.0.0.1:9/v1', 'AGENTIC_EYES_URL': 'http://127.0.0.1:9/v1'}
        with patch.dict(os.environ, gone):
            self.assertIn('no model server answers', quick.not_ready(False))


class Numbers(unittest.TestCase):
    def test_a_sum_that_is_worked_out_counts_by_its_result(self):
        import shared
        self.assertEqual(shared.first_number('25 + 35 + 53 = 113'), 113)
        self.assertEqual(shared.first_number('25 + 35 = **60**'), 60)
        for said, first in (('7 of 12 = most', 7), ('3 (2 + 1 = 3, or 4)', 3), ('25 + 35', 25), ('Row 4: 2 + 2 = 5', 4)):
            self.assertEqual(shared.first_number(said), first, said)


if __name__ == '__main__':
    unittest.main()
