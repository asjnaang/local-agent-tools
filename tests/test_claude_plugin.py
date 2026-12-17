"""Claude Code plugin: manifests parse and the session-start hook speaks only when needed."""
import json
import os
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PLUGIN = ROOT / 'plugin'
HOOK = PLUGIN / 'scripts/session-start.sh'


class ManifestTest(unittest.TestCase):
    def test_marketplace_points_at_the_plugin(self):
        market = json.loads((ROOT / '.claude-plugin/marketplace.json').read_text())
        plugin = json.loads((PLUGIN / '.claude-plugin/plugin.json').read_text())
        self.assertEqual(market['plugins'][0]['source'], './plugin')
        self.assertEqual(market['plugins'][0]['name'], plugin['name'])
        self.assertFalse(plugin['name'].startswith(('claude', 'anthropic')))

    def test_hook_and_skills_exist(self):
        hooks = json.loads((PLUGIN / 'hooks/hooks.json').read_text())
        command = hooks['hooks']['SessionStart'][0]['hooks'][0]['command']
        self.assertIn('scripts/session-start.sh', command)
        self.assertTrue(os.access(HOOK, os.X_OK))
        for name in ('setup', 'checkup'):
            text = (PLUGIN / 'skills' / name / 'SKILL.md').read_text()
            self.assertTrue(text.startswith('---\n'), name)

    def test_no_bin_folder(self):
        # A plugin bin/ goes on PATH and is refused by the claude.ai plugin directory.
        self.assertFalse((PLUGIN / 'bin').exists())


class HookTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.bin = self.tmp / 'bin'
        self.bin.mkdir()
        self.media = self.tmp / 'media'
        self.media.mkdir()
        self.src = self.tmp / 'src'
        (self.src / 'temp/benchmarks').mkdir(parents=True)
        (self.media / 'source-repo').write_text(str(self.src) + '\n')

    def run_hook(self, ready_output=None):
        if ready_output is not None:
            fake = self.bin / 'agentic-ready'
            fake.write_text('#!/bin/sh\nprintf "%s"\n' % ready_output)
            fake.chmod(0o755)
        env = {'PATH': f'{self.bin}:/usr/bin:/bin', 'HOME': str(self.tmp),
               'CLAUDE_PLUGIN_DATA': str(self.tmp / 'data'),
               'AGENTIC_MEDIA_HOME': str(self.media)}
        result = subprocess.run([str(HOOK)], capture_output=True, text=True, env=env, timeout=20)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout.strip()

    def test_offers_setup_when_tools_missing(self):
        self.assertIn('/local-agent-tools:setup', self.run_hook())

    def test_passes_on_problems(self):
        self.assertIn('skills stale', self.run_hook('skills stale'))

    def test_nudges_checkup_once_a_week(self):
        self.assertIn('/local-agent-tools:checkup', self.run_hook(''))
        self.assertEqual(self.run_hook(''), '')

    def test_silent_with_a_fresh_report(self):
        (self.src / 'temp/benchmarks/report.html').write_text('<html></html>')
        self.assertEqual(self.run_hook(''), '')

    def test_old_report_nudges(self):
        report = self.src / 'temp/benchmarks/report.html'
        report.write_text('<html></html>')
        old = time.time() - 40 * 86400
        os.utime(report, (old, old))
        self.assertIn('/local-agent-tools:checkup', self.run_hook(''))


if __name__ == '__main__':
    unittest.main()
