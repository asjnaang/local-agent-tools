"""Python 3.13 floor: old Pythons restart or explain, launchers quote paths, a failed upgrade changes nothing."""
import ast
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'bin'))
import install_runtime  # noqa: E402
import python_floor  # noqa: E402

FAKE_UV = '''#!/bin/sh
echo "$@" >> "$UV_LOG"
case "$1 $2" in
  "pip sync") [ -z "$UV_FAILS" ] || exit 1 ;;
  venv*) for d; do :; done; mkdir -p "$d/bin"; printf '#!/bin/sh\\necho 3 13\\n' > "$d/bin/python"; chmod +x "$d/bin/python" ;;
esac
'''


class FloorTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.dir = Path(temp.name).resolve()

    def script(self, path, text):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        path.chmod(0o755)
        return path

    def test_programs_an_old_python_may_start_still_parse_there(self):
        started = [p for p in sorted((ROOT / 'bin').glob('*.py')) if 'python_floor.ensure()' in p.read_text()]
        self.assertGreaterEqual(len(started), 7)
        for path in [ROOT / 'bin/python_floor.py', *started]:
            ast.parse(path.read_text(), feature_version=(3, 9))

    def test_no_newer_python_gives_one_plain_line(self):
        code = ('import sys; sys.path.insert(0, sys.argv.pop(1)); import python_floor as f\n'
                'sys.argv[0] = "agentic-leaks"; f.FLOOR = (99, 0); f.ensure()')
        result = subprocess.run([sys.executable, '-c', code, str(ROOT / 'bin')], capture_output=True, text=True,
                                env={**os.environ, 'HOME': str(self.dir), 'AGENTIC_MEDIA_HOME': str(self.dir)})
        self.assertEqual(result.returncode, 1)
        self.assertIn('agentic-leaks needs Python 3.13 or newer', result.stderr)
        self.assertNotIn('Traceback', result.stderr)

    def test_launcher_quotes_paths_passes_arguments_and_keeps_a_set_variable(self):
        folder = self.dir / "it's $(touch pwned) dir"
        script = self.script(folder / 'show.py', 'import os, sys; print(os.environ["A"], os.environ["B"], sys.argv[1:])')
        launcher = self.script(self.dir / 'show', python_floor.launcher(
            sys.executable, [script], env=[('A', "x'y", True), ('B', 'fixed', False)]).decode())
        run = lambda **env: subprocess.run([launcher, 'a b', '$HOME'], capture_output=True, text=True, cwd=self.dir,  # noqa: E731
                                           env={'PATH': '/usr/bin:/bin', **env}).stdout.strip()
        self.assertEqual(run(), "x'y fixed ['a b', '$HOME']")
        self.assertEqual(run(A='mine', B='mine'), "mine fixed ['a b', '$HOME']")
        self.assertFalse((self.dir / 'pwned').exists())

    def test_launcher_without_its_environment_falls_back_or_says_how_to_repair(self):
        script = self.script(self.dir / 'tool.py', 'print("ran")')
        self.script(self.dir / '.local/bin/uv', f'#!/bin/sh\necho {sys.executable}\n')
        env = {'PATH': '/usr/bin:/bin', 'HOME': str(self.dir)}
        for stdlib, code, text in ((True, 0, 'ran'), (False, 1, 'run ./install.sh')):
            launcher = self.script(self.dir / 'tool', python_floor.launcher(
                self.dir / 'gone/python', [script], stdlib=stdlib).decode())
            result = subprocess.run([launcher], capture_output=True, text=True, env=env)
            self.assertEqual(result.returncode, code, result.stderr)
            self.assertIn(text, result.stdout + result.stderr)

    def upgrade(self, **env):
        self.script(self.dir / 'fake/uv', FAKE_UV)
        log = self.dir / 'uv.log'
        with patch.dict(os.environ, {'PATH': f'{self.dir / "fake"}:{os.environ["PATH"]}', 'UV_LOG': str(log), **env}):
            python_floor.build_env(self.dir / '.venv', ['a.lock'])
        return log.read_text()

    def test_older_environment_is_replaced_whole(self):
        old = self.script(self.dir / '.venv/bin/python', '#!/bin/sh\necho 3 12\n')
        (self.dir / '.venv/lib/python3.12').mkdir(parents=True)
        self.assertIn('.venv-new', self.upgrade())
        self.assertIn('3 13', old.read_text())
        self.assertEqual(sorted(p.name for p in self.dir.glob('.venv*')), ['.venv'])
        self.assertFalse((self.dir / '.venv/lib/python3.12').exists())

    def test_failed_download_leaves_the_old_environment_working(self):
        old = self.script(self.dir / '.venv/bin/python', '#!/bin/sh\necho 3 12\n')
        with self.assertRaises(subprocess.CalledProcessError):
            self.upgrade(UV_FAILS='1')
        self.assertIn('3 12', old.read_text())
        self.assertEqual(sorted(p.name for p in self.dir.glob('.venv*')), ['.venv'])

    def test_switch_killed_halfway_is_picked_up_with_its_extras(self):
        self.script(self.dir / '.venv-old/bin/python', '#!/bin/sh\necho 3 12\n')
        self.script(self.dir / '.venv-new/bin/python', '#!/bin/sh\necho 3 13\n')
        seen = []
        with patch.object(install_runtime, 'ocr_support', return_value=(False, '')), \
                patch.object(install_runtime, 'installed_extra_locks', side_effect=lambda p: seen.append(p.exists()) or []), \
                patch.object(python_floor, 'build_env'):
            install_runtime.build_runtime(self.dir)
        self.assertEqual(seen, [True])  # the old environment is back, so its extras are found
        self.assertIn('.venv-new', self.upgrade())
        self.assertEqual(sorted(p.name for p in self.dir.glob('.venv*')), ['.venv'])

    def test_extras_are_read_before_the_environment_changes(self):
        seen = []
        with patch.object(install_runtime, 'ocr_support', return_value=(False, '')), \
                patch.object(install_runtime, 'installed_extra_locks', side_effect=lambda p: seen.append('extras') or ['web.lock']), \
                patch.object(python_floor, 'build_env', side_effect=lambda venv, locks: seen.append(locks[-1])):
            install_runtime.build_runtime(self.dir)
        self.assertEqual(seen, ['extras', 'web.lock'])


if __name__ == '__main__':
    unittest.main()
