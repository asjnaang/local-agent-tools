"""Build a small git repository with a 40-file staged change, standard library only.

Used by the savings and trap benchmarks. The change holds the cases a diff budget must not hide:
a rename, a binary file, a deleted file and a deeply nested path, beside 35 ordinary edits. The file the
question concerns, TARGET, has a large diff of its own: a rounding change in each of its 150 functions and,
in one function in the middle, the rate change the question asks about.
"""
from pathlib import Path
import subprocess

DEEP = 'services/payments/adapters/regional/eu_west/settlement_reconciliation_report.py'
RENAMED = ('util/dates.py', 'util/calendar_math.py')
BINARY = 'assets/logo.png'
DELETED = 'legacy/old_report.py'
TARGET = 'billing/tax.py'
TARGET_BEFORE = 'rate = 0.07'
TARGET_FACT = 'rate = 0.0825'
TARGET_FUNCTION = 'vat_amount'


def tax_module(version):
    """150 small functions; version 1 changes the rounding call in each and the rate in TARGET_FUNCTION."""
    names = [f'duty_{i:03d}' for i in range(150)]
    names[97] = TARGET_FUNCTION
    rounding = 'round_half_even(amount * rate, 2)' if version else 'round(amount * rate, 2)'
    lines = ['"""Tax and duty amounts per product class."""', '', 'from decimal_rounding import round_half_even', '']
    for i, name in enumerate(names):
        rate = TARGET_FACT if version and name == TARGET_FUNCTION else (
            TARGET_BEFORE if name == TARGET_FUNCTION else f'rate = 0.{i % 9 + 1:02d}')
        lines += ['', f'def {name}(amount):', f'    """Amount owed for class {i}."""', f'    {rate}',
                  '    if amount <= 0:', '        return 0', '    # amounts are in the account currency',
                  f'    return {rounding}']
    return '\n'.join(lines) + '\n'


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
    files[TARGET] = tax_module(0)
    for name, text in files.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text)
    (root / BINARY).parent.mkdir(parents=True, exist_ok=True)
    (root / BINARY).write_bytes(bytes(range(256)) * 8)
    git(root, 'add', '-A')
    git(root, 'commit', '-q', '-m', 'base')
    for name in ordinary + [DEEP]:
        (root / name).write_text(module(name, 1))
    (root / TARGET).write_text(tax_module(1))
    (root / RENAMED[0]).rename(root / RENAMED[1])
    (root / DELETED).unlink()
    (root / BINARY).write_bytes(bytes(reversed(range(256))) * 8)
    git(root, 'add', '-A')  # staged, so git pairs the rename; read it with `git diff --staged`
    return root


CONFLICT = 'config/regions.txt'
CONFLICT_LINES = 2000
CRLF_FILE = 'scripts/deploy.bat'


def make_conflict_repo(root):
    """A merge stopped on CONFLICT: both branches rewrote every one of its lines."""
    root = Path(root)
    (root / CONFLICT).parent.mkdir(parents=True, exist_ok=True)
    git(root, 'init', '-q', '-b', 'main')
    for branch, suffix in (('main', ''), ('side', ' side'), ('main', ' main')):
        if branch == 'side':
            git(root, 'checkout', '-q', '-b', 'side')
        elif suffix:
            git(root, 'checkout', '-q', 'main')
        (root / CONFLICT).write_text(''.join(f'{i}{suffix}\n' for i in range(CONFLICT_LINES)))
        git(root, 'add', '-A')
        git(root, 'commit', '-q', '-m', branch + suffix)
    subprocess.run(['git', '-c', 'user.name=fixture', '-c', 'user.email=fixture@example.invalid', 'merge', 'side'],
                   cwd=root, capture_output=True)  # exits 1: the conflict is the fixture
    return root


def make_crlf_repo(root):
    """CRLF_FILE committed with CRLF endings; in the work tree an editor saved one line with LF only."""
    root = Path(root)
    (root / CRLF_FILE).parent.mkdir(parents=True, exist_ok=True)
    git(root, 'init', '-q')
    lines = [b'@echo off', b'set TARGET=prod', b'call build.bat', b'call upload.bat %TARGET%']
    (root / CRLF_FILE).write_bytes(b''.join(line + b'\r\n' for line in lines))
    git(root, '-c', 'core.autocrlf=false', 'add', '-A')
    git(root, 'commit', '-q', '-m', 'base')
    lines[1] += b'\n'
    (root / CRLF_FILE).write_bytes(b''.join(line if line.endswith(b'\n') else line + b'\r\n' for line in lines))
    return root
