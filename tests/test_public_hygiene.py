"""Tracked files must not carry personal paths, emails, keys or tokens.

Also checks the terms in a private list kept OUTSIDE the repo, if present: one regex per line in
$PRIVATE_TERMS_FILE or ~/.config/local-agent-tools/private-terms.txt (your name, other project
names, hostnames). Binary files are allowed only where listed in BINARY_DIRS.
"""
import os
import re
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BINARY_DIRS = ('ui-checks/tests/fixture.spec.cjs-snapshots/',)
PATTERNS = {
    # Placeholders allowed: /Users/<you>/, /Users/Shared/, $HOME-style variables, Linux /home/user/ fixtures.
    'home path': r'/(?:Users/(?!Shared/|<you>|you/|\$|\{)|home/(?!user/|<you>|\$))[A-Za-z0-9._-]+/',
    'email': r'(?<![\w.+-])(?!git@)[\w.+-]+@(?!users\.noreply\.github\.com|example\.(?:com|org|invalid)|anthropic\.com)'
             r'[A-Za-z0-9-]+\.(?!(?:md|py|json|txt|sh|js|cjs|ts|toml|ya?ml|lock)\b)[A-Za-z.]{2,}',
    'private key': r'-----BEGIN (?:RSA |OPENSSH |EC |DSA )?PRIVATE KEY-----',
    'token': r'\b(?:ghp_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{30,}|sk-[A-Za-z0-9]{32,}|xox[abp]-[A-Za-z0-9-]{10,}|AKIA[0-9A-Z]{16})\b',
}
SELF = 'tests/test_public_hygiene.py'


def tracked():
    try:
        out = subprocess.run(['git', '-C', str(ROOT), 'ls-files', '-z'], capture_output=True, check=True)
        return [n for n in out.stdout.decode().split('\0') if n]
    except (OSError, subprocess.CalledProcessError):
        return [str(p.relative_to(ROOT)) for p in ROOT.rglob('*') if p.is_file() and '.git' not in p.parts]


def private_terms():
    path = Path(os.environ.get('PRIVATE_TERMS_FILE') or Path.home() / '.config/local-agent-tools/private-terms.txt')
    try:
        return [line.strip() for line in path.read_text().splitlines() if line.strip() and not line.startswith('#')]
    except OSError:
        return []


def machine_terms():
    import importlib.util
    spec = importlib.util.spec_from_file_location('check_leaks', ROOT / 'scripts/check-leaks.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.machine_terms()


class PublicHygieneTests(unittest.TestCase):
    def test_no_personal_data_in_tracked_files(self):
        patterns = dict(PATTERNS)
        patterns.update({f'private term {i}': term for i, term in enumerate(private_terms(), 1)})
        patterns.update({f'private machine {label}': rx for label, rx in machine_terms()})  # this machine's ids
        compiled = {name: re.compile(rx, re.I if name.startswith('private') else 0) for name, rx in patterns.items()}
        problems = []
        for name in tracked():
            if name == SELF:
                continue
            data = (ROOT / name).read_bytes() if (ROOT / name).is_file() else b''
            if b'\0' in data[:4096]:
                if not name.startswith(BINARY_DIRS):
                    problems.append(f'{name}: binary file outside the allowed folders')
                continue
            text = data.decode('utf-8', 'replace')
            for label, rx in compiled.items():
                for match in rx.finditer(text):
                    line = text.count('\n', 0, match.start()) + 1
                    problems.append(f'{name}:{line}: {label}')  # never echo the matched text
        self.assertEqual(problems, [], '\n'.join(problems[:40]))


if __name__ == '__main__':
    unittest.main()
