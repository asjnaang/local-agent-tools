"""Uninstall removes only what setup owns, including files from an interrupted install."""
import hashlib
import json
import os
import shlex
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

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
            out = subprocess.run([sys.executable, str(ROOT / 'bin/uninstall.py'), '--json'], env=env,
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

    def test_read_guard_hook_is_removed_so_claude_does_not_call_a_deleted_command(self):
        with tempfile.TemporaryDirectory() as temp:
            home = Path(temp)
            (home / '.claude').mkdir()
            settings = home / '.claude/settings.json'
            settings.write_text(json.dumps({'theme': 'dark', 'hooks': {'PreToolUse': [
                {'matcher': '^Read$', 'hooks': [{'type': 'command', 'command': str(home / '.local/bin/agentic-guard')}]},
                {'matcher': 'Bash', 'hooks': [{'type': 'command', 'command': 'mine'}]}]}}))
            env = {k: v for k, v in os.environ.items() if not k.startswith(('AGENTIC_', 'CODEX_HOME', 'GROK_HOME'))}
            env['HOME'] = str(home)
            out = subprocess.run([sys.executable, str(ROOT / 'bin/uninstall.py'), '--json'], env=env,
                                 capture_output=True, text=True, timeout=60)
            self.assertEqual(out.returncode, 0, out.stderr)
            self.assertEqual(json.loads(out.stdout)['read_guard'], 'removed')
            self.assertEqual(json.loads(settings.read_text()), {'theme': 'dark', 'hooks': {'PreToolUse': [
                {'matcher': 'Bash', 'hooks': [{'type': 'command', 'command': 'mine'}]}]}})

    def test_it_says_in_words_what_it_removed_and_what_it_kept(self):
        with tempfile.TemporaryDirectory() as temp:
            home = Path(temp).resolve()
            runtime, tool, mine = home / '.local/share/agentic-media', home / '.local/bin/agentic-run', home / '.local/bin/mine'
            (runtime / '.venv').mkdir(parents=True)
            (runtime / 'rendered').mkdir()
            tool.parent.mkdir(parents=True)
            tool.write_bytes(b'installed')
            mine.write_bytes(b'edited since')
            (runtime / 'installed-files.json').write_text(json.dumps({
                str(tool): digest(b'installed'), str(mine): digest(b'as installed')}))
            env = {k: v for k, v in os.environ.items() if not k.startswith(('AGENTIC_', 'CODEX_HOME', 'GROK_HOME'))}
            env['HOME'] = str(home)

            def setup(*args):
                out = subprocess.run(['bash', str(ROOT / 'install.sh'), '--uninstall', *args], env=env,
                                     capture_output=True, text=True, timeout=60)
                self.assertEqual(out.returncode, 0, out.stderr)
                return out.stdout
            shown = setup('--dry-run')
            self.assertEqual(shown.splitlines()[0], 'Would remove local-agent-tools: 2 files and 1 Python environment.')
            self.assertIn('Nothing has changed yet.', shown)
            self.assertTrue(tool.exists())
            self.assertFalse(json.loads(setup('--dry-run', '--json'))['applied'])

            shown = setup()
            self.assertRegex(shown.splitlines()[0], r'^Removed local-agent-tools: 2 files and 1 Python environment\.'
                             r' To install it again: \S+/install\.sh$')
            self.assertIn('Kept, because you edited them: ~/.local/bin/mine\n', shown)
            self.assertIn('Kept your own data: ~/.local/share/agentic-media/rendered\n', shown)
            self.assertNotIn('{', shown)
            self.assertNotIn(str(home), shown)
            self.assertFalse(tool.exists())
            self.assertEqual(setup().splitlines()[0], 'Nothing to remove: local-agent-tools is not installed here.')

    def test_a_shared_rules_file_is_named_when_its_note_stays(self):
        sys.path.insert(0, str(ROOT / 'bin'))
        import uninstall
        steps = {'delete': ['a'], 'journals': [], 'remove_dirs': [], 'keep_edited': [], 'keep_data': [], 'login_agent': None,
                 'searxng': '/x', 'guard': {'action': 'removed'}, 'rules': [
                     {'action': 'remove', 'file': '/r/one'}, {'action': 'preview-remove', 'file': '/r/two'},
                     {'action': 'skip', 'file': '/r/three', 'reason': 'block edited by hand; remove it yourself'}]}
        first, *rest = uninstall.sentences(steps, True)
        self.assertIn('1 file, the note in 1 agent instructions file, the read guard and local web search.', first)
        self.assertEqual(rest, ['Kept the note in /r/two, a shared file; --include-linked removes it there too.',
                                'Kept the note in /r/three: block edited by hand; remove it yourself'])

    def test_the_way_back_is_a_command_also_with_a_space_in_the_path(self):
        sys.path.insert(0, str(ROOT / 'bin'))
        import uninstall
        steps = {'delete': ['a'], 'journals': [], 'remove_dirs': [], 'keep_edited': [], 'keep_data': [], 'login_agent': None,
                 'searxng': None, 'guard': {'action': 'none'}, 'rules': []}
        with tempfile.TemporaryDirectory(prefix='my tools ') as temp, patch.object(uninstall, 'ROOT', Path(temp)):
            Path(temp, 'install.sh').touch()
            [line] = uninstall.sentences(steps, True)
            self.assertEqual(shlex.split(line.partition('install it again: ')[2]), [str(Path(temp, 'install.sh'))])

    def test_file_edited_after_planning_is_kept(self):
        import importlib.util
        with tempfile.TemporaryDirectory() as temp:
            home = Path(temp)
            runtime = home / '.local/share/agentic-media'
            runtime.mkdir(parents=True)
            tool = home / '.local/bin/agentic-run'
            tool.parent.mkdir(parents=True)
            tool.write_bytes(b'installed bytes')
            (runtime / 'installed-files.json').write_text(json.dumps({str(tool): digest(b'installed bytes')}))
            env = {k: v for k, v in os.environ.items() if not k.startswith(('AGENTIC_', 'CODEX_HOME', 'GROK_HOME'))}
            env['HOME'] = str(home)
            with patch.dict(os.environ, env, clear=True):
                spec = importlib.util.spec_from_file_location('uninstall_race', ROOT / 'bin/uninstall.py')
                module = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(module)
                steps = module.plan()
                self.assertIn(str(tool), steps['delete'])
                tool.write_bytes(b'saved by an editor after the plan')
                module.apply(steps)
            self.assertEqual(tool.read_bytes(), b'saved by an editor after the plan')
            self.assertIn(str(tool), steps['keep_edited'])
            self.assertNotIn(str(tool), steps['delete'])


if __name__ == '__main__':
    unittest.main()
