"""Plain-language output for install.sh. Reads installer JSON on stdin; prints a short summary.

Runs on the system python3 (3.9 on a new Mac), so keep it 3.9-compatible and stdlib-only.

    setup_ui.py style KIND TEXT        print TEXT as a header/ok/note/dim line
    setup_ui.py installed|preflight    summarize bin/install_runtime.py JSON
    setup_ui.py rules                  summarize `agent_setup.py rules --json`
    setup_ui.py rules-count KIND       print how many files are pending (KIND: direct|linked)
"""
import json
import os
import sys
from pathlib import Path

COLOR = sys.stdout.isatty() and not os.environ.get('NO_COLOR') and os.environ.get('TERM') != 'dumb'
CODES = {'header': '1', 'ok': '32', 'note': '33', 'dim': '2'}
MARKS = {'ok': '✓ ', 'note': '! '}
PENDING = ('append', 'update', 'create', 'remove')
AGENT_NAMES = {'claude': 'Claude Code', 'codex': 'Codex', 'gemini': 'Gemini CLI', 'grok': 'Grok',
               'opencode': 'OpenCode', 'copilot': 'Copilot', 'cursor': 'Cursor', 'windsurf': 'Windsurf'}


def paint(kind, text):
    text = MARKS.get(kind, '') + text
    return '\033[%sm%s\033[0m' % (CODES[kind], text) if COLOR and kind in CODES else text


def tilde(path):
    home = str(Path.home())
    path = str(path)
    return '~' + path[len(home):] if path == home or path.startswith(home + '/') else path


def read_json():
    raw = sys.stdin.read().strip()
    if not raw:
        return {}
    for candidate in (raw, raw.splitlines()[-1]):  # whole document, else a last-line summary
        try:
            return json.loads(candidate)
        except ValueError:
            pass
    print(raw)  # not ours to reformat; show it as is
    return None


def runtime(kind):
    data = read_json()
    if not data:
        return
    ocr = data.get('ocr')
    ocr_text = 'on' if ocr is True else 'not available on this Mac (everything else works)'
    if kind == 'preflight':
        print(paint('ok', 'Ready to install. Nothing on this Mac is in the way.'))
        print('   Commands go to %s, skills to %s.' % (tilde(Path.home() / '.local/bin'),
                                                       tilde(data.get('skills_dir', ''))))
    else:
        skills = data.get('skills') or []
        print(paint('ok', 'Tools installed: commands in %s, %d skills in %s.' % (
            tilde(Path(data.get('installed', '')).parent), len(skills), tilde(data.get('skills_dir', '')))))
    print('   On-device text recognition (OCR): %s.' % ocr_text)


def describe(item, applied=False):
    action = item['action']
    linked = action.startswith('preview-')
    action = action[len('preview-'):] if linked else action
    if linked:
        return ('shared file, left alone', 'dim') if applied else ('shared file, left alone unless you agree below', 'note')
    if action in ('append', 'create'):
        return ('will add the note' if action == 'append' else 'will create it with the note'), None
    if action == 'update':
        return 'will refresh the note to the latest version', None
    if action == 'remove':
        return 'will remove the note', None
    if action == 'unchanged':
        return 'already up to date', 'dim'
    if item.get('reason'):
        return 'skipped: ' + item['reason'], 'dim'
    return 'nothing to do', 'dim'


def rules():
    data = read_json()
    if data is None:
        return
    files = data.get('files', [])
    if not files:
        print(paint('dim', '   No agent instructions files found, so there is nothing to update.'))
        return
    for item in files:
        agents = ', '.join(AGENT_NAMES.get(h, h) for h in item.get('harnesses', []))
        text, kind = describe(item, data.get('applied'))
        if data.get('applied') and item['action'] in PENDING:
            text, kind = 'note added' + (' (backup: %s)' % tilde(item['backup']) if item.get('backup') else ''), 'ok'
        line = '%s  (%s)' % (tilde(item['file']), agents) if agents else tilde(item['file'])
        print('   • ' + line)
        if item.get('resolves_to'):
            print('     ' + paint('dim', 'links to ' + tilde(item['resolves_to'])))
        print('     ' + paint(kind, text) if kind else '     ' + text)


def rules_count(kind):
    data = read_json() or {}
    want = (lambda a: a.startswith('preview-')) if kind == 'linked' else (lambda a: a in PENDING)
    print(sum(1 for item in data.get('files', []) if want(item['action'])))


def main(argv):
    if not argv:
        print(__doc__)
        return 2
    command = argv[0]
    if command == 'style':
        print(paint(argv[1], ' '.join(argv[2:])))
    elif command in ('installed', 'preflight'):
        runtime(command)
    elif command == 'rules':
        rules()
    elif command == 'rules-count':
        rules_count(argv[1])
    else:
        print('setup_ui: unknown command %s' % command, file=sys.stderr)
        return 2
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
