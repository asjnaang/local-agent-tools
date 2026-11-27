#!/usr/bin/env python3
"""Discover local tools; preview or apply explicitly selected install profiles."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

DATA = Path(__file__).resolve().parents[1] / 'skills/local-agentic-tools/references'
STATE = Path.home() / '.local/share/agentic-tools'


def load_catalog():
    return json.loads((DATA / 'catalog.json').read_text())


def selected(catalog, profile=None, query=''):
    if profile and profile not in catalog['profiles']:
        raise ValueError(f'Unknown profile: {profile}')
    needle = query.casefold()

    def matches(tool):
        if not needle:
            return True
        fields = [tool['id'], tool['purpose'], *tool.get('aliases', ()), *tool.get('executables', ())]
        return any(needle in str(field).casefold() for field in fields)

    return [t for t in catalog['tools'] if (not profile or profile in t['profiles']) and matches(t)]


def executable(tool, state):
    for name in tool['executables']:
        found = shutil.which(name)
        if found:
            return found
    if tool.get('node_profile'):
        path = state / tool['node_profile'] / 'node_modules/.bin' / tool['executables'][0]
        if path.is_file() and os.access(path, os.X_OK):
            return str(path)
    return None


def doctor(catalog, profile, state):
    return {'tools': [{'id': t['id'], 'path': executable(t, state),
                       'requires': t['requires']}
                      for t in selected(catalog, profile)],
            'note': 'Presence only; readiness, permissions, model quality and agent discovery are untested.'}


# Profiles setup offers as one bundle; intelligence, alternatives and desktop stay opt-in or manual.
SETUP_PROFILES = ('core', 'code', 'data', 'media', 'browser', 'mcp', 'benchmark')


def install_steps(catalog, profile, state, copyleft=False, skipped=None):
    steps, manual, seen = [], [], set()
    for tool in selected(catalog, profile):
        pending = (state / tool['node_profile'] / '.agentic-pending.json').exists() if tool.get('node_profile') else False
        if executable(tool, state) and not pending:
            continue
        if tool.get('copyleft') and not copyleft:  # GPL/AGPL tools need an explicit yes
            if skipped is not None and tool['id'] not in {t['id'] for t in skipped}:
                skipped.append({'id': tool['id'], 'formula': tool['formula'], 'license': tool['copyleft'],
                                'purpose': tool['purpose']})
            continue
        if tool.get('formula'):
            key = tool['formula']
            step = {'kind': 'brew', 'argv': ['brew', 'install', 'homebrew/core/' + key]}
        elif tool.get('node_profile'):
            key = tool['node_profile']
            step = {'kind': 'npm', 'profile': key,
                    'argv': ['npm', 'ci', '--prefix', str(state / key),
                             '--ignore-scripts', '--no-audit', '--no-fund']}
        else:
            manual.append(tool['id'])
            continue
        if key not in seen:
            steps.append(step)
            seen.add(key)
    return steps, manual


def safe_path(path, root):
    for item in (path, *path.parents):
        if item.is_symlink():
            raise ValueError(f'Refusing symlink installation destination: {item}')
        if item == root:
            break


def write_atomic(path, content):
    fd, temp = tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(fd, 'wb') as stream:
            stream.write(content)
        os.replace(temp, path)
    finally:
        if os.path.exists(temp):
            os.unlink(temp)


def prepare_node(profile, state):
    if profile not in ('browser', 'mcp'):
        raise ValueError('Unknown Node profile')
    dest = state / profile
    safe_path(dest / 'node_modules', state)
    marker = dest / '.agentic-profile.json'
    safe_path(marker, state)
    journal = dest / '.agentic-pending.json'
    safe_path(journal, state)
    previous = json.loads(marker.read_text()) if marker.exists() else {}
    pending = json.loads(journal.read_text()) if journal.exists() else {}
    for record in (previous, pending):
        if not isinstance(record, dict) or not all(k in ('package.json', 'package-lock.json')
                                                  and isinstance(v, str) for k, v in record.items()):
            raise ValueError('Invalid dependency ownership record')
    if dest.exists() and any(dest.iterdir()) and not marker.exists() and not journal.exists():
        raise ValueError(f'Refusing unmanaged dependency directory: {dest}')
    assets = {name: (DATA / profile / name).read_bytes()
              for name in ('package.json', 'package-lock.json')}
    hashes = {name: hashlib.sha256(content).hexdigest() for name, content in assets.items()}
    current = {}
    for name in assets:
        path = dest / name
        safe_path(path, state)
        if path.exists():
            actual = hashlib.sha256(path.read_bytes()).hexdigest()
            if actual not in (previous.get(name), pending.get(name), hashes[name]):
                raise ValueError(f'Preserve modified dependency file: {path}')
            current[name] = actual
    dest.mkdir(parents=True, exist_ok=True)
    write_atomic(marker, json.dumps(current).encode())
    # Record both old and intended bytes so a failed copy can be retried.
    write_atomic(journal, json.dumps(hashes).encode())
    # Locks are copied atomically; npm runs only after the ownership record.
    for name, content in assets.items():
        write_atomic(dest / name, content)
    write_atomic(marker, json.dumps(hashes).encode())
    # Keep the journal through npm ci: executable links can exist before a
    # failed installation has populated all of its dependencies.


def apply_steps(steps, state):
    results = []
    for step in steps:
        if step['kind'] == 'npm':
            prepare_node(step['profile'], state)
        safe_path(state / 'logs', state)
        logs = state / 'logs'
        logs.mkdir(parents=True, exist_ok=True)
        fd, filename = tempfile.mkstemp(prefix='install-', suffix='.log', dir=logs)
        env = dict(os.environ, HOMEBREW_NO_AUTO_UPDATE='1', HOMEBREW_NO_INSTALL_CLEANUP='1',
                   HOMEBREW_NO_INSTALL_UPGRADE='1', HOMEBREW_NO_INSTALLED_DEPENDENTS_CHECK='1',
                   PLAYWRIGHT_SKIP_BROWSER_DOWNLOAD='1',
                   PUPPETEER_SKIP_DOWNLOAD='true', npm_config_ignore_scripts='true')
        with os.fdopen(fd, 'w') as log:
            try:
                process = subprocess.run(step['argv'], stdout=log, stderr=log, env=env, timeout=600)
                code = process.returncode
            except (OSError, subprocess.TimeoutExpired) as error:
                log.write(str(error) + '\n')
                code = 1
        results.append({'argv': step['argv'], 'exit_code': code, 'log': filename})
        if code:
            return {'exit_code': code, 'results': results}
        if step['kind'] == 'npm':
            (state / step['profile'] / '.agentic-pending.json').unlink()
    return {'exit_code': 0, 'results': results}


def setup_plan(catalog, state, copyleft=False):
    """Everything setup would add from SETUP_PROFILES, grouped by profile, one step per formula or Node
    profile (deduplicated across profiles), plus what is already present and what stays manual."""
    groups, steps, seen, skipped, manual = [], [], set(), [], []
    for profile in SETUP_PROFILES:
        found, missing = [], []
        for tool in selected(catalog, profile):
            (found if executable(tool, state) else missing).append(tool)
        group_steps, group_manual = install_steps(catalog, profile, state, copyleft, skipped)
        manual += [m for m in group_manual if m not in manual
                   and not m.startswith(('agentic-', 'agent-setup'))]  # this pack installs those
        adds = []
        for step in group_steps:
            key = step.get('profile') or step['argv'][-1]
            tools = [t for t in missing if (t.get('node_profile') == step.get('profile') if step['kind'] == 'npm'
                                            else 'homebrew/core/' + t.get('formula', '') == step['argv'][-1])]
            if key not in seen:
                seen.add(key)
                steps.append(step)
            adds += [{'id': t['id'], 'purpose': t['purpose'], 'via': step['kind']} for t in tools
                     if t['id'] not in {a['id'] for g in groups for a in g['add']}]
        groups.append({'profile': profile, 'add': adds, 'present': [t['id'] for t in found]})
    managers = sorted({step['argv'][0] for step in steps})
    return {'groups': groups, 'steps': steps, 'copyleft_skipped': skipped, 'manual': manual,
            'missing_managers': [m for m in managers if not shutil.which(m)]}


def apply_setup(plan, state):
    """Run every step whose manager exists; keep going past a failure and report each one."""
    results = []
    for step in plan['steps']:
        if step['argv'][0] in plan['missing_managers']:
            results.append({'argv': step['argv'], 'exit_code': None, 'skipped': 'missing ' + step['argv'][0]})
            continue
        outcome = apply_steps([step], state)
        results += outcome['results']
    failed = [r for r in results if r.get('exit_code')]
    return {'results': results, 'exit_code': 1 if failed else 0}


class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise ValueError(message)


def main():
    global DATA
    parser = Parser(description=__doc__)
    parser.add_argument('--data-dir', type=Path, default=DATA)
    commands = parser.add_subparsers(dest='command', required=True, parser_class=Parser)
    listing = commands.add_parser('list')
    listing.add_argument('--profile')
    listing.add_argument('--query', default='')
    listing.add_argument('--limit', type=int, default=5)
    listing.add_argument('--offset', type=int, default=0)
    show = commands.add_parser('show')
    show.add_argument('id')
    check = commands.add_parser('doctor')
    check.add_argument('--profile')
    install = commands.add_parser('install')
    install.add_argument('--profile', required=True)
    install.add_argument('--apply', action='store_true')
    install.add_argument('--copyleft', action='store_true', help='also install GPL/AGPL tools in the profile')
    setup = commands.add_parser('setup', help='plan (or --apply) every tool setup offers, in one go')
    setup.add_argument('--apply', action='store_true')
    setup.add_argument('--copyleft', action='store_true', help='also install the GPL/AGPL media tools')
    for command in (show, check, install, setup):
        command.add_argument('--state-dir', type=Path, default=STATE)
    args = parser.parse_args()
    DATA = args.data_dir.expanduser().absolute()
    catalog = load_catalog()
    if args.command == 'list':
        if not 1 <= args.limit <= 50 or args.offset < 0:
            raise ValueError('limit must be 1..50 and offset must be nonnegative')
        tools = selected(catalog, args.profile, args.query)
        end = args.offset + args.limit
        print(json.dumps({'tools': [{k: t[k] for k in ('id', 'purpose', 'profiles')}
                                    for t in tools[args.offset:end]],
                          'total': len(tools), 'truncated': end < len(tools),
                          'next_offset': end if end < len(tools) else None,
                          'profiles': catalog['profiles']}))
        return 0
    state = args.state_dir.expanduser().absolute()
    if args.command == 'show':
        tool = next((t for t in catalog['tools'] if t['id'] == args.id), None)
        if tool is None:
            raise ValueError(f'Unknown tool: {args.id}')
        print(json.dumps({'tool': tool, 'path': executable(tool, state),
                          'recipe_path': str(DATA / tool['recipe']),
                          'recipe': (DATA / tool['recipe']).read_text()}))
        return 0
    if args.command == 'doctor':
        print(json.dumps(doctor(catalog, args.profile, state)))
        return 0
    if args.command == 'setup':
        plan = setup_plan(catalog, state, args.copyleft)
        result = {'applied': False, **plan}
        if args.apply:
            result.update(apply_setup(plan, state))
            result['applied'] = True
        print(json.dumps(result))
        return result.get('exit_code', 0)
    skipped = []
    steps, manual = install_steps(catalog, args.profile, state, args.copyleft, skipped)
    manual += [t['id'] for t in skipped]
    result = {'applied': False, 'steps': steps, 'manual': manual, 'copyleft_skipped': skipped,
              'note': 'Homebrew versions resolve at install time; Node dependencies use committed integrity locks. No MCP registration or server startup.'}
    if args.apply:
        # Preflight every selected dependency manager before the first mutation.
        for name in {step['argv'][0] for step in steps}:
            if not shutil.which(name):
                raise ValueError(f'Missing {name}; install it separately before applying this profile')
        result.update(apply_steps(steps, state))
        result['applied'] = True
    print(json.dumps(result))
    return result.get('exit_code', 0)


if __name__ == '__main__':
    try:
        sys.exit(main())
    except (ValueError, OSError, KeyError) as error:
        print(json.dumps({'error': str(error)}))
        sys.exit(2)
