"""agentic-ready reports problems, stays silent when told to, and reuses a fresh status."""
import json
import os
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
        return subprocess.run([sys.executable, str(SCRIPT), *args], capture_output=True, text=True,
                              env={**os.environ, 'HOME': str(self.home)}, timeout=60)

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


if __name__ == '__main__':
    unittest.main()
