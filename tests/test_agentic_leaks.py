import importlib.util
import re
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('agentic_leaks', ROOT / 'bin/agentic_leaks.py')
leaks = importlib.util.module_from_spec(spec)
spec.loader.exec_module(leaks)
FAKE = [('serial number', r'(?<![\w-])ABC123XYZ(?![\w-])')]


def repo(tmp):
    subprocess.run(['git', 'init', '-q', str(tmp)], check=True)
    subprocess.run(['git', '-C', str(tmp), 'config', 'user.email', 'x@users.noreply.github.com'], check=True)
    subprocess.run(['git', '-C', str(tmp), 'config', 'user.name', 'x'], check=True)
    return tmp


def in_repo(tmp, *args):
    with patch.object(leaks, 'machine_terms', return_value=FAKE), patch.object(leaks, 'private_terms', return_value=['Mallory']):
        cwd = Path.cwd()
        try:
            import os
            os.chdir(tmp)
            return leaks.main(list(args))
        finally:
            os.chdir(cwd)


class AgenticLeaks(unittest.TestCase):
    def test_machine_terms_cover_this_machine_without_common_words(self):
        labels = dict(leaks.machine_terms())
        self.assertIn('home folder', labels)
        for rx in labels.values():
            self.assertNotRegex('user admin root box', rx)

    def test_any_repo_staged_leaks_are_blocked_and_clean_changes_pass(self):
        with tempfile.TemporaryDirectory() as tmp:
            r = repo(Path(tmp))
            (r / 'ok.md').write_text('Run it from ~/project.\n')
            subprocess.run(['git', '-C', tmp, 'add', 'ok.md'], check=True)
            self.assertEqual(in_repo(r), 0)
            (r / 'notes.md').write_text('Built on ABC123XYZ for Mallory, see /' + 'Users/someone/x\n')
            (r / 'temp').mkdir()
            (r / 'temp/run.jsonl').write_text('{}\n')
            (r / 'shot.png').write_bytes(b'\x89PNG\0\0binary')
            subprocess.run(['git', '-C', tmp, 'add', '-f', 'notes.md', 'temp/run.jsonl', 'shot.png'], check=True)
            self.assertEqual(in_repo(r), 1)

    def test_allowed_binary_folder_and_message_check(self):
        with tempfile.TemporaryDirectory() as tmp:
            r = repo(Path(tmp))
            (r / 'fixtures').mkdir()
            (r / 'fixtures/a.png').write_bytes(b'\x89PNG\0\0')
            subprocess.run(['git', '-C', tmp, 'config', '--add', 'agentic-leaks.allow', 'fixtures'], check=True)
            subprocess.run(['git', '-C', tmp, 'add', 'fixtures/a.png'], check=True)
            self.assertEqual(in_repo(r), 0)
            msg = r / 'msg.txt'
            msg.write_text('Fix guard\n\nMeasured on ABC123XYZ\n# comment lines are ignored ABC123XYZ\n')
            self.assertEqual(in_repo(r, '--message', str(msg)), 1)
            msg.write_text('Fix guard\n# ABC123XYZ only in a comment\n')
            self.assertEqual(in_repo(r, '--message', str(msg)), 0)

    def test_history_finds_a_leak_in_an_old_commit(self):
        with tempfile.TemporaryDirectory() as tmp:
            r = repo(Path(tmp))
            (r / 'a.md').write_text('owner Mallory\n')
            subprocess.run(['git', '-C', tmp, 'add', 'a.md'], check=True)
            subprocess.run(['git', '-C', tmp, 'commit', '-qm', 'add'], check=True)
            (r / 'a.md').write_text('owner: the owner\n')
            subprocess.run(['git', '-C', tmp, 'commit', '-qam', 'scrub'], check=True)
            self.assertEqual(in_repo(r, '--files'), 0)
            self.assertEqual(in_repo(r, '--history'), 1)

    def test_a_private_commit_email_is_blocked_before_commit_and_found_in_history(self):
        with tempfile.TemporaryDirectory() as tmp:
            r = repo(Path(tmp))
            (r / 'a.md').write_text('clean\n')
            subprocess.run(['git', '-C', tmp, 'add', 'a.md'], check=True)
            self.assertEqual(in_repo(r), 0)  # noreply identity passes
            subprocess.run(['git', '-C', tmp, 'config', 'user.name', 'Mallory'], check=True)
            self.assertEqual(in_repo(r), 0)  # the author name is not scanned, only the email
            subprocess.run(['git', '-C', tmp, 'config', 'user.email', 'someone' + '@mail.test'], check=True)
            self.assertEqual(in_repo(r), 1)  # the commit would carry a private email
            subprocess.run(['git', '-C', tmp, 'commit', '-qm', 'add'], check=True)
            self.assertEqual(in_repo(r, '--files'), 0)
            self.assertEqual(in_repo(r, '--history'), 1)

    def test_hooks_install_once_and_never_overwrite_foreign_hooks(self):
        with tempfile.TemporaryDirectory() as tmp:
            r = repo(Path(tmp))
            (r / '.git/hooks/pre-commit').write_text('#!/bin/sh\necho mine\n')
            self.assertEqual(in_repo(r, 'install-hooks'), 0)
            self.assertEqual((r / '.git/hooks/pre-commit').read_text(), '#!/bin/sh\necho mine\n')
            self.assertIn(leaks.MARKER, (r / '.git/hooks/commit-msg').read_text())
            self.assertEqual(in_repo(r, 'uninstall-hooks'), 0)
            self.assertFalse((r / '.git/hooks/commit-msg').exists())

    def test_ignoreline_allows_required_lines_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            r = repo(Path(tmp))
            (r / 'log.md').write_text('- Where: notes · ABC123XYZ · branch main\nBuilt on ABC123XYZ\n')
            subprocess.run(['git', '-C', tmp, 'add', 'log.md'], check=True)
            subprocess.run(['git', '-C', tmp, 'config', '--add', 'agentic-leaks.ignoreline', '^- ?Where: '], check=True)
            self.assertEqual(in_repo(r), 1)  # the second line still leaks
            (r / 'log.md').write_text('- Where: notes · ABC123XYZ · branch main\nBuilt on the build Mac\n')
            subprocess.run(['git', '-C', tmp, 'add', 'log.md'], check=True)
            self.assertEqual(in_repo(r), 0)

    def test_allowterm_is_per_repo_and_generic_accounts_are_not_home_paths(self):
        with tempfile.TemporaryDirectory() as tmp:
            r = repo(Path(tmp))
            (r / 'a.md').write_text('Mallory runs /home/box/bin and /home/runner/work in CI\n')
            subprocess.run(['git', '-C', tmp, 'add', 'a.md'], check=True)
            self.assertEqual(in_repo(r), 1)  # Mallory is a private term
            subprocess.run(['git', '-C', tmp, 'config', '--add', 'agentic-leaks.allowterm', 'Mallory'], check=True)
            self.assertEqual(in_repo(r), 0)
        self.assertRegex('/home/' + 'alice/x', leaks.PATTERNS['home path'])
        self.assertNotRegex('/home/box/x /home/oai/.skills /Users/<owner>/x', leaks.PATTERNS['home path'])

    def test_current_api_key_families_are_tokens_and_near_misses_are_not(self):
        rx = re.compile(leaks.PATTERNS['token'])
        a, d = 'Ab3' * 40, 'x-_Y9' * 30  # key bodies built at run time: no key text sits in the repository
        keys = {
            'anthropic': 'sk-ant-' + 'api03-' + a[:91] + '-_AA',
            'anthropic admin': 'sk-ant-' + 'admin01-' + a[:93] + 'AA',
            'openai project': 'sk-' + 'proj-' + d[:74] + 'T3Blbk' + 'FJ' + d[:58],
            'openai service': 'sk-' + 'svcacct-' + a[:58] + 'T3Blbk' + 'FJ' + a[:74],
            'google': 'AI' + 'za' + d[:34] + '-',
            'stripe': 'sk' + '_live_' + a[:24],
            'stripe restricted': 'rk' + '_live_' + a[:99],
            'hugging face': 'hf' + '_' + 'abCD' * 8 + 'ef',
            'gitlab': 'gl' + 'pat-' + d[:20],
            'gitlab routable': 'gl' + 'pat-' + d[:40] + '.01' + 'a1b2c3d',
            'slack refresh': 'xo' + 'xe-1-' + 'AB12' * 36 + 'CD',
            'stripe prod': 'sk' + '_prod_' + a[:30],
            'slack config access': 'xo' + 'xe.xo' + 'xp-1-' + 'AB12' * 41,  # found by the older xoxp- rule
        }
        for name, key in keys.items():
            for text in (f'KEY="{key}"', f'{key}\n', f'{{"key": "{key}"}}', f'https://x.test/?k={key}&a=1',
                         f'export KEY={key}'):
                self.assertTrue(rx.search(text), f'{name} missed in {text[:20]}')
            short = {'openai project': 'sk-' + 'proj-' + d[:57] + 'T3Blbk' + 'FJ' + d[:58],
                     'openai service': 'sk-' + 'svcacct-' + a[:58] + 'T3Blbk' + 'FJ' + a[:57],
                     'stripe': 'sk' + '_live_' + a[:9], 'stripe restricted': 'rk' + '_live_' + a[:9],
                     'stripe prod': 'sk' + '_prod_' + a[:9],
                     'gitlab routable': 'gl' + 'pat-' + d[:40] + '.01' + 'a1b2c3'}.get(name, key[:-1])
            if name != 'slack config access':  # its xoxp- part is a Slack token at any length
                self.assertFalse(rx.search(f'KEY="{short}"'), f'{name} near miss matched')
        self.assertFalse(rx.search('see https://example.test/docs/hf_tokens and sk-ant-api03-REDACTED'))

    def test_outside_a_repo_exits_2(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(in_repo(Path(tmp)), 2)


if __name__ == '__main__':
    unittest.main()
