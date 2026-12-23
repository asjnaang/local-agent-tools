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
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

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
            calls.append((tool, payload.get('key') or payload.get('keys') or payload.get('text')))
            if tool == 'type_text' and refuse_type:
                return {'status': 'refused', 'effect': 'refused', 'code': 'no_focused_text_input'}
            return {}
        drv.call = call
        return drv.act('keys', None, '(4+5)/3=-2*1%'), calls

    def test_refused_typing_falls_back_to_single_keys(self):
        problem, calls = self.drive(refuse_type=True)
        self.assertEqual(problem, '')
        self.assertEqual(calls[1:], [
            ('hotkey', ['shift', '9']), ('press_key', '4'), ('hotkey', ['shift', '=']), ('press_key', '5'),
            ('hotkey', ['shift', '0']), ('hotkey', ['/']), ('press_key', '3'), ('hotkey', ['=']),
            ('hotkey', ['-']), ('press_key', '2'), ('hotkey', ['shift', '8']), ('press_key', '1'),
            ('hotkey', ['shift', '5'])])

    def test_a_text_field_still_gets_one_type_call(self):
        problem, calls = self.drive(refuse_type=False)
        self.assertEqual((problem, calls), ('', [('type_text', '(4+5)/3=-2*1%')]))

    def test_typing_on_a_button_sends_the_keys_to_the_app(self):
        # Qwen4 typed "(45+55)/4=" onto Calculator's Equals button: a button takes no text, so it is a keys action.
        mod = self.load()
        drv = mod.Mac.__new__(mod.Mac)
        drv.pid, drv.window, calls = 7, 9, []

        def call(tool, payload):
            calls.append((tool, payload.get('element_token'), payload.get('key') or payload.get('keys') or payload.get('text')))
            if tool == 'type_text' and not payload.get('element_token'):
                return {'status': 'refused', 'effect': 'refused', 'code': 'no_focused_text_input'}
            return {}
        drv.call = call
        button = {'snap': 's1', 'n': 4, 'line': 'AXButton (Equals) [id=Equals actions=[press]]'}
        self.assertEqual(drv.act('type', button, '(1)='), '')
        self.assertEqual(calls, [('type_text', None, '(1)='), ('hotkey', None, ['shift', '9']), ('press_key', None, '1'),
                                 ('hotkey', None, ['shift', '0']), ('hotkey', None, ['='])])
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
