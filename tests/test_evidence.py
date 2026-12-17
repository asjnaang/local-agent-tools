"""make-demo-video evidence gate: frame checks and before/after pairing.

Pure logic runs everywhere. The end-to-end cases draw short slide videos with ffmpeg and need ffmpeg,
Pillow and an OCR engine (tesseract, or agentic-media text on a Mac); they skip when one is missing.
"""
import importlib.util
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1] / 'skills/make-demo-video/scripts'
sys.path.insert(0, str(SCRIPTS))
spec = importlib.util.spec_from_file_location('evidence', SCRIPTS / 'evidence.py')
ev = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ev)

WHITE, GREY = bytes([255] * 100), bytes([255] * 90 + [0] * 10)


def samples(*thumbs, every=1.0):
    return [(i * every, t, len(set(t)) == 1) for i, t in enumerate(thumbs)]


class LogicTests(unittest.TestCase):
    def test_parse_detect_reads_black_and_open_ended_freeze(self):
        log = ('[blackdetect @ 0x1] black_start:4 black_end:6 black_duration:2\n'
               '[freezedetect @ 0x2] lavfi.freezedetect.freeze_start: 1.5\n'
               'lavfi.freezedetect.freeze_duration: 9\nlavfi.freezedetect.freeze_end: 10.5\n'
               'lavfi.freezedetect.freeze_start: 20\n')
        black, freeze = ev.parse_detect(log, duration=30.0)
        self.assertEqual(black, [(4.0, 6.0)])
        self.assertEqual(freeze, [(1.5, 10.5), (20.0, 30.0)])

    def test_distance_counts_strong_changes_only(self):
        self.assertEqual(ev.distance(WHITE, bytes([250] * 100)), 0.0)  # noise
        self.assertAlmostEqual(ev.distance(WHITE, GREY), 0.1)

    def test_screens_group_same_frames_and_drop_short_transitions(self):
        other = bytes([0] * 50 + [255] * 50)
        scr = ev.screens(samples(GREY, GREY, other, WHITE, WHITE), every=1.0, hold=2.0)
        self.assertEqual([(s['start'], s['end']) for s in scr], [(0.0, 2.0), (3.0, 5.0)])

    def test_repeats_need_a_different_screen_in_between(self):
        other = bytes([0] * 50 + [255] * 50)
        scr = ev.screens(samples(GREY, other, GREY), every=1.0)
        self.assertEqual(ev.repeats(scr), [{'first': 0.0, 'again': 2.0}])
        self.assertEqual(ev.repeats(ev.screens(samples(GREY, other), every=1.0)), [])

    def test_blank_screens_never_count_as_repeats(self):
        black = bytes(100)
        scr = ev.screens(samples(WHITE, GREY, WHITE), every=1.0)
        self.assertEqual(ev.repeats(scr), [])
        self.assertEqual(ev.blank_runs(samples(GREY, black, black, GREY), every=1.0), [(1.0, 3.0)])

    def test_check_text_order_absent_and_banned_words(self):
        texts = [(0.0, 'Runs page'), (2.0, 'Search test results'), (4.0, 'Run 2 selected')]
        problems, found = ev.check_text(texts, expect=['Runs page', 'Run 2 selected'])
        self.assertEqual(problems, [])
        self.assertEqual([f['at'] for f in found], [0.0, 4.0])
        problems, _ = ev.check_text(texts, expect=['Run 2 selected', 'Runs page'], absent=['Search test'],
                                    ban=['test', 'lorem'])
        self.assertIn('expected text "Runs page" out of order', problems)
        self.assertIn('text "Search test" should be absent, seen at 2.0s', problems)
        self.assertIn('banned word "test" at 2.0s', problems)
        # a banned word is a whole word: "testing" or "latest" don't count
        self.assertEqual(ev.check_text([(0.0, 'latest testing')], ban=['test'])[0], [])

    def test_verdict_allows_declared_repeats(self):
        reps = [{'first': 0.0, 'again': 4.0}]
        self.assertEqual(ev.verdict([], [], [], reps, [], max_repeats=1), [])
        self.assertEqual(ev.verdict([], [], [], reps, []), ['screen from 0.0s repeats at 4.0s'])


FONT = next((f for f in ('/System/Library/Fonts/Supplemental/Arial.ttf',
                         '/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf') if Path(f).exists()), None)
HAVE = shutil.which('ffmpeg') and shutil.which('ffprobe') and FONT and (
    shutil.which('tesseract') or shutil.which('agentic-media'))


def slides(out, items):
    """A video of flat slides: (text or '', seconds, colour)."""
    inputs, parts = [], []
    for i, (text, sec, colour) in enumerate(items):
        inputs += ['-f', 'lavfi', '-i', 'color=c=%s:s=1280x720:r=10:d=%s' % (colour, sec)]
        parts.append("[%d:v]drawtext=fontfile=%s:text='%s':x=(w-tw)/2:y=(h-th)/2:fontsize=64:fontcolor=black[s%d]"
                     % (i, FONT, text, i) if text else '[%d:v]null[s%d]' % (i, i))
    graph = ';'.join(parts) + ';' + ''.join('[s%d]' % i for i in range(len(items))) + \
        'concat=n=%d:v=1:a=0[v]' % len(items)
    subprocess.run(['ffmpeg', '-v', 'error', '-y'] + inputs + ['-filter_complex', graph, '-map', '[v]',
                    '-pix_fmt', 'yuv420p', str(out)], check=True)


@unittest.skipUnless(HAVE, 'needs ffmpeg, a font and an OCR engine')
class EndToEndTests(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir)

    def test_gate_fails_the_known_bad_take(self):
        # the 14 Dec README failures: placeholder text, a blank screen, a screen shown twice
        bad = self.dir / 'bad.mp4'
        slides(bad, [('Runs page', 2, 'white'), ('Search test', 2, '#ffeeee'), ('', 2, 'black'),
                     ('', 2, 'white'), ('Runs page', 2, 'white')])
        r = ev.gate(bad, self.dir / 'bad', expect=['Runs page'], ban=['test'])
        self.assertFalse(r['pass'])
        joined = ' | '.join(r['reasons'])
        for part in ('black 4.0-6.0s', 'blank', 'repeats at 8.0s', 'banned word "test"'):
            self.assertIn(part, joined)
        self.assertTrue(Path(r['sheet']).exists())

    def test_pair_passes_a_clean_fix_and_fails_when_the_bug_remains(self):
        slides(self.dir / 'before.mp4', [('Runs page', 2, 'white'), ('No run selected', 2, '#eeeeff')])
        slides(self.dir / 'after.mp4', [('Runs page', 2, 'white'), ('Run 2 selected', 2, '#eeffee')])
        spec = {'name': 'run picker', 'ban': ['test'],
                'before': {'video': 'before.mp4', 'expect': ['Runs page', 'No run selected']},
                'after': {'video': 'after.mp4', 'expect': ['Runs page', 'Run 2 selected'],
                          'absent': ['No run selected']}}
        path = self.dir / 'spec.json'
        path.write_text(json.dumps(spec))
        r = ev.pair(path, self.dir / 'evidence')
        self.assertTrue(r['pass'], r)
        self.assertTrue(Path(r['clip']).exists())
        spec['after']['video'] = 'before.mp4'  # the "fix" didn't change anything
        path.write_text(json.dumps(spec))
        r = ev.pair(path, self.dir / 'evidence2')
        self.assertFalse(r['pass'])
        self.assertIn('text "No run selected" should be absent, seen at 2.0s', r['after']['reasons'])


if __name__ == '__main__':
    unittest.main()
