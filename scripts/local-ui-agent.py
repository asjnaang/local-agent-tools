#!/usr/bin/env python3
"""Drive an Android app or a native macOS app with the local model only: zero cloud tokens inside the loop.

    scripts/local-ui-agent.py android --serial emulator-5556 --package com.android.settings \
        --goal "Open About emulated device" --expect 'Android version'
    scripts/local-ui-agent.py ready --pid 4242 --expect 'sample . build.gradle' --trust-folder ~/code/sample
    scripts/local-ui-agent.py mac --bundle-id com.apple.calculator --goal "Compute 12 x 7" --expect '84'
    scripts/local-ui-agent.py android --serial S --scenarios scenarios.json --json results.json

Each step reads the screen as text (Android: `uiautomator dump`; macOS: cua-driver accessibility tree),
numbers the actionable elements, asks the local OpenAI-compatible server (LOCAL_LLM_URL, default
http://127.0.0.1:$SIDEKICK_PORT/v1, optional LOCAL_LLM_KEY) for one JSON action, and performs it. The run
passes only when --expect (a regex) matches the visible text, checked by this script, never by the
model's claim. Taps on labels matching --deny are refused; typing into password, token, card or PIN
fields is always refused. Web pages use scripts/local-web-agent.py (same rules, agent-browser driver);
Electron apps such as VS Code are web pages too (references/computer-use.md).

`ready` uses no model: it clears the known startup dialogs of an IDE you just launched (STARTUP below) until
--expect matches a window's title or text. Exit 0 ready, 1 not ready in time, 3 a person must look.
"""
import argparse
import json
import os
import re
import subprocess
import sys
import time
import xml.etree.ElementTree as ET

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'bin'))
import llm_client  # noqa: E402  loopback-only client and robust reply parsing

DENY = (r'\b(delete|remove|erase|reset|uninstall|clear (data|storage|cache)|force stop|format|factory|'
        r'sign ?(in|out|up)|log ?(in|out)|register|buy|pay|checkout|purchase|submit|send|install|update now|'
        r'allow|grant|trust|turn off|power off|restart|shut ?down)\b')
SECRET = r'password|passwd|\bpw\b|secret|token|api.?key|card number|cvv|cvc|\botp\b|\bpin\b|AXSecureTextField'
VISION = os.environ.get('NATIVE_VISION', os.path.join(os.environ.get('AGENTIC_MEDIA_HOME') or os.path.expanduser('~/.local/share/agentic-media'), 'bin/native-vision'))
SYSTEM = ('You operate an app through a numbered list of its on-screen elements to reach a goal. Reply with '
          'ONE JSON object only, no prose:\n{"action":"tap","n":N} | {"action":"type","n":N,"text":"..."} | '
          '{"action":"keys","text":"..."} (type into the focused window, e.g. "12*7=") | '
          '{"action":"scroll","dir":"down"|"up"} | {"action":"back"} | {"action":"done"}\n'
          'For a sequence of keypresses or a calculation prefer one keys action over many taps. '
          'Use numbers from the CURRENT list only; they change after every action. If the target is not '
          'listed, scroll. Type exactly the value the goal names. Do not repeat an action the history shows '
          'already happened. Say done only when the list shows the goal is met.')


def adb_text(value):
    """`adb shell input text` goes through the device shell: one line only, metacharacters escaped."""
    value = re.sub(r'[\r\n]+', ' ', value)
    return re.sub(r'([\\\'"`$&|;<>()*?!#~])', r'\\\1', value).replace(' ', '%s')


def run(argv, timeout=60):
    return subprocess.run(argv, capture_output=True, text=True, timeout=timeout)


# Startup dialogs `ready` may answer: (name, text that identifies the dialog, the one button it presses). All were read
# from real windows. Signing in, accepting terms, sending data and installing are never on this list.
STARTUP = [('trust', r"Trust all projects in '", 'Trust Project'),
           ('sign-in', r'Sign in to Android Studio', 'Skip for now'),
           ('usage data', r'Allow Google to collect usage data', "Don't send")]


def plain(text):
    return text.replace('\u2019', "'")


def startup_dialog(text):
    return next((d for d in STARTUP if re.search(d[1], plain(text))), None)


def button(items, label):
    """The button with exactly this label: "Trust Project" is not "Trust Project and Install"."""
    pattern = rf'AXButton (?:\({re.escape(label)}\)|"{re.escape(label)}")(?: \[|$)'
    return next((it for it in items if re.match(pattern, plain(it['line']))), None)


def trusts_only(text, folder, command):
    """The dialog shows folder names, not paths. The parent's name must match, and the folder itself must be named by
    the dialog or be an argument of the running app."""
    if not folder:
        return False
    given = os.path.abspath(os.path.expanduser(folder))
    path = os.path.realpath(os.path.expanduser(folder))
    own, parent = os.path.basename(path), os.path.basename(os.path.dirname(path))
    parents = re.findall(r"Trust all projects in '([^']+)' folder", plain(text))
    owns = re.findall(r"Add IDE and '([^']+)' folders", plain(text))
    opened = any(re.search(r'(^|\s)' + re.escape(f) + r'/?(\s|$)', command) for f in (given, path))
    return bool(parents) and all(p == parent for p in parents) and (all(o == own for o in owns) if owns else opened)


class Android:
    """uiautomator dump to read, adb input to act. No Maestro, Appium or app instrumentation."""

    def __init__(self, args):
        self.adb = ['adb'] + (['-s', args.serial] if args.serial else [])
        self.package = args.package

    def sh(self, *cmd, timeout=60):
        return run(self.adb + ['shell', *cmd], timeout).stdout

    def open(self, scenario):
        package = scenario.get('package', self.package)
        if package:
            comp = self.sh('cmd', 'package', 'resolve-activity', '--brief', '-c', 'android.intent.category.LAUNCHER',
                           package).strip().splitlines()[-1:]
            if comp and '/' in comp[0]:  # fresh: force-stop and clear the task so each scenario starts at the top
                flags = ['-S', '--activity-clear-task'] if scenario.get('fresh') else []
                self.sh('am', 'start', '-W', *flags, '-n', comp[0])
            else:
                self.sh('monkey', '-p', package, '-c', 'android.intent.category.LAUNCHER', '1')
            time.sleep(1.5)
        size = re.search(r'(\d+)x(\d+)', self.sh('wm', 'size'))
        self.w, self.h = (int(size.group(1)), int(size.group(2))) if size else (1080, 1920)

    def dump(self):
        out = ''
        for _ in range(4):  # the dump fails ("could not get idle state") while the screen animates
            out = run(self.adb + ['exec-out', 'uiautomator', 'dump', '/dev/tty'], 60).stdout
            if '<hierarchy' in out:
                return ET.fromstring(out[out.find('<?xml') if '<?xml' in out else out.find('<hierarchy'):out.rfind('>') + 1])
            time.sleep(1)
        raise RuntimeError(out.strip()[:120] or 'uiautomator dump failed')

    def observe(self):
        try:
            root = self.dump()
        except (RuntimeError, ET.ParseError) as exc:
            return [], '', str(exc)
        items, texts = [], []

        def label(node):
            own = node.get('text') or node.get('content-desc') or ''
            if own:
                return own
            kids = [n.get('text') or n.get('content-desc') for n in node.iter() if n is not node]
            return ' / '.join(k for k in kids if k)[:80]

        def walk(node, inside):
            text = node.get('text') or node.get('content-desc') or ''
            if text:
                texts.append(text)
            cls = (node.get('class') or '').rsplit('.', 1)[-1]
            act = node.get('clickable') == 'true' or node.get('checkable') == 'true' or cls == 'EditText'
            b = re.findall(r'\d+', node.get('bounds') or '')
            if not inside and (act or text) and len(b) == 4 and node.get('enabled') != 'false':
                flags = [f for f in ('checked', 'selected', 'focused') if node.get(f) == 'true']
                rid = (node.get('resource-id') or '').rsplit('/', 1)[-1]
                secret = node.get('password') == 'true'
                items.append(dict(
                    text=node.get('text') or '', x=(int(b[0]) + int(b[2])) // 2, y=(int(b[1]) + int(b[3])) // 2, secret=secret,
                    line=f'{cls} "{label(node)}"' + (f' id={rid}' if rid else '') + (' [password]' if secret else '') +
                         ''.join(f' [{f}]' for f in flags) + ('' if act else ' (text)')))
            for child in node:
                walk(child, inside or act)
        walk(root, False)
        return items, '\n'.join(texts), ''

    def act(self, kind, item, value):
        if kind == 'back':
            self.sh('input', 'keyevent', 'KEYCODE_BACK')
        elif kind == 'keys':
            self.sh('input', 'text', adb_text(value))
        elif kind == 'scroll':
            lo, hi = int(self.h * .3), int(self.h * .75)
            y1, y2 = (lo, hi) if value == 'up' else (hi, lo)
            self.sh('input', 'swipe', str(self.w // 2), str(y1), str(self.w // 2), str(y2), '300')
        else:
            self.sh('input', 'tap', str(item['x']), str(item['y']))
            if kind == 'type':
                time.sleep(.5)
                if item.get('text'):  # replace, do not append: move to the end and delete what is there
                    self.sh('input', 'keyevent', 'KEYCODE_MOVE_END', *['KEYCODE_DEL'] * len(item['text']))
                self.sh('input', 'text', adb_text(value))
        return ''

    def close(self):
        pass


TEXT_ROLE = re.compile(r'AX(Text(Field|Area)|SecureTextField|SearchField|ComboBox)')


class Mac:
    """cua-driver accessibility tree; presses are delivered in the background (no pointer, no focus steal)."""

    def __init__(self, args):
        self.bundle, self.session = args.bundle_id, f'local-ui-{os.getpid()}'
        self.pid, self.window, self.ocr, self.pid_arg, self.window_arg = None, None, args.ocr, args.pid, args.window
        self.shot = os.path.join(os.environ.get('TMPDIR', '/tmp'), f'local-ui-{os.getpid()}.png')

    def call(self, tool, payload):
        for attempt in (1, 2):
            done = run(['cua-driver', 'call', tool, json.dumps({**payload, 'session': self.session})], 90)
            try:
                data = json.loads(done.stdout or '{}')
                return data.get('structuredContent', data)
            except ValueError:  # the driver reports some errors as plain text
                if attempt == 1 and tool in self.READS:
                    time.sleep(1)
                    continue
                return {'status': 'refused', 'code': done.stdout.strip()[:120]}

    READS = ('get_window_state', 'list_windows')  # safe to ask twice; an action might have happened already

    def key(self, base, name, *modifiers):
        """One key or shortcut. cua-driver 0.86 has no separate shortcut tool; 0.51 takes this form too."""
        return self.call('press_key', {**base, 'key': name, **({'modifiers': list(modifiers)} if modifiers else {})})

    def open(self, scenario):
        if self.pid_arg:  # attach to a running app window instead of launching
            self.pid = self.pid_arg
        else:
            started = self.call('launch_app', {'bundle_id': scenario.get('bundle_id', self.bundle)})
            if 'pid' not in started:  # empty when the driver's service is not running
                sys.exit(f"cua-driver could not open the app: {started.get('code') or 'no answer'}. If `cua-driver status` says it is "
                         'not running, start it with: open -n -g -a CuaDriver --args serve')
            self.pid = started['pid']
        windows = self.windows()
        for _ in range(20):  # an app that is still starting has no window yet
            if windows or self.window_arg:
                break
            time.sleep(0.5)
            windows = self.windows()
        if not (windows or self.window_arg):
            sys.exit(f'process {self.pid} has no window on screen')
        # A startup dialog that is already open is read as a popup, never taken for the main window.
        read = {w['window_id']: self.read_tree(w['window_id']) for w in windows if len(windows) > 1 and w['window_id'] != self.window_arg}
        dialogs = [wid for wid, (_, text) in read.items() if startup_dialog(text)]
        windows = [w for w in windows if w['window_id'] not in dialogs] or windows
        # The order says nothing: Android Studio can list a small untitled window before the project's.
        area = lambda w: w.get('bounds', {}).get('width', 0) * w.get('bounds', {}).get('height', 0)  # noqa: E731
        main = max(windows, key=area)
        self.window = self.window_arg or main['window_id']
        # So is any other small window with a button: an announcement or question that no list of dialogs knows.
        asks = [w['window_id'] for w in windows if w['window_id'] != self.window and area(w) < area(main) / 2
                and any('AXButton' in it['line'] for it in read.get(w['window_id'], ([], ''))[0])]
        if scenario.get('fresh'):  # clear what the last task left (Calculator keeps its display across launches)
            for _ in range(2):
                self.call('press_key', {'pid': self.pid, 'window_id': self.window, 'key': 'escape'})
        self.known = {w['window_id'] for w in windows} - set(asks)  # windows opened later (popups, dialogs) are read too

    def windows(self):
        """Windows on screen. A starting JVM also lists hidden placeholders; reading one takes up to 17 s."""
        found = self.call('list_windows', {'pid': self.pid}).get('windows', [])
        self.exist = {w['window_id'] for w in found}  # also those on another desktop
        return [w for w in found if w.get('is_on_screen', True)]

    def popups(self):
        listed = [w['window_id'] for w in self.windows()]
        if self.window not in self.exist and listed and not self.window_arg:  # the main window (a splash) was replaced
            self.window = next((w for w in listed if w in self.known), listed[0])
        return [w for w in listed if w not in self.known and w != self.window]

    def read_tree(self, window, **options):
        payload = {'pid': self.pid, 'window_id': window, 'include_screenshot': False, **options}
        state = self.call('get_window_state', payload)
        if len(re.findall(r'^\s*-?\s*\[\d+\]', state.get('tree_markdown', ''), re.M)) < 6:
            time.sleep(1)  # Java/Swing apps (Android Studio) build their accessibility tree on the first query
            state = self.call('get_window_state', payload)
        tree = state.get('tree_markdown', '')
        self.partial = bool(state.get('truncated') or not tree or 'PARTIAL TREE' in tree)
        items = [dict(n=int(m.group(1)), win=window, snap=state.get('snapshot_id'), line=m.group(2)[:110],
                      secret='AXSecureTextField' in m.group(2))
                 for m in re.finditer(r'^\s*-?\s*\[(\d+)\]\s*(.*)$', tree, re.M)]
        return items, re.sub(r'\[(?:\d+|[a-z_]+=[^\]]*)\]', '', tree)  # verify on labels, not [actions=...]

    def observe(self):
        items, texts = [], []
        for window in self.popups() + [self.window]:  # popups first: they are what the last action opened
            got, text = self.read_tree(window)
            seen = set()  # Swing lists expose each row twice (AXRow + AXStaticText): keep the first
            for it in got:
                key = re.sub(r'^\w+\s*|\s*\[[^\]]*\]', '', it['line'])
                if key and key in seen:
                    continue
                seen.add(key)
                items.append(dict(it, line=('(popup) ' if window != self.window else '') + it['line']))
            texts.append(text)
        if self.ocr == 'on' or (self.ocr == 'auto' and len(items) < 6):  # Java/Swing, canvas, games: read pixels
            ocr_items, text = self.read_pixels({'pid': self.pid, 'window_id': self.window})
            items, texts = items + ocr_items, texts + [text]
        return items, '\n'.join(texts), '' if items else 'nothing readable'

    def read_pixels(self, payload):
        """Window screenshot -> on-device Vision OCR boxes -> clickable text items at window-pixel centres."""
        self.call('get_window_state', {**payload, 'screenshot_out_file': self.shot})
        out = run([VISION, self.shot, '--mode', 'text'], 60).stdout
        with open(self.shot, 'rb') as fh:
            head = fh.read(24)
        width, height = int.from_bytes(head[16:20], 'big'), int.from_bytes(head[20:24], 'big')  # PNG IHDR
        blocks = json.loads(out or '{}').get('blocks', [])
        items = []
        for b in blocks:
            x, y, w, h = b['bounds']  # normalised, origin bottom-left
            items.append(dict(px=round((x + w / 2) * width), py=round((1 - y - h / 2) * height),
                              line=f'text "{b["text"][:80]}" (on screen)',
                              secret=bool(re.search(SECRET, b['text'], re.I))))
        return items, '\n'.join(b['text'] for b in blocks)

    def act(self, kind, item, value):
        base = {'pid': self.pid, 'window_id': (item or {}).get('win', self.window)}
        if kind == 'type' and item and 'px' not in item and not TEXT_ROLE.search(item.get('line', '')):
            kind = 'keys'  # typing onto a button or label (Calculator's "=") means pressing those keys in the app
        if kind == 'back':
            result = self.key(base, '[', 'cmd')
        elif kind == 'keys':
            result = self.call('type_text', {**base, 'text': value})
            if refusal(result) == 'no_focused_text_input':  # no text field (Calculator): send the keys one by one
                result = self.press_keys(base, value)
        elif kind == 'scroll':
            result = self.key(base, 'pageup' if value == 'up' else 'pagedown')
        elif 'px' in item:  # OCR item: pixel click at the text centre (needs a visible window)
            result = self.call('click', {**base, 'x': item['px'], 'y': item['py'], 'delivery_mode': 'background'})
            if kind == 'type' and result.get('status') != 'refused':
                result = self.call('type_text', {**base, 'text': value})
        elif kind == 'type':
            result = self.call('type_text', {**base, 'element_token': f"{item['snap']}:{item['n']}", 'text': value})
        else:
            result = self.call('click', {**base, 'element_token': f"{item['snap']}:{item['n']}",
                                         'delivery_mode': 'background'})
        return refusal(result)

    SHIFTED = {'(': '9', ')': '0', '+': '=', '*': '8', '%': '5'}

    def press_keys(self, base, text):
        result = {}
        for ch in text:
            result = self.key(base, self.SHIFTED[ch], 'shift') if ch in self.SHIFTED else self.key(base, ch)
            if refusal(result):
                break
        return result

    def close(self):
        if os.path.exists(self.shot):  # window screenshots are private screen content: never leave them behind
            os.remove(self.shot)
        if self.pid:
            self.call('end_session', {})


def ready(drv, args):
    """Answer known startup dialogs until --expect matches and stays for --hold seconds. Returns the exit code."""
    start, matched, pressed, still = time.time(), None, {}, {}
    drv.pid, others = args.pid, set()
    command = run(['ps', '-ww', '-o', 'command=', '-p', str(args.pid)]).stdout

    def say(text):
        print(f'  {time.time() - start:5.1f} s {text}', flush=True)

    def stop(window, why, items):
        labels = [it['line'].split(' [')[0] for it in items if it['line'].startswith('AXButton')]
        shot = os.path.join(os.environ.get('TMPDIR', '/tmp'), f'local-ui-ready-{os.getpid()}.png')
        drv.call('get_window_state', {'pid': drv.pid, 'window_id': window['window_id'], 'screenshot_out_file': shot})
        if os.path.exists(shot):
            os.chmod(shot, 0o600)
            run(['sips', '-Z', '800', shot])
        say(f"NEEDS A PERSON: {why}. Window {window.get('title')!r}, buttons: {', '.join(labels[:12]) or 'none'}"
            + (f'. Screenshot: {shot}' if os.path.exists(shot) else ''))
        return 3

    while matched or time.time() - start < args.timeout:  # a match near the end still gets its --hold time
        try:
            os.kill(drv.pid, 0)
        except ProcessLookupError:
            say('the app has exited')
            return 1
        hit, blocked = None, False
        others.clear()
        for window in drv.windows():
            wid, title = window['window_id'], window.get('title') or ''
            if title == 'splash':
                continue
            items, text = drv.read_tree(wid, timeout_ms=5000)
            known = startup_dialog(text)
            if known:
                name, _, label = known
                blocked, target = True, button(items, label)
                if not target:  # the tree of a Java dialog arrives in parts
                    if not drv.partial and time.time() - still.setdefault(wid, ('', time.time()))[1] > args.patience:
                        return stop(window, f'the {name} dialog has no "{label}" button', items)
                    continue
                if name == 'trust' and drv.partial:
                    continue  # judge the folder only on the whole dialog
                if name == 'trust' and not trusts_only(text, args.trust_folder, command):
                    return stop(window, 'the trust dialog does not name the folder given with --trust-folder', items)
                if pressed.get(wid, 0) == 3:
                    return stop(window, f'the {name} dialog stayed open after 3 presses', items)
                pressed[wid] = pressed.get(wid, 0) + 1
                problem = drv.act('tap', target, '')
                say(f'{name}: pressed "{label}"' + (f' FAILED {problem}' if problem else ''))
                continue
            found = re.search(args.expect, f'{title}\n{text}', re.M)
            if found:
                hit = found.group(0)[:100]
            elif not drv.partial and any(it['line'].startswith('AXButton') for it in items):
                others.add(title or 'untitled')
                seen = still.get(wid)
                if not seen or seen[0] != text:
                    still[wid] = (text, time.time())
                elif time.time() - seen[1] > args.patience:
                    return stop(window, f'unknown window, unchanged for {args.patience:g} s', items)
        if hit and not blocked:
            matched = matched or time.time()
            if time.time() - matched >= args.hold:
                say(f'READY: {hit}' + (f" (also open: {', '.join(sorted(others))})" if others else ''))
                return 0
        else:
            matched = None
        time.sleep(0.5)
    seen = ', '.join(w.get('title') or 'untitled' for w in drv.windows())
    say(f'NOT READY: /{args.expect}/ not found in {args.timeout:g} s. ' + (f'On screen: {seen}' if seen else
        'No window on screen: the app may have frozen while starting; start it again'))
    return 1


def refusal(result):
    """A cua-driver refusal code, or '' when the action was delivered. The driver reports it in status or in effect."""
    if result.get('status') == 'refused' or result.get('effect') == 'refused':
        return result.get('refusal', {}).get('code') or result.get('code') or 'refused'
    return ''


def ask(messages):
    url = llm_client.base_url()
    if not hasattr(ask, 'model'):
        ask.model = llm_client.pick_model('agent', url=url)
    reply = llm_client.chat(messages, ask.model, url=url, max_tokens=120, timeout=300, job='ui')['text']
    try:
        return llm_client.parse_json_reply(reply)
    except ValueError:
        return {'action': 'invalid', 'raw': llm_client.strip_noise(reply)[:80]}


def scenario_run(drv, sc, args):
    deny, hint = sc.get('deny', args.deny), sc.get('hint', args.hint)
    print(f"- goal: {sc['goal']}", flush=True)
    drv.open(sc)
    history, commands, claims, start = [], [], 0, time.time()
    scrolled, stuck = None, None  # the last scroll and what it started from; the direction with nothing more to show
    for step in range(1, sc.get('steps', args.max_steps) + 1):
        items, blob, err = drv.observe()
        if re.search(sc['expect'], blob, re.M):
            break
        lines = [it['line'] for it in items]
        if scrolled and scrolled[1] == lines:
            stuck = scrolled[0]
            history[-1] += ': nothing moved, there is no more in that direction'
        scrolled = None
        shown = items[:args.max_lines]
        listing = '\n'.join(f'[{i}] {it["line"]}' for i, it in enumerate(shown)) or f'(nothing listed: {err})'
        if len(items) > len(shown):
            listing += f'\n({len(items) - len(shown)} more elements are not listed)'
        action = ask([dict(role='system', content=SYSTEM + (f'\nApp notes: {hint}' if hint else '')),
                      dict(role='user', content=f"Goal: {sc['goal']}\nHistory: {'; '.join(history[-8:]) or 'none'}\n"
                                                f"Elements:\n{listing}")])
        kind, n = action.get('action'), action.get('n')
        item = shown[n] if isinstance(n, int) and 0 <= n < len(shown) else None
        if kind == 'done':
            history.append(f'{step}. done claimed but the goal check did not match')
            print(f'  {step:2d} done claimed; script check not met', flush=True)
            claims += 1
            if claims == 3:  # asking again gives the same answer and only costs time
                break
            time.sleep(args.settle)  # the app may still be working on it
            continue
        claims = 0
        if kind not in ('tap', 'type', 'keys', 'scroll', 'back') or (kind in ('tap', 'type') and not item):
            history.append(f'{step}. invalid reply {json.dumps(action)[:80]}')
            print(f'  {step:2d} invalid {json.dumps(action)[:90]}', flush=True)
            continue
        target = item['line'] if item else kind
        if kind == 'tap' and re.search(deny, target, re.I):
            history.append(f'{step}. REFUSED tap on {target[:60]} (not allowed in this test)')
            print(f'  {step:2d} refused {target[:80]}', flush=True)
            continue
        if kind == 'type' and (item.get('secret') or re.search(SECRET, target, re.I)):
            history.append(f'{step}. REFUSED typing into a credential/payment field (never allowed)')
            print(f'  {step:2d} refused type {target[:80]}', flush=True)
            continue
        if kind == 'keys' and any(it.get('secret') for it in shown):
            history.append(f'{step}. REFUSED keys while a credential field is on screen (never allowed)')
            print(f'  {step:2d} refused keys (credential field on screen)', flush=True)
            continue
        if kind == 'scroll' and action.get('dir', 'down') == stuck:
            history.append(f'{step}. REFUSED scroll {stuck}: nothing more there. Use a listed element, or go back.')
            print(f'  {step:2d} refused scroll {stuck} (nothing moved)', flush=True)
            continue
        command = re.sub(r'\s*\[.*', '', target) if kind == 'tap' and 'AXMenuItem' in target else None
        if command and commands.count(command) == 2:  # opening its menu in between hides the loop from the history
            history.append(f'{step}. REFUSED {command[:60]}: already run twice without reaching the goal. '
                           'Use the controls listed in the window instead.')
            print(f'  {step:2d} refused repeat {command[:70]}', flush=True)
            continue
        commands.append(command)
        value = str(action.get('text', '')) if kind in ('type', 'keys') else str(action.get('dir', 'down'))
        problem = drv.act(kind, item, value)
        stuck = None
        scrolled = (value, lines) if kind == 'scroll' and not problem else None
        note = f'{kind} {target[:70]}' + (f' = {value!r}' if kind in ('type', 'keys') else '') + (f' FAILED {problem}' if problem else '')
        history.append(f'{step}. {note}')
        print(f'  {step:2d} {note}  [{len(shown)} elements]', flush=True)
        time.sleep(args.settle)
    _, blob, _ = drv.observe()
    hit = re.search(sc['expect'], blob, re.M)
    took = time.time() - start
    print(f"  => {'PASS' if hit else 'FAIL'} in {len(history)} steps, {took:.1f} s: " +
          (hit.group(0)[:100] if hit else f"expect /{sc['expect']}/ not found"), flush=True)
    return dict(name=sc.get('name', 'goal'), verdict='PASS' if hit else 'FAIL', steps=len(history),
                seconds=round(took, 1), history=history, evidence=hit.group(0)[:200] if hit else None)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('driver', choices=['android', 'mac', 'ready'])
    ap.add_argument('--serial', help='adb serial (android)')
    ap.add_argument('--package', help='app to launch first (android)')
    ap.add_argument('--bundle-id', help='app to launch (mac)')
    ap.add_argument('--pid', type=int, help='attach to this running app instead of launching (mac, ready)')
    ap.add_argument('--window', type=int, help='window id when the app has several (mac)')
    ap.add_argument('--ocr', choices=['auto', 'on', 'off'], default='auto',
                    help='mac: add on-device OCR text boxes when the accessibility tree is near empty (Java/Swing '
                         'IDEs such as Android Studio, canvases); clicks them by pixel')
    ap.add_argument('--goal')
    ap.add_argument('--expect', help='regex that must match the visible text')
    ap.add_argument('--scenarios', help='JSON list of {name, goal, expect, package?, bundle_id?, fresh?, deny?, hint?, steps?}')
    ap.add_argument('--only', action='append', default=[])
    ap.add_argument('--deny', default=DENY)
    ap.add_argument('--hint', help='one line of app-specific guidance for the model')
    ap.add_argument('--max-steps', type=int, default=10)
    ap.add_argument('--max-lines', type=int, default=120, help='elements sent to the model per step')
    ap.add_argument('--settle', type=float, default=1.0)
    ap.add_argument('--json', help='write results here')
    ap.add_argument('--trust-folder', help='ready: press "Trust Project" only when the dialog names this folder')
    ap.add_argument('--timeout', type=float, default=90, help='ready: give up after this many seconds')
    ap.add_argument('--hold', type=float, default=5, help='ready: --expect must stay matched this long (late dialogs)')
    ap.add_argument('--patience', type=float, default=15, help='ready: report an unknown window unchanged this long')
    args = ap.parse_args()
    if args.driver == 'ready':
        if not (args.pid and args.expect):
            ap.error('ready needs --pid and --expect')
        drv = Mac(args)
        try:
            return ready(drv, args)
        finally:
            drv.close()
    if args.scenarios:
        with open(args.scenarios) as fh:
            scenarios = [s for s in json.load(fh) if not args.only or any(o in s.get('name', '') for o in args.only)]
    elif args.goal and args.expect:
        scenarios = [dict(name='goal', goal=args.goal, expect=args.expect)]
    else:
        ap.error('give --goal and --expect, or --scenarios')
    if args.driver == 'mac' and not (args.bundle_id or args.pid or all(s.get('bundle_id') for s in scenarios)):
        ap.error('mac needs --bundle-id or --pid')
    drv = Android(args) if args.driver == 'android' else Mac(args)
    try:
        results = [scenario_run(drv, sc, args) for sc in scenarios]
    finally:
        drv.close()
    if args.json:
        with open(args.json, 'w') as fh:
            json.dump(results, fh, indent=1)
    passed = sum(r['verdict'] == 'PASS' for r in results)
    print(f'local-ui-agent {args.driver}: {passed}/{len(results)} passed')
    return 0 if passed == len(results) else 1


if __name__ == '__main__':
    sys.exit(main())
