#!/usr/bin/env python3
"""Remove what local-agent-tools installed, and nothing else.

Deletes only files listed in an installation manifest whose bytes are unchanged, removes the
rules block from agents' rules files (unedited blocks only), and unloads the optional login
agent. Caches, the state folder (retros, field reports) and anything you edited are kept and
listed. --dry-run shows the plan without changing anything; --json prints every detail.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
HOME = Path.home()
AGENT = 'com.local.agentic-ready'
CACHES = ('extracted', 'pages.sqlite3', 'rendered', 'vision', 'answers', 'ocr')


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def runtimes():
    media = Path(os.environ.get('AGENTIC_MEDIA_HOME') or HOME / '.local/share/agentic-media')
    llm = Path(os.environ.get('AGENTIC_LLM_HOME') or HOME / '.local/share/agentic-llm')
    journals = ('installed-files.json', 'pending-files.json')
    return [r.expanduser() for r in (media, llm) if any((r.expanduser() / j).is_file() for j in journals)]


def plan(include_linked=False):
    steps = {'delete': [], 'keep_edited': [], 'remove_dirs': [], 'bytecode': [], 'keep_data': [], 'rules': [], 'journals': [],
             'owned': {}}
    owned = {}  # path -> hashes any installer recorded (a skill can be owned by two installers)
    for runtime in runtimes():
        # An interrupted install leaves its intended hashes in pending-files.json: honour both.
        for journal in ('installed-files.json', 'pending-files.json'):
            if (runtime / journal).is_file():
                steps['journals'].append(str(runtime / journal))
                for name, digest in json.loads((runtime / journal).read_text()).items():
                    owned.setdefault(name, set()).add(digest)
        for name in ('.venv', '.venv-new', '.venv-old'):  # the last two only after a killed upgrade
            if (runtime / name).is_dir() and not (runtime / name).is_symlink():
                steps['remove_dirs'].append(str(runtime / name))
        steps['bytecode'].append(str(runtime / 'bin/__pycache__'))
        steps['keep_data'] += [str(runtime / c) for c in CACHES if (runtime / c).exists()]
    for name, digests in owned.items():
        path = Path(name)
        if path.name == '.venv' or not path.is_file() or path.is_symlink():
            continue
        if sha(path) in digests:
            steps['delete'].append(str(path))
            steps['owned'][str(path)] = sorted(digests)  # rechecked right before removal
        else:
            steps['keep_edited'].append(str(path))
    sys.path.insert(0, str(ROOT / 'bin'))
    import agent_setup
    steps['rules'] = [i for i in agent_setup.plan_rules(HOME, remove=True, include_linked=include_linked)
                      if i['action'] != 'none']
    # The Read hook would call a removed agentic-guard on every Read: take it out (backup kept).
    steps['guard'] = agent_setup.guard_plan(HOME, HOME / '.local/bin/agentic-guard', remove=True)
    steps['handoff'] = agent_setup.handoff_setup(HOME, HOME / '.local/bin/agentic-handoff', remove=True)
    plist = HOME / f'Library/LaunchAgents/{AGENT}.plist'
    import agentic_ready  # only a plist this tool wrote (our label, our launcher) is removed
    steps['login_agent'] = str(plist) if plist.exists() and agentic_ready.owns_agent_plist(plist) else None
    searxng = Path(os.environ.get('AGENTIC_SEARXNG_HOME') or HOME / '.local/share/agentic-searxng').expanduser()
    # The web search folder is made whole by install_websearch.py; its marker proves it is ours.
    steps['searxng'] = str(searxng) if (searxng / 'agentic-searxng.json').is_file() and not searxng.is_symlink() else None
    backups = agent_setup.backup_root(HOME)
    if backups.exists():
        steps['keep_data'].append(str(backups))  # your rules-file backups: never removed
    try:
        import agentic_usage
        steps['keep_data'].append(agentic_usage.state_dir().as_posix())
    except ImportError:
        pass
    return steps


def stop_login_agent():
    """Stop the health check before anything is removed, so a repair cannot reinstall files or
    rewrite the journals while uninstall runs. Only our own login agent is touched."""
    plist = HOME / f'Library/LaunchAgents/{AGENT}.plist'
    sys.path.insert(0, str(ROOT / 'bin'))
    import agentic_ready
    if plist.exists() and agentic_ready.owns_agent_plist(plist):
        subprocess.run(['launchctl', 'bootout', f'gui/{os.getuid()}/{AGENT}'], capture_output=True)


def stop_searxng(home):
    """Stop the on-demand SearXNG if it is running from this folder (its own pid file, its own script)."""
    try:
        pid = int((home / 'searxng.pid').read_text())
        command = subprocess.run(['ps', '-o', 'command=', '-p', str(pid)], capture_output=True, text=True).stdout
        if str(home / 'bin/searxng_serve.py') in command:
            os.kill(pid, 15)
    except (OSError, ValueError):
        pass


def apply(steps):
    import agent_setup
    agent_setup.apply_rules(steps['rules'], home=HOME)
    if steps['guard']['action'] == 'remove':
        steps['guard'] = agent_setup.apply_guard(HOME, HOME / '.local/bin/agentic-guard', remove=True)
    steps['handoff'] = agent_setup.handoff_setup(HOME, HOME / '.local/bin/agentic-handoff', remove=True, apply=True)
    for name in steps['bytecode']:  # first: it would keep the emptied bin folder from being tidied
        shutil.rmtree(name, ignore_errors=True)
    for name in list(steps['delete']):
        path = Path(name)
        # An editor or sync client may have saved over the file since plan(): keep it then.
        if path.is_symlink() or (path.is_file() and sha(path) not in steps['owned'].get(name, ())):
            steps['delete'].remove(name)
            steps['keep_edited'].append(name)
            continue
        path.unlink(missing_ok=True)
        for parent in Path(name).parents:  # tidy now-empty skill/runtime folders, never home itself
            if parent in (HOME, HOME / '.local', HOME / '.local/bin', HOME / '.local/share') or \
                    not parent.is_dir() or any(parent.iterdir()):
                break
            parent.rmdir()
    for name in steps['remove_dirs']:
        shutil.rmtree(name)
    if steps['searxng']:
        stop_searxng(Path(steps['searxng']))
        shutil.rmtree(steps['searxng'])
    if steps['login_agent']:
        Path(steps['login_agent']).unlink(missing_ok=True)  # already stopped by stop_login_agent()
    # Journals go last: if anything above failed, a rerun still knows what this tool owns.
    for name in steps['journals']:
        Path(name).unlink(missing_ok=True)


def tilde(path):
    home, path = str(HOME), str(path)
    return '~' + path[len(home):] if path.startswith(home + '/') else path


def count(number, name):
    return '%d %s%s' % (number, name, '' if number == 1 else 's')


def sentences(steps, applied):
    """One sentence on what was removed, then a line for each thing that is still there."""
    files = len(steps['delete']) + len(steps['journals'])
    notes = [i for i in steps['rules'] if i['action'] == 'remove']
    parts = [count(files, 'file')] if files else []
    if steps['remove_dirs']:
        parts.append(count(len(steps['remove_dirs']), 'Python environment'))
    if notes:
        parts.append('the note in ' + count(len(notes), 'agent instructions file'))
    if steps['guard']['action'] in ('remove', 'removed'):
        parts.append('the read guard')
    if steps['login_agent']:
        parts.append('the login agent')
    if steps['searxng']:
        parts.append('local web search')
    if parts:
        what = ', '.join(parts[:-1]) + ' and ' + parts[-1] if len(parts) > 1 else parts[0]
        setup = ROOT / 'install.sh'
        again = ' To install it again: %s' % (shlex.quote(str(setup)) if setup.is_file() else './install.sh in your clone')
        yield ('Removed local-agent-tools: %s.' % what + again) if applied else 'Would remove local-agent-tools: %s.' % what
    else:
        yield 'Nothing to remove: local-agent-tools is not installed here.'
    stay = 'Kept' if applied else 'Would keep'
    if steps['keep_edited']:
        yield '%s, because you edited them: %s' % (stay, ', '.join(map(tilde, steps['keep_edited'])))
    for item in steps['rules']:
        if item['action'].startswith('preview-'):
            yield '%s the note in %s, a shared file; --include-linked removes it there too.' % (stay, tilde(item['file']))
        elif item['action'] == 'skip':
            yield '%s the note in %s: %s' % (stay, tilde(item['file']), item.get('reason'))
    if steps['guard']['action'] == 'skip':
        yield 'Not changed: %s: %s' % (tilde(steps['guard']['file']), steps['guard']['reason'])
    data = [name for name in steps['keep_data'] if Path(name).exists()]
    if data:
        yield '%s your own data: %s' % (stay, ', '.join(map(tilde, data)))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--dry-run', action='store_true')
    parser.add_argument('--include-linked', action='store_true',
                        help='also remove the block from symlinked rules files or files in git checkouts')
    parser.add_argument('--json', action='store_true', help='print every detail as JSON instead of a sentence')
    args = parser.parse_args()
    if args.dry_run:
        steps = plan(args.include_linked)
    else:
        stop_login_agent()
        sys.path.insert(0, str(ROOT / 'bin'))
        import install_lock
        # A repair the agent had already started holds the lock; wait for it to be stopped, then
        # plan and remove under the lock so no installer can change the manifests meanwhile.
        with install_lock.held(wait=30):
            steps = plan(args.include_linked)
            apply(steps)
    if not args.json:
        lines = list(sentences(steps, not args.dry_run))
        print('\n'.join(lines))
        if lines[0].startswith('Would'):
            print('Nothing has changed yet. Run without --dry-run to uninstall.')
        return 0
    summary = {'applied': not args.dry_run,
               'deleted_files': len(steps['delete']) + len(steps['journals']), 'removed_environments': steps['remove_dirs'],
               'kept_edited_files': steps['keep_edited'], 'kept_data': steps['keep_data'],
               'rules': [{k: v for k, v in i.items() if k != 'new'} for i in steps['rules']],
               'login_agent_removed': steps['login_agent'], 'web_search_removed': steps['searxng'], 'read_guard': steps['guard']['action'],
               'idle_handoff': [i['action'] for i in steps['handoff']]}
    print(json.dumps(summary, indent=2))
    if args.dry_run:
        print('Dry run: nothing changed. Run without --dry-run to uninstall.', file=sys.stderr)
    return 0


if __name__ == '__main__':
    import python_floor
    python_floor.ensure()
    sys.exit(main())
