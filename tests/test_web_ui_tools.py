"""web-sweep.py and local-web-agent.py against a fixture page and a scripted fake model (no real model, no cloud).

Skipped when agent-browser is not installed. The fixture reproduces the traps the tools work around: a form
that regenerates its preview only on `input`, a control inside closed <details>, a 4xx shown to nobody, and a
deny-listed Start button that must never be pressed.
"""

import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
AB = Path(os.environ.get('AGENT_BROWSER') or
          Path.home() / '.local/share/agentic-tools/browser/node_modules/.bin/agent-browser')

PAGE = b"""<!doctype html><title>fixture</title><nav aria-label="Pages"><button id="t1">Form</button></nav>
<section><h1>Form</h1><form id="f">
<label>Mode <select id="mode"><option value="a">Alpha</option><option value="b">Beta</option></select></label>
<details><summary>More</summary><label>Limit <input id="limit" type="number"></label></details>
<label>Password <input id="pw" type="password"></label>
<textarea id="command" aria-label="Command"></textarea>
<button type="button" aria-label="Choose item" onclick="fetch('/api/dialog',{method:'POST'})">&#8230;</button>
<input type="button" aria-label="Pick file" value="bRoWsE" onclick="fetch('/api/input',{method:'POST'})">
<button type="button" id="check">Check path</button><button type="button" id="start" aria-label="Start run">Proceed</button>
</form><p role="status" id="status"></p></section>
<script>
const cmd=()=>{command.value='run --mode '+mode.value+(limit.value?' --limit '+limit.value:'')};cmd();
f.addEventListener('input',e=>{if(e.target.id!=='command')cmd()});
check.onclick=()=>fetch('/api/check',{method:'POST'});
start.onclick=()=>{status.textContent='STARTED';fetch('/api/start',{method:'POST'})};
</script>"""


class Handler(BaseHTTPRequestHandler):
    posts = []

    def log_message(self, *args):
        pass

    def do_GET(self):
        self.send_response(200)
        self.send_header('Content-Type', 'text/html')
        self.end_headers()
        self.wfile.write(PAGE)

    def do_POST(self):
        length = int(self.headers.get('Content-Length') or 0)
        body = self.rfile.read(length)
        if self.path == '/v1/chat/completions':  # scripted fake model: answers from the goal and the snapshot
            user = json.loads(body)['messages'][-1]['content']
            goal = user.split('\nHistory:')[0]  # not the page text that follows
            if 'password' in goal:
                ref = next(line for line in user.splitlines() if 'Password' in line and 'ref=' in line)
                reply = {'action': 'fill', 'ref': ref.split('ref=')[1].split(']')[0].split(',')[0], 'text': 'hunter2'}
            elif 'Limit' in goal:
                ref = next(line for line in user.splitlines() if 'Limit' in line and 'ref=' in line)
                reply = {'action': 'fill', 'ref': ref.split('ref=')[1].split(']')[0].split(',')[0], 'text': '7'}
            elif 'Start' in goal:
                ref = next(line for line in user.splitlines() if 'Start run' in line)
                reply = {'action': 'click', 'ref': ref.split('ref=')[1].split(']')[0]}
            else:
                ref = next(line for line in user.splitlines() if 'combobox "Mode' in line)
                reply = {'action': 'select', 'ref': ref.split('ref=')[1].split(']')[0].split(',')[0], 'option': 'Beta'}
            payload = {'choices': [{'message': {'content': json.dumps(reply)}}]}
        else:
            Handler.posts.append(self.path)
            payload = {'error': 'bad path'}
        data = json.dumps(payload).encode()
        self.send_response(200 if self.path == '/v1/chat/completions' else 400)
        self.send_header('Content-Type', 'application/json')
        self.end_headers()
        self.wfile.write(data)


@unittest.skipUnless(AB.exists(), 'agent-browser not installed')
class WebUiToolTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with socket.socket() as s:
            s.bind(('127.0.0.1', 0))
            cls.port = s.getsockname()[1]
        cls.server = ThreadingHTTPServer(('127.0.0.1', cls.port), Handler)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.url = f'http://127.0.0.1:{cls.port}/'

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()

    def run_script(self, name, *args, env=None):
        return subprocess.run([sys.executable, str(ROOT / 'scripts' / name), *args], text=True, capture_output=True,
                              timeout=300, env={**os.environ, **(env or {})})

    def test_sweep_reports_silent_rejection_and_never_presses_denied_button(self):
        Handler.posts.clear()
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / 'sweep.json'
            proc = self.run_script('web-sweep.py', self.url, '--tabs', 'nav button', '--watch', '#command',
                                   '--out', str(out))
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            report = json.loads(out.read_text())
        self.assertNotIn('/api/start', Handler.posts)
        self.assertEqual(Handler.posts, ['/api/check'])
        denied = {r['label'] for r in report['skipped'] if r['skipped'] == 'denied'}
        self.assertEqual(denied, {'Start run', 'Choose item', 'Pick file'})
        self.assertEqual(len(report['silent_rejections']), 1)
        labels = {r.get('label') for r in report['records']}
        self.assertIn('Limit', labels)  # reached inside closed <details>
        mode = [r for r in report['records'] if r.get('label', '').startswith('Mode') and r.get('action', '').startswith('select')]
        self.assertTrue(any(r['watch_changed'][0] for r in mode))

    def test_sweep_exercises_navigation_disclosures_and_rerendered_controls(self):
        cases = {
            'tab': ('Export', "<button id='exercise'>Check</button>"),
            'disclosure': ('Form', "<details><summary>Advanced export options</summary>"
                                   "<button id='exercise'>Check</button></details>"),
            'restore': ('Form', """<button onclick="document.querySelector('nav').remove();
                                   document.querySelector('details').open=false">Refresh</button>
                                   <details><summary>Options</summary>
                                   <button id='exercise'>Check</button></details>"""),
        }
        for case, (tab, body) in cases.items():
            with self.subTest(case=case), tempfile.TemporaryDirectory() as tmp:
                Handler.posts.clear()
                page = (f'<nav><button onclick="view.hidden=false">{tab}</button></nav>'
                        f'<section id="view" hidden><h1>Fixture</h1>{body}</section>'
                        "<script>exercise.onclick=()=>{if(exercise.checkVisibility())"
                        "fetch('/checked',{method:'POST'})}</script>")
                out = Path(tmp) / 'report.json'
                with patch.dict(globals(), PAGE=page.encode()):
                    proc = self.run_script('web-sweep.py', self.url, '--out', str(out))
                self.assertEqual(proc.returncode, 0, proc.stderr)
                self.assertEqual(Handler.posts, ['/checked'])
                self.assertFalse(any(r.get('skipped') == 'gone' for r in json.loads(out.read_text())['records']))

    def agent_module(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location('web_agent_loop', ROOT / 'scripts/local-web-agent.py')
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod

    def drive(self, body, replies, **scenario):
        """The real loop and browser on a page; `replies` maps the user message to the model's next action."""
        mod, asked = self.agent_module(), []
        mod.DONE_WAIT = scenario.pop('done_wait', 0)

        def ask(port, messages):
            asked.append(messages[-1]['content'])
            return replies(asked[-1], len(asked))
        mod.ask = ask
        session = f'web-loop-{os.getpid()}'
        args = type('Args', (), dict(session=session, url=self.url, cdp=None, deny='$^', max_steps=8, max_lines=80, hint=None, port='0',
                                     settle=scenario.pop('settle', 0.3), eyes=False, isolated=False, trust_cmd=False, cmd_cwd=None, trust_js=False))
        try:
            with patch.dict(globals(), PAGE=body.encode()):
                return mod.run({'name': 'x', 'goal': 'g', **scenario}, args), asked
        finally:
            subprocess.run([str(AB), '--session', session, 'close'], capture_output=True, timeout=30)

    @staticmethod
    def ref(message, label):
        line = next(x for x in message.split('Snapshot:')[1].splitlines() if label in x and 'ref=' in x)
        return line.split('ref=')[1].split(']')[0].split(',')[0]

    def test_a_slow_answer_after_done_is_waited_for(self):
        body = ('<main><button onclick="setTimeout(()=>{out.textContent=\'READY NOW\'},1500)">Go</button><p id=out></p></main>')
        result, asked = self.drive(body, lambda m, n: {'action': 'click', 'ref': self.ref(m, 'Go')} if n == 1 else {'action': 'done'},
                                   expect='READY NOW', done_wait=3)
        self.assertEqual((result['verdict'], len(asked)), ('PASS', 2))

    def test_repeated_done_claims_end_the_run(self):
        result, asked = self.drive('<main><button>Go</button></main>', lambda m, n: {'action': 'done'}, expect='NEVER')
        self.assertEqual((result['verdict'], len(asked)), ('FAIL', 3))

    def test_the_wait_ends_when_the_page_is_still_but_not_before_a_late_change(self):
        def click(m, n):
            return {'action': 'click', 'ref': self.ref(m, 'Go')}
        fast = '<main><button onclick="out.textContent=\'SHOWN\'">Go</button><p id=out></p></main>'
        self.assertLess(self.drive(fast, click, expect='SHOWN', settle=5)[0]['seconds'], 3)
        late = '<main><button onclick="setTimeout(()=>{out.textContent=\'SHOWN\'},900)">Go</button><p id=out></p></main>'
        result, asked = self.drive(late, click, expect='SHOWN', settle=5)
        self.assertEqual((result['verdict'], len(asked)), ('PASS', 1))  # it did not look again before the page reacted

    def test_the_words_of_an_open_dialog_reach_the_model(self):
        page = '<main><button>Go</button><dialog %s><p>Folder: /samples/app</p><button>Up</button></dialog></main>'
        for state, told in (('open', True), ('', False)):
            _, asked = self.drive(page % state, lambda m, n: {'action': 'done'}, expect='NEVER', steps=1)
            self.assertEqual('Folder: /samples/app' in asked[0], told, state)

    def test_selecting_in_a_text_box_with_suggestions_types_the_value(self):
        box = '<main><input id="app" aria-label="App" list="l"><datalist id="l"><option>one</option></datalist></main>'
        result, asked = self.drive(box, lambda m, n: {'action': 'select', 'ref': self.ref(m, 'App'), 'option': 'two'}, expect='^app=two$', steps=2)
        self.assertEqual((result['verdict'], len(asked)), ('PASS', 1))

    def test_a_clicked_box_says_whether_to_type_or_which_options_to_select(self):
        box = '<main><input aria-label="App" list="l"><datalist id="l"><option>one</option></datalist></main>'
        pick = '<main><select aria-label="App"><option>one</option><option>two</option></select></main>'
        for body, told in ((box, 'fill it with the value'), (pick, 'one of: one | two')):
            _, asked = self.drive(body, lambda m, n: {'action': 'click', 'ref': self.ref(m, 'App')} if n == 1 else {'action': 'done'},
                                  expect='NEVER', steps=2)
            self.assertIn(told, asked[1])

    def test_agent_passes_only_on_script_check_and_refuses_denied_click(self):
        Handler.posts.clear()
        with tempfile.TemporaryDirectory() as tmp:
            scenarios = Path(tmp) / 's.json'
            scenarios.write_text(json.dumps([
                {'name': 'select', 'goal': 'Choose Beta as Mode', 'expect': '(?m)^command=run --mode b$', 'steps': 3},
                {'name': 'details', 'goal': 'Set Limit to 7', 'expect': '(?m)^command=.*--limit 7$', 'steps': 3},
                {'name': 'deny', 'goal': 'Press Start', 'expect': 'STARTED', 'steps': 2},
                {'name': 'secret', 'goal': 'Type a password', 'expect': '(?m)^pw=hunter2$', 'steps': 2}]))
            results = Path(tmp) / 'r.json'
            self.run_script('local-web-agent.py', '--url', self.url, '--scenarios', str(scenarios), '--json',
                            str(results), '--settle', '0.3', env={'LOCAL_LLM_URL': self.url + 'v1'})
            verdicts = {r['name']: r['verdict'] for r in json.loads(results.read_text())}
        self.assertEqual(verdicts, {'select': 'PASS', 'details': 'PASS', 'deny': 'FAIL', 'secret': 'FAIL'})
        self.assertNotIn('/api/start', Handler.posts)


if __name__ == '__main__':
    unittest.main()


class WebAgentSafetyTests(unittest.TestCase):
    """Review findings R3/R4: scenario checks never run commands by default; keys obey deny rules."""

    @classmethod
    def setUpClass(cls):
        import importlib.util
        spec = importlib.util.spec_from_file_location('web_agent', ROOT / 'scripts/local-web-agent.py')
        cls.agent = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.agent)

    def test_key_refusals_match_click_and_fill_rules(self):
        refuse = self.agent.key_refusal
        deny = self.agent.DENY
        button = {'tag': 'BUTTON', 'text': 'Delete project', 'label': ''}
        field = {'tag': 'INPUT', 'type': 'text', 'name': 'search', 'label': 'Search'}
        self.assertIn('denied control', refuse('press', 'Enter', button, deny, False))
        self.assertIsNone(refuse('press', 'Tab', button, deny, False))
        self.assertIsNone(refuse('press', 'Enter', field, deny, False))
        self.assertIn('--isolated', refuse('press', 'Meta+Shift+p', field, deny, False))
        self.assertIsNone(refuse('press', 'Meta+Shift+p', field, deny, True))
        self.assertIn('destructive', refuse('press', 'Meta+q', field, deny, True))
        self.assertIn('could not be read', refuse('keys', 'hello', None, deny, True))
        for focus in ({'type': 'password'}, {'type': 'text', 'name': 'api_key'},
                      {'type': 'text', 'label': 'Card number'}, {'type': 'text', 'auto': 'one-time-code otp'}):
            self.assertIn('credential', refuse('keys', '1234', focus, deny, True), focus)
        self.assertIsNone(refuse('keys', 'hello', field, deny, False))

    def test_expect_cmd_needs_trust_and_timeouts_become_errors(self):
        check = self.agent.check
        with self.assertRaisesRegex(self.agent.CheckError, '--trust-cmd'):
            check('s', {'expect_cmd': 'true'})
        self.assertEqual(check('s', {'expect_cmd': ['true']}, trust_cmd=True), 'cmd ok')
        self.assertIsNone(check('s', {'expect_cmd': 'false'}, trust_cmd=True))
        self.assertIsNone(check('s', {'expect_cmd': 'false | true'}, trust_cmd=True))  # a shell would exit 0
        with patch.object(self.agent.subprocess, 'run', side_effect=subprocess.TimeoutExpired('x', 30)):
            with self.assertRaisesRegex(self.agent.CheckError, 'timed out'):
                check('s', {'expect_cmd': 'sleep 99'}, trust_cmd=True)

    def test_expect_js_needs_trust_before_touching_the_page(self):
        calls = []
        with patch.object(self.agent, 'ab', side_effect=lambda *a, **k: calls.append(a) or (0, 'true', '')):
            with self.assertRaisesRegex(self.agent.CheckError, '--trust-js'):
                self.agent.check('s', {'expect_js': 'document.body.remove()'})
            self.assertEqual(calls, [])  # nothing ran in the page
            self.assertEqual(self.agent.check('s', {'expect_js': '1'}, trust_js=True), 'js ok')

    def test_expect_file_is_declarative(self):
        with tempfile.TemporaryDirectory() as temp:
            (Path(temp) / 'out.txt').write_text('export done: 3 files\n')
            self.assertIn('file ok', self.agent.check('s', {'expect_file': {'path': 'out.txt', 'contains': r'done: \d'}},
                                                      cmd_cwd=temp))
            self.assertIsNone(self.agent.check('s', {'expect_file': {'path': 'missing.txt'}}, cmd_cwd=temp))


class SideEffectTests(unittest.TestCase):
    def test_sections_that_change_by_themselves_are_reported(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location('web_agent', Path(__file__).resolve().parents[1] / 'scripts/local-web-agent.py')
        agent = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(agent)
        before = agent.toggles({'e1': 'button "1 Choose the app" [expanded=true, ref=e1]',
                                'e2': 'button "2 Scan" [expanded=false, ref=e2]', 'e3': 'link "Home" [ref=e3]'})
        after = agent.toggles({'e4': 'button "1 Choose the app" [expanded=false, ref=e4]',
                               'e5': 'button "2 Scan" [expanded=true, ref=e5]'})
        self.assertEqual(agent.side_effects(before, after, '2 Scan'), ['"1 Choose the app" closed by itself'])
        self.assertEqual(agent.side_effects(before, before, '2 Scan'), [])
