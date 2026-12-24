#!/usr/bin/env python3
"""Pre-push gate: nothing private leaves in any commit being pushed, not just the final tree.

Install once per clone:  python3 scripts/pre_publish_check.py --install-hook
As a git pre-push hook it reads the refs being pushed and checks every new commit:
  - history: the pushed tip's root commit must be one of `git config --get-all publish.root`
    (set by --install-hook to this clone's root), so a branch with other history is refused;
  - identity: author and committer emails must match `git config publish.email`
    (default: *@users.noreply.github.com);
  - content: every file added or changed in each commit (even if deleted later) and each commit
    message is scanned with the agentic-leaks rules (via tests/test_public_hygiene.py): public patterns,
    your private terms file and this machine's identifiers;
  - binaries: only under the folders that test allows.
Manual run over a range:  python3 scripts/pre_publish_check.py --range origin/main..HEAD
"""
import importlib.util
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ZERO = '0' * 40


def git(*args, binary=False):
    out = subprocess.run(['git', '-C', str(ROOT), *args], capture_output=True, check=True)
    return out.stdout if binary else out.stdout.decode()


def hygiene():
    spec = importlib.util.spec_from_file_location('hygiene', ROOT / 'tests/test_public_hygiene.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    patterns = dict(module.PATTERNS)
    patterns.update({f'private term {i}': t for i, t in enumerate(module.private_terms(), 1)})
    patterns.update({f'private machine {label}': rx for label, rx in module.machine_terms()})  # this Mac's ids
    return ({k: re.compile(v, re.I if k.startswith('private') else 0) for k, v in patterns.items()},
            module.BINARY_DIRS)


def introduced_paths(commit):
    """Paths whose content in this commit differs from at least one parent (all for a root commit).
    Diffing against every parent catches content first introduced while resolving a merge."""
    parents = git('rev-list', '--parents', '-n', '1', commit).split()[1:]
    bases = parents or [None]
    paths = set()
    for base in bases:
        args = ['diff-tree', '-r', '--no-commit-id', '--no-renames', '--diff-filter=AM', '-z', '--name-only']
        args += ['--root', commit] if base is None else [base, commit]
        paths.update(n for n in git(*args).split('\0') if n)
    return paths


def remote_tips(url, remote_sha):
    """Commits the push URL itself says it has now, as far as they are known here. Local tracking refs are not asked:
    they outlive a deleted branch or a changed URL. If the remote cannot be read, only the pushed branch's old tip."""
    tips = {remote_sha}
    try:
        out = subprocess.run(['git', '-C', str(ROOT), 'ls-remote', '--heads', '--tags', url], capture_output=True,
                             text=True, timeout=30, env={**os.environ, 'GIT_TERMINAL_PROMPT': '0'})
        if out.returncode == 0:
            tips.update(line.split()[0] for line in out.stdout.splitlines() if line.strip())
    except subprocess.TimeoutExpired:
        pass
    return [t for t in sorted(tips) if subprocess.run(['git', '-C', str(ROOT), 'cat-file', '-e', t + '^{commit}'],
                                                      capture_output=True).returncode == 0]


def check_commits(commits, tip):
    problems = []
    patterns, binary_dirs = hygiene()
    allowed_roots = set(git('config', '--get-all', 'publish.root').split()) if \
        subprocess.run(['git', '-C', str(ROOT), 'config', '--get-all', 'publish.root'], capture_output=True).returncode == 0 else set()
    roots = set(git('rev-list', '--max-parents=0', tip).split())
    if not allowed_roots:
        problems.append('no publish.root configured; run --install-hook in the public clone')
    elif not roots <= allowed_roots:
        problems.append(f'history has a root not allowed for publishing: {sorted(roots - allowed_roots)}')
    email_rx = re.compile(git('config', '--default', r'@users\.noreply\.github\.com$', 'publish.email').strip())
    publish_name = git('config', '--default', '', 'publish.name').strip()
    for commit in commits:
        fields = git('show', '-s', '--format=%an%x00%ae%x00%cn%x00%ce', commit).strip().split('\0')
        for label, name, email in (('author', fields[0], fields[1]), ('committer', fields[2], fields[3])):
            if not email_rx.search(email):
                problems.append(f'{commit[:10]}: {label} email is not the publishing identity')
            if publish_name and name != publish_name:
                problems.append(f'{commit[:10]}: {label} name is not the publishing identity')
            for term, rx in patterns.items():
                if rx.search(name):
                    problems.append(f'{commit[:10]}: {label} name: {term}')
        message = git('show', '-s', '--format=%B', commit)
        for label, rx in patterns.items():
            if rx.search(message):
                problems.append(f'{commit[:10]}: commit message: {label}')
        for name in sorted(introduced_paths(commit)):
            hits = [label for label, rx in patterns.items() if rx.search(name)]
            if hits:  # a private name in a path: report without echoing the path
                problems += [f'{commit[:10]}: a file path: {label}' for label in hits]
                name_shown = '(path withheld)'
            else:
                name_shown = name
            data = git('show', f'{commit}:{name}', binary=True)
            if b'\0' in data[:4096]:
                if not name.startswith(binary_dirs):
                    problems.append(f'{commit[:10]}: {name_shown}: binary outside allowed folders')
                continue
            text = data.decode('utf-8', 'replace')
            if name == 'tests/test_public_hygiene.py':
                continue
            for label, rx in patterns.items():
                if rx.search(text):
                    problems.append(f'{commit[:10]}: {name_shown}: {label}')
    return problems


def install_hook():
    root = git('rev-list', '--max-parents=0', 'HEAD').split()
    for sha in root:
        subprocess.run(['git', '-C', str(ROOT), 'config', '--add', 'publish.root', sha], check=True)
    for key, value in (('publish.name', git('config', 'user.name').strip()),
                       ('publish.email', re.escape(git('config', 'user.email').strip()) + '$')):
        if value and value != '$':
            subprocess.run(['git', '-C', str(ROOT), 'config', key, value], check=True)
    hook = Path(git('rev-parse', '--git-path', 'hooks').strip())
    hook = (ROOT / hook if not hook.is_absolute() else hook) / 'pre-push'
    hook.write_text('#!/bin/sh\nexec python3 "$(git rev-parse --show-toplevel)/scripts/pre_publish_check.py" --hook "$@"\n')
    hook.chmod(0o755)
    print(f'pre-push hook installed at {hook}; allowed root(s): {", ".join(r[:10] for r in root)}')


def main():
    args = sys.argv[1:]
    if args[:1] == ['--install-hook']:
        return install_hook()
    if args[:1] == ['--range']:
        tip = git('rev-parse', args[1].split('..')[-1]).strip()
        commits = git('rev-list', args[1]).split()
    elif args[:1] == ['--hook']:
        commits, tip = [], None
        for line in sys.stdin.read().splitlines():
            local_ref, local_sha, remote_ref, remote_sha = line.split()
            if local_sha == ZERO:
                continue
            # Only commits this remote does not have yet, on any branch (its merges are already public).
            commits += git('rev-list', local_sha, '--not', *remote_tips(args[2], remote_sha)).split()
            tip = local_sha
        if tip is None:
            return 0
    else:
        print(__doc__)
        return 2
    problems = check_commits(commits, tip)
    for problem in problems:
        print('publish check:', problem, file=sys.stderr)
    if problems:
        print(f'publish check: refused ({len(problems)} problem(s)); nothing was pushed.', file=sys.stderr)
        return 1
    print(f'publish check: {len(commits)} commit(s) clean', file=sys.stderr)
    return 0


if __name__ == '__main__':
    sys.exit(main())
