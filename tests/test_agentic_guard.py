"""The Read guard blocks whole PDFs and large images through the real hook entry point."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

GUARD = Path(__file__).resolve().parents[1] / 'bin/agentic_guard.py'


def run(path, tool='Read', extra=None, **env):
    event = json.dumps({'tool_name': tool, 'tool_input': {'file_path': str(path), **(extra or {})}})
    return subprocess.run([sys.executable, str(GUARD)], input=event, capture_output=True, text=True,
                          env={**os.environ, **env})


class GuardTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.dir = Path(temp.name)

    def write(self, name, size):
        path = self.dir / name
        path.write_bytes(b'0' * size)
        return path

    def test_pdf_is_blocked_with_the_local_route(self):
        result = run(self.write('a.pdf', 10))
        self.assertEqual(result.returncode, 2)
        self.assertIn('agentic-media index', result.stderr)

    def test_video_points_to_frames(self):
        result = run(self.write('demo.MOV', 10))
        self.assertEqual(result.returncode, 2)
        self.assertIn('agentic-media frames', result.stderr)
        self.assertIn('agentic-media search', result.stderr)

    def test_large_image_blocked_small_crop_allowed(self):
        self.assertEqual(run(self.write('big.PNG', 400_000)).returncode, 2)
        self.assertEqual(run(self.write('crop.png', 20_000)).returncode, 0)

    def test_other_tools_files_and_opt_out_pass(self):
        self.assertEqual(run(self.write('a.py', 2_000)).returncode, 0)
        self.assertEqual(run(self.write('b.pdf', 10), tool='Edit').returncode, 0)
        self.assertEqual(run(self.write('c.pdf', 10), AGENTIC_GUARD='off').returncode, 0)

    def test_large_text_needs_a_bounded_line_count(self):
        big = self.write('big.py', 200_000)
        result = run(big)
        self.assertEqual(result.returncode, 2)
        self.assertIn('agentic-code symbol', result.stderr)
        self.assertIn('60 lines', result.stderr)
        self.assertEqual(run(big, extra={'offset': 120, 'limit': 40}).returncode, 0)
        self.assertEqual(run(big, extra={'limit': 60}).returncode, 0)
        for extra in ({'limit': 61}, {'limit': 100_000}, {'offset': 0}, {'limit': 0},
                      {'limit': True}, {'limit': -1}):
            with self.subTest(extra=extra):
                self.assertEqual(run(big, extra=extra).returncode, 2)
        self.assertEqual(run(self.dir / 'missing.py').returncode, 0)

    def invoke_hook(self, event):
        return subprocess.run([sys.executable, str(GUARD)], input=json.dumps(event), cwd='/',
                              capture_output=True, text=True)

    def test_gemini_relative_file_uses_event_cwd_and_json_denial(self):
        self.write('large.txt', 200_000)
        event = {'hook_event_name': 'BeforeTool', 'tool_name': 'read_file', 'cwd': str(self.dir),
                 'tool_input': {'file_path': 'large.txt'}}
        result = self.invoke_hook(event)
        self.assertEqual(result.returncode, 0)
        denial = json.loads(result.stdout)
        self.assertEqual(denial['decision'], 'deny')
        self.assertIn('agentic-code outline', denial['reason'])
        event['tool_input']['limit'] = 40
        self.assertEqual(self.invoke_hook(event).stdout, '')

    def test_codex_plain_cat_blocks_bulky_files_and_preserves_bounded_reads(self):
        self.write('large file.txt', 200_000)
        self.write('small.txt', 40)
        event = {'hook_event_name': 'PreToolUse', 'tool_name': 'Bash', 'cwd': str(self.dir),
                 'tool_input': {}}
        for command, expected in [('cat -- "large file.txt"', 2), ('cat small.txt', 0),
                                  ('sed -n "1,40p" "large file.txt"', 0),
                                  ('cat "large file.txt" > copy.txt', 0)]:
            with self.subTest(command=command):
                event['tool_input']['command'] = command
                self.assertEqual(self.invoke_hook(event).returncode, expected)

    def test_codex_view_image_allows_a_crop(self):
        self.write('large.webp', 400_000)
        self.write('crop.webp', 20_000)
        for name, expected in [('large.webp', 2), ('crop.webp', 0)]:
            event = {'hook_event_name': 'PreToolUse', 'tool_name': 'view_image', 'cwd': str(self.dir),
                     'tool_input': {'path': name}}
            self.assertEqual(self.invoke_hook(event).returncode, expected)

    def test_first_bytes_decide_not_the_name(self):
        import gzip
        import zipfile
        cases = {'notes.txt': b'\x89PNG\r\n\x1a\n' + b'\0' * 40, 'scan.bin': b'%PDF-1.7\n',
                 'photo.dat': b'\xff\xd8\xff\xe0' + b'\0' * 20, 'log.txt': gzip.compress(b'hello'),
                 'blob': b'abc\0def', 'bundle.txt': b'PK\x03\x04rest'}
        for name, data in cases.items():
            with self.subTest(name=name):
                (self.dir / name).write_bytes(data)
                result = run(self.dir / name)
                self.assertEqual(result.returncode, 2)
        self.assertIn('PNG image', run(self.dir / 'notes.txt').stderr)
        self.assertIn('agentic-media index', run(self.dir / 'scan.bin').stderr)
        self.assertIn('gzip -dc', run(self.dir / 'log.txt').stderr)

    def test_office_file_points_to_search(self):
        import zipfile
        path = self.dir / 'report.docx'
        with zipfile.ZipFile(path, 'w') as z:
            z.writestr('word/document.xml', '<w:document/>')
        result = run(path)
        self.assertEqual(result.returncode, 2)
        self.assertIn('Word', result.stderr)
        self.assertIn('agentic-media search', result.stderr)

    def test_text_that_looks_odd_still_passes(self):
        for name, data in {'utf16.txt': '\ufeffhello'.encode('utf-16'), 'emoji.md': 'caf\u00e9 \u2713'.encode(),
                           'empty.txt': b'', 'nb.ipynb': b'{"cells": []}'}.items():
            with self.subTest(name=name):
                (self.dir / name).write_bytes(data)
                self.assertEqual(run(self.dir / name).returncode, 0)

    def test_bad_payload_never_blocks(self):
        result = subprocess.run([sys.executable, str(GUARD)], input='not json', capture_output=True, text=True)
        self.assertEqual(result.returncode, 0)


if __name__ == '__main__':
    unittest.main()
