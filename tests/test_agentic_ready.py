"""agentic-ready reports problems, stays silent when told to, and reuses a fresh status."""
import json
import os
import shutil
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SCRIPT = Path(__file__).resolve().parents[1] / 'bin/agentic_ready.py'


class ReadyTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)

    def run_ready(self, *args):
        """A stand-in osascript first on PATH: a test must never post a real macOS notification."""
        fake = self.home / 'fake-bin'
        fake.mkdir(parents=True, exist_ok=True)
        (fake / 'osascript').write_text(f"#!/bin/sh\nprintf '%s\\n' \"$2\" >> \"{fake}/notified\"\n")
        (fake / 'osascript').chmod(0o755)
        return subprocess.run([sys.executable, str(SCRIPT), *args], capture_output=True, text=True,
                              env={**os.environ, 'HOME': str(self.home),
                                   'PATH': f"{fake}{os.pathsep}{os.environ['PATH']}"}, timeout=60)

    def test_empty_machine_fails_with_actionable_lines_and_saves_status(self):
        result = self.run_ready()
        self.assertEqual(result.returncode, 1)
        self.assertIn('FAIL launchers: missing: agentic-media', result.stdout)
        self.assertIn('run install.sh', result.stdout)
        status = json.loads((self.home / '.local/state/agentic-tools/ready.json').read_text())
        self.assertTrue(any(not row['ok'] for row in status['rows']))

    def test_quiet_prints_only_problems_and_cached_reuses_status(self):
        self.run_ready()
        state = self.home / '.local/state/agentic-tools/ready.json'
        status = json.loads(state.read_text())
        status['rows'] = [{'item': 'x', 'ok': True, 'detail': '', 'repair': None}]
        state.write_text(json.dumps(status))
        result = self.run_ready('--cached', '--quiet')
        self.assertEqual((result.returncode, result.stdout), (0, ''))  # healthy: zero tokens

    def test_core_json_reports_optional_features_without_counting_them_as_failures(self):
        result = self.run_ready('--core', '--json')
        self.assertEqual(result.returncode, 1)
        report = json.loads(result.stdout)
        rows = {row['item']: row for row in report['rows']}
        self.assertFalse(rows['launchers']['ok'])
        self.assertTrue(rows['native vision']['ok'])
        self.assertEqual(rows['native vision']['status'], 'unavailable')
        self.assertTrue(rows['on-device models']['ok'])
        self.assertEqual(rows['on-device models']['status'], 'optional')
        self.assertFalse((self.home / '.local/state/agentic-tools/ready.json').exists())

    def test_repair_never_installs_from_a_branch_other_than_main(self):
        src = self.home / 'repo'
        (src / 'bin').mkdir(parents=True)
        (src / 'bin/install_runtime.py').write_text('raise SystemExit("must not run")\n')
        git = ['git', '-C', str(src), '-c', 'user.name=t', '-c', 'user.email=t@t']
        subprocess.run(['git', '-C', str(src), 'init', '-q', '-b', 'feature'], check=True)
        subprocess.run(git + ['add', '.'], check=True)
        subprocess.run(git + ['commit', '-qm', 'x'], check=True)
        runtime = self.home / '.local/share/agentic-media'
        runtime.mkdir(parents=True)
        (runtime / 'installed-files.json').write_text('{}')
        (runtime / 'source-repo').write_text(str(src))
        result = self.run_ready('--repair')
        self.assertIn('reinstall skipped: repo is on feature, not main', result.stdout)

    def test_legacy_scheduled_check_cannot_repair_or_install_a_login_agent(self):
        result = self.run_ready('--repair', '--notify')
        self.assertEqual(result.returncode, 1)
        self.assertIn('problem(s); run agentic-ready', (self.home / 'fake-bin/notified').read_text())
        status = json.loads((self.home / '.local/state/agentic-tools/ready.json').read_text())
        self.assertEqual(status['repairs'], [])
        self.assertNotEqual(self.run_ready('install-agent').returncode, 0)
        self.assertFalse((self.home / 'Library/LaunchAgents').exists())

    @unittest.skipUnless(shutil.which('osacompile'), 'macOS only')
    def test_the_notification_script_compiles(self):
        """The stand-in keeps the suite from posting; osacompile checks the AppleScript without running it."""
        self.run_ready('--notify')
        script = (self.home / 'fake-bin/notified').read_text().strip()
        compiled = subprocess.run(['osacompile', '-e', script, '-o', str(self.home / 'notify.scpt')],
                                  capture_output=True, text=True, timeout=30)
        self.assertEqual(compiled.returncode, 0, compiled.stderr)


if __name__ == '__main__':
    unittest.main()
