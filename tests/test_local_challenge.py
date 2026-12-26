import contextlib
import importlib.util
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('local_challenge', ROOT / 'scripts/local-challenge.py')
tool = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tool)

DIFF = '''diff --git a/shop.py b/shop.py
--- a/shop.py
+++ b/shop.py
@@ -10,3 +10,3 @@ def total
 def total(items):
-    return sum(items)
+    return sum(items) / len(items)
 # end
'''


def finding(quote, **more):
    return {'severity': 'major', 'file': 'shop.py', 'quote': quote, 'problem': 'empty list divides by zero', 'fix': 'guard', **more}


class ChallengeTests(unittest.TestCase):
    def review(self, *replies, parts=None, size=5000):
        replies, asked = list(replies), []

        def chat(system, user):
            asked.append(user)
            reply = replies.pop(0)
            return reply if isinstance(reply, str) else json.dumps(reply)
        return tool.challenge(parts or tool.numbered_diff(DIFF), 'sum the items', None, chat, size), asked

    def test_a_diff_carries_the_new_files_line_numbers(self):
        [(name, text)] = tool.numbered_diff(DIFF)
        self.assertEqual(name, 'shop.py')
        self.assertIn('11|+    return sum(items) / len(items)', text)
        self.assertIn('-|-    return sum(items)', text)

    def test_a_finding_that_quotes_the_work_is_kept_with_its_line(self):
        report, _ = self.review([finding('11|+    return sum(items) / len(items)')], {'holds': True, 'reason': 'no guard'})
        self.assertEqual([(f['file'], f['line']) for f in report['findings']], [('shop.py', '11')])

    def test_a_quote_on_a_removed_and_a_new_line_points_at_the_new_one(self):
        report, _ = self.review([finding('return sum(items)')], {'holds': True, 'reason': 'x'})
        self.assertEqual(report['findings'][0]['line'], '11')

    def test_a_finding_without_its_line_in_the_work_is_dropped_unasked(self):
        report, asked = self.review([finding('return cache[key]'), finding('')])
        self.assertEqual((report['findings'], report['dropped_without_source'], len(asked)), ([], 2, 1))

    def test_a_refuted_finding_is_listed_apart_with_its_reason(self):
        report, _ = self.review([finding('sum(items) / len(items)')], {'holds': False, 'reason': 'callers never pass []'})
        self.assertEqual((report['findings'], [f['reason'] for f in report['refuted']]), ([], ['callers never pass []']))

    def test_an_unreadable_reply_is_not_a_clean_review(self):
        report, _ = self.review('')
        self.assertEqual((report['parts_reviewed'], report['not_reviewed']), (0, ['shop.py']))
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            tool.show({**report, 'model': 'm', 'seconds': 1, 'skipped': []})
        self.assertIn('NOT REVIEWED', out.getvalue())
        self.assertNotIn('no findings', out.getvalue())

    def test_a_reply_that_ran_out_is_asked_again_in_smaller_pieces(self):
        report, asked = self.review('', [], [], parts=[('a.py', '1| one'), ('b.py', '1| two')])
        self.assertEqual((report['parts_reviewed'], report['not_reviewed'], len(asked)), (2, [], 3))
        self.assertNotIn('two', asked[1])
        long = '\n'.join(f'{n}| line number {n}' for n in range(200))
        report, asked = self.review('', [], [], parts=[('a.py', long)])
        self.assertEqual((report['parts_reviewed'], len(asked)), (2, 3))

    def test_a_large_change_is_reviewed_in_parts_and_a_cut_is_named(self):
        parts = [('a', '1| ' + 'x' * 90), ('b', '1| ' + 'y' * 90), ('c', '1| ' + 'z' * 500)]
        report, asked = self.review([], [], [], parts=parts, size=120)
        self.assertEqual((len(asked), report['parts_reviewed'], report['cut_short']), (3, 3, ['c']))

    def test_a_file_name_with_accents_keeps_its_name(self):
        with tempfile.TemporaryDirectory() as repo:
            def git(*args):
                subprocess.run(['git', '-C', repo, '-c', 'user.name=t', '-c', 'user.email=t@example.com', *args], check=True, capture_output=True)
            git('init', '-q')
            (Path(repo) / 'café.py').write_text('a = 1\n')
            git('add', '-A')
            git('commit', '-qm', 'one')
            (Path(repo) / 'café.py').write_text('a = 2\n')
            self.assertEqual([name for name, _ in tool.numbered_diff(tool.git(repo, 'diff'))], ['café.py'])

    def test_a_packet_that_cannot_be_written_does_not_lose_the_report(self):
        reply = {'text': '[]'}
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(tool.llm_client, 'chat', return_value=reply), \
                mock.patch.object(tool.llm_client, 'context_limit', return_value=32768), \
                mock.patch.object(sys, 'argv', ['x', '--claim', 'the sky is blue', '--model', 'm', '--packet', '/no/such/folder/p.md']), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = tool.main()
        self.assertEqual(code, 2)
        self.assertIn('no findings', out.getvalue())
        self.assertIn('packet not written', err.getvalue())

    def test_the_packet_shows_the_source_around_each_finding(self):
        report, _ = self.review([finding('sum(items) / len(items)')], {'holds': True, 'reason': 'no guard'})
        text = tool.packet(report, tool.numbered_diff(DIFF), 'sum the items')
        self.assertIn('shop.py:11', text)
        self.assertIn('10| def total(items):', text)

    def test_git_says_what_the_base_already_has_and_what_conflicts(self):
        with tempfile.TemporaryDirectory() as tmp:
            def git(*args):
                subprocess.run(['git', '-C', tmp, '-c', 'user.name=t', '-c', 'user.email=t@example.com', *args], check=True,
                               capture_output=True)

            def commit(name, text):
                Path(tmp, name).write_text(text)
                git('add', name)
                git('commit', '-qm', f'{name} {text}')
            git('init', '-q', '-b', 'main')
            commit('a', '1\n')
            git('checkout', '-qb', 'work')
            commit('b', 'same\n')
            commit('a', 'work\n')
            git('checkout', '-q', 'main')
            commit('c', 'other\n')
            commit('b', 'same\n')
            commit('a', 'main\n')
            facts = tool.git_facts(tmp, 'main', 'work')
        self.assertEqual(facts, {'commits': 2, 'already_in_base': 1, 'conflicts': ['a']})


if __name__ == '__main__':
    unittest.main()
