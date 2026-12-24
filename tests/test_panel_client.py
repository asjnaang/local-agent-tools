"""panel_client.py and the web agent's use of it, against a stand-in debugging port (no browser, no model)."""
import base64
import hashlib
import http.server
import importlib.util
import json
from pathlib import Path
import struct
import sys
import threading
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'bin'))
import panel_client  # noqa: E402


def node(number, role, name, parent='1', **props):
    value = props.pop('value', None)
    out = {'nodeId': str(number), 'parentId': parent, 'role': {'value': role}, 'name': {'value': name}, 'childIds': [],
           'backendDOMNodeId': number, 'properties': [{'name': k, 'value': {'value': v}} for k, v in props.items()]}
    return dict(out, value={'value': value}) if value else out


def ax_tree():
    nodes = [node(5, 'button', 'Write report'), node(2, 'textbox', 'Title', value='old'), node(3, 'checkbox', 'Drafts', checked='false'),
             node(4, 'textbox', 'Password'), node(6, 'StaticText', 'words')]
    return [dict(node(1, 'document', '', parent=None), childIds=['2', '3', '4', '5', '6'])] + nodes


class Port(http.server.BaseHTTPRequestHandler):
    """A window "W" with one plugin panel "P"; another window "X" is listed first."""
    protocol_version = 'HTTP/1.1'

    def log_message(self, *args):
        pass

    def do_GET(self):
        if 'Upgrade' not in self.headers:
            body = json.dumps({'webSocketDebuggerUrl': f'ws://127.0.0.1:{self.server.server_port}/devtools/browser/1'}).encode()
            self.send_response(200)
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        accept = base64.b64encode(hashlib.sha1((self.headers['Sec-WebSocket-Key'] + '258EAFA5-E914-47DA-95CA-C5AB0DC85B11').encode()).digest())
        self.wfile.write(b'HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Accept: ' + accept + b'\r\n\r\n')
        self.close_connection = True
        while True:
            head = self.rfile.read(2)
            if len(head) < 2 or head[0] & 15 == 8:
                return
            n = head[1] & 127
            n = struct.unpack('>H', self.rfile.read(2))[0] if n == 126 else struct.unpack('>Q', self.rfile.read(8))[0] if n == 127 else n
            mask, data = self.rfile.read(4), self.rfile.read(n)
            if head[0] & 15 != 1:
                continue
            ask = json.loads(bytes(b ^ mask[i % 4] for i, b in enumerate(data)))
            self.server.asked.append(ask)
            reply = json.dumps({'id': ask['id'], 'result': self.server.answer(ask)}).encode()
            # a ping, an event and a reply in two pieces: what a real port may send between question and answer
            event = b'{"method":"Target.targetInfoChanged"}'
            half = len(reply) // 2
            self.wfile.write(b'\x89\x01p' + b'\x81' + bytes([len(event)]) + event + self.frame(1, reply[:half]) + self.frame(0x80, reply[half:]))

    @staticmethod
    def frame(first, data):
        return bytes([first, 127]) + struct.pack('>Q', len(data)) + data


class FakeApp(http.server.ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self):
        super().__init__(('127.0.0.1', 0), Port)
        self.asked, self.active, self.cover, self.focus = [], False, '', {'tag': 'INPUT', 'type': 'text', 'label': 'Title'}
        self.values = {'type': '', 'now': ''}
        threading.Thread(target=self.serve_forever, args=(0.02,), daemon=True).start()

    def answer(self, ask):
        method, params, session = ask['method'], ask['params'], ask.get('sessionId')
        if method == 'Target.getTargets':
            return {'targetInfos': [{'targetId': t, 'type': k} for t, k in (('X', 'page'), ('W', 'page'), ('P', 'iframe'))]}
        if method == 'Target.attachToTarget':
            return {'sessionId': 's' + params['targetId']}
        if method == 'DOM.getFrameOwner':
            return {'backendNodeId': 99}
        if method == 'Page.getFrameTree':
            return {'frameTree': {'frame': {'id': 'P'}}}
        if method == 'Page.createIsolatedWorld':
            return {'executionContextId': 7}
        if method == 'Accessibility.getFullAXTree':
            return {'nodes': ax_tree()}
        if method == 'DOM.resolveNode':
            return {'object': {'objectId': str(params['backendNodeId'])}}
        if method == 'Input.insertText':
            self.values['now'] = params['text']
        if method == 'Runtime.evaluate':
            if params['expression'] == 'performance.timeOrigin':
                return {'result': {'value': {'sX': 1.5, 'sW': 2.5}[session]}}
            if 'activeElement' in params['expression']:
                return {'result': {'value': json.dumps(self.focus)}}
            return {'result': {'value': json.dumps({'status': ['Report written'], 'fields': ['title=old'], 'text': 'Panel words'})}}
        if method == 'Runtime.callFunctionOn':
            code = params['functionDeclaration']
            value = ({'x': 100, 'y': 50, 'w': 300, 'h': 400, 'shown': True, 'active': self.active} if code == panel_client.FRAME else
                     {'x': 10, 'y': 20} if code == panel_client.PLACE else self.cover if code == panel_client.HIT else
                     'INPUT' if 'tagName}' in code else ('password' if params['objectId'] == '4' else 'text') if 'this.type' in code else
                     self.values['now'] if 'innerText' in code else False if 'aria-checked' in code else '')
            return {'result': {'value': value}}
        return {}

    def did(self, method):
        return [a for a in self.asked if a['method'] == method]


def load_agent():
    spec = importlib.util.spec_from_file_location('local_web_agent', ROOT / 'scripts/local-web-agent.py')
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class PanelTests(unittest.TestCase):
    WINDOW = '- tab "Explorer" [ref=e1]\n- Iframe [ref=e2]'

    def setUp(self):
        self.app = FakeApp()
        self.addCleanup(self.app.server_close)
        self.addCleanup(self.app.shutdown)
        self.agent, self.sent = load_agent(), []
        patch = mock.patch.object(self.agent, 'ab', side_effect=self.browser)
        patch.start()
        self.addCleanup(patch.stop)
        self.agent.attach_panels('s', str(self.app.server_port))
        self.addCleanup(self.agent.close_panels, 's')

    def browser(self, session, *args, timeout=60):
        self.sent.append(args)
        if args[:1] == ('snapshot',):
            return 0, self.WINDOW, ''
        if args == ('eval', 'performance.timeOrigin'):
            return 0, '2.5', ''
        if args == ('eval', self.agent.PAGE):
            return 0, json.dumps({'app': 'vscode', 'status': [], 'fields': [], 'text': 'Window words'}), ''
        return 0, '', ''

    def ref(self, text):
        self.snap, refs = self.agent.snapshot('s', 110)
        return next(r for r, line in refs.items() if text in line)

    def test_the_controls_inside_a_panel_are_listed_in_reading_order_after_the_windows_own(self):
        self.ref('Title')
        self.assertEqual(self.snap.splitlines()[2:], [
            '- Panel "" (its controls):', '  - textbox "Title" [ref=e3]: old', '  - checkbox "Drafts" [checked=false, ref=e4]',
            '  - textbox "Password" [ref=e5]', '  - button "Write report" [ref=e6]'])

    def test_a_long_window_does_not_push_the_panel_past_the_line_cap(self):
        self.WINDOW = '\n'.join(f'- button "B{n}" [ref=e{n}]' for n in range(1, 300))
        self.ref('Title')
        self.assertIn('Write report', self.snap)
        self.assertLessEqual(len(self.snap.splitlines()), 110)

    def test_a_click_is_a_real_mouse_click_at_the_panels_place_in_the_right_window(self):
        self.assertEqual(self.agent.perform('s', ['click', '@' + self.ref('Write report')])[0], 0)
        mouse = self.app.did('Input.dispatchMouseEvent')
        self.assertEqual([m['params']['type'] for m in mouse], ['mouseMoved', 'mousePressed', 'mouseReleased'])
        self.assertEqual({(m['sessionId'], m['params']['x'], m['params']['y']) for m in mouse}, {('sW', 110, 70)})
        self.assertFalse([a for a in self.sent if a[0] == 'click'])

    def test_a_click_is_not_made_when_the_window_covers_the_panel(self):
        ref, self.app.cover = self.ref('Write report'), 'div.dialog'
        code, _, error = self.agent.perform('s', ['click', '@' + ref])
        self.assertEqual((code, 'div.dialog' in error), (1, True))
        self.assertFalse(self.app.did('Input.dispatchMouseEvent'))

    def test_a_control_of_the_window_still_goes_to_the_browser_tool(self):
        self.ref('Title')
        self.agent.perform('s', ['click', '@e1'])
        self.assertEqual(self.sent[-1], ('click', '@e1'))
        self.assertFalse(self.app.did('Input.dispatchMouseEvent'))

    def test_a_box_is_filled_and_long_text_survives_the_connection(self):
        text = 'src docs ' * 9000
        self.assertEqual(self.agent.perform('s', ['fill', '@' + self.ref('Title'), text])[0], 0)
        self.assertEqual(self.app.did('Input.insertText')[0]['params']['text'], text)

    def test_a_password_box_in_a_panel_is_never_filled(self):
        self.assertEqual(self.agent.perform('s', ['fill', '@' + self.ref('Password'), 'x'])[0], 1)
        self.assertFalse(self.app.did('Input.insertText'))

    def test_keys_go_to_the_panel_that_has_the_keyboard_and_obey_the_same_rules(self):
        a = self.agent
        self.assertNotIn('panel', a.focused('s') or {})  # the window has the keyboard
        self.app.active = True
        focus = a.focused('s')
        self.assertIsNone(a.key_refusal('keys', 'hi', focus, a.DENY, False))
        self.assertEqual(a.type_keys('s', 'keys', 'hi', focus)[0], 0)
        self.assertEqual([(k['sessionId'], k['params'].get('text')) for k in self.app.did('Input.dispatchKeyEvent')],
                         [('sP', 'h'), ('sP', None), ('sP', 'i'), ('sP', None)])
        self.app.focus = {'tag': 'INPUT', 'type': 'password'}
        self.assertIn('credential', a.key_refusal('keys', 'hi', a.focused('s'), a.DENY, True))
        self.app.focus = {'tag': 'BUTTON', 'text': 'Delete all'}
        self.assertIn('denied', a.key_refusal('press', 'Enter', a.focused('s'), a.DENY, True))

    def test_keys_are_refused_when_the_panel_with_the_keyboard_cannot_be_read(self):
        self.app.active, self.app.focus = True, None
        self.assertIsNone(self.agent.focused('s'))

    def test_the_check_sees_the_panels_text_and_status(self):
        for words in ('Window words', 'Panel words', 'Report written', 'title=old'):
            self.assertTrue(self.agent.met('s', words)[0], words)

    def test_another_machine_is_never_contacted(self):
        with mock.patch.object(panel_client.urllib.request, 'build_opener', side_effect=AssertionError('contacted')):
            for address in ('http://192.0.2.1:9333', 'ws://example.com:9333/devtools/browser/1'):
                with self.assertRaises(panel_client.PanelError):
                    panel_client.Panels(address)


if __name__ == '__main__':
    unittest.main()
