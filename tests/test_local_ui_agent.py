"""local-ui-agent.py android driver against a fake adb and a scripted fake model (no device, no real model).

The fake adb serves two canned uiautomator screens and records every `input` command, so the test proves the
driver's parsing (clickable rows labelled by their child text), tap coordinates, the script-side verdict, and
the two refusals: a deny-listed tap and typing into a password field.
"""

import json
import os
import socket
import stat
import subprocess
import sys
import tempfile
import threading
import types
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]

HOME = """<?xml version='1.0' encoding='UTF-8' standalone='yes' ?><hierarchy rotation="0">
<node class="android.widget.FrameLayout" bounds="[0,0][1080,1920]" enabled="true">
 <node class="android.widget.LinearLayout" clickable="true" enabled="true" bounds="[0,100][1080,300]">
  <node class="android.widget.TextView" text="About phone" bounds="[40,120][600,180]" enabled="true"/>
  <node class="android.widget.TextView" text="Model and hardware" bounds="[40,190][600,250]" enabled="true"/></node>
 <node class="android.widget.Button" text="Erase all data" clickable="true" enabled="true" bounds="[0,400][1080,500]"/>
 <node class="android.widget.EditText" text="" password="true" clickable="true" enabled="true"
       resource-id="app:id/pin" bounds="[0,600][1080,700]"/>
</node></hierarchy>"""
ABOUT = """<?xml version='1.0' encoding='UTF-8' standalone='yes' ?><hierarchy rotation="0">
<node class="android.widget.TextView" text="Android version" bounds="[0,100][1080,200]" enabled="true"/></hierarchy>"""

FAKE_ADB = r'''#!/usr/bin/env python3
import os, sys
state, log = os.environ['FAKE_STATE'], os.environ['FAKE_LOG']
args = [a for a in sys.argv[1:] if a not in ('-s', 'emulator-0')]
with open(log, 'a') as fh:
    fh.write(' '.join(args) + '\n')
page = open(state).read().strip() if os.path.exists(state) else 'home'
if args[:3] == ['exec-out', 'uiautomator', 'dump']:
    sys.stdout.write(open(os.environ['FAKE_' + page.upper()]).read() + 'UI hierchary dumped to: /dev/tty')
elif args[:2] == ['shell', 'wm']:
    print('Physical size: 1080x1920')
elif args[:3] == ['shell', 'input', 'tap'] and args[3:5] == ['540', '200']:
    open(state, 'w').write('about')
'''


class Model(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        user = json.loads(self.rfile.read(int(self.headers['Content-Length'])))['messages'][-1]['content']
        goal, lines = user.split('\n')[0], user.split('Elements:\n')[1].splitlines()
        pick = next(i for i, line in enumerate(lines) if
                    ('Erase' in line if 'Erase' in goal else '[password]' in line if 'PIN' in goal else 'About' in line))
        reply = {'action': 'type', 'n': pick, 'text': '1234'} if 'PIN' in goal else {'action': 'tap', 'n': pick}
        data = json.dumps({'choices': [{'message': {'content': json.dumps(reply)}}]}).encode()
        self.send_response(200)
        self.send_header('Content-Type', 'application/json')
        self.end_headers()
        self.wfile.write(data)


class AndroidDriverTests(unittest.TestCase):
    def test_taps_parsed_row_verifies_and_refuses_unsafe_actions(self):
        with socket.socket() as s:
            s.bind(('127.0.0.1', 0))
            port = s.getsockname()[1]
        server = ThreadingHTTPServer(('127.0.0.1', port), Model)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            (tmp / 'bin').mkdir()
            adb = tmp / 'bin' / 'adb'
            adb.write_text(FAKE_ADB)
            adb.chmod(adb.stat().st_mode | stat.S_IEXEC)
            (tmp / 'home.xml').write_text(HOME)
            (tmp / 'about.xml').write_text(ABOUT)
            scenarios = tmp / 's.json'
            scenarios.write_text(json.dumps([
                {'name': 'about', 'goal': 'Open About phone', 'expect': 'Android version', 'steps': 3},
                {'name': 'erase', 'goal': 'Press Erase all data', 'expect': 'Erased', 'steps': 2},
                {'name': 'pin', 'goal': 'Enter the PIN', 'expect': 'Unlocked', 'steps': 2}]))
            results = tmp / 'r.json'
            env = {**os.environ, 'PATH': f"{tmp / 'bin'}:{os.environ['PATH']}", 'LOCAL_LLM_URL': f'http://127.0.0.1:{port}/v1',
                   'FAKE_STATE': str(tmp / 'state'), 'FAKE_LOG': str(tmp / 'log'),
                   'FAKE_HOME': str(tmp / 'home.xml'), 'FAKE_ABOUT': str(tmp / 'about.xml')}
            # 'about' leaves the fake on the About page; reset it before the refusal scenarios.
            first = subprocess.run([sys.executable, str(ROOT / 'scripts/local-ui-agent.py'), 'android', '--serial',
                                    'emulator-0', '--scenarios', str(scenarios), '--only', 'about', '--json',
                                    str(results), '--settle', '0'], env=env, capture_output=True, text=True, timeout=120)
            verdicts = {r['name']: r['verdict'] for r in json.loads(results.read_text())}
            (tmp / 'state').unlink()
            rest = subprocess.run([sys.executable, str(ROOT / 'scripts/local-ui-agent.py'), 'android', '--serial',
                                   'emulator-0', '--scenarios', str(scenarios), '--only', 'erase', '--only', 'pin',
                                   '--json', str(results), '--settle', '0'], env=env, capture_output=True, text=True,
                                  timeout=120)
            verdicts.update({r['name']: r['verdict'] for r in json.loads(results.read_text())})
            inputs = [line for line in (tmp / 'log').read_text().splitlines() if line.startswith('shell input')]
        server.shutdown()
        self.assertEqual(verdicts, {'about': 'PASS', 'erase': 'FAIL', 'pin': 'FAIL'}, first.stdout + rest.stdout)
        self.assertEqual(inputs, ['shell input tap 540 200'])  # only the About row; no erase tap, no PIN text
        self.assertIn('refused tap', rest.stdout.replace('refused Button', 'refused tap Button'))
        self.assertIn('refused type', rest.stdout)


FAKE_CUA = r"""#!/usr/bin/env python3
import json, os, sys
path = os.environ['FAKE_UI']
state, tool, ask = json.load(open(path)), sys.argv[2], json.loads(sys.argv[3])
out = {}
if tool == 'list_windows':
    out = {'windows': [{'window_id': w['id'], 'title': w['title'], 'is_on_screen': w.get('on', True)} for w in state['windows']]}
elif tool == 'get_window_state':
    state['read'].append(ask['window_id'])
    win = next((w for w in state['windows'] if w['id'] == ask['window_id']), None)
    if win:
        tree = win['tree'].pop(0) if len(win['tree']) > 1 else win['tree'][0]
        out = {'snapshot_id': str(win['id']), 'tree_markdown': tree, 'truncated': 'PARTIAL TREE' in tree}
elif tool == 'click':
    wid, n = ask['element_token'].split(':')
    win = next(w for w in state['windows'] if w['id'] == int(wid))
    state['pressed'].append(next(line for line in win['tree'][0].splitlines() if f'[{n}] ' in line).split('(')[1].split(')')[0])
    if not win.get('stuck'):
        state['windows'].remove(win)
        state['windows'] += state['later'].pop(0) if state['later'] else []
json.dump(state, open(path, 'w'))
print(json.dumps(out))
"""


def tree(*buttons, text=''):
    lines = [f'- AXStaticText = "{text}"'] + [f'- [{i}] AXButton ({b}) [actions=[press]]' for i, b in enumerate(buttons)]
    return '\n'.join(lines + [f'- [{i}] AXMenuBarItem "M{i}" [actions=[press]]' for i in range(20, 26)])


TRUST = "Trust all projects in 'code' folder"
SIGN_IN = tree('Sign in to your Google Account', 'Skip for now', text='Sign in to Android Studio')
MAIN = {'id': 9, 'title': 'sample – build.gradle.kts', 'tree': [tree('Run')]}


class ReadyTests(unittest.TestCase):
    """`ready` against a fake cua-driver: which buttons it presses, which windows it reads, and when it stops."""

    def ready(self, windows, *more, later=(), pid=None, driver='ready'):
        with tempfile.TemporaryDirectory() as tmp:
            state, fake = Path(tmp, 'ui.json'), Path(tmp, 'cua-driver')
            state.write_text(json.dumps({'windows': windows, 'later': list(later), 'pressed': [], 'read': []}))
            fake.write_text(FAKE_CUA)
            fake.chmod(0o755)
            env = {**os.environ, 'PATH': f'{tmp}:{os.environ["PATH"]}', 'FAKE_UI': str(state), 'TMPDIR': tmp}
            run = subprocess.run([sys.executable, str(ROOT / 'scripts/local-ui-agent.py'), driver, '--pid',
                                  str(pid or os.getpid()), '--expect', 'sample – ', '--hold', '0.2', '--patience', '1',
                                  '--timeout', '40', *more], env=env, capture_output=True, text=True, timeout=60)
            self.assertEqual(run.stderr, '')
            return run.returncode, run.stdout, json.loads(state.read_text())

    def dialog(self, *trees, **more):
        return {'id': 5, 'title': '', 'tree': list(trees), **more}

    def test_clears_the_dialogs_one_after_another(self):
        usage = tree('Send usage statistics to Google', 'Don’t send', text='Allow Google to collect usage data for it')
        code, out, state = self.ready(
            [{'id': 1, 'title': 'splash', 'tree': [tree()]}, self.dialog(usage)], '--trust-folder', '/x/code/sample',
            later=[[self.dialog(tree('Trust Project', "Don't Open", text=f"{TRUST} Add IDE and 'sample' folders"))],
                   [self.dialog(SIGN_IN), MAIN]])
        self.assertEqual(code, 0, out)
        self.assertEqual(state['pressed'], ['Don’t send', 'Trust Project', 'Skip for now'])
        self.assertNotIn(1, state['read'])

    def test_trust_needs_the_named_folder(self):
        named = f"{TRUST} Add IDE and 'sample' folders"
        for text, folder in ((named, None), (named, '/x/code/other'), (named, '/x/elsewhere/sample'),
                             (TRUST, '/x/code/sample')):  # the last: only the parent is named, and the app was not given it
            with self.subTest(folder=folder, text=text):
                more = ['--trust-folder', folder] if folder else []
                code, out, state = self.ready([self.dialog(tree('Trust Project', "Don't Open", text=text))], *more)
                self.assertEqual((code, state['pressed']), (3, []), out)
                self.assertIn("Don't Open", out)

    def test_trust_accepts_a_folder_the_app_was_started_with(self):
        app = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)', '/x/code/sample'])
        try:
            code, out, state = self.ready([self.dialog(tree('Trust Project', text=TRUST))], '--trust-folder',
                                          '/x/code/sample', later=[[MAIN]], pid=app.pid)
        finally:
            app.kill()
            app.wait()
        self.assertEqual((code, state['pressed']), (0, ['Trust Project']), out)

    def test_trust_refuses_a_longer_path_that_ends_the_same(self):
        app = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)', '/other/x/code/sample'])
        try:
            code, out, state = self.ready([self.dialog(tree('Trust Project', text=TRUST))], '--trust-folder',
                                          '/x/code/sample', pid=app.pid)
        finally:
            app.kill()
            app.wait()
        self.assertEqual((code, state['pressed']), (3, []), out)

    def test_trust_waits_for_the_whole_dialog(self):
        partial = tree('Trust Project', text=TRUST) + '\n⚠️ PARTIAL TREE'
        whole = tree('Trust Project', text=f"{TRUST} Add IDE and 'other' folders")
        code, out, state = self.ready([self.dialog(partial, whole)], '--trust-folder', '/x/code/sample')
        self.assertEqual((code, state['pressed']), (3, []), out)

    def test_an_unknown_dialog_is_reported_and_never_pressed(self):
        # look-alike: the same button label in a dialog that is not on the list
        code, out, state = self.ready([self.dialog(tree('Accept', 'Skip for now', text='Licence terms'))])
        self.assertEqual((code, state['pressed']), (3, []), out)
        self.assertIn('AXButton (Accept), AXButton (Skip for now)', out)

    def test_a_dialog_that_does_not_close_stops_the_run(self):
        code, out, state = self.ready([self.dialog(SIGN_IN, stuck=True), MAIN])
        self.assertEqual((code, state['pressed']), (3, ['Skip for now'] * 3), out)

    def test_an_app_that_has_exited(self):
        gone = subprocess.Popen(['true'])
        gone.wait()
        code, out, _ = self.ready([MAIN], pid=gone.pid)
        self.assertEqual(code, 1)
        self.assertIn('exited', out)

    def test_an_app_that_shows_no_window(self):
        code, out, state = self.ready([{'id': 2, 'title': '', 'on': False, 'tree': [tree()]}], '--timeout', '1')
        self.assertEqual((code, state['read']), (1, []))
        self.assertIn('No window on screen', out)

    def test_hidden_placeholder_windows_are_never_read(self):
        code, _, state = self.ready([{'id': 2, 'title': '', 'on': False, 'tree': [tree()]}, MAIN])
        self.assertEqual((code, set(state['read'])), (0, {9}))


class MacWindowTests(unittest.TestCase):
    """Which window the goal loop takes as the main one."""

    def attach(self, frames):
        drv = MacKeysTests.load(self).Mac.__new__(MacKeysTests.load(self).Mac)
        drv.pid_arg, drv.window_arg, drv.ocr = 7, None, 'off'

        def call(tool, payload):
            if tool == 'list_windows':
                return {'windows': frames.pop(0) if len(frames) > 1 else frames[0]}
            return {'tree_markdown': next(w['tree'][0] for w in frames[0] if w['window_id'] == payload['window_id'])}
        drv.call = call
        drv.open({})
        return drv

    def window(self, wid, content, on=True):
        return {'window_id': wid, 'title': '', 'is_on_screen': on, 'tree': [content]}

    def test_a_dialog_already_open_is_read_as_a_popup(self):
        drv = self.attach([[self.window(5, SIGN_IN), self.window(9, tree('Run'))]])
        self.assertEqual((drv.window, drv.popups()), (9, [5]))

    def test_other_windows_already_open_are_left_out(self):
        drv = self.attach([[self.window(9, tree('Run')), self.window(8, tree('Run', text='another project'))]])
        self.assertEqual((drv.window, drv.popups()), (9, []))

    def test_an_unfamiliar_small_window_already_open_is_read_too(self):
        # an announcement no list knows: it blocked the app, and the model was never shown it
        sized = lambda w, width, height: {**w, 'bounds': {'width': width, 'height': height}}  # noqa: E731
        main = sized(self.window(9, tree('Run')), 1400, 800)
        news = sized(self.window(5, tree('Maybe later', text='Meet the new assistant')), 500, 300)
        empty = sized(self.window(6, tree()), 300, 60)  # Android Studio lists such placeholders: nothing to press there
        second = sized(self.window(7, tree('Run', text='another project')), 1300, 800)
        drv = self.attach([[empty, news, main, second]])
        self.assertEqual((drv.window, drv.popups()), (9, [5]))

    def test_waits_for_the_first_visible_window(self):
        hidden = self.window(2, tree(), on=False)
        drv = self.attach([[], [hidden], [hidden, self.window(9, tree('Run'))]])
        self.assertEqual(drv.window, 9)

    def test_a_closed_main_window_is_replaced_but_one_on_another_desktop_is_not(self):
        splash, main = self.window(1, tree()), self.window(9, tree('Run'))
        drv = self.attach([[splash], [main]])
        self.assertEqual((drv.popups(), drv.window), ([], 9))
        drv = self.attach([[main], [self.window(9, tree('Run'), on=False), self.window(4, tree('OK'))]])
        self.assertEqual((drv.popups(), drv.window), ([4], 9))


if __name__ == '__main__':
    unittest.main()


class MacKeysTests(unittest.TestCase):
    """A calculator has no focused text field: cua-driver refuses type_text, so keys go one key at a time."""

    def load(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location('local_ui_agent', ROOT / 'scripts/local-ui-agent.py')
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod

    def drive(self, refuse_type):
        mod = self.load()
        drv = mod.Mac.__new__(mod.Mac)
        drv.pid, drv.window, calls = 7, 9, []

        def call(tool, payload):
            calls.append((tool, payload.get('key') or payload.get('text'), *([payload['modifiers']] if 'modifiers' in payload else [])))
            if tool == 'type_text' and refuse_type:
                return {'status': 'refused', 'effect': 'refused', 'code': 'no_focused_text_input'}
            return {}
        drv.call = call
        return drv.act('keys', None, '(4+5)/3=-2*1%'), calls

    def test_refused_typing_falls_back_to_single_keys(self):
        problem, calls = self.drive(refuse_type=True)
        self.assertEqual(problem, '')
        self.assertEqual(calls[1:], [
            ('press_key', '9', ['shift']), ('press_key', '4'), ('press_key', '=', ['shift']), ('press_key', '5'),
            ('press_key', '0', ['shift']), ('press_key', '/'), ('press_key', '3'), ('press_key', '='),
            ('press_key', '-'), ('press_key', '2'), ('press_key', '8', ['shift']), ('press_key', '1'),
            ('press_key', '5', ['shift'])])

    def test_a_text_field_still_gets_one_type_call(self):
        problem, calls = self.drive(refuse_type=False)
        self.assertEqual((problem, calls), ('', [('type_text', '(4+5)/3=-2*1%')]))

    def test_typing_on_a_button_sends_the_keys_to_the_app(self):
        # Qwen4 typed "(45+55)/4=" onto Calculator's Equals button: a button takes no text, so it is a keys action.
        mod = self.load()
        drv = mod.Mac.__new__(mod.Mac)
        drv.pid, drv.window, calls = 7, 9, []

        def call(tool, payload):
            calls.append((tool, payload.get('element_token'), '+'.join([*payload.get('modifiers', []), payload.get('key') or payload.get('text')])))
            if tool == 'type_text' and not payload.get('element_token'):
                return {'status': 'refused', 'effect': 'refused', 'code': 'no_focused_text_input'}
            return {}
        drv.call = call
        button = {'snap': 's1', 'n': 4, 'line': 'AXButton (Equals) [id=Equals actions=[press]]'}
        self.assertEqual(drv.act('type', button, '(1)='), '')
        self.assertEqual(calls, [('type_text', None, '(1)='), ('press_key', None, 'shift+9'), ('press_key', None, '1'),
                                 ('press_key', None, 'shift+0'), ('press_key', None, '=')])
        # look-alike: a text field keeps its element-targeted type call
        calls.clear()
        field = {'snap': 's1', 'n': 2, 'line': 'AXTextField (Search) [id=search actions=[confirm]]'}
        drv.act('type', field, 'abc')
        self.assertEqual(calls, [('type_text', 's1:2', 'abc')])

    def test_fresh_clears_the_window_before_the_first_look(self):
        mod = self.load()
        drv = mod.Mac.__new__(mod.Mac)
        drv.bundle, drv.pid_arg, drv.window_arg, calls = 'com.apple.calculator', None, None, []

        def call(tool, payload):
            calls.append((tool, payload.get('key')))
            return {'pid': 7} if tool == 'launch_app' else {'windows': [{'window_id': 9}]}
        drv.call = call
        drv.open({'bundle_id': 'com.apple.calculator', 'fresh': True})
        self.assertEqual(calls[-2:], [('press_key', 'escape'), ('press_key', 'escape')])
        calls.clear()
        drv.open({'bundle_id': 'com.apple.calculator'})
        self.assertNotIn(('press_key', 'escape'), calls)


class MacFailureTests(unittest.TestCase):
    """Both were seen while testing a plugin in Android Studio."""

    load = MacKeysTests.load

    def driver(self, *replies):
        mod = self.load()
        patch = mock.patch.object(mod.time, 'sleep', lambda seconds: None)  # the real, shared time module: put it back
        patch.start()
        self.addCleanup(patch.stop)
        drv = mod.Mac.__new__(mod.Mac)
        drv.session, sent, left = 's', [], list(replies)

        def run(argv, timeout=60):
            sent.append(argv[2])
            return mod.subprocess.CompletedProcess(argv, 1, left.pop(0), '')
        mod.run = run
        return drv, sent

    def test_a_plain_text_error_is_a_refusal_not_a_crash(self):
        drv, sent = self.driver('tool failed: window is gone')
        self.assertEqual(drv.call('click', {}), {'status': 'refused', 'code': 'tool failed: window is gone'})
        self.assertEqual(sent, ['click'])  # an action is never sent twice: it may have happened

    def test_a_read_is_asked_again_once(self):
        drv, sent = self.driver('busy', '{"structuredContent": {"windows": [1]}}')
        self.assertEqual(drv.call('list_windows', {}), {'windows': [1]})
        drv, _ = self.driver('busy', 'busy')
        self.assertEqual(drv.call('list_windows', {})['code'], 'busy')

    def test_a_stopped_driver_service_is_named(self):
        drv, _ = self.driver('')
        drv.pid_arg, drv.bundle = None, 'com.example.app'
        with self.assertRaises(SystemExit) as stop:
            drv.open({})
        self.assertIn('--args serve', str(stop.exception))

    def test_a_menu_command_that_leads_nowhere_is_stopped(self):
        mod = self.load()
        taps, asked = [], []
        bar = {'line': 'AXMenuBarItem "Tools" [actions=[press]]', 'n': 1}
        export = {'line': 'AXMenuItem "Export" [actions=[press]]', 'n': 2}

        class Driver:
            def open(self, scenario): pass
            def observe(self): return [bar, export], 'nothing yet', ''
            def act(self, kind, item, value): taps.append(item['line'].split('"')[1]); return ''

        def ask(messages):
            asked.append(messages[1]['content'])
            return {'action': 'tap', 'n': (len(asked) - 1) % 2}
        mod.ask = ask
        args = types.SimpleNamespace(deny='$^', hint=None, max_steps=8, max_lines=80, settle=0)
        result = mod.scenario_run(Driver(), {'goal': 'export', 'expect': 'done$'}, args)
        self.assertEqual(taps.count('Export'), 2)
        self.assertIn('already run twice', asked[6])
        self.assertEqual(result['verdict'], 'FAIL')

    def test_the_largest_window_is_the_main_one_whatever_the_order(self):
        # Android Studio sometimes lists a small untitled window first; the project window was then never read
        small = {'window_id': 1, 'title': '', 'bounds': {'width': 300, 'height': 60, 'x': 0, 'y': 0}}
        main = {'window_id': 2, 'title': 'workspace', 'bounds': {'width': 1400, 'height': 816, 'x': 0, 'y': 0}}
        for windows in ([small, main], [main, small]):
            mod = self.load()
            drv = mod.Mac(types.SimpleNamespace(pid=7, window=None, bundle_id=None, ocr='off'))
            drv.windows = lambda: windows
            drv.read_tree = lambda window, **options: ([], '')
            drv.open({})
            self.assertEqual(drv.window, 2)

    def test_the_model_is_told_when_the_list_is_cut(self):
        mod, asked = self.load(), []

        class Driver:
            def open(self, scenario): pass
            def observe(self): return [{'line': f'AXButton "B{n}"', 'n': n} for n in range(5)], 'nothing yet', ''
        mod.ask = lambda messages: asked.append(messages[1]['content']) or {'action': 'done'}
        args = types.SimpleNamespace(deny='$^', hint=None, max_steps=1, max_lines=3, settle=0)
        mod.scenario_run(Driver(), {'goal': 'go', 'expect': 'done$'}, args)
        self.assertIn('2 more elements are not listed', asked[0])

    def scrolling(self, screens):
        """Always scroll down over these screens (the last one stays); the scrolls sent and what the model read."""
        mod, sent, asked = self.load(), [], []

        class Driver:
            def open(self, scenario): pass
            def observe(self): return [{'line': screens[min(len(sent), len(screens) - 1)], 'n': 1}], 'nothing yet', ''
            def act(self, kind, item, value): sent.append(value); return ''
        mod.ask = lambda messages: asked.append(messages[1]['content']) or {'action': 'scroll', 'dir': 'down'}
        args = types.SimpleNamespace(deny='$^', hint=None, max_steps=6, max_lines=80, settle=0)
        mod.scenario_run(Driver(), {'goal': 'find', 'expect': 'done$'}, args)
        return sent, asked

    def test_a_scroll_that_moves_nothing_is_reported_and_not_repeated(self):
        sent, asked = self.scrolling(['View "End"'])
        self.assertEqual(len(sent), 1)
        self.assertIn('nothing moved', asked[1])
        self.assertIn('REFUSED scroll down', asked[2])

    def test_a_scroll_that_moves_the_list_goes_on(self):
        sent, asked = self.scrolling([f'View "Row {n}"' for n in range(9)])
        self.assertEqual(len(sent), 6)
        self.assertNotIn('nothing moved', asked[-1])

    def test_repeated_done_claims_end_the_run(self):
        mod = self.load()
        asked = []

        class Driver:
            def open(self, scenario): pass
            def observe(self): return [{'line': 'AXButton "Go"', 'n': 1}], 'nothing yet', ''
        mod.ask = lambda messages: asked.append(1) or {'action': 'done'}
        args = types.SimpleNamespace(deny='$^', hint=None, max_steps=8, max_lines=80, settle=0)
        result = mod.scenario_run(Driver(), {'goal': 'go', 'expect': 'done$'}, args)
        self.assertEqual((result['verdict'], len(asked)), ('FAIL', 3))


if __name__ == '__main__':
    unittest.main()
