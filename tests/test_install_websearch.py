import importlib.util
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('install_websearch', ROOT / 'bin/install_websearch.py')
install_websearch = importlib.util.module_from_spec(spec)
spec.loader.exec_module(install_websearch)


class InstallWebsearchTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: __import__('shutil').rmtree(self.tmp))
        self.home = self.tmp / 'agentic-searxng'
        patcher = patch.dict(os.environ, {'AGENTIC_SEARXNG_HOME': str(self.home)})
        patcher.start()
        self.addCleanup(patcher.stop)

    def main(self, *flags):
        commands = []

        def fake_run(*command, cwd=None):
            commands.append(command)

        def fake_env(venv, locks):
            commands.append(('build_env', *map(str, locks)))
        with patch.object(install_websearch, 'run', fake_run), \
                patch.object(install_websearch.python_floor, 'build_env', fake_env), \
                patch.object(install_websearch.shutil, 'which', return_value='/usr/bin/tool'), \
                patch.object(sys, 'argv', ['install_websearch', *flags]):
            install_websearch.main()
        return commands

    def test_check_changes_nothing_and_an_unowned_folder_is_refused(self):
        self.main('--check')
        self.assertFalse(self.home.exists())
        self.home.mkdir()
        (self.home / 'notes.txt').write_text('mine')
        with self.assertRaises(SystemExit) as raised:
            self.main()
        self.assertIn('was not made by this setup', str(raised.exception))
        self.assertEqual((self.home / 'notes.txt').read_text(), 'mine')

    def test_missing_uv_or_git_names_the_fix(self):
        with patch.object(install_websearch.shutil, 'which', return_value=None), \
                self.assertRaises(SystemExit) as raised:
            install_websearch.check(self.home)
        self.assertIn('brew install uv git', str(raised.exception))

    def test_install_pins_the_commit_listens_on_loopback_and_keeps_settings_edits(self):
        commands = self.main()
        self.assertIn(('git', 'fetch', '-q', '--depth', '1', install_websearch.REPO, install_websearch.COMMIT), commands)
        self.assertTrue(any(c[0] == 'build_env' and c[-1].endswith('requirements-searxng.lock') for c in commands))
        settings = (self.home / 'settings.yml').read_text()
        self.assertIn('bind_address: "127.0.0.1"', settings)
        self.assertIn('formats: [html, json]', settings)
        self.assertEqual(oct((self.home / 'settings.yml').stat().st_mode & 0o777), '0o600')
        self.assertTrue((self.home / 'bin/searxng_serve.py').is_file())
        self.assertEqual(json.loads((self.home / 'agentic-searxng.json').read_text())['state'], 'installed')
        (self.home / 'settings.yml').write_text(settings + '# my edit\n')
        self.main()  # a rerun is safe and keeps the edit (and the secret)
        self.assertTrue((self.home / 'settings.yml').read_text().endswith('# my edit\n'))


if __name__ == '__main__':
    unittest.main()
