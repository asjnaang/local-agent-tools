"""Plain-language output for install.sh. Reads installer JSON on stdin; prints a short summary.

Stdlib only, so setup can use it before any package is installed.

    setup_ui.py style KIND TEXT        print TEXT as a header/ok/note/dim line
    setup_ui.py installed|preflight    summarize bin/install_runtime.py JSON
    setup_ui.py memory GB              which models this much memory runs, in one sentence
    setup_ui.py receipt               check the installed launchers and offer a first task
    setup_ui.py rules                  summarize `agent_setup.py rules --json`
    setup_ui.py rules-count KIND       print how many files are pending (KIND: direct|linked)
    setup_ui.py links                  summarize `agent_setup.py links-plan` JSON (shared rules folder)
    setup_ui.py links-count            print how many links are missing or blocked
"""
import json
import os
import re
import shlex
import subprocess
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


def skills_seen(skills_dir):
    """One line: which agents on this machine see the skills (setup copies them where an agent needs it)."""
    import harnesses
    home = Path.home()
    folders = {Path(skills_dir), *harnesses.mirror_dirs(home, Path(skills_dir))}
    seen, unknown = [], []
    for entry in harnesses.present(home):
        name, reads = AGENT_NAMES.get(entry['name'], entry['name']), harnesses.skill_dirs(entry, home)
        if folders.intersection(reads):
            seen.append(name)
        elif not reads:
            unknown.append(name)
    if not seen and not unknown:
        return 'Skills visible to: no agent yet. Run setup again after you add one.'
    line = 'Skills visible to: ' + (', '.join(seen) or 'no agent we could confirm')
    return line + (' (not confirmed for %s).' % ', '.join(unknown) if unknown else '.')


def memory(gb):
    """What this much memory means for on-device models, in one sentence."""
    from llm_roster import load_roster, recommend
    if not gb:
        return 'This machine\'s memory could not be read; agentic-llm roster shows the models for each size.'
    roster = load_roster()
    if gb < 16:
        return '%d GB of memory: too little for the on-device models (they start at 16 GB). The core tools need none.' % gb

    def short(task):  # mlx-community/Qwen3-14B-4bit -> Qwen3-14B
        name = recommend(gb, task, roster)['recommended'].split('/')[-1]
        return re.sub(r'(-\d+B)-.*', r'\1', name)
    text, agent = short('compact'), short('agent')
    uses = 'text tasks and the UI agents use %s' % text if text == agent else \
        'text tasks use %s, the UI agents %s' % (text, agent)
    return '%d GB of memory: %s. Weights download only when you ask.' % (gb, uses)


def runtime(kind):
    data = read_json()
    if not data:
        return
    ocr = data.get('ocr')
    ocr_text = 'on' if ocr is True else ocr if isinstance(ocr, str) else 'not available on this Mac'
    if kind == 'preflight':
        print(paint('ok', 'Ready to install. Nothing on this Mac is in the way.'))
        print('   Commands go to %s, skills to %s.' % (tilde(data.get('bin_dir', Path.home() / '.local/bin')),
                                                       tilde(data.get('skills_dir', ''))))
        if data.get('runtime'):
            print('   Their Python environment goes to %s.' % tilde(data['runtime']))
    else:
        skills = data.get('skills') or []
        print(paint('ok', 'Tools installed: commands in %s, %d skills in %s.' % (
            tilde(Path(data.get('installed', '')).parent), len(skills), tilde(data.get('skills_dir', '')))))
    if data.get('skills_dir'):
        print('   ' + skills_seen(data['skills_dir']))
    print('   On-device text recognition (OCR): %s.' % ocr_text)


def receipt():
    data = read_json() or {}
    bindir = Path(data['installed']).parent
    try:
        env = {**os.environ, 'AGENTIC_MEDIA_HOME': data['runtime']} if 'runtime' in data else None
        ready = subprocess.run([str(bindir / 'agentic-ready'), '--core', '--json'],
                               capture_output=True, text=True, timeout=30, env=env)
        if not ready.stdout.strip():
            raise ValueError(ready.stderr.strip() or 'readiness command produced no report')
        rows = json.loads(ready.stdout)['rows']
        for row in rows:
            print('   %s · %s%s' % (row['item'], row['status'],
                                    ': ' + row['detail'] if row['detail'] else ''))
        if ready.returncode:
            return ready.returncode
        sample = subprocess.run([str(bindir / 'agentic-code'), 'symbol', 'paint', __file__],
                                capture_output=True, text=True, timeout=30)
        if sample.returncode or 'def paint(' not in sample.stdout:
            print(paint('note', 'Sample failed: ' + (sample.stderr.strip() or 'expected a source definition')[-240:]))
            return 1
    except (OSError, ValueError, KeyError, subprocess.TimeoutExpired) as error:
        print(paint('note', 'Could not verify the installed commands: ' + str(error)[-240:]))
        return 1
    print(paint('ok', 'Sample passed. The installed code tool found one definition in a local file.'))
    print('   Restart a configured agent and try: "Why did these tests fail?"')
    image = 'What does this screenshot say?' if any(
        row['item'] == 'native vision' and row['status'] == 'ready' for row in rows
    ) else 'How large is this screenshot?'
    print('   Or ask: "What are the key points in this PDF?" or "%s"' % image)
    print('   Added an agent later? Rerun setup to connect it.')
    print('   Check again: ' + shlex.quote(str(bindir / 'agentic-ready')))
    return 0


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


def links():
    data = read_json() or {}
    if data.get('error'):
        print('   ' + paint('note', 'Your shared rules folder is set but unusable: ' + data['error']))
        return
    if not data.get('source'):
        return
    print('   Your shared rules folder: ' + tilde(data['source']))
    if data['missing']:
        print('   • will link %s to its AGENTS.md' % ', '.join(tilde(a) for a in data['missing']))
    for alias in data['conflicts']:
        print('   ' + paint('note', '%s is your own file, so it is kept and not linked; move it aside and'
                            ' run setup again to link it' % tilde(alias)))
    if not data['missing'] and not data['conflicts']:
        print('   • ' + paint('dim', 'all %d links already in place' % data['linked']))


def links_count():
    data = read_json() or {}
    print(len(data.get('missing', [])) + len(data.get('conflicts', [])) + (1 if data.get('error') else 0))


def main(argv):
    if not argv:
        print(__doc__)
        return 2
    command = argv[0]
    if command == 'style':
        print(paint(argv[1], ' '.join(argv[2:])))
    elif command in ('installed', 'preflight'):
        runtime(command)
    elif command == 'memory':
        print(memory(int(argv[1])))
    elif command == 'rules':
        rules()
    elif command == 'receipt':
        return receipt()
    elif command == 'rules-count':
        rules_count(argv[1])
    elif command == 'links':
        links()
    elif command == 'links-count':
        links_count()
    else:
        print('setup_ui: unknown command %s' % command, file=sys.stderr)
        return 2
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
