"""Build a small git repository with a 40-file staged change, standard library only.

Used by the savings and trap benchmarks. The change holds the cases a diff budget must not hide:
a rename, a binary file, a deleted file and a deeply nested path, beside 35 ordinary edits.
"""
from pathlib import Path
import subprocess

DEEP = 'services/payments/adapters/regional/eu_west/settlement_reconciliation_report.py'
RENAMED = ('util/dates.py', 'util/calendar_math.py')
BINARY = 'assets/logo.png'
DELETED = 'legacy/old_report.py'
TARGET = 'billing/tax.py'
TARGET_BEFORE = 'VAT_RATE = 0.07'
TARGET_FACT = 'VAT_RATE = 0.0825'


def module(name, version):
    lines = [f'"""{name}: request handling for the {name.split("/")[-1][:-3]} area."""', '', 'import logging', '',
             'log = logging.getLogger(__name__)', '']
    for i in range(8):
        lines += [f'def handle_{i}(request, retries={5 if version and i % 3 == 0 else 3}):',
                  f'    """Handle step {i} and return the response body."""',
                  f'    log.info("step {i} for %s", request.get("id"))',
                  f'    total = sum(request.get("amounts", [])) * {i + 1}',
                  f'    return {{"step": {i}, "total": total, "ok": total >= 0}}', '']
    return '\n'.join(lines) + '\n'


def git(root, *args):
    subprocess.run(['git', '-c', 'user.name=fixture', '-c', 'user.email=fixture@example.invalid',
                    '-c', 'commit.gpgsign=false', *args], cwd=root, check=True, capture_output=True)


def make_diff_repo(root):
    """Create the repository in `root` and stage 40 changed files."""
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    git(root, 'init', '-q')
    ordinary = [f'pkg{i // 6}/mod{i}.py' for i in range(35)]
    files = {name: module(name, 0) for name in ordinary + [TARGET, DEEP, RENAMED[0], DELETED]}
    files[TARGET] = files[TARGET].replace('log = logging', f'{TARGET_BEFORE}\nlog = logging')
    for name, text in files.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text)
    (root / BINARY).parent.mkdir(parents=True, exist_ok=True)
    (root / BINARY).write_bytes(bytes(range(256)) * 8)
    git(root, 'add', '-A')
    git(root, 'commit', '-q', '-m', 'base')
    for name in ordinary + [DEEP]:
        (root / name).write_text(module(name, 1))
    (root / TARGET).write_text(files[TARGET].replace(TARGET_BEFORE, TARGET_FACT))
    (root / RENAMED[0]).rename(root / RENAMED[1])
    (root / DELETED).unlink()
    (root / BINARY).write_bytes(bytes(reversed(range(256))) * 8)
    git(root, 'add', '-A')  # staged, so git pairs the rename; read it with `git diff --staged`
    return root
