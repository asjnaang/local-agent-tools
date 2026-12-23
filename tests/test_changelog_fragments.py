"""scripts/changelog-fragments.py: fragments merge without conflicts, check catches bad ones, fold is safe."""
import importlib.util
import io
import os
import subprocess
import tempfile
import unittest
from contextlib import redirect_stdout, redirect_stderr
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
SPEC = importlib.util.spec_from_file_location('changelog_fragments', ROOT / 'scripts' / 'changelog-fragments.py')
cf = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(cf)

BASE_LOG = '# Changelog\n\n## Unreleased\n\n- Older entry.\n\n## 0.1.0 - first public release\n\n- First.\n'
ENV = {**os.environ, 'GIT_AUTHOR_NAME': 't', 'GIT_AUTHOR_EMAIL': 't@example.invalid',
       'GIT_COMMITTER_NAME': 't', 'GIT_COMMITTER_EMAIL': 't@example.invalid'}


def run(root, *argv):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = cf.main(['--root', str(root), *argv])
    return code, out.getvalue() + err.getvalue()


class Repo:
    def __init__(self, tmp):
        self.root = Path(tmp)
        self.git('init', '-q', '-b', 'main')
        self.git('config', 'commit.gpgsign', 'false')  # a host may sign every commit
        self.git('config', 'core.hooksPath', '/dev/null')
        (self.root / 'CHANGELOG.md').write_text(BASE_LOG)
        (self.root / 'changelog.d').mkdir()
        (self.root / 'changelog.d' / 'README.md').write_text('# How to\n\nNot an entry.\n')
        self.commit('base', when=1000)

    def git(self, *args, when=None, check=True):
        env = dict(ENV, **({'GIT_AUTHOR_DATE': f'@{1700000000 + when} +0000', 'GIT_COMMITTER_DATE': f'@{1700000000 + when} +0000'} if when else {}))
        return subprocess.run(['git', '-C', str(self.root), *args], capture_output=True, text=True, env=env,
                              check=check)

    def write(self, name, text):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text if isinstance(text, bytes) else text.encode())
        return path

    def commit(self, message, when=None):
        self.git('add', '-A')
        self.git('commit', '-q', '-m', message, when=when)


class FragmentTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.repo = Repo(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def two_branches(self, edit):
        r = self.repo
        for branch, text in (('one', '- Entry one.'), ('two', '- Entry two.')):
            r.git('checkout', '-q', '-b', branch, 'main')
            edit(branch, text)
            r.commit(branch, when=2000)
        r.git('checkout', '-q', 'main')
        first = r.git('merge', '-q', '--no-edit', 'one', check=False)
        second = r.git('merge', '-q', '--no-edit', 'two', check=False)
        return first.returncode, second.returncode

    def test_fragments_from_two_branches_merge_cleanly(self):
        codes = self.two_branches(lambda b, t: self.repo.write(f'changelog.d/{b}.md', t + '\n'))
        self.assertEqual(codes, (0, 0))
        self.assertEqual(run(self.repo.root, 'check')[0], 0)

    def test_the_old_way_conflicts(self):
        def edit(branch, text):
            self.repo.write('CHANGELOG.md', BASE_LOG.replace('## Unreleased\n\n', f'## Unreleased\n\n{text}\n'))
        self.assertNotEqual(self.two_branches(edit)[1], 0)

    def test_same_name_on_two_branches_is_a_visible_conflict(self):
        r = self.repo
        for branch, text in (('one', '- A.\n'), ('two', '- B.\n')):
            r.git('checkout', '-q', '-b', branch, 'main')
            r.write('changelog.d/same.md', text)
            r.commit(branch)
        r.git('checkout', '-q', 'main')
        r.git('merge', '-q', '--no-edit', 'one')
        self.assertNotEqual(r.git('merge', '-q', '--no-edit', 'two', check=False).returncode, 0)

    def test_check_rejects_malformed_fragments(self):
        cases = {'empty.md': '\n\n', 'heading.md': '## Added\n', 'prose.md': 'Just words.\n',
                 'unindented.md': '- Entry\nnot indented\n', 'crlf.md': '- Entry.\r\n', 'latin.md': b'- caf\xe9\n',
                 'Upper.md': '- Entry.\n'}
        for name, text in cases.items():
            with self.subTest(name=name):
                path = self.repo.write(f'changelog.d/{name}', text)
                code, out = run(self.repo.root, 'check')
                self.assertEqual(code, 1, out)
                self.assertIn(name, out)
                path.unlink()

    def test_check_accepts_several_entries_and_continuations(self):
        self.repo.write('changelog.d/many.md', '- One.\n- Two,\n  continued.\n')
        self.assertEqual(run(self.repo.root, 'check'), (0, '1 fragment(s) pending, all fine\n'))

    def test_readme_is_never_an_entry(self):
        self.repo.write('changelog.d/x.md', '- X.\n')
        self.assertEqual(run(self.repo.root, 'fold')[0], 0)
        text = (self.repo.root / 'CHANGELOG.md').read_text()
        self.assertNotIn('Not an entry', text)
        self.assertTrue((self.repo.root / 'changelog.d' / 'README.md').exists())

    def test_fold_orders_by_mainline_arrival_newest_first(self):
        r = self.repo
        r.git('checkout', '-q', '-b', 'early', 'main')
        r.write('changelog.d/a-early.md', '- Written first, merged second.\n')
        r.commit('early', when=2000)
        r.git('checkout', '-q', '-b', 'late', 'main')
        r.write('changelog.d/z-late.md', '- Written second, merged first.\n')
        r.commit('late', when=3000)
        r.git('checkout', '-q', 'main')
        r.git('merge', '-q', '--no-ff', '--no-edit', 'late', when=4000)
        r.git('merge', '-q', '--no-ff', '--no-edit', 'early', when=5000)
        r.write('changelog.d/m-uncommitted.md', '- Not committed yet.\n')
        self.assertEqual(run(r.root, 'fold')[0], 0)
        lines = (r.root / 'CHANGELOG.md').read_text().split('\n')
        self.assertEqual(lines[3:8], ['', '- Not committed yet.', '- Written first, merged second.',
                                      '- Written second, merged first.', '- Older entry.'])
        self.assertEqual(cf.fragments(r.root), [])

    def test_fold_twice_and_after_an_interrupted_fold(self):
        r = self.repo
        r.write('changelog.d/x.md', '- X.\n')
        self.assertEqual(run(r.root, 'fold')[0], 0)
        once = (r.root / 'CHANGELOG.md').read_text()
        self.assertEqual(run(r.root, 'fold'), (0, 'nothing to fold\n'))
        r.write('changelog.d/x.md', '- X.\n')  # killed after writing CHANGELOG.md, before deleting the file
        self.assertEqual(run(r.root, 'fold')[0], 0)
        self.assertEqual((r.root / 'CHANGELOG.md').read_text(), once)
        self.assertEqual(once.count('- X.'), 1)

    def test_fold_writes_an_entry_two_fragments_share_once(self):
        self.repo.write('changelog.d/parent.md', '- Parent entry.\n')
        self.repo.write('changelog.d/child.md', '- Parent entry.\n- Child entry,\n  continued.\n')
        self.assertEqual(run(self.repo.root, 'fold')[0], 0)
        text = (self.repo.root / 'CHANGELOG.md').read_text()
        self.assertEqual(text.count('- Parent entry.'), 1)
        self.assertIn('- Child entry,\n  continued.\n', text)

    def test_fold_refuses_a_broken_fragment_and_changes_nothing(self):
        self.repo.write('changelog.d/bad.md', 'no bullet\n')
        self.assertEqual(run(self.repo.root, 'fold')[0], 1)
        self.assertEqual((self.repo.root / 'CHANGELOG.md').read_text(), BASE_LOG)

    def test_guard_fails_a_new_changelog_line_and_allows_a_fold(self):
        r = self.repo
        r.git('checkout', '-q', '-b', 'old-habit', 'main')
        r.write('CHANGELOG.md', BASE_LOG.replace('- Older entry.', '- Direct line.\n- Older entry.'))
        r.commit('old habit')
        code, out = run(r.root, 'check', '--base', 'main')
        self.assertEqual(code, 1)
        self.assertIn('changelog.d', out)
        r.git('checkout', '-q', '-b', 'with-fragment', 'main')
        r.write('changelog.d/x.md', '- X.\n')
        r.commit('fragment')
        self.assertEqual(run(r.root, 'check', '--base', 'main')[0], 0)
        r.git('checkout', '-q', 'main')
        r.git('merge', '-q', '--no-edit', 'with-fragment')
        r.git('checkout', '-q', '-b', 'fold', 'main')
        run(r.root, 'fold')
        r.commit('fold')
        self.assertEqual(run(r.root, 'check', '--base', 'main')[0], 0)

    def test_guard_fails_a_direct_line_hidden_behind_a_deleted_fragment(self):
        r = self.repo
        r.write('changelog.d/x.md', '- X.\n')
        r.commit('fragment')
        r.git('checkout', '-q', '-b', 'sneaky', 'main')
        run(r.root, 'fold')
        text = (r.root / 'CHANGELOG.md').read_text()
        r.write('CHANGELOG.md', text.replace('- X.', '- Never a fragment.\n- X.'))
        r.commit('fold plus a direct line')
        code, out = run(r.root, 'check', '--base', 'main')
        self.assertEqual(code, 1)
        self.assertIn('gained 1 Unreleased line', out)

    def guard_after(self, fragment, edit, start=BASE_LOG):
        """check --base main on a branch that starts with FRAGMENT merged and then applies EDIT to CHANGELOG.md's text."""
        r = self.repo
        r.write('CHANGELOG.md', start)
        r.write('changelog.d/x.md', fragment)
        r.commit('start')
        r.git('checkout', '-q', '-b', 'work', 'main')
        (r.root / 'changelog.d/x.md').unlink()
        r.write('CHANGELOG.md', edit((r.root / 'CHANGELOG.md').read_text()))
        r.commit('work')
        return run(r.root, 'check', '--base', 'main')

    def test_guard_fails_a_fold_that_loses_an_entry(self):
        code, out = self.guard_after('- A.\n- B.\n', lambda t: t.replace('- Older', '- A.\n- Older'))
        self.assertEqual(code, 1)
        self.assertIn('- B.', out)

    def test_guard_allows_dropping_a_fragment_with_its_change(self):
        self.assertEqual(self.guard_after('- A.\n', lambda t: t)[0], 0)

    def test_guard_fails_a_continuation_moved_to_another_entry(self):
        code, _ = self.guard_after('- A,\n  details.\n', lambda t: t.replace('- Older entry.', '- A,\n  details.\n- Older entry.\n  details.\n- New.'))
        self.assertEqual(code, 1)

    def test_guard_allows_correcting_an_old_entry_but_not_a_repeat(self):
        self.assertEqual(self.guard_after('- A.\n', lambda t: t.replace('Older entry.', 'Older entry, corrected.'))[0], 0)
        self.repo.git('checkout', '-q', 'main')
        self.repo.git('branch', '-q', '-D', 'work')
        self.assertEqual(self.guard_after('- A.\n', lambda t: t.replace('- Older entry.', '- Older entry.\n- Older entry.'), BASE_LOG + '\n')[0], 1)

    def test_guard_fails_a_new_entry_put_in_place_of_an_old_one(self):
        self.assertEqual(self.guard_after('- A.\n', lambda t: t.replace('Older entry.', 'Brand new feature that does something else.'))[0], 1)

    def test_guard_fails_a_second_unreleased_heading(self):
        self.assertEqual(self.guard_after('- A.\n', lambda t: t + '\n## Unreleased\n\n- New.\n')[0], 1)

    def test_guard_fails_a_broken_unreleased_heading(self):
        code, _ = self.guard_after('- A.\n', lambda t: t.replace('## Unreleased\n', '## Unreleased \n'))
        self.assertEqual(code, 1)

    def test_every_file_in_the_folder_is_checked(self):
        for name in ('topic.MD', 'topic.txt', '.topic.md'):
            path = self.repo.write(f'changelog.d/{name}', '- X.\n')
            self.assertEqual(run(self.repo.root, 'check')[0], 1, name)
            path.unlink()

    def test_a_failed_write_keeps_the_old_changelog(self):
        self.repo.write('changelog.d/x.md', '- X.\n')
        with mock.patch.object(cf.os, 'replace', side_effect=OSError('disk full')), self.assertRaises(OSError):
            run(self.repo.root, 'fold')
        self.assertEqual((self.repo.root / 'CHANGELOG.md').read_text(), BASE_LOG)
        self.assertTrue((self.repo.root / 'changelog.d/x.md').exists())

    def test_a_linked_fragment_is_refused_and_never_copied(self):
        outside = Path(self.tmp.name + '-outside.md')
        outside.write_text('- Text from another file.\n')
        self.addCleanup(outside.unlink)
        os.symlink(outside, self.repo.root / 'changelog.d' / 'link.md')
        self.assertEqual(run(self.repo.root, 'check')[0], 1)
        self.assertEqual(run(self.repo.root, 'fold')[0], 1)
        self.assertEqual((self.repo.root / 'CHANGELOG.md').read_text(), BASE_LOG)

    def test_guard_reports_a_missing_base(self):
        self.assertEqual(run(self.repo.root, 'check', '--base', 'no-such-ref')[0], 2)

    def test_this_repository_passes(self):
        code, out = run(ROOT, 'check')
        self.assertEqual(code, 0, out)


if __name__ == '__main__':
    unittest.main()
