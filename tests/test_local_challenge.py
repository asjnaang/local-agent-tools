import contextlib
import http.server
import importlib.util
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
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
        self.assertEqual((report['parts_reviewed'], report['not_reviewed']), (0, ['shop.py:10-12']))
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

    def test_a_stop_keeps_what_was_found_and_names_the_rest(self):
        parts = [('a', '1| first line'), ('b', '7| second line\n8| more'), ('c', '1| third line')]
        steps = [json.dumps([finding('first line'), finding('first lin')]), tool.Stopped]

        def chat(system, user):
            step = steps.pop(0)  # nothing more is asked after the stop: that would fail here
            if step is tool.Stopped:
                raise step(tool.LIMIT)
            return step
        said = []
        report = tool.challenge(parts, '', None, chat, 20, said.append)
        self.assertEqual(([f['file'] for f in report['findings']], report['parts_reviewed']), (['a', 'a'], 1))
        self.assertEqual((report['not_reviewed'], report['stopped_by']), (['b:7-8', 'c:1-1'], tool.LIMIT))
        self.assertEqual(said, ['part 1 of 3: a; 0 findings so far'])
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            tool.show({**report, 'model': 'm', 'seconds': 1, 'skipped': []})
        self.assertEqual(out.getvalue().count('not checked: the time limit was reached'), 2)
        self.assertIn('NOT REVIEWED, the time limit was reached', out.getvalue())
        self.assertIn('stopped early: the time limit was reached', out.getvalue())
        packet = tool.packet(report, parts, '')
        self.assertIn('Not reviewed: b:7-8, c:1-1', packet)
        self.assertIn('stopped early: the time limit was reached', packet)
        self.assertEqual(packet.count('(not checked: '), 2)

    def run_against(self, then, *args):
        """(result, seconds) of a review of a long plan whose second request is answered by THEN(handler)."""
        class Model(http.server.BaseHTTPRequestHandler):
            asked, sizes = 0, []

            def do_GET(self):
                self.send(json.dumps({'data': [{'id': 'm', 'context_length': 13000}]}))

            def do_POST(self):
                sent = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
                Model.sizes.append(sum(len(m['content']) for m in sent['messages']))
                Model.asked += 1
                if Model.asked == 2:
                    return then(self)
                self.send(json.dumps({'choices': [{'message': {'content': '[]'}, 'finish_reason': 'stop'}]}))

            def send(self, body, status=200):
                self.send_response(status)
                self.end_headers()
                self.wfile.write(body.encode())

            def log_message(self, *args):
                pass
        server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Model)
        server.daemon_threads = True
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        with tempfile.TemporaryDirectory() as tmp:
            plan = Path(tmp, 'plan.md')
            plan.write_text('one line of the plan\n' * 1200)
            started = time.monotonic()
            done = subprocess.run([sys.executable, str(ROOT / 'scripts/local-challenge.py'), '--plan', str(plan), '--model', 'm',
                                   '--json', *args], capture_output=True, text=True, timeout=40,
                                  env={**os.environ, 'LOCAL_LLM_URL': f'http://127.0.0.1:{server.server_port}/v1'})
        self.sizes = Model.sizes
        return done, time.monotonic() - started

    def test_the_limit_ends_a_reply_that_never_comes_or_trickles(self):
        over = threading.Event()
        self.addCleanup(over.set)

        def trickle(handler):
            handler.send_response(200)
            handler.end_headers()
            with contextlib.suppress(OSError):  # until the command is gone
                while not over.wait(0.3):  # each byte starts a socket timeout again
                    handler.wfile.write(b' ')
        for slow in (lambda handler: over.wait(30), trickle):
            done, seconds = self.run_against(slow, '--time-limit', '0.05')
            self.assertLess(seconds, 9)
            self.assertEqual(done.returncode, 0, done.stderr)
            report = json.loads(done.stdout)
            self.assertEqual((report['parts_reviewed'], report['stopped_by']), (1, tool.LIMIT))
            self.assertRegex(report['not_reviewed'][0], r'plan\.md:[1-9]\d+-\d+')
            self.assertRegex(report['not_reviewed'][-1], r'plan\.md:\d+-1200$')
            self.assertIn('part 1 of ', done.stderr)

    def test_a_server_that_fails_halfway_does_not_lose_the_report(self):
        def break_off(handler):
            handler.send_response(200)
            handler.send_header('Content-Length', '500')
            handler.end_headers()
            handler.wfile.write(b'{"choices": [')
        for how, named in ((lambda handler: handler.send('broken', 500), 'HTTP Error 500'), (break_off, 'IncompleteRead'),
                           (lambda handler: handler.send('{"error": "out of memory"}'), 'KeyError')):
            done, _ = self.run_against(how, '--time-limit', '1e12')
            self.assertEqual(done.returncode, 2, done.stderr)
            report = json.loads(done.stdout)
            self.assertEqual(report['parts_reviewed'], 1)
            self.assertIn(named, report['stopped_by'])
            self.assertTrue(report['not_reviewed'])

    def test_a_reply_cut_off_at_the_token_limit_is_counted_and_said(self):
        def cut_off(handler):
            handler.send(json.dumps({'choices': [{'message': {'content': ''}, 'finish_reason': 'length'}]}))
        done, _ = self.run_against(cut_off)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(json.loads(done.stdout)['cut_off'], 1)
        self.assertIn('cut off at the token limit', done.stderr)

    def test_a_cut_off_reply_never_counts_its_part_as_reviewed(self):
        """The cut-off list does not parse, but the "[]" quoted inside it does: it read as "no findings"."""
        half = '[{"severity": "major", "file": "plan.md", "quote": "x = []", "problem": "the rest was cut'
        plain, _ = self.run_against(lambda handler: handler.send(json.dumps(
            {'choices': [{'message': {'content': '[]'}, 'finish_reason': 'stop'}]})))
        cut, _ = self.run_against(lambda handler: handler.send(json.dumps(
            {'choices': [{'message': {'content': half}, 'finish_reason': 'length'}]})))
        self.assertEqual(json.loads(cut.stdout)['cut_off'], 1)
        # the part is asked again in halves, or named as not reviewed
        asked, before = json.loads(cut.stdout), json.loads(plain.stdout)
        self.assertTrue(asked['not_reviewed'] or asked['parts_reviewed'] > before['parts_reviewed'], asked)

    def test_a_part_leaves_room_for_the_answer_in_dense_text(self):
        with tempfile.TemporaryDirectory() as tmp:
            small = Path(tmp, 'small.md')  # many small files fill a part to its limit; a long plan alone fills half
            small.write_text('one line of a file\n' * 40)
            done, _ = self.run_against(lambda handler: handler.send(json.dumps({'choices': [{'message': {'content': '[]'}}]})),
                                       '--source', *[str(small)] * 20)
        self.assertEqual(done.returncode, 0, done.stderr)
        fullest = max(self.sizes) / (13000 - tool.REPLY_TOKENS - 1500)  # characters a token; dense code runs 2.8
        self.assertGreater(fullest, 2)
        self.assertLess(fullest, 2.7)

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
