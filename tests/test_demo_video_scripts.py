"""make-demo-video assembler and frame QA: pure logic (no ffmpeg or OCR needed)."""
import importlib.util
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1] / 'skills/make-demo-video/scripts'


def load(name):
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / f'{name}.py')
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


assemble, qa = load('assemble'), load('qa_frames')


class AssembleTests(unittest.TestCase):
    def test_concat_list_times_each_frame_and_returns_span(self):
        text, span = assemble.concat_list([['frames/1.jpg', 10.0], ['frames/2.jpg', 10.5], ['end', 14.5]])
        self.assertAlmostEqual(span, 4.5)
        self.assertEqual(text.splitlines(), ['ffconcat version 1.0', "file 'frames/1.jpg'", 'duration 0.5000',
                                             "file 'frames/2.jpg'", 'duration 4.0000', "file 'frames/2.jpg'"])

    def test_concat_list_rejects_unclosed_or_empty_index(self):
        for bad in ([], [['end', 1.0]], [['frames/1.jpg', 1.0], ['frames/2.jpg', 2.0]]):
            with self.assertRaises(ValueError):
                assemble.concat_list(bad)


class QaFramesTests(unittest.TestCase):
    SRT = ('1\n00:00:04,559 --> 00:00:12,509\nThe home page — One database\n\n'
           '2\n01:00:12,559 --> 01:00:20,441\nIts tables\n')

    def test_parse_srt_reads_times_and_text(self):
        cues = qa.parse_srt(self.SRT)
        self.assertEqual([c['text'] for c in cues], ['The home page — One database', 'Its tables'])
        self.assertAlmostEqual(cues[0]['start'], 4.559)
        self.assertAlmostEqual(cues[1]['end'], 3620.441)

    def test_caption_found_tolerates_ocr_noise_but_not_another_caption(self):
        self.assertTrue(qa.caption_found('Open a table', 'Open a tabie Facets show where'))
        self.assertTrue(qa.caption_found('The home page', 'THE HOME PAGE. One database'))
        self.assertFalse(qa.caption_found('Open a table', 'Its tables Sessions and their tool calls'))
        self.assertFalse(qa.caption_found('', 'anything'))


if __name__ == '__main__':
    unittest.main()


class KeepWindowsTests(unittest.TestCase):
    def setUp(self):
        import tempfile
        self.kw = load('keep_windows')
        self.log = Path(tempfile.mkdtemp()) / 'run.log'
        self.log.write_text("\n".join([
            "[00:07.000] SCREEN local=x title='Sign in'",
            "[00:09.000] SCREEN local=x title='Sign in'",
            "[00:20.000] SCREEN local=x title='Home'",
            "[00:30.000] SCREEN local=x title='Sign in'",
            "[00:40.000] GESTURE SWIPE instead of a tap",
            "[00:50.000] SCREEN local=x title='Done'",
        ]))

    def test_once_keeps_first_appearance_of_each_screen_with_offset(self):
        wins = self.kw.log_windows(self.log, 10.0, 2.0, True, None, 0.0, None)
        self.assertEqual([round(a, 1) for a, _ in wins], [16.9, 29.9, 49.9, 59.9])

    def test_until_and_match_narrow_the_windows(self):
        wins = self.kw.log_windows(self.log, 0.0, 2.0, False, 'Sign in|Home', 0.0, 25.0)
        self.assertEqual([round(a, 1) for a, _ in wins], [6.9, 19.9])

    def test_merge_joins_overlaps(self):
        self.assertEqual(self.kw.merge([(5, 8), (0, 3), (2, 4)]), [(0, 4), (5, 8)])
