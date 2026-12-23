#!/usr/bin/env python3
"""One changelog file per change, so parallel branches never conflict on CHANGELOG.md.

    changelog-fragments.py check [--base REF]   validate changelog.d/*.md; with --base, also fail when
                                                CHANGELOG.md gained Unreleased lines that no deleted fragment held
    changelog-fragments.py fold                 move every fragment under "## Unreleased", newest first,
                                                then delete the fragment files

A fragment is changelog.d/<name>.md holding one or more entries. Each entry starts with "- "; a longer
entry continues on lines indented by two spaces. changelog.d/README.md is not an entry.
Exit 0 ok, 1 a check failed, 2 usage or repository error.
"""
import argparse
import re
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FOLDER = 'changelog.d'
SKIP = {'README.md'}
NAME = re.compile(r'[a-z0-9][a-z0-9._-]*\.md')
HEADING = '## Unreleased'


def git(root, *args):
    run = subprocess.run(['git', '-C', str(root), *args], capture_output=True, text=True)
    return run.stdout if run.returncode == 0 else None


def fragments(root):
    folder = root / FOLDER
    return sorted(p for p in folder.glob('*.md') if p.name not in SKIP) if folder.is_dir() else []


def problems(path):
    """Why one fragment would render wrong; empty when it is fine."""
    out = []
    if path.is_symlink():
        return ['is a link; a fragment must be a regular file']
    if not NAME.fullmatch(path.name):
        out.append('name must be lowercase letters, digits, ".", "_" or "-" and end in .md')
    raw = path.read_bytes()
    try:
        text = raw.decode('utf-8')
    except UnicodeDecodeError:
        return out + ['not UTF-8']
    if '\r' in text:
        out.append('Windows line ends (CR); save with LF')
    lines = [line for line in text.split('\n') if line.strip()]
    if not lines:
        return out + ['empty']
    if not lines[0].startswith('- '):
        out.append('first line must start an entry with "- "')
    for number, line in enumerate(text.split('\n'), 1):
        if line.strip() and not (line.startswith('- ') or line.startswith('  ')):
            out.append(f'line {number} is neither an entry ("- ") nor a two-space continuation')
    return out


def entries(text):
    """The entries of a block of changelog lines: each "- " line with its indented continuation lines."""
    out = []
    for line in text.split('\n'):
        if line.startswith('- '):
            out.append(line)
        elif line.startswith('  ') and line.strip() and out:
            out[-1] += '\n' + line
    return out


def unreleased(text):
    """(start, end) line indexes of the Unreleased body, or None."""
    lines = text.split('\n')
    try:
        start = lines.index(HEADING) + 1
    except ValueError:
        return None
    end = next((i for i in range(start, len(lines)) if lines[i].startswith('## ')), len(lines))
    return start, end


def added_unreleased_lines(root, base):
    """Lines CHANGELOG.md gained inside Unreleased since its merge base with REF; None on a git error."""
    merge_base = git(root, 'merge-base', base, 'HEAD')
    if not merge_base:
        return None
    old = git(root, 'show', f'{merge_base.strip()}:CHANGELOG.md') or ''
    new = (root / 'CHANGELOG.md').read_text(encoding='utf-8')
    span_old, span_new = unreleased(old), unreleased(new)
    if span_new is None:
        return []
    before = set(old.split('\n')[span_old[0]:span_old[1]]) if span_old else set()
    return [line for line in new.split('\n')[span_new[0]:span_new[1]] if line.strip() and line not in before]


def folded_lines(root, base):
    """Every line of the fragments deleted since the merge base with REF: what a fold may add to CHANGELOG.md."""
    merge_base = (git(root, 'merge-base', base, 'HEAD') or '').strip()
    listed = git(root, 'diff', '--name-only', '--no-renames', '--diff-filter=D', merge_base, '--', FOLDER) or ''
    return {line for name in listed.splitlines() if not name.endswith('/README.md')
            for line in (git(root, 'show', f'{merge_base}:{name}') or '').split('\n')}


def check(root, base=None):
    bad = 0
    found = fragments(root)
    for path in found:
        for why in problems(path):
            print(f'{FOLDER}/{path.name}: {why}')
            bad += 1
    if base:
        added = added_unreleased_lines(root, base)
        if added is None:
            print(f'cannot find a merge base with {base}', file=sys.stderr)
            return 2
        folded = folded_lines(root, base) if added else set()
        added = [line for line in added if line not in folded]
        if added:
            print(f'CHANGELOG.md gained {len(added)} Unreleased line(s) since {base}; '
                  f'put the entry in {FOLDER}/<topic>.md instead (see {FOLDER}/README.md)')
            bad += 1
    print(f'{len(found)} fragment(s) pending' + ('' if bad else ', all fine'))
    return 1 if bad else 0


def added_at(root, path):
    """When the fragment reached this branch's mainline: first-parent history gives merge order."""
    stamp = git(root, 'log', '--first-parent', '-m', '--diff-filter=A', '--format=%ct', '-1', '--',
                f'{FOLDER}/{path.name}')
    return int(stamp.split()[0]) if stamp and stamp.strip() else int(time.time()) + 1  # uncommitted: newest


def fold(root):
    found = fragments(root)
    broken = [(p, why) for p in found for why in problems(p)]
    if broken:
        for path, why in broken:
            print(f'{FOLDER}/{path.name}: {why}')
        return 1
    if not found:
        print('nothing to fold')
        return 0
    changelog = root / 'CHANGELOG.md'
    text = changelog.read_text(encoding='utf-8')
    span = unreleased(text)
    if span is None:
        print(f'CHANGELOG.md has no "{HEADING}" heading', file=sys.stderr)
        return 2
    lines = text.split('\n')
    seen = set(entries('\n'.join(lines[span[0]:span[1]])))
    ordered = sorted(found, key=lambda p: (-added_at(root, p), p.name))
    new = []
    for path in ordered:
        for entry in entries(path.read_text(encoding='utf-8')):
            # An entry already under Unreleased (a rerun after an interrupted fold) or in an earlier fragment
            # (a branch built on another branch that copied its entry) is written once.
            if entry not in seen:
                seen.add(entry)
                new.extend(entry.split('\n'))
    insert = span[0] + 1 if span[0] < len(lines) and not lines[span[0]].strip() else span[0]
    lines[insert:insert] = new
    changelog.write_text('\n'.join(lines), encoding='utf-8')  # write first, delete after: nothing is lost
    for path in found:
        path.unlink()
    print(f'folded {len(found)} fragment(s), {len(new)} line(s) into CHANGELOG.md')
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    sub = parser.add_subparsers(dest='command', required=True)
    p = sub.add_parser('check')
    p.add_argument('--base', help='fail when CHANGELOG.md gained Unreleased lines since this ref (not a fold)')
    sub.add_parser('fold')
    parser.add_argument('--root', type=Path, default=ROOT, help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    root = args.root.resolve()
    if not (root / 'CHANGELOG.md').is_file():
        print(f'no CHANGELOG.md in {root}', file=sys.stderr)
        return 2
    return check(root, args.base) if args.command == 'check' else fold(root)


if __name__ == '__main__':
    sys.exit(main())
