"""Claude Code plugin: manifests parse and the session-start hook speaks only when needed."""
import json
import os
import subprocess
import sys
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

    def test_offers_setup_when_tools_missing_once_a_week(self):
        self.assertIn('/local-agent-tools:setup', self.run_hook())
        self.assertEqual(self.run_hook(), '')
        stamp = self.tmp / 'data/setup-nudged'
        old = time.time() - 8 * 86400
        os.utime(stamp, (old, old))
        self.assertIn('/local-agent-tools:setup', self.run_hook())

    def test_the_optional_read_guard_is_no_problem_when_off(self):
        home = self.tmp / 'home'
        (home / '.claude').mkdir(parents=True)
        (home / '.claude/settings.json').write_text('{}')
        code = ("import sys, json, pathlib; sys.path.insert(0, sys.argv[1]); import agentic_ready as r\n"
                "r.HOME = pathlib.Path(sys.argv[2]); print(json.dumps([x for x in r.check() if 'guard' in x['item']]))")
        result = subprocess.run([sys.executable, '-c', code, str(ROOT / 'bin'), str(home)], capture_output=True, text=True,
                                env={**os.environ, 'HOME': str(home), 'AGENTIC_MEDIA_HOME': str(self.media)}, timeout=60)
        row, = json.loads(result.stdout)
        self.assertEqual((row['ok'], row['status']), (True, 'optional'))

    def test_a_configured_server_address_never_reaches_the_session(self):
        # agentic-ready's problem lines are added to the agent's context; a base URL can hold a user name and key.
        home = self.tmp / 'home'
        (home / 'Library/LaunchAgents').mkdir(parents=True)
        code = ("import sys, json, pathlib; sys.path.insert(0, sys.argv[1]); import agentic_ready as r; from unittest import mock\n"
                "r.HOME = pathlib.Path(sys.argv[2]); (r.HOME / f'Library/LaunchAgents/{r.SIDEKICK}.plist').write_text('x')\n"
                "(r.HOME / '.claude.json').write_text(json.dumps({'mcpServers': {'local-llm': {'env': "
                "{'MLX_BASE_URL': 'http://user:canary-key@127.0.0.1:8080/v1'}}}}))\n"
                "with mock.patch.object(r.urllib.request, 'urlopen'), mock.patch.object(r, 'sh', return_value=(0, '')):\n"
                "    print(json.dumps([x for x in r.check() if not x['ok']]))")
        result = subprocess.run([sys.executable, '-c', code, str(ROOT / 'bin'), str(home)], capture_output=True, text=True,
                                env={**os.environ, 'HOME': str(home), 'AGENTIC_MEDIA_HOME': str(self.media)}, timeout=60)
        self.assertIn('MCP base URL', result.stdout, result.stderr)
        self.assertNotIn('canary-key', result.stdout)

    def test_names_problems_without_their_details(self):
        # What the hook prints reaches the model: a detail can hold a private path, or an address from an older cache.
        said = self.run_hook('FAIL launchers: missing: agentic-run\\nFAIL local-llm MCP base URL: http://user:canary@host/v1 ends'
                             '\\nFAIL media runtime: /private-folder/x failed\\nagentic-ready: local tools degraded; run it')
        self.assertIn('launchers, local-llm MCP base URL, media runtime', said)
        self.assertIn('agentic-ready', said)
        for private in ('canary', 'private-folder', 'missing'):
            self.assertNotIn(private, said)

    def test_finds_tools_that_are_installed_but_not_on_path(self):
        local = self.tmp / '.local/bin'
        local.mkdir(parents=True)
        (local / 'agentic-ready').write_text('#!/bin/sh\n')
        (local / 'agentic-ready').chmod(0o755)
        self.assertNotIn(':setup', self.run_hook())
        # the installed command wins over one that an opened project put first on PATH
        self.assertNotIn('planted', self.run_hook('FAIL planted: x'))

    def test_nudges_checkup_once_a_week(self):
        self.assertIn('/local-agent-tools:checkup', self.run_hook(''))
        self.assertEqual(self.run_hook(''), '')

    def test_silent_after_a_recent_checkup(self):
        (self.src / 'temp/benchmarks/report.html').write_text('<html></html>')  # a benchmark run alone is no checkup
        self.assertIn('/local-agent-tools:checkup', self.run_hook(''))
        (self.src / 'temp/benchmarks/checkup-latest.json').write_text('{}')
        (self.tmp / 'data/checkup-nudged').unlink()  # past the weekly limit: only the checkup keeps it quiet
        self.assertEqual(self.run_hook(''), '')

    def test_old_checkup_nudges(self):
        report = self.src / 'temp/benchmarks/checkup-latest.json'
        report.write_text('{}')
        old = time.time() - 40 * 86400
        os.utime(report, (old, old))
        self.assertIn('/local-agent-tools:checkup', self.run_hook(''))


if __name__ == '__main__':
    unittest.main()
