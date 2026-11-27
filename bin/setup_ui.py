"""Plain-language output for install.sh. Reads installer JSON on stdin; prints a short summary.

Runs on the system python3 (3.9 on a new Mac), so keep it 3.9-compatible and stdlib-only.

    setup_ui.py style KIND TEXT        print TEXT as a header/ok/note/dim line
    setup_ui.py installed|preflight    summarize bin/install_runtime.py JSON
    setup_ui.py rules                  summarize `agent_setup.py rules --json`
    setup_ui.py rules-count KIND       print how many files are pending (KIND: direct|linked)
    setup_ui.py tools [--copyleft]     summarize `toolbox.py setup` JSON: what, how, and why it saves tokens
    setup_ui.py tools-done             summarize `toolbox.py setup --apply` JSON
    setup_ui.py tools-count KIND       print how many installs are pending (KIND: steps|copyleft)
    setup_ui.py links                  summarize `agent_setup.py links-plan` JSON (shared rules folder)
    setup_ui.py links-count            print how many links are missing or blocked
    setup_ui.py guard                  summarize `agent_setup.py guard --json` (Claude read guard)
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


# What each helper-tool group does for the agent, in the user's terms: (title, how it saves tokens).
GROUPS = {
    'core': ('Search and logs', 'scoped code search, so agents read matching lines instead of whole files'),
    'code': ('Code checks', 'lint, structural search and secret scans run here; agents read the short result'),
    'data': ('Data questions', 'DuckDB answers SQL over CSV, JSON and Parquet; agents read the answer, not the file'),
    'media': ('PDFs, scans and images', 'the pdf and image skills read text and crops here instead of sending pages as images'),
    'browser': ('Browser testing', 'agents drive pages through small accessibility snapshots instead of screenshots'),
    'mcp': ('Browser tools for MCP agents', 'the same for agents that use MCP; registered only when you ask'),
    'benchmark': ('Benchmarks', 'time commands here to check a change is really faster'),
}
COPYLEFT_WHY = ('video frames and search (agentic-media frames/watch, make-demo-video) and fast PDF text')


def tools(copyleft=False):
    data = read_json()
    if data is None:
        return
    groups = [g for g in data.get('groups', []) if g['add']]
    present = sum(len(g['present']) for g in data.get('groups', []))
    for group in groups:
        title, why = GROUPS.get(group['profile'], (group['profile'], ''))
        print('   • %s: %s' % (title, ', '.join(t['id'] for t in group['add'])))
        if why:
            print('     ' + paint('dim', why))
    if not groups:
        print('   • ' + paint('dim', 'All %d helper tools are already on this Mac.' % present))
    elif present:
        print('   ' + paint('dim', 'Already on this Mac: %d more.' % present))
    skipped = data.get('copyleft_skipped', [])
    if skipped and not copyleft:
        seen, names = set(), []
        for t in skipped:  # one entry per formula: ffmpeg also provides ffprobe
            if t.get('formula') not in seen:
                seen.add(t.get('formula'))
                names.append('%s (%s)' % (t['id'], t['license'].split('-')[0]))
        names = ', '.join(names)
        print('   • Optional, copyleft licences: ' + names)
        print('     ' + paint('dim', 'for ' + COPYLEFT_WHY + '; installed only if you say so'))
    managers = data.get('missing_managers', [])
    if managers and data.get('steps'):
        hint = {'brew': 'Homebrew (https://brew.sh)', 'npm': 'Node.js (brew install node)'}
        print('   ' + paint('note', 'Needs %s first; those tools are skipped until then.'
                            % ' and '.join(hint.get(m, m) for m in managers)))


def tools_done():
    data = read_json()
    if data is None:
        return
    results = data.get('results', [])
    done = [r for r in results if r.get('exit_code') == 0]
    failed = [r for r in results if r.get('exit_code')]
    waiting = [r for r in results if r.get('skipped')]
    if not results:
        print(paint('ok', 'Helper tools: all already installed.'))
        return
    if done:
        print(paint('ok', 'Helper tools installed: %d.' % len(done)))
    for item in failed:
        print(paint('note', 'Could not install %s; log: %s' % (item['argv'][-1].split('/')[-1], tilde(item['log']))))
    if waiting:
        print(paint('note', '%d skipped (%s).' % (len(waiting), waiting[0]['skipped'])))


def tools_count(kind):
    data = read_json() or {}
    print(len(data.get('steps', [])) if kind == 'steps' else len(data.get('copyleft_skipped', [])))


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


def guard():
    data = read_json() or {}
    action = data.get('action')
    if action == 'add':
        print('   • adds a Read hook to %s (backup first): it stops whole-PDF, video and very large'
              % tilde(data['file']))
        print('     ' + paint('dim', 'file reads and names the local command instead, so they never reach the model'))
    elif action == 'added':
        print(paint('ok', 'Read guard added to %s.' % tilde(data['file'])))
    elif action == 'unchanged':
        print('   • ' + paint('dim', 'Read guard already on in %s' % tilde(data['file'])))
    elif data.get('reason'):
        print('   • ' + paint('dim', 'Read guard skipped: ' + data['reason']))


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
    elif command == 'guard':
        guard()
    elif command == 'links':
        links()
    elif command == 'links-count':
        links_count()
    elif command == 'tools':
        tools('--copyleft' in argv[1:])
    elif command == 'tools-done':
        tools_done()
    elif command == 'tools-count':
        tools_count(argv[1])
    else:
        print('setup_ui: unknown command %s' % command, file=sys.stderr)
        return 2
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
