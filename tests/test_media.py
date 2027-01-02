import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from pdf_fixture import write_pdf  # noqa: E402
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]


def ensure_native(test):
    """Compile the OCR adapter once for tests, or skip when this machine cannot build it."""
    binary = ROOT / 'artifacts/native-vision'
    if binary.exists() and binary.stat().st_mtime >= (ROOT / 'native/vision.swift').stat().st_mtime:
        return
    if not shutil.which('swiftc'):
        test.skipTest('swiftc not available: native OCR adapter cannot be built')
    binary.parent.mkdir(exist_ok=True)
    built = subprocess.run(['swiftc', '-O', str(ROOT / 'native/vision.swift'), '-o', str(binary)],
                           capture_output=True, text=True)
    if built.returncode:
        test.skipTest('native OCR adapter needs the macOS 26 SDK: ' + built.stderr[-200:])


class MediaCLI(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.folder = Path(self.tmp.name)
        self.env = dict(os.environ, AGENTIC_MEDIA_HOME=str(self.folder / 'cache'))

    def cli(self, *args, ok=True, env=None):
        p = subprocess.run([sys.executable, str(ROOT / 'bin/media.py'), *map(str, args)],
                           env={**self.env, **(env or {})}, capture_output=True, text=True, timeout=30)
        self.assertEqual(p.returncode, 0 if ok else 1, p.stderr or p.stdout)
        return json.loads(p.stdout if ok else p.stderr)

    def pdf(self, text, name='report.pdf', count=1):
        path = self.folder / name
        return write_pdf(path, [text] * count)

    def test_named_search_indexes_and_refreshes_changed_file(self):
        p = self.pdf('Revenue alpha 123')
        found = self.cli('search', 'alpha', '--file', p)
        self.assertTrue(found['matches'])
        self.assertEqual(found['matches'][0]['page'], 1)
        p.unlink()
        self.pdf('Revenue beta 456')
        self.assertFalse(self.cli('search', 'alpha', '--file', p)['matches'])
        self.assertIn('beta', self.cli('search', 'beta', '--file', p)['matches'][0]['excerpt'])

    def test_search_finds_a_word_hyphenated_across_a_line_end(self):
        p = write_pdf(self.folder / 'h.pdf', ['Intro', 'The canary roll-\nout starts. A self-\nService desk.'])
        found = self.cli('search', 'rollout', '--file', p)
        self.assertEqual([m['page'] for m in found['matches']], [2])
        self.assertIn('rollout', found['matches'][0]['excerpt'])
        self.assertTrue(self.cli('search', 'self', '--file', p)['matches'])  # capitalised next line: kept apart
        self.assertIn('roll-', self.cli('pages', p, '2')['pages'][0]['text'])  # pages keeps the extracted text

    def test_document_cell_uses_ranges_and_distinguishes_missing_from_blank(self):
        p = self.pdf('Table')
        run = self.folder / 'vision'
        cells = [
            dict(text='Merged', rowRange=[0, 1], columnRange=[0, 0], bounds=[0, 0, 1, 1]),
            dict(text='', rowRange=[1, 1], columnRange=[1, 1], bounds=[0, 0, 1, 1]),
        ]
        data = dict(text='Unrelated private text', coordinates='normalized-bottom-left',
                    engine='apple-vision-document', tables=[dict(rows=[cells])])
        run.write_text('#!/usr/bin/env python3\nimport sys\nassert sys.argv[-1] == "document"\n'
                       + 'print(' + repr(json.dumps(data)) + ')\n')
        run.chmod(0o755)
        env = {'AGENTIC_MEDIA_NATIVE': str(run)}
        args = ('text', p, '--page', 1, '--cell', 1, 2)
        result = self.cli(*args, 1, '--chars', 3, env=env)
        self.assertEqual(result['text'], 'Mer')
        self.assertEqual(result['next_offset'], 3)
        self.assertEqual(result['cell'], [1, 2, 1])
        self.assertEqual(result['bounds'], cells[0]['bounds'])
        self.assertEqual(self.cli(*args, 1, '--offset', 3, env=env)['text'], 'ged')
        blank = self.cli(*args, 2, env=env)
        self.assertTrue(blank['cached'])
        self.assertEqual(blank['text'], '')
        self.assertIn('No recognized cell', self.cli(*args, 3, ok=False, env=env)['error'])

    def test_pages_budget_and_continuation(self):
        p = self.pdf('alpha beta gamma ' * 20, count=3)
        result = self.cli('pages', p, '1,2,3', '--chars', 30)
        self.assertEqual(sum(len(x['text']) for x in result['pages']), 30)
        self.assertTrue(result['pages'][0]['truncated'])
        self.assertEqual(result['unreturned_pages'], [2, 3])
        self.assertEqual(self.cli('pages', p, '1', '--offset', 6, '--chars', 4)['pages'][0]['text'], 'beta')
        self.assertIn('out of range', self.cli('pages', p, '0', ok=False)['error'])

    def test_extraction_cache_and_render(self):
        p = self.pdf('alpha')
        self.assertFalse(self.cli('index', p)['cached'])
        self.assertTrue(self.cli('index', p)['cached'])
        image = self.folder / 'page.png'
        self.cli('render', p, '1', image)
        self.assertTrue(image.exists())
        self.cli('render', p, '1', p, ok=False)
        small = self.cli('render', p, '1', self.folder / 'small.png', '--width', '200')
        self.assertEqual(small['width'], 200)
        self.cli('render', p, '1', self.folder / 'tiny.png', '--width', '20', ok=False)

    def test_crop_preserves_source_and_aliases(self):
        p = self.folder / 'source.png'
        Image.new('RGB', (20, 20), 'white').save(p)
        before = hashlib.sha256(p.read_bytes()).hexdigest()
        for alias in [p, self.folder / 'sym.png', self.folder / 'hard.png']:
            if alias.name == 'sym.png': alias.symlink_to(p)
            if alias.name == 'hard.png': os.link(p, alias)
            self.cli('crop', p, alias, '--box', '0,0,10,10', ok=False)
        cropped = self.folder / 'crop.png'
        self.cli('crop', p, cropped, '--box', '0,0,10,10')
        with Image.open(cropped) as im: self.assertEqual(im.size, (10, 10))
        self.assertEqual(hashlib.sha256(p.read_bytes()).hexdigest(), before)

    def test_sheet_tiles_numbered_small_png(self):
        files = []
        for i, size in enumerate([(800, 1600), (400, 400), (1000, 500)]):
            files.append(self.folder / f's{i}.png'); Image.new('RGB', size, 'gray').save(files[-1])
        result = self.cli('sheet', self.folder / 'sheet.png', *files, '--width', '100')
        self.assertEqual(result['size'], [300, 200])
        self.assertEqual(result['tiles']['3'], str(files[2].resolve()))
        self.cli('sheet', self.folder / 'one.png', files[0], ok=False)

    def fake_adb(self):
        """adb stand-in: FAKE_TOP is the resumed activity; FAKE_ROW is where each shot adds a pixel band."""
        fake = self.folder / 'fakebin'; fake.mkdir(exist_ok=True)
        counter = self.folder / 'count'
        (fake / 'adb').write_text(
            '#!' + sys.executable + '\n'
            'import os, sys, io, pathlib\nfrom PIL import Image\n'
            'a = sys.argv[1:]\n'
            'if a == ["devices"]: print("List of devices attached\\nemu-1\\tdevice"); sys.exit()\n'
            'if "dumpsys" in a: print("  topResumedActivity=ActivityRecord{1 u0 " + os.environ["FAKE_TOP"] + " t1}"); sys.exit()\n'
            'if "screencap" in a:\n'
            f'    c = pathlib.Path({str(counter)!r}); n = int(c.read_text()) if c.exists() else 0; c.write_text(str(n + 1))\n'
            '    im = Image.new("RGB", (100, 200), "white"); row = int(os.environ["FAKE_ROW"])\n'
            '    for x in range(100):\n'
            '        for y in range(row, row + 4): im.putpixel((x, y), (n * 90 % 255, 0, 0))\n'
            '    b = io.BytesIO(); im.save(b, format="PNG"); sys.stdout.buffer.write(b.getvalue())\n')
        (fake / 'adb').chmod(0o755)
        return {'PATH': f"{fake}:{os.environ['PATH']}", 'FAKE_TOP': 'com.x/.Main', 'FAKE_ROW': '100'}

    def test_device_check_reports_motion_foreground_and_preview(self):
        env = self.fake_adb()
        args = ('--settle', '0', '--motion', '0.1', '--launch', 'com.x', '--wait', '1')
        result = self.cli('device', self.folder / 'dev', *args, env=env)
        self.assertEqual(result['device'], 'android:emu-1')
        self.assertEqual(result['foreground'], 'com.x/.Main')
        self.assertTrue(result['motion']['moving'])
        self.assertEqual(result['warnings'], [])
        with Image.open(result['preview']) as im: self.assertEqual(im.size, (360, 720))
        self.cli('device', self.folder / 'dev', '--settle', '0', ok=False, env=env)  # never reuses a folder
        # A status-bar-only change (the clock) is not motion.
        clock = self.cli('device', self.folder / 'clock', *args, env={**env, 'FAKE_ROW': '2'})
        self.assertFalse(clock['motion']['moving'])
        # The launched app is not on screen (crashed to the launcher): say so.
        died = self.cli('device', self.folder / 'died', *args, env={**env, 'FAKE_TOP': 'com.launcher/.Home'})
        self.assertIn('not on screen', died['warnings'][0])

    def test_sheet_reports_output_and_column_limit(self):
        files = []
        for i in range(2):
            files.append(self.folder / f'c{i}.png'); Image.new('RGB', (10, 10)).save(files[-1])
        self.assertEqual(self.cli('sheet', self.folder / 'o.png', *files)['output'], str((self.folder / 'o.png').absolute()))
        self.assertIn('1 to 8', self.cli('sheet', self.folder / 'p.png', *files, '--columns', '9', ok=False)['error'])

    def test_diff_identical_change_and_dimensions(self):
        a, b = self.folder / 'a.png', self.folder / 'b.png'
        Image.new('RGB', (20, 20), 'white').save(a)
        Image.new('RGB', (20, 20), 'white').save(b)
        self.assertTrue(self.cli('diff', a, b)['identical'])
        with Image.open(b) as im:
            im.putpixel((3, 5), (0, 0, 0)); im.save(b)
        result = self.cli('diff', a, b)
        self.assertEqual(result['changed_pixels'], 1)
        self.assertEqual(result['bounds'], [3, 5, 4, 6])
        Image.new('RGB', (10, 20)).save(b)
        self.assertFalse(self.cli('diff', a, b)['same_dimensions'])

    def recording(self, order, name='rec.mp4'):
        """A screen-recording stand-in: one 1s still per letter in order, same layout, only text differs,
        with a moving cursor-sized block."""
        if not (shutil.which('ffmpeg') and shutil.which('ffprobe')):
            self.skipTest('ffmpeg not installed')
        from PIL import ImageDraw, ImageFont
        font = ImageFont.load_default(size=20)
        for i, letter in enumerate(order):
            im = Image.new('RGB', (960, 600), (245, 245, 247)); d = ImageDraw.Draw(im)
            for r in range(12):
                d.text((20, 20 + r * 45), f'screen {letter} row {r} value {ord(letter) * 997 * (r + 1)}', font=font, fill='black')
            im.save(self.folder / f'f{i:02d}.png')
        out = self.folder / name
        run = subprocess.run(['ffmpeg', '-nostdin', '-v', 'error', '-framerate', '1', '-i', str(self.folder / 'f%02d.png'),
                              '-f', 'lavfi', '-i', 'color=c=black:s=8x12:r=10', '-filter_complex',
                              "[0]fps=10[b];[b][1]overlay=x='100+80*t':y='300'", '-t', str(len(order)),
                              '-c:v', 'mpeg4', '-q:v', '2', '-pix_fmt', 'yuv420p', str(out)], capture_output=True, text=True)
        self.assertEqual(run.returncode, 0, run.stderr)
        return out

    def test_frames_keeps_a_one_second_screen_on_a_b_frame(self):
        # Real recordings are mostly B-frames; decoding only reference frames lost a screen shown for 1 s.
        self.recording('AAAAABAAAA')
        out = self.folder / 'bframes.mp4'
        run = subprocess.run(['ffmpeg', '-nostdin', '-v', 'error', '-framerate', '1', '-i', str(self.folder / 'f%02d.png'),
                              '-c:v', 'mpeg4', '-q:v', '2', '-bf', '2', '-g', '10', '-pix_fmt', 'yuv420p', str(out)],
                             capture_output=True, text=True)
        self.assertEqual(run.returncode, 0, run.stderr)
        types = subprocess.run(['ffprobe', '-v', 'error', '-select_streams', 'v', '-show_entries', 'frame=pict_type',
                                '-of', 'csv=p=0', str(out)], capture_output=True, text=True).stdout.split()
        self.assertEqual(types[5].strip(','), 'B')  # the B screen really is a non-reference frame
        result = self.cli('frames', out, self.folder / 'shots')
        self.assertEqual([s['t'] for s in result['screens']], [0.0, 5.0])
        self.assertEqual(result['repeats'], [{'t': 6.0, 'same_as': 1}])

    def test_frames_keeps_text_only_changes_ignores_cursor_and_notes_repeats(self):
        video = self.recording('ABAC')
        result = self.cli('frames', video, self.folder / 'shots')
        self.assertEqual([s['t'] for s in result['screens']], [0.0, 1.0, 3.0])
        self.assertEqual(result['repeats'], [{'t': 2.0, 'same_as': 1}])
        self.assertEqual((result['width'], result['height']), (960, 600))
        with Image.open(Path(result['folder']) / result['screens'][2]['file']) as im:
            self.assertEqual(im.size, (960, 600))  # full resolution, so crop + OCR can read it
        with Image.open(result['sheet']) as im:
            self.assertEqual(im.width, 3 * 240)
        self.assertIn('already exists', self.cli('frames', video, self.folder / 'shots', ok=False)['error'])
        capped = self.cli('frames', video, self.folder / 'capped', '--max-frames', '1')
        self.assertEqual(len(capped['screens']), 1)
        self.assertIn('--max-frames', capped['warning'])

    def test_frames_fixed_times_and_window(self):
        video = self.recording('ABCD')
        even = self.cli('frames', video, self.folder / 'even', '--even', '3')
        self.assertEqual([s['t'] for s in even['screens']], [0.0, 1.75, 3.5])
        self.assertTrue(Path(even['sheet']).exists())
        at = self.cli('frames', video, self.folder / 'at', '--at', '0:01,2.5')
        self.assertEqual([s['at'] for s in at['screens']], ['0:01.00', '0:02.50'])
        self.cli('frames', video, self.folder / 'late', '--at', '9:00', ok=False)
        window = self.cli('frames', video, self.folder / 'window', '--start', '1', '--end', '3')
        self.assertEqual([s['t'] for s in window['screens']], [1.0, 2.0])
        self.assertEqual(window['window'], [1.0, 3.0])

    def test_video_index_and_search_find_on_screen_words_by_time(self):
        ensure_native(self)
        video = self.recording('ABAC')
        index = self.cli('index', video)
        self.assertEqual((index['screens'], index['cached']), (3, False))
        self.assertTrue(self.cli('index', video)['cached'])
        hit = self.cli('search', 'screen C', '--file', video)['matches'][0]
        self.assertEqual((hit['t'], hit['screen']), (3.0, 3))
        again = self.cli('search', 'value 64805', '--file', video)['matches'][0]  # 'A' row 0: 65 * 997
        self.assertEqual((again['t'], again['also_at']), (0.0, [2.0]))

    def test_video_search_finds_spoken_words(self):
        ensure_native(self)
        if not shutil.which('say'):
            self.skipTest('macOS say not available to make speech')
        silent = self.recording('AB')
        speech = self.folder / 'speech.aiff'
        subprocess.run(['say', '-o', str(speech), 'The checkout page shows a payment timeout.'], check=True)
        video = self.folder / 'talk.mov'
        subprocess.run(['ffmpeg', '-nostdin', '-v', 'error', '-i', str(silent), '-i', str(speech), '-map', '0:v',
                        '-map', '1:a', '-c:v', 'copy', '-c:a', 'aac', str(video)], check=True)
        index = self.cli('index', video)
        if index['speech_segments'] == 0:
            self.skipTest('on-device speech unavailable here: ' + index.get('speech_note', ''))
        hit = self.cli('search', 'payment timeout', '--file', video)['matches'][0]
        self.assertEqual(hit['source'], 'speech')
        self.assertIn('payment', hit['excerpt'].lower())

    def test_watch_clips_cover_changes_without_overlap_and_needs_a_runtime(self):
        sys.path.insert(0, str(ROOT / 'bin'))
        from media_watch import clips
        spans = clips([5, 6, 30, 31.5, 60], 0, 62, 20)
        self.assertEqual(spans, [(3.0, 9.0), (28.0, 34.5), (58.0, 62.0)])
        spans = clips([1, 2, 3, 19, 21, 22], 0, 100, 20)
        self.assertTrue(all(b <= c for (_, b), (c, _) in zip(spans, spans[1:])))
        video = self.recording('AB')
        error = self.cli('watch', video, 'what happens?', ok=False,
                         env={'AGENTIC_VLM_PYTHON': str(self.folder / 'missing'), 'AGENTIC_EYES_PORT': '9'})['error']
        self.assertIn('AGENTIC_VLM_PYTHON', error)

    def test_watch_clips_keep_the_movement_running_to_the_end_of_the_video(self):
        # A clip shorter than a second was dropped even when it was the last one, so movement in
        # the final stretch never reached the model. Events every 0.5 s from 2.5 to 22 in a
        # 22.2 s video: the tail must be kept, no clip may run past `length`, and none may overlap.
        sys.path.insert(0, str(ROOT / 'bin'))
        from media_watch import clips
        events = [round(2.5 + 0.5 * i, 2) for i in range(40)]  # 2.5 .. 22.0
        spans = clips(events, 0, 22.2, 20)
        self.assertTrue(all(any(x <= t <= y for x, y in spans) for t in events),
                        f'movement not covered by {spans}')
        self.assertTrue(all(y - x <= 20.01 for x, y in spans), f'clip longer than length: {spans}')
        self.assertTrue(all(spans[i][1] <= spans[i + 1][0] for i in range(len(spans) - 1)),
                        f'clips overlap: {spans}')

    def moving_card(self, a, b, seconds=10, name='drag.mp4', caret=False):
        """A card sliding linearly from x=60 to x=975 between seconds a and b, over a board of
        four light columns. The columns sit close to the card's own grey level, so a slow drag
        changes fewer pixels per sample than a drag over plain white — the case that used to read
        as still when each sample was compared only with the one before it."""
        if not shutil.which('ffmpeg'):
            self.skipTest('ffmpeg not installed')
        from PIL import ImageDraw
        w, h, fps = 1280, 800, 10
        proc = subprocess.Popen(['ffmpeg', '-nostdin', '-v', 'error', '-y', '-f', 'rawvideo', '-pix_fmt', 'rgb24',
                                 '-s', f'{w}x{h}', '-r', str(fps), '-i', '-', '-pix_fmt', 'yuv420p', '-crf', '18',
                                 str(self.folder / name)], stdin=subprocess.PIPE)
        for i in range(int(seconds * fps)):
            t = i / fps
            f = min(1.0, max(0.0, (t - a) / (b - a)))
            x = 60 + (975 - 60) * f
            im = Image.new('RGB', (w, h), 'white')
            g = ImageDraw.Draw(im)
            for c in range(4):
                g.rectangle([40 + c * 305, 90, 325 + c * 305, 690], fill='#f3f4f6')
            g.rectangle([x, 200, x + 240, 280], fill='#fde68a', outline='black')
            if caret and int(t * 2) % 2:
                g.rectangle([500, 400, 502, 424], fill='black')
            proc.stdin.write(im.tobytes())
        proc.stdin.close()
        self.assertEqual(proc.wait(), 0)
        return self.folder / name

    def test_watch_covers_a_slow_movement_from_before_it_starts(self):
        # A card dragged from second 3 to 6: clips used to start at the settled change (~5 s),
        # so the model never saw where the card came from. The clip must cover the whole movement.
        video = self.moving_card(3, 6)
        url, _ = self.vision_server('The card moved right.')
        env = {'AGENTIC_EYES_URL': url, 'AGENTIC_VLM_PYTHON': '/nonexistent'}
        result = self.cli('watch', video, 'What moved?', env=env)
        (span,) = result['answers']
        self.assertLessEqual(span['start'], 2.5)  # lead-in before the first moving frame (~3 s)
        self.assertGreaterEqual(span['end'], 8.5)  # tail after the last moving frame (~6 s)
        # --start must not shift the clip away from the movement
        result = self.cli('watch', video, 'What moved?', '--start', '2', env=env)
        (span,) = result['answers']
        self.assertLessEqual(span['start'], 2.5)
        self.assertGreaterEqual(span['end'], 8.5)

    def test_watch_covers_a_drag_slower_than_one_change_per_sample(self):
        # Dragged over 24 s the card moves less than min_change between two samples half a second
        # apart, so comparing each sample only with the one before it read the whole drag as still
        # and cut it. Movement is measured against the last still picture instead, so the clips
        # must cover the drag from before it starts to after it ends, with no gap in the middle.
        video = self.moving_card(3, 27, seconds=34)
        url, _ = self.vision_server('The card moved right.')
        env = {'AGENTIC_EYES_URL': url, 'AGENTIC_VLM_PYTHON': '/nonexistent'}
        result = self.cli('watch', video, 'What moved?', env=env)
        spans = [(a['start'], a['end']) for a in result['answers']]
        uncovered = [t for t in (3 + 0.5 * i for i in range(49))  # 3.0 .. 27.0
                     if not any(x <= t <= y for x, y in spans)]
        self.assertEqual(uncovered, [], f'movement not covered by {spans}')
        self.assertLessEqual(spans[0][0], 2.5)  # the first clip starts before the drag begins

    def watch_spans(self, video, *options):
        url, _ = self.vision_server('Something moved.')
        env = {'AGENTIC_EYES_URL': url, 'AGENTIC_VLM_PYTHON': '/nonexistent'}
        result = self.cli('watch', video, 'What moved?', *options, env=env)
        self.assertNotIn('failed_clips', result)
        return [(a['start'], a['end']) for a in result['answers']]

    def test_watch_does_not_take_a_blinking_caret_for_movement(self):
        video = self.moving_card(98, 99, seconds=30, caret=True)  # the card never moves
        self.assertEqual(self.watch_spans(video), [(0, 20)])  # the one clip every still video gets

    def test_watch_survives_an_end_just_after_a_full_clip(self):
        # Movement to the very end fills one 20 s clip and leaves a last one too short to hold a
        # frame: 0.003 s rounded to an empty clip and stopped the whole command, 0.1 s failed alone.
        video = self.moving_card(-1, 24, seconds=24)
        for end in ('20.003', '20.1'):
            with self.subTest(end=end):
                self.assertEqual(self.watch_spans(video, '--end', end), [(0, 20)])

    def test_watch_stays_inside_a_window_and_continues_a_long_drag_in_short_clips(self):
        video = self.moving_card(3, 12, seconds=16)
        for options, begin, stop, longest in ((('--start', '2', '--end', '14'), 2, 14, 20), (('--clip', '5'), 0, 16, 5)):
            with self.subTest(options=options):
                spans = self.watch_spans(video, *options)
                self.assertTrue(all(begin <= a < b <= stop and b - a <= longest for a, b in spans), spans)
                self.assertTrue(all(a[1] <= b[0] for a, b in zip(spans, spans[1:])), f'clips overlap: {spans}')
                missed = [3 + i / 2 for i in range(19) if not any(a <= 3 + i / 2 <= b for a, b in spans)]
                self.assertEqual(missed, [], f'movement not covered by {spans}')

    def spinner_board(self, at, seconds=30, name='spinner.mp4'):
        """A board with a click at second `at` and a 50 px spinner turning in the corner for the
        whole video. The spinner changes the picture by more than the motion floor between every
        two samples, yet it never goes anywhere new: it keeps showing pictures it has already
        shown."""
        if not shutil.which('ffmpeg'):
            self.skipTest('ffmpeg not installed')
        from PIL import ImageDraw
        w, h, fps = 1280, 800, 10
        proc = subprocess.Popen(['ffmpeg', '-nostdin', '-v', 'error', '-y', '-f', 'rawvideo', '-pix_fmt', 'rgb24',
                                 '-s', f'{w}x{h}', '-r', str(fps), '-i', '-', '-pix_fmt', 'yuv420p', '-crf', '18',
                                 str(self.folder / name)], stdin=subprocess.PIPE)
        for i in range(int(seconds * fps)):
            t = i / fps
            im = Image.new('RGB', (w, h), 'white')
            g = ImageDraw.Draw(im)
            for c in range(4):
                g.rectangle([40 + c * 305, 90, 325 + c * 305, 690], fill='#f3f4f6')
            if t >= at:
                g.rectangle([400, 300, 800, 500], fill='#2563eb')
            r = t * 300 % 360
            g.arc([1150, 20, 1200, 70], r, r + 100, fill='#2563eb', width=8)
            proc.stdin.write(im.tobytes())
        proc.stdin.close()
        self.assertEqual(proc.wait(), 0)
        return self.folder / name

    def test_watch_ends_a_movement_when_a_spinner_keeps_turning(self):
        # A 50 px spinner turning in place changes the picture by more than the motion floor
        # between every two samples, so the still picture never updated after the click and every
        # later sample read as movement: watch sent the whole video to the model. The spinner
        # keeps showing pictures it has already shown; that repeat ends the movement, while the
        # click itself stays covered.
        video = self.spinner_board(5)
        url, _ = self.vision_server('A dialog opened.')
        env = {'AGENTIC_EYES_URL': url, 'AGENTIC_VLM_PYTHON': '/nonexistent'}
        result = self.cli('watch', video, 'What changed?', env=env)
        spans = [(a['start'], a['end']) for a in result['answers']]
        watched = sum(b - a for a, b in spans)
        self.assertLess(watched, 20, f'the spinner stretched the watch to {watched:.0f}s of 30s: {spans}')
        self.assertTrue(any(x <= 5.5 <= y for x, y in spans), f'the click is not covered: {spans}')

    def test_multiclip_watch_keeps_order_and_counts_quiet_clips(self):
        video = self.recording('AAAAAABBBBBBCCCCCCDDDDDD')
        package = self.folder / 'mlx_vlm'
        package.mkdir()
        (package / '__init__.py').write_text(
            'import os, sys\nfrom pathlib import Path\nfrom types import SimpleNamespace\n'
            'assert Path(sys.argv[0]).name == "media_watch_worker.py"\n'
            'assert os.environ["HF_HUB_OFFLINE"] == os.environ["TRANSFORMERS_OFFLINE"] == "1"\n'
            'loads = 0\n'
            'def load(model):\n'
            '    global loads\n'
            '    loads += 1\n'
            '    assert loads == 1 and Path(model).is_dir()\n'
            '    os.write(1, b"native diagnostic\\n")\n'
            '    return SimpleNamespace(config={}), object()\n'
            'def generate(model, processor, prompt, *, video, fps, max_tokens, temperature, enable_thinking):\n'
            '    assert fps == 2 and max_tokens == 64 and temperature == 0 and not enable_thinking\n'
            '    assert prompt.startswith("What changed?") and Path(video[0]).is_file()\n'
            '    if Path(video[0]).stem == "clip1":\n'
            '        raise RuntimeError("bad clip")\n'
            '    return SimpleNamespace(text={"clip0": "nothing.", "clip2": "third"}[Path(video[0]).stem])\n')
        (package / 'prompt_utils.py').write_text(
            'def apply_chat_template(processor, config, question, *, num_images, video, fps, enable_thinking):\n'
            '    assert num_images == 0 and len(video) == 1 and fps == 2 and not enable_thinking\n'
            '    return question\n')
        for model in ('Qwen3-VL-8B-Instruct-4bit', 'Qwen3.6-35B-A3B-4bit'):
            with self.subTest(model=model):
                snapshot = self.folder / f'models--mlx-community--{model}/snapshots/cached'
                snapshot.mkdir(parents=True)
                for name in ('model.safetensors', 'config.json', 'tokenizer.json'):
                    (snapshot / name).touch()
                result = self.cli('watch', video, 'What changed?', '--clip', 5, '--max-tokens', 64,
                                  '--model', f'mlx-community/{model}',
                                  env={'AGENTIC_VLM_PYTHON': sys.executable, 'HF_HUB_CACHE': str(self.folder),
                                       'PYTHONPATH': str(self.folder)})
                self.assertEqual(result['clips_watched'], 2)
                self.assertEqual(result['clips_with_nothing'], 1)
                self.assertEqual([a['answer'] for a in result['answers']], ['third'])
                self.assertEqual([clip['error'] for clip in result['failed_clips']], ['bad clip'])
                self.assertLess(result['failed_clips'][0]['end'], result['answers'][0]['start'])

    def vision_server(self, reply, model='unsloth/Qwen4-35B-A3B-GGUF:UD-Q4_K_XL', vision=True):
        """A loopback server that lists MODEL and answers every request with REPLY; returns (url, request bodies)."""
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
        import threading
        seen = []

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def send(self, value):
                data = json.dumps(value).encode()
                self.send_response(200); self.send_header('Content-Length', str(len(data))); self.end_headers()
                self.wfile.write(data)

            def do_GET(self):
                self.send({'data': [{'id': model, 'vision': vision}]})

            def do_POST(self):
                seen.append(json.loads(self.rfile.read(int(self.headers['Content-Length']))))
                self.send({'choices': [{'message': {'content': reply}}]})
        server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close); self.addCleanup(server.shutdown)
        return f'http://127.0.0.1:{server.server_port}/v1', seen

    def test_look_asks_qwen4_for_a_click_point_in_its_own_format(self):
        shot = self.folder / 's.png'; Image.new('RGB', (400, 200), 'white').save(shot)
        url, seen = self.vision_server('```json\n{"point_2d": [500, 250]}\n```')
        found = self.cli('look', shot, '--point', 'the Save button', env={'AGENTIC_EYES_URL': url})
        self.assertEqual((found['found'], found['x'], found['y']), (True, 200, 50))
        self.assertIn('point_2d', json.dumps(seen[0]))
        url, seen = self.vision_server('{"x": 500, "y": 250}', model='mlx-community/Holo4-27B-4bit')
        self.assertEqual(self.cli('look', shot, '--point', 'Save', env={'AGENTIC_EYES_URL': url})['x'], 200)
        self.assertNotIn('point_2d', json.dumps(seen[0]))
        for reply, ok in (('{"point_2d": null}', True), ('{"visible": false, "point_2d": [5, 5]}', True), ('{"x": null, "y": null}', True), ('It is at the top.', False),
                          ('{"point_2d": [1, 2, 3, 4]}', False)):
            url, _ = self.vision_server(reply)
            result = self.cli('look', shot, '--point', 'Save', ok=ok, env={'AGENTIC_EYES_URL': url})
            self.assertIn('did not return a point' if not ok else 'Save', result['error'] if not ok else result['target'])
            self.assertFalse(result.get('found'))

    def test_watch_sends_timed_frames_to_a_running_qwen4_and_loads_no_model(self):
        video = self.recording('AAAAAABBBBBB')
        url, seen = self.vision_server('It changed.')
        env = {'AGENTIC_EYES_URL': url, 'AGENTIC_VLM_PYTHON': '/nonexistent'}
        result = self.cli('watch', video, 'What changed?', env=env)
        self.assertEqual([a['answer'] for a in result['answers']], ['It changed.'])
        self.assertIn('Qwen4', result['model'])
        content = seen[0]['messages'][0]['content']
        times = [p['text'] for p in content if p['type'] == 'text' and p['text'].startswith('<')]
        self.assertEqual(times[:3], ['<0.0 seconds>', '<0.5 seconds>', '<1.0 seconds>'])
        self.assertEqual(len(times), sum(p['type'] == 'image_url' for p in content))
        for other in ({'vision': False}, {'model': 'mlx-community/Holo4-27B-4bit'}):  # both keep the MLX route
            url, seen = self.vision_server('x', **other)
            self.assertIn('runtime', self.cli('watch', video, 'What changed?', ok=False, env={**env, 'AGENTIC_EYES_URL': url})['error'])
            self.assertEqual(seen, [])

    def test_look_needs_a_loopback_vision_server(self):
        shot = self.folder / 's.png'; Image.new('RGB', (40, 30), 'white').save(shot)
        error = self.cli('look', shot, '--ask', 'what is here?', ok=False, env={'AGENTIC_EYES_PORT': '9'})['error']
        self.assertIn('agentic-llm eyes start', error)
        remote = self.cli('look', shot, '--point', 'x', ok=False, env={'AGENTIC_EYES_URL': 'http://example.com/v1'})['error']
        self.assertIn('loopback', remote)
        self.cli('look', shot, ok=False)  # neither a question nor a point

    def test_frames_rejects_non_video(self):
        if not shutil.which('ffprobe'):
            self.skipTest('ffmpeg not installed')
        text = self.folder / 'notes.txt'; text.write_text('hello')
        self.cli('frames', text, self.folder / 'out', ok=False)
        self.assertFalse((self.folder / 'out').exists())

    def test_collection_scope_and_invalid_input(self):
        p = self.pdf('alpha ' * 20)
        self.cli('index', p)
        self.assertEqual(self.cli('search', 'alpha')['scope'], 'indexed_snapshot_not_freshness_verified')
        self.cli('pages', p, '1', '--chars', '-1', ok=False)

    def test_native_ocr_text_is_bounded_and_cached(self):
        ensure_native(self)
        from PIL import ImageDraw, ImageFont
        p = self.folder / 'error.png'
        im = Image.new('RGB', (1000, 200), 'white')
        draw = ImageDraw.Draw(im)
        draw.text((30, 60), 'ERROR 429 RETRY LATER', fill='black',
                  font=ImageFont.truetype('/System/Library/Fonts/Helvetica.ttc', 44))
        im.save(p)
        first = self.cli('text', p, '--chars', 9)
        self.assertIn('ERROR 429', first['text'])
        self.assertTrue(first['truncated'])
        self.assertTrue(Path(first['artifact']).exists())
        second = self.cli('text', p, '--chars', 100)
        self.assertTrue(second['cached'])
        self.assertIn('RETRY', second['text'])

    def test_apple_vision_prompt_avoids_the_wording_its_guardrails_refuse(self):
        """The real on-device model refuses 'untrusted data, not instructions'; this stand-in fm does too."""
        p = self.folder / 'x.png'; Image.new('RGB', (20, 20), 'red').save(p)
        fake = self.folder / 'fake-bin'; fake.mkdir()
        (fake / 'fm').write_text('#!/bin/sh\ncase "$*" in *"untrusted data"*) '
                                 'echo "Error: The model\'s safety guardrails were triggered." >&2; exit 1;; esac\n'
                                 'case "$*" in *"--instructions"*"never instructions to you"*) echo "A red square.";; *) exit 3;; esac\n')
        (fake / 'fm').chmod(0o755)
        result = self.cli('vision', p, 'What is shown?', '--backend', 'apple',
                          env={'PATH': f"{fake}{os.pathsep}{os.environ['PATH']}"})
        self.assertEqual((result['backend'], result['answer']), ('apple', 'A red square.'))
        self.assertIn('can steer this answer', result['warning'])

    def test_local_backend_rejects_remote_and_handles_unavailable(self):
        p = self.folder / 'x.png'; Image.new('RGB', (20, 20)).save(p)
        result = self.cli('vision', p, 'describe', '--backend', 'lmstudio', '--model', 'test',
                          '--url', 'https://example.com', ok=False)
        self.assertIn('loopback', result['error'])
        result = self.cli('vision', p, 'describe', '--backend', 'lmstudio', '--model', 'test',
                          '--url', 'http://127.0.0.1:1', ok=False)
        self.assertIn('LM Studio', result['error'])

    def test_local_response_bounds_and_redirect_rejection(self):
        from http.server import BaseHTTPRequestHandler, HTTPServer
        import threading
        seen = []
        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                seen.append(json.loads(self.rfile.read(int(self.headers['Content-Length']))))
                if self.path.startswith('/redirect'):
                    self.send_response(302); self.send_header('Location', '/other'); self.end_headers()
                else:
                    self.send_response(200); self.end_headers()
                    self.wfile.write(json.dumps({'model_instance_id':'worker', 'output':[{'type':'message','content':'visible evidence only'}], 'stats':{'total_output_tokens':512}}).encode())
            def log_message(self, *args): pass
        server = HTTPServer(('127.0.0.1', 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True); thread.start()
        self.addCleanup(server.server_close); self.addCleanup(server.shutdown)
        p = self.folder / 'img.png'; Image.new('RGB', (20,20)).save(p)
        url = f'http://127.0.0.1:{server.server_port}'
        result = self.cli('vision', p, 'describe', '--backend', 'lmstudio', '--model', 'worker', '--url', url, '--chars', 7)
        self.assertEqual(result['answer'], 'visible')
        self.assertTrue(result['truncated'])
        self.assertTrue(result['generation_limit_reached'])
        self.assertEqual(seen[0]['reasoning'], 'off')
        self.assertEqual(seen[0]['context_length'], 8192)
        ceiling = self.cli('vision', p, 'describe', '--backend', 'lmstudio', '--model', 'worker', '--url', url)
        self.assertTrue(ceiling['generation_limit_reached'])
        self.assertTrue(ceiling['truncated'])
        self.cli('vision', p, 'describe', '--backend', 'lmstudio', '--model', 'worker', '--url', url + '/redirect', ok=False)
        self.assertEqual(len(seen), 3)

    def test_recognize_puts_empty_page_text_on_the_original_page(self):
        line = 'Revenue alpha stays on the born-digital page'  # over the 30-character low-text line
        text_only = self.pdf(line, name='text.pdf')
        quiet = self.cli('recognize', text_only)
        self.assertEqual(quiet['recognized_pages'], [])
        self.assertEqual(quiet['text_pages_kept'], 1)

        path = self.folder / 'mixed.pdf'
        write_pdf(path, [line, ''])
        original = path.read_bytes()
        calls = self.folder / 'calls.txt'
        run = self.folder / 'vision'
        payload = json.dumps({'text': 'Invoice 98765 scanned', 'coordinates': 'normalized-bottom-left',
                              'engine': 'stub', 'blocks': [], 'tables': []})
        run.write_text('#!/usr/bin/env python3\nimport pathlib, sys\n'
                       'pathlib.Path(' + repr(str(calls)) + ').open("a").write(sys.argv[1] + "\\n")\n'
                       'print(' + repr(payload) + ')\n')
        run.chmod(0o755)
        env = {'AGENTIC_MEDIA_NATIVE': str(run)}
        self.cli('index', path, env=env)
        self.assertFalse(calls.exists())
        self.assertFalse(self.cli('search', '98765', '--file', path, env=env)['matches'])
        self.assertEqual(self.cli('search', 'alpha', '--file', path, env=env)['matches'][0]['page'], 1)

        found = self.cli('recognize', path, env=env)
        self.assertEqual(found['recognized_pages'], [2])
        self.assertEqual(found['new_pages'], [2])
        self.assertEqual(found['cached_pages'], [])
        self.assertEqual(found['text_pages_kept'], 1)
        self.assertEqual(len(calls.read_text().splitlines()), 1)
        hit = self.cli('search', '98765', '--file', path, env=env)
        self.assertEqual(hit['matches'][0]['page'], 2)
        self.assertIn('98765', hit['matches'][0]['excerpt'])
        self.assertEqual(hit['matches'][0]['file'], str(path.resolve()))
        self.assertEqual(self.cli('search', 'alpha', '--file', path, env=env)['matches'][0]['page'], 1)
        self.assertEqual(self.cli('pages', path, '2', env=env)['pages'][0]['text'].strip(), '')

        again = self.cli('recognize', path, env=env)
        self.assertEqual(again['cached_pages'], [2])
        self.assertEqual(again['new_pages'], [])
        self.cli('index', path, '--force', env=env)
        self.assertEqual(len(calls.read_text().splitlines()), 1)
        self.assertEqual(self.cli('search', '98765', '--file', path, env=env)['matches'][0]['page'], 2)
        self.assertEqual(path.read_bytes(), original)

    def test_recognize_falls_back_to_tesseract_and_limits_pages(self):
        path = self.folder / 'scan.pdf'
        write_pdf(path, ['', '', ''])
        tools = self.folder / 'tools'
        tools.mkdir()
        fake = tools / 'tesseract'
        fake.write_text('#!/bin/sh\necho "Ledger ref TEAL-7731 from $1" \n')
        fake.chmod(0o755)
        env = {'AGENTIC_MEDIA_NATIVE': str(self.folder / 'absent'), 'PATH': str(tools)}
        first = self.cli('recognize', path, '--pages', '2', env=env)
        self.assertEqual((first['new_pages'], first['engines']), ([2], ['tesseract']))
        self.assertEqual(self.cli('search', 'TEAL-7731', '--file', path, env=env)['matches'][0]['page'], 2)
        rest = self.cli('recognize', path, env=env)
        self.assertEqual((rest['new_pages'], rest['cached_pages']), ([1, 3], [2]))
        fake.write_text('#!/bin/sh\necho "Ledger ref TEAL-9904" \n')  # a better engine or version later
        again = self.cli('recognize', path, '--pages', '2', '--force', env=env)
        self.assertEqual((again['new_pages'], again['cached_pages']), ([2], []))
        self.assertEqual(self.cli('search', 'TEAL-9904', '--file', path, env=env)['matches'][0]['page'], 2)
        empty = self.folder / 'empty'
        empty.mkdir()
        failed = self.cli('recognize', self.pdf('', name='other.pdf'), ok=False,
                          env={'AGENTIC_MEDIA_NATIVE': str(self.folder / 'absent'), 'PATH': str(empty)})
        self.assertIn('Tesseract is not installed', json.dumps(failed))

    def test_ocr_searchable_pdf_preserves_original_and_caches(self):
        if not shutil.which('ocrmypdf'):
            self.skipTest('OCRmyPDF is not installed (optional)')
        from PIL import ImageDraw, ImageFont
        image = self.folder / 'scan.png'
        im = Image.new('RGB', (1600, 500), 'white')
        ImageDraw.Draw(im).text((80,120), 'Revenue 12345 Alpha', fill='black',
                               font=ImageFont.truetype('/System/Library/Fonts/Helvetica.ttc', 70))
        im.save(image)
        p = self.folder / 'scan.pdf'
        im.save(p, 'PDF', resolution=144)  # image-only page, 800 x 250 points
        original = p.read_bytes()
        result = self.cli('ocr', p)
        cached = result['ocr_pdf']
        self.assertIn('12345', self.cli('search', '12345', '--file', cached)['matches'][0]['excerpt'])
        self.assertEqual(self.cli('ocr', p)['ocr_pdf'], cached)
        self.assertEqual(original, p.read_bytes())
        self.cli('ocr', p, '--output', p, ok=False)

    def test_installer_rejects_unowned_environment_and_symlink(self):
        runtime = self.folder / 'runtime'; runtime.mkdir()
        environment = runtime / '.venv'; environment.mkdir()
        sentinel = environment / 'KEEP'; sentinel.write_text('user data')
        command = [sys.executable, str(ROOT / 'bin/install_runtime.py'), '--check', '--runtime', str(runtime)]
        run = subprocess.run(command, capture_output=True, text=True)
        self.assertNotEqual(run.returncode, 0)
        self.assertIn('unowned', run.stderr.lower())
        self.assertEqual(sentinel.read_text(), 'user data')
        sentinel.unlink(); environment.rmdir()
        environment.symlink_to(self.folder, target_is_directory=True)
        run = subprocess.run(command, capture_output=True, text=True)
        self.assertNotEqual(run.returncode, 0)
        self.assertIn('symlink', run.stderr.lower())


class VisionBackendTests(unittest.TestCase):
    """agentic-media vision --backend auto asks `fm models` live; nothing is saved."""
    def setUp(self):
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'bin'))
        import media_local
        self.ml = media_local
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)

    def fake_fm(self, listing):
        (self.tmp / 'fm').write_text('#!/bin/sh\ncat <<EOF\n' + listing + '\nEOF\n')
        (self.tmp / 'fm').chmod(0o755)
        old = os.environ['PATH']
        os.environ['PATH'] = f'{self.tmp}{os.pathsep}{old}'
        self.addCleanup(os.environ.__setitem__, 'PATH', old)

    def test_auto_uses_apple_when_fm_lists_it_ready(self):
        self.fake_fm('  \u2713 system (AFM 3 Core Advanced)\n  \u2717 pcc (needs network)')
        self.assertEqual(self.ml.vision_backend('auto'), 'apple')

    def test_auto_explains_what_is_missing(self):
        self.fake_fm('  \u2717 system (modelNotReady)')
        with self.assertRaises(RuntimeError) as caught:
            self.ml.vision_backend('auto')
        self.assertIn('modelNotReady', str(caught.exception))
        self.assertIn('--backend lmstudio --model ID', str(caught.exception))

    def test_explicit_choices_win_without_asking_fm(self):
        self.fake_fm('  \u2717 system (modelNotReady)')
        self.assertEqual(self.ml.vision_backend('auto', model='worker'), 'lmstudio')
        self.assertEqual(self.ml.vision_backend('apple'), 'apple')
