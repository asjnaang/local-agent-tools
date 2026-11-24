import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
UI = ROOT / 'bin' / 'setup_ui.py'


class SetupUiTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.home = Path(self.temp.name).resolve()

    def run_ui(self, *args, data):
        env = {**os.environ, 'HOME': str(self.home), 'NO_COLOR': '1'}
        result = subprocess.run([sys.executable, str(UI), *args], input=json.dumps(data, indent=2),
                                capture_output=True, text=True, env=env, check=True)
        return result.stdout

    def rules_plan(self, applied):
        return {'applied': applied, 'files': [
            {'file': str(self.home / '.claude/CLAUDE.md'), 'harnesses': ['claude'], 'action': 'append',
             **({'backup': str(self.home / '.claude/CLAUDE.md.bak')} if applied else {})},
            {'file': str(self.home / '.codex/AGENTS.md'), 'harnesses': ['codex'], 'action': 'preview-append'},
        ]}

    def test_rules_preview_is_plain_language_with_home_shortened(self):
        out = self.run_ui('rules', data=self.rules_plan(False))
        self.assertIn('~/.claude/CLAUDE.md  (Claude Code)', out)
        self.assertIn('will add the note', out)
        self.assertIn('shared file, left alone unless you agree below', out)
        self.assertNotIn(str(self.home), out)
        self.assertNotIn('{', out)

    def test_rules_applied_reports_backup_and_skipped_shared_file(self):
        out = self.run_ui('rules', data=self.rules_plan(True))
        self.assertIn('note added (backup: ~/.claude/CLAUDE.md.bak)', out)
        self.assertIn('shared file, left alone\n', out)

    def test_rules_count_separates_direct_and_shared(self):
        self.assertEqual(self.run_ui('rules-count', 'direct', data=self.rules_plan(False)).strip(), '1')
        self.assertEqual(self.run_ui('rules-count', 'linked', data=self.rules_plan(False)).strip(), '1')

    def test_install_summary_replaces_json(self):
        out = self.run_ui('installed', data={
            'installed': str(self.home / '.local/bin/agentic-media'), 'skills_dir': str(self.home / '.agents/skills'),
            'skills': ['a', 'b'], 'ocr': False})
        self.assertIn('Tools installed: commands in ~/.local/bin, 2 skills in ~/.agents/skills.', out)
        self.assertIn('OCR): not available on this Mac', out)

    def test_unknown_output_is_shown_unchanged(self):
        env = {**os.environ, 'NO_COLOR': '1'}
        result = subprocess.run([sys.executable, str(UI), 'installed'], input='plain error text\n',
                                capture_output=True, text=True, env=env, check=True)
        self.assertEqual(result.stdout, 'plain error text\n')


if __name__ == '__main__':
    unittest.main()
