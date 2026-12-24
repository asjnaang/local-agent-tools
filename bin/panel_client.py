#!/usr/bin/env python3
"""Read and use plugin panels (webviews) of an app opened on a debugging port, for agentic-web-agent --cdp.

A VS Code extension's panel is a cross-origin frame with its own debugging target. agent-browser lists it only as
"Iframe" and always attaches to the window, so this talks to the target directly: controls come from its
accessibility tree, clicks are real mouse events in the window at the control's place, text and keys go to the panel.
Loopback only, standard library only, Python 3.9."""
from __future__ import annotations

import base64
import json
import os
import re
import socket
import struct
import sys
import time
import urllib.parse
import urllib.request

import llm_client

ROLES = {'button', 'link', 'textbox', 'searchbox', 'combobox', 'listbox', 'checkbox', 'radio', 'switch', 'slider',
         'spinbutton', 'tab', 'menuitem', 'menuitemcheckbox', 'menuitemradio', 'treeitem', 'option', 'heading'}
ROLE_NAMES = {'ComboBoxMenuButton': 'combobox', 'ToggleButton': 'button'}
STATES = ('checked', 'pressed', 'expanded', 'selected', 'disabled')
KEYS = {'enter': ('Enter', 13, '\r'), 'return': ('Enter', 13, '\r'), 'tab': ('Tab', 9, ''), 'escape': ('Escape', 27, ''),
        'backspace': ('Backspace', 8, ''), 'delete': ('Delete', 46, ''), 'space': (' ', 32, ' '), ' ': (' ', 32, ' '),
        'arrowleft': ('ArrowLeft', 37, ''), 'arrowup': ('ArrowUp', 38, ''), 'arrowright': ('ArrowRight', 39, ''),
        'arrowdown': ('ArrowDown', 40, ''), 'pageup': ('PageUp', 33, ''), 'pagedown': ('PageDown', 34, ''),
        'end': ('End', 35, ''), 'home': ('Home', 36, ''), **{f'f{n}': (f'F{n}', 111 + n, '') for n in range(1, 13)}}
MODIFIERS = {'alt': 1, 'control': 2, 'ctrl': 2, 'meta': 4, 'cmd': 4, 'shift': 8}

# The middle of an element (or of its label, when the real input is hidden), measured from the panel's own corner,
# and what would really receive a click there.
PLACE = """function(){let e=this.nodeType===1?this:this.parentElement;e.scrollIntoView({block:'center',inline:'nearest'});
let r=e.getBoundingClientRect();const l=e.labels&&e.labels[0];
if((r.width<2||r.height<2)&&l){e=l;r=e.getBoundingClientRect()}
if(r.width<1||r.height<1)return{error:'it is not visible'};
let x=r.left+r.width/2,y=r.top+r.height/2;const d=e.ownerDocument;
let h=d.elementFromPoint(x,y);while(h&&h.shadowRoot){const i=h.shadowRoot.elementFromPoint(x,y);if(!i||i===h)break;h=i}
const own=[e,this,...(this.labels||[])];
if(!h)return{error:'it is outside the visible part of the panel'};
if(!own.some(o=>o.contains(h)||h.contains(o)&&h.tagName==='LABEL'||o.getRootNode().host===h))
return{error:'another element covers it: '+h.tagName.toLowerCase()+' '+(h.innerText||'').trim().slice(0,40)};
for(let w=d.defaultView;w!==w.parent;w=w.parent){let f;try{f=w.frameElement}catch(_){break}if(!f)break;
const b=f.getBoundingClientRect();x+=b.left+f.clientLeft;y+=b.top+f.clientTop}
return{x,y}}"""
FRAME = """function(){const r=this.getBoundingClientRect();return{x:r.left+this.clientLeft,y:r.top+this.clientTop,
w:r.width,h:r.height,shown:r.width>1&&r.height>1&&this.checkVisibility({visibilityProperty:true}),
active:this.ownerDocument.activeElement===this}}"""
HIT = "function(x,y){const h=document.elementFromPoint(x,y);return h===this?'':(h?h.tagName.toLowerCase()+'.'+h.className:'nothing')}"
CHOOSE = """function(want){let s=this;if(s.tagName==='OPTION'){want=s.text;s=s.closest('select')}
if(!s||s.tagName!=='SELECT')return'not a select box';const t=want.trim();
const o=[...s.options].find(o=>o.text.trim()===t||o.label===t)||[...s.options].find(o=>o.value===t);
if(!o)return'no option '+JSON.stringify(t);if(o.disabled)return'that option is disabled';s.focus();
if(s.multiple)o.selected=true;else s.value=o.value,o.selected=true;
s.dispatchEvent(new Event('input',{bubbles:true}));s.dispatchEvent(new Event('change',{bubbles:true}));return''}"""


class PanelError(Exception):
    pass


class Socket:
    """The little of WebSocket (RFC 6455) a debugging port needs: text messages, one caller, no extensions."""

    def __init__(self, url, timeout=15):
        parts = urllib.parse.urlsplit(url)
        self.sock = socket.create_connection((parts.hostname, parts.port), timeout)
        self.data = b''
        key = base64.b64encode(os.urandom(16)).decode()
        self.sock.sendall((f'GET {parts.path or "/"} HTTP/1.1\r\nHost: {parts.netloc}\r\nUpgrade: websocket\r\n'
                           f'Connection: Upgrade\r\nSec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n').encode())
        while b'\r\n\r\n' not in self.data:
            self._more()
        head, self.data = self.data.split(b'\r\n\r\n', 1)
        if b' 101 ' not in head.split(b'\r\n')[0]:
            raise OSError('the debugging port refused the connection')

    def _more(self):
        piece = self.sock.recv(1 << 16)
        if not piece:
            raise OSError('the debugging port closed the connection')
        self.data += piece

    def _take(self, n):
        while len(self.data) < n:
            self._more()
        out, self.data = self.data[:n], self.data[n:]
        return out

    def send(self, text, opcode=1):
        body, mask = text if isinstance(text, bytes) else text.encode(), os.urandom(4)
        n = len(body)
        size = bytes([0x80 | n]) if n < 126 else b'\xfe' + struct.pack('>H', n) if n < 65536 else b'\xff' + struct.pack('>Q', n)
        pad = (mask * (n // 4 + 1))[:n]
        masked = (int.from_bytes(body, 'big') ^ int.from_bytes(pad, 'big')).to_bytes(n, 'big')
        self.sock.sendall(bytes([0x80 | opcode]) + size + mask + masked)

    def receive(self):
        message = b''
        while True:
            first, second = self._take(2)
            n = second & 127
            if n > 125:
                n = struct.unpack('>H', self._take(2))[0] if n == 126 else struct.unpack('>Q', self._take(8))[0]
            body, opcode = self._take(n), first & 15
            if opcode == 8:
                raise OSError('the debugging port closed the connection')
            if opcode == 9:
                self.send(body, 10)
            elif opcode < 3:
                message += body
                if first & 0x80:
                    return message.decode('utf-8', 'replace')

    def close(self):
        self.sock.close()


def browser_socket(cdp):
    """The browser's WebSocket address for a --cdp value (a port or a loopback URL); None for anything else."""
    base = f'http://127.0.0.1:{cdp}' if str(cdp).isdigit() else str(cdp)
    if not llm_client.is_loopback(base):
        return None
    parts = urllib.parse.urlsplit(base)
    with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(
            f'http://{parts.netloc}/json/version', timeout=10) as reply:
        url = json.load(reply)['webSocketDebuggerUrl']
    return url if llm_client.is_loopback(url) else None


class Panels:
    """The visible panels of one window. window_id is performance.timeOrigin of the page agent-browser drives, so
    controls of another window of the same app are never mixed in."""

    def __init__(self, cdp, window_id=None):
        url = browser_socket(cdp)
        if not url:
            raise PanelError('panels are read only on this machine (a port or a loopback address)')
        self.socket, self.count = Socket(url), 0
        self.sessions, self.refs, self.panels = {}, {}, []
        pages = [t for t in self.call('Target.getTargets')['targetInfos'] if t['type'] == 'page']
        self.page = None
        for target in pages:
            session = self.attach(target['targetId'])
            if window_id is None or self.evaluate(session, 'performance.timeOrigin') == window_id:
                self.page = session
                break
        if not self.page:
            raise PanelError('the window was not found on the debugging port')

    def call(self, method, params=None, session=None):
        self.count += 1
        want, message = self.count, {'id': self.count, 'method': method, 'params': params or {}}
        if session:
            message['sessionId'] = session
        self.socket.send(json.dumps(message))
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            reply = json.loads(self.socket.receive())
            if reply.get('id') == want:
                if 'error' in reply:
                    raise PanelError(f"{method}: {reply['error'].get('message', '')}")
                return reply.get('result', {})
        raise PanelError(f'{method}: no answer in 15 s')

    def attach(self, target):
        if target not in self.sessions:
            session = self.call('Target.attachToTarget', {'targetId': target, 'flatten': True})['sessionId']
            # a test window is often behind others; without this the panel believes it has no focus
            self.call('Emulation.setFocusEmulationEnabled', {'enabled': True}, session)
            self.sessions[target] = session
        return self.sessions[target]

    def evaluate(self, session, expression, frame=None):
        """Value of an expression; in a frame it runs in a separate world, so the page's own scripts never see it."""
        params = {'expression': expression, 'returnByValue': True}
        if frame:
            params['contextId'] = self.call('Page.createIsolatedWorld', {'frameId': frame, 'worldName': 'panel-client'},
                                            session)['executionContextId']
        reply = self.call('Runtime.evaluate', params, session)
        if 'exceptionDetails' in reply:
            raise PanelError('the panel could not be read')
        return reply['result'].get('value')

    def on_node(self, session, node, function, *args):
        found = self.call('DOM.resolveNode', {'backendNodeId': node}, session)['object']['objectId']
        reply = self.call('Runtime.callFunctionOn', {'objectId': found, 'functionDeclaration': function,
                                                     'arguments': [{'value': a} for a in args], 'returnByValue': True}, session)
        if 'exceptionDetails' in reply:
            raise PanelError('the control could not be used')
        return reply['result'].get('value')

    def refresh(self):
        """Find the visible panels again: opening, closing or reloading one replaces its target."""
        targets = [t for t in self.call('Target.getTargets')['targetInfos'] if t['type'] == 'iframe']
        live, self.panels = {t['targetId'] for t in targets}, []
        for target in targets:
            try:
                owner = self.call('DOM.getFrameOwner', {'frameId': target['targetId']}, self.page)['backendNodeId']
                box = self.on_node(self.page, owner, FRAME)
                if not box['shown']:
                    continue
                session = self.attach(target['targetId'])
                frames, todo = [], [self.call('Page.getFrameTree', session=session)['frameTree']]
                while todo:
                    tree = todo.pop(0)
                    frames.append(tree['frame']['id'])
                    todo += tree.get('childFrames', [])
                self.panels.append({'session': session, 'owner': owner, 'box': box, 'frames': frames})
            except PanelError:
                continue  # another window's panel, or one that closed while it was read
        self.sessions = {t: s for t, s in self.sessions.items() if t in live or s == self.page}
        return self.panels

    def snapshot(self, first_ref, open_details=True):
        """Lines like agent-browser's `snapshot -i` for every visible panel, numbered from first_ref."""
        lines, self.refs, number = [], {}, first_ref
        for panel in self.refresh():
            inside, title = [], ''
            for frame in panel['frames']:
                try:
                    if open_details:
                        self.evaluate(panel['session'], "document.querySelectorAll('details:not([open])').forEach(d=>d.open=true)", frame)
                    nodes = self.call('Accessibility.getFullAXTree', {'frameId': frame}, panel['session'])['nodes']
                except PanelError:
                    continue
                for node in in_order(nodes):
                    role = (node.get('role') or {}).get('value', '')
                    role, name = ROLE_NAMES.get(role, role), ' '.join(str((node.get('name') or {}).get('value') or '').split())
                    if role == 'Iframe':
                        title = title or name
                    if node.get('ignored') or role not in ROLES or not node.get('backendDOMNodeId'):
                        continue
                    states = {p['name']: p['value'].get('value') for p in node.get('properties', [])}
                    shown = [f'{s}={str(states[s]).lower()}' for s in STATES if s in states and not (s in ('selected', 'disabled') and not states[s])]
                    value = str((node.get('value') or {}).get('value', ''))
                    ref = f'e{number}'
                    number += 1
                    self.refs[ref] = (panel, node['backendDOMNodeId'], states.get('checked'))
                    inside.append(f'  - {role} "{name[:120]}" [{", ".join(shown + ["ref=" + ref])}]' + (f': {value[:120]}' if value else ''))
            if inside:
                lines += [f'- Panel "{title}" (its controls):'] + inside
        return lines

    def state(self, expression):
        """The given page-reading expression's value for every readable frame of every visible panel."""
        found = []
        for panel in self.refresh():
            for frame in panel['frames']:
                try:
                    found.append(json.loads(self.evaluate(panel['session'], expression, frame)))
                except (PanelError, TypeError, ValueError):
                    continue
        return found

    def focus(self, expression):
        """What has the keyboard inside a panel, or None when no panel has it. Only 'panel' is set when it cannot be read."""
        for panel in self.refresh():
            if panel['box']['active']:
                for value in reversed([v for v in (self._focus(panel, f, expression) for f in panel['frames']) if v]):
                    if value.get('tag') != 'IFRAME':
                        return dict(value, panel=panel)
                return {'panel': panel}
        return None

    def _focus(self, panel, frame, expression):
        try:
            return json.loads(self.evaluate(panel['session'], expression, frame))
        except (PanelError, TypeError, ValueError):
            return None

    def _click(self, panel, node):
        spot = self.on_node(panel['session'], node, PLACE)
        if spot.get('error'):
            raise PanelError(spot['error'])
        box = self.on_node(self.page, panel['owner'], FRAME)
        x, y = box['x'] + spot['x'], box['y'] + spot['y']
        cover = self.on_node(self.page, panel['owner'], HIT, x, y)
        if cover:
            raise PanelError(f'the app shows something over the panel ({cover[:60]}); close it first')
        for kind, held in (('mouseMoved', 0), ('mousePressed', 1), ('mouseReleased', 0)):
            self.call('Input.dispatchMouseEvent', {'type': kind, 'x': x, 'y': y, 'button': 'none' if kind == 'mouseMoved' else 'left',
                                                   'buttons': held, 'clickCount': 0 if kind == 'mouseMoved' else 1}, self.page)

    def act(self, kind, ref, value=''):
        """Do one action on a control from the last snapshot. Returns (exit code, output, error) like agent-browser."""
        if ref not in self.refs:
            return 1, '', 'that control is gone; use the current snapshot'
        panel, node, checked = self.refs[ref]
        session = panel['session']
        try:
            tag = self.on_node(session, node, 'function(){return this.tagName}')
            if kind == 'select' or (kind == 'click' and tag == 'OPTION'):
                error = self.on_node(session, node, CHOOSE, value)
                return (1, '', error) if error else (0, 'ok', '')
            if kind == 'click' and tag == 'SELECT':
                return 1, '', 'use select with the option text for this box'
            if kind in ('check', 'uncheck'):
                want = kind == 'check'
                if checked is None:
                    return 1, '', 'this control cannot be checked'
                read = "function(){return 'checked' in this?this.checked:this.getAttribute('aria-checked')==='true'}"
                if self.on_node(session, node, read) != want:
                    self._click(panel, node)
                return 0, 'ok', ''
            if kind == 'fill':
                if self.on_node(session, node, "function(){return this.type||''}") == 'password':
                    return 1, '', 'typing into a password box is never allowed'
                self._click(panel, node)
                self.on_node(session, node, "function(){this.focus();if(this.select)this.select();else getSelection().selectAllChildren(this)}")
                if value:
                    self.call('Input.insertText', {'text': value}, session)
                else:
                    self.press('Backspace', panel)
                now = self.on_node(session, node, "function(){return 'value' in this?this.value:this.innerText}")
                return (0, 'ok', '') if (now or '').strip() == value.strip() else (1, '', f'the box now holds {str(now)[:60]!r}')
            self._click(panel, node)
            return 0, 'ok', ''
        except PanelError as error:
            return 1, '', str(error)

    def press(self, key, panel):
        *held, last = [key] if key in ('+', ' ') else re.split(r'\+(?=.)', key)
        try:
            flags = sum({MODIFIERS[h.lower()] for h in held})
        except KeyError:
            raise PanelError(f'unknown key {key!r}') from None
        if last.lower() in KEYS:
            name, code, text = KEYS[last.lower()]
        elif len(last) == 1:
            name, code, text = last, ord(last.upper()) if last.isalnum() and last.isascii() else 0, last
        else:
            raise PanelError(f'unknown key {key!r}')
        event = {'key': name, 'code': 'Space' if name == ' ' else f'Key{last.upper()}' if len(last) == 1 and last.isascii() and last.isalpha() else name,
                 'windowsVirtualKeyCode': code, 'modifiers': flags}
        down = dict(event, type='rawKeyDown')
        if text and not flags & 7:
            down.update(type='keyDown', text=text)
        if last.lower() == 'a' and flags == (4 if sys.platform == 'darwin' else 2):
            down['commands'] = ['selectAll']
        self.call('Input.dispatchKeyEvent', down, panel['session'])
        self.call('Input.dispatchKeyEvent', dict(event, type='keyUp'), panel['session'])

    def keys(self, kind, value, panel):
        """Press a key or type text in the panel that has the keyboard."""
        try:
            for key in [value] if kind == 'press' else ['Enter' if c == '\n' else c for c in value]:
                self.press(key, panel)
            return 0, 'ok', ''
        except PanelError as error:
            return 1, '', str(error)

    def close(self):
        self.socket.close()


def in_order(nodes):
    """Accessibility nodes in reading order (the port returns them level by level)."""
    by_id, out = {n['nodeId']: n for n in nodes}, []
    todo = [n['nodeId'] for n in nodes if n.get('parentId') not in by_id][::-1]
    while todo:
        node = by_id.get(todo.pop())
        if node:
            out.append(node)
            todo += node.get('childIds', [])[::-1]
    return out
