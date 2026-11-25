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

    def test_large_text_needs_a_line_range_and_any_range_passes(self):
        big = self.write('big.py', 200_000)
        result = run(big)
        self.assertEqual(result.returncode, 2)
        self.assertIn('agentic-code symbol', result.stderr)
        self.assertIn('explicit offset and limit', result.stderr)  # the deliberate way through
        self.assertEqual(run(big, extra={'offset': 120, 'limit': 40}).returncode, 0)
        self.assertEqual(run(big, extra={'limit': 100_000}).returncode, 0)
        self.assertEqual(run(big, extra={'offset': 0}).returncode, 0)
        self.assertEqual(run(self.dir / 'missing.py').returncode, 0)

    def test_bad_payload_never_blocks(self):
        result = subprocess.run([sys.executable, str(GUARD)], input='not json', capture_output=True, text=True)
        self.assertEqual(result.returncode, 0)


if __name__ == '__main__':
    unittest.main()
