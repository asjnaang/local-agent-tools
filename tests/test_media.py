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
    if binary.exists():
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
