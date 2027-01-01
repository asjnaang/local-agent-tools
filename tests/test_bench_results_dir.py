import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
TOOLS = {'record': 'HISTORY', 'report': 'HISTORY', 'judge': 'HISTORY', 'cost': 'HISTORY', 'checkup': 'OUT', 'live': 'folder().parent'}


class ResultsDir(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.tmp = Path(temp.name).resolve()
        self.main = self.tmp / 'main'
        shutil.copytree(ROOT / 'benchmarks', self.main / 'benchmarks', ignore=shutil.ignore_patterns('__pycache__'))
        shutil.copytree(ROOT / 'bin', self.main / 'bin', ignore=shutil.ignore_patterns('__pycache__'))
        self.git('init', '-q')
        self.git('add', '.')
        self.git('commit', '-qm', 'x')

    def git(self, *args, cwd=None):
        env = {k: v for k, v in os.environ.items() if not k.startswith('GIT_')}
        subprocess.run(['git', '-c', 'user.name=t', '-c', 'user.email=t@example.invalid', '-c', 'protocol.file.allow=always',
                        '-c', 'core.hooksPath=/dev/null', *args], cwd=cwd or self.main, env=env, check=True, capture_output=True)

    def folders(self, root, **extra):
        env = {k: v for k, v in os.environ.items() if k not in ('AGENTIC_BENCH_DIR', 'BENCH_LIVE_DIR')}
        code = 'import json,' + ','.join(TOOLS) + '; print(json.dumps([str(x) for x in (' + ','.join(f'{m}.{a}' for m, a in TOOLS.items()) + ')]))'
        done = subprocess.run([sys.executable, '-c', code], cwd=root / 'benchmarks', env={**env, **extra}, capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stderr)
        return set(json.loads(done.stdout))

    def test_a_worktree_saves_to_the_main_checkout(self):
        side = self.tmp / 'side'
        self.git('worktree', 'add', '-q', str(side))
        here = str(self.main / 'temp/benchmarks')
        self.assertEqual(self.folders(self.main), {here})
        self.assertEqual(self.folders(side), {here})
        self.assertEqual(self.folders(side, GIT_DIR=str(self.tmp)), {here})
        self.assertEqual(self.folders(side, AGENTIC_BENCH_DIR='/x'), {'/x'})

    def test_other_checkouts_keep_their_own_folder(self):
        outer = self.tmp / 'outer'
        outer.mkdir()
        self.git('init', '-q', cwd=outer)
        self.git('submodule', 'add', '-q', str(self.main), 'sub', cwd=outer)
        self.git('clone', '-q', '--bare', str(self.main), str(self.tmp / 'bare'))
        self.git('worktree', 'add', '-q', '-b', 'b', str(self.tmp / 'of-bare'), cwd=self.tmp / 'bare')
        shutil.copytree(self.main, self.tmp / 'no-git', ignore=shutil.ignore_patterns('.git'))
        for root in (outer / 'sub', self.tmp / 'of-bare', self.tmp / 'no-git'):
            self.assertEqual(self.folders(root), {str(root / 'temp/benchmarks')})


if __name__ == '__main__':
    unittest.main()
