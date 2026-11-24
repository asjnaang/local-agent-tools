"""Uninstall removes only what setup owns, including files from an interrupted install."""
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def digest(data):
    return hashlib.sha256(data).hexdigest()


class UninstallTests(unittest.TestCase):
    def test_interrupted_install_is_cleaned_and_user_edits_kept(self):
        with tempfile.TemporaryDirectory() as temp:
            home = Path(temp)
            runtime = home / '.local/share/agentic-media'
            bindir = home / '.local/bin'
            (runtime / '.venv').mkdir(parents=True)
            bindir.mkdir(parents=True)
            old, new, edited = bindir / 'agentic-media', bindir / 'agentic-new', bindir / 'agentic-run'
            old.write_bytes(b'new launcher bytes')       # replaced just before the interruption
            new.write_bytes(b'brand new command')        # only in the pending journal
            edited.write_bytes(b'user changed this')     # matches neither journal
            (runtime / 'pages.sqlite3').write_bytes(b'cache')
            (runtime / 'installed-files.json').write_text(json.dumps({
                str(old): digest(b'old launcher bytes'), str(edited): digest(b'original'),
                str(runtime / '.venv'): digest(b'managed Python environment')}))
            (runtime / 'pending-files.json').write_text(json.dumps({
                str(old): digest(b'new launcher bytes'), str(new): digest(b'brand new command')}))
            env = {k: v for k, v in os.environ.items() if not k.startswith(('AGENTIC_', 'CODEX_HOME', 'GROK_HOME'))}
            env['HOME'] = str(home)
            out = subprocess.run([sys.executable, str(ROOT / 'bin/uninstall.py')], env=env,
                                 capture_output=True, text=True, timeout=60)
            self.assertEqual(out.returncode, 0, out.stderr)
            summary = json.loads(out.stdout)
            self.assertFalse(old.exists())
            self.assertFalse(new.exists())
            self.assertEqual(edited.read_bytes(), b'user changed this')
            self.assertIn(str(edited), summary['kept_edited_files'])
            self.assertFalse((runtime / '.venv').exists())
            self.assertFalse((runtime / 'installed-files.json').exists())
            self.assertFalse((runtime / 'pending-files.json').exists())
            self.assertEqual((runtime / 'pages.sqlite3').read_bytes(), b'cache')


if __name__ == '__main__':
    unittest.main()
