"""Installs, repairs and uninstalls never run at the same time."""
import importlib.util
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location('install_lock', ROOT / 'bin/install_lock.py')
HOLD = ("import sys, time; sys.path.insert(0, sys.argv[1]); import install_lock\n"
        "with install_lock.held():\n    print('held', flush=True); time.sleep(float(sys.argv[2]))\n")


class InstallLockTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        self.env = {**os.environ, 'HOME': str(self.home)}
        self.module = importlib.util.module_from_spec(SPEC)
        SPEC.loader.exec_module(self.module)

    def hold(self, seconds):
        child = subprocess.Popen([sys.executable, '-c', HOLD, str(ROOT / 'bin'), str(seconds)], env=self.env,
                                 stdout=subprocess.PIPE, text=True)
        self.addCleanup(child.stdout.close)
        self.addCleanup(child.wait)
        self.addCleanup(child.kill)  # cleanups run last-first: stop it, reap it, close its pipe
        self.assertEqual(child.stdout.readline().strip(), 'held')
        return child

    def test_second_writer_is_refused_and_changes_nothing(self):
        self.hold(5)
        with patch.dict(os.environ, {'HOME': str(self.home)}):
            with self.assertRaisesRegex(SystemExit, 'nothing was changed'):
                with self.module.held():
                    self.fail('ran while another install held the lock')

    def test_waiting_writer_runs_once_the_holder_finishes(self):
        self.hold(1)
        with patch.dict(os.environ, {'HOME': str(self.home)}):
            with self.module.held(wait=10):
                pass

    def test_read_only_checks_do_not_wait_for_the_lock(self):
        self.hold(5)
        with patch.dict(os.environ, {'HOME': str(self.home)}):
            self.assertEqual(self.module.run_locked(lambda: 'checked', ['--check']), 'checked')

    def test_uninstall_stops_the_health_check_first_then_refuses_while_an_install_runs(self):
        import hashlib
        import json
        tool = self.home / '.local/bin/agentic-media'
        tool.parent.mkdir(parents=True)
        tool.write_bytes(b'launcher')
        runtime = self.home / '.local/share/agentic-media'
        runtime.mkdir(parents=True)
        (runtime / 'installed-files.json').write_text(json.dumps({str(tool): hashlib.sha256(b'launcher').hexdigest()}))
        self.hold(10)
        order = []
        clean = {k: v for k, v in os.environ.items() if not k.startswith(('AGENTIC_', 'CODEX_HOME', 'GROK_HOME'))}
        with patch.dict(os.environ, {**clean, 'HOME': str(self.home)}, clear=True):
            spec = importlib.util.spec_from_file_location('uninstall', ROOT / 'bin/uninstall.py')
            uninstall = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(uninstall)
            sys.modules['install_lock'] = self.module
            self.addCleanup(sys.modules.pop, 'install_lock', None)
            real_held = self.module.held
            with patch.object(uninstall, 'stop_login_agent', side_effect=lambda: order.append('stop')), \
                    patch.object(self.module, 'held', side_effect=lambda wait=0: order.append('lock') or real_held(0)), \
                    patch.object(sys, 'argv', ['uninstall.py']):
                with self.assertRaisesRegex(SystemExit, 'nothing was changed'):
                    uninstall.main()
        self.assertEqual(order, ['stop', 'lock'])
        self.assertTrue(tool.exists())
        self.assertTrue((runtime / 'installed-files.json').exists())

if __name__ == '__main__':
    unittest.main()
