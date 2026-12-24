"""Rehearse the publish gate in throwaway repositories (no network)."""
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
NOREPLY = '1+someone@users.noreply.github.com'


class PrePublishTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.repo = Path(temp.name) / 'public'
        (self.repo / 'scripts').mkdir(parents=True)
        (self.repo / 'tests').mkdir()
        (self.repo / 'bin').mkdir()
        shutil.copy(ROOT / 'bin/agentic_leaks.py', self.repo / 'bin')  # the hygiene rules live here
        shutil.copy(ROOT / 'scripts/pre_publish_check.py', self.repo / 'scripts')
        shutil.copy(ROOT / 'tests/test_public_hygiene.py', self.repo / 'tests')
        self.env = {**os.environ, 'PRIVATE_TERMS_FILE': str(Path(temp.name) / 'terms'),
                    'GIT_CONFIG_GLOBAL': '/dev/null', 'GIT_CONFIG_SYSTEM': '/dev/null'}
        (Path(temp.name) / 'terms').write_text('secret-project-name\n')
        self.git('init', '-q', '-b', 'main')
        self.git('config', 'user.name', 'a')
        self.git('config', 'user.email', NOREPLY)
        self.commit('README.md', 'hello\n', 'initial')
        self.run_gate('--install-hook')
        self.base = self.git('rev-parse', 'HEAD').strip()

    def git(self, *args, email=NOREPLY):
        env = {**self.env, 'GIT_AUTHOR_NAME': 'a', 'GIT_AUTHOR_EMAIL': email,
               'GIT_COMMITTER_NAME': 'a', 'GIT_COMMITTER_EMAIL': email}
        return subprocess.run(['git', '-C', str(self.repo), *args], env=env, capture_output=True,
                              text=True, check=True).stdout

    def commit(self, name, text, message, email=NOREPLY):
        (self.repo / name).write_text(text)
        self.git('add', '-A')
        self.git('commit', '-q', '-m', message, email=email)

    def run_gate(self, *args):
        return subprocess.run(['python3', str(self.repo / 'scripts/pre_publish_check.py'), *args],
                              env=self.env, capture_output=True, text=True)

    def gate(self):
        return self.run_gate('--range', f'{self.base}..HEAD')

    def test_clean_commit_passes(self):
        self.commit('notes.md', 'plain text\n', 'add notes')
        result = self.gate()
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_private_file_added_then_deleted_is_refused(self):
        self.commit('leak.md', 'see /' + 'Users/somebody/projects\n', 'oops')  # split: keep this file clean
        (self.repo / 'leak.md').unlink()
        self.git('add', '-A')
        self.git('commit', '-q', '-m', 'remove leak')
        result = self.gate()
        self.assertEqual(result.returncode, 1)
        self.assertIn('leak.md: home path', result.stderr)
        self.assertNotIn('somebody', result.stderr)  # never echo the private text

    def test_private_term_message_and_identity_are_refused(self):
        self.commit('a.md', 'fine\n', 'work on secret-project-name', email='me' + '@personal.example.net')
        result = self.gate()
        self.assertEqual(result.returncode, 1)
        self.assertIn('commit message: private term', result.stderr)
        self.assertIn('author email', result.stderr)

    def test_other_author_name_is_refused(self):
        (self.repo / 'b.md').write_text('b\n')
        self.git('add', '-A')
        env_name = {'GIT_AUTHOR_NAME': 'Real Person'}
        subprocess.run(['git', '-C', str(self.repo), 'commit', '-q', '-m', 'b'], env={**self.env, **env_name,
                       'GIT_AUTHOR_EMAIL': NOREPLY, 'GIT_COMMITTER_NAME': 'a', 'GIT_COMMITTER_EMAIL': NOREPLY},
                       check=True, capture_output=True)
        result = self.gate()
        self.assertEqual(result.returncode, 1)
        self.assertIn('author name is not the publishing identity', result.stderr)

    def test_private_term_in_a_file_name_is_refused_without_echo(self):
        self.commit('secret-project-name-notes.md', 'harmless\n', 'add notes')
        result = self.gate()
        self.assertEqual(result.returncode, 1)
        self.assertIn('a file path: private term', result.stderr)
        self.assertNotIn('secret-project-name', result.stderr)

    def test_content_introduced_only_by_merge_resolution_is_refused(self):
        self.commit('shared.md', 'base\n', 'base')
        self.base = self.git('rev-parse', 'HEAD').strip()
        self.git('checkout', '-q', '-b', 'side')
        self.commit('shared.md', 'side\n', 'side edit')
        self.git('checkout', '-q', 'main')
        self.commit('shared.md', 'main\n', 'main edit')
        subprocess.run(['git', '-C', str(self.repo), 'merge', '-q', 'side'], env=self.env, capture_output=True)
        (self.repo / 'shared.md').write_text('resolved: secret-project-name\n')
        self.git('add', '-A')
        self.git('commit', '-q', '--no-edit')
        result = self.gate()
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn('shared.md: private term', result.stderr)

    def test_foreign_history_is_refused(self):
        self.git('checkout', '-q', '--orphan', 'other')
        self.commit('x.md', 'x\n', 'unrelated root')
        result = self.run_gate('--range', 'HEAD')
        self.assertEqual(result.returncode, 1)
        self.assertIn('root not allowed', result.stderr)

    def test_hook_reads_pushed_refs(self):
        self.commit('ok.md', 'ok\n', 'ok')
        tip = self.git('rev-parse', 'HEAD').strip()
        hook = subprocess.run(['python3', str(self.repo / 'scripts/pre_publish_check.py'), '--hook', 'public', 'url'],
                              input=f'refs/heads/main {tip} refs/heads/main {self.base}\n', env=self.env,
                              capture_output=True, text=True)
        self.assertEqual(hook.returncode, 0, hook.stderr)


    def test_a_push_checks_only_commits_the_remote_does_not_have(self):
        # A merge the hosting site committed under its own identity is already on the remote's main.
        self.commit('merged.md', 'merged\n', 'Merge #1', email='noreply' + '@' + 'github.com')
        hosted, empty = self.repo.parent / 'hosted.git', self.repo.parent / 'empty.git'
        for bare in (hosted, empty):
            self.git('init', '-q', '--bare', str(bare))
        self.git('push', '-q', '--no-verify', str(hosted), 'HEAD:refs/heads/main')
        self.git('update-ref', 'refs/remotes/public/main', 'HEAD')
        self.git('checkout', '-q', '-b', 'feature')
        self.commit('ok.md', 'ok\n', 'ok')
        zero = '0' * 40

        def push(remote=zero, url=hosted):
            tip = self.git('rev-parse', 'HEAD').strip()
            return subprocess.run(['python3', str(self.repo / 'scripts/pre_publish_check.py'), '--hook', 'public', str(url)],
                                  input=f'refs/heads/feature {tip} refs/heads/feature {remote}\n', env=self.env,
                                  capture_output=True, text=True)
        result = push()
        self.assertEqual(result.returncode, 0, result.stderr)
        # Local tracking refs prove nothing: a repointed or unreachable remote lacks that merge, so it is checked.
        for url in (empty, self.repo.parent / 'missing.git'):
            result = push(url=url)
            self.assertEqual(result.returncode, 1, url)
            self.assertIn('not the publishing identity', result.stderr)
        # A branch the remote already has, after main (with that merge) was merged into it.
        before = self.git('rev-parse', 'HEAD~2').strip()
        result = push(before)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.commit('bad.md', 'bad\n', 'bad', email='someone' + '@' + 'example.com')
        for remote in (zero, before):
            result = push(remote)
            self.assertEqual(result.returncode, 1)
            self.assertIn('not the publishing identity', result.stderr)

if __name__ == '__main__':
    unittest.main()
