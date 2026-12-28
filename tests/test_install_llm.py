"""Safety and routing contracts for the optional LLM installer."""
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from tests.test_install import installer as media_installer

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('install_llm', ROOT / 'bin/install_llm.py')
installer = importlib.util.module_from_spec(spec)
if spec.loader is not None and spec.origin and Path(spec.origin).exists():
    spec.loader.exec_module(installer)


def fake_uv(folder, python):
    """install.sh asks uv for its Python: this uv always answers with `python`, so no real setup runs."""
    uv = Path(folder) / 'uv'
    uv.write_text(f'#!/bin/sh\necho "{python}"\n')
    uv.chmod(0o755)


class InstallLlmTests(unittest.TestCase):
    def test_shell_wrapper_accepts_no_arguments(self):
        with tempfile.TemporaryDirectory() as temp:
            fake_python = Path(temp) / 'python3'
            fake_python.write_text('#!/bin/sh\nexit 0\n')
            fake_python.chmod(0o755)
            fake_uv(temp, fake_python)
            result = subprocess.run(
                ['bash', str(ROOT / 'install.sh')],
                env={**os.environ, 'PATH': temp + os.pathsep + os.environ['PATH']},
                capture_output=True, text=True,
            )
            self.assertEqual(result.returncode, 0, result.stderr)

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.home = Path(self.temp.name).resolve()
        self.runtime = self.home / '.local/share/agentic-llm'
        self.bin = self.home / '.local/bin'
        self.skills = self.home / '.agents/skills'
        self.source = self.home / 'source'
        (self.source / 'bin').mkdir(parents=True)
        for name in ('llm.py', 'llm_client.py', 'llm_common.py', 'llm_compact.py', 'llm_eval.py', 'llm_generate.py', 'llm_roster.py', 'llm_suite.py', 'llm_eyes.py', 'llm_context.py'):
            (self.source / 'bin' / name).write_text(f'# {name}\n')
        roster = self.source / 'skills/local-agent-tools/references/llm-roster.json'
        roster.parent.mkdir(parents=True)
        roster.write_text('{}')
        for name in ('local-llm', 'local-compact', 'local-compact-test'):
            path = self.source / 'skills' / name / 'SKILL.md'
            path.parent.mkdir(parents=True)
            path.write_text(f'---\nname: {name}\n---\n')
        cases = self.source / 'benchmarks/compact/cases'
        cases.mkdir(parents=True)
        (cases / 'cases.json').write_text('{}')

    def build(self, runtime):
        (runtime / '.venv/bin').mkdir(parents=True, exist_ok=True)

    def run_install(self, *flags):
        with patch.object(Path, 'home', return_value=self.home), \
                patch.object(sys, 'argv', ['install_llm', *flags]), \
                patch.object(installer, 'ROOT', self.source), \
                patch.object(installer, 'check_prerequisites'), \
                patch.object(installer, 'build_llm_runtime', side_effect=self.build):
            installer.main()

    def test_install_writes_launcher_and_journal(self):
        self.run_install()
        launcher = self.bin / 'agentic-llm'
        self.assertTrue(os.access(launcher, os.X_OK))
        self.assertIn('llm.py', launcher.read_text())
        self.assertTrue((self.runtime / 'installed-files.json').is_file())
        self.assertTrue((self.runtime / 'bin/llm-roster.json').is_file())
        self.assertTrue((self.runtime / 'bin/llm_eval.py').is_file())
        self.assertTrue((self.runtime / 'bin/llm_suite.py').is_file())
        self.assertTrue((self.runtime / 'benchmarks/compact/cases/cases.json').is_file())
        for name in ('local-llm', 'local-compact', 'local-compact-test'):
            skill = self.skills / name / 'SKILL.md'
            self.assertTrue(skill.is_file())
            journal = json.loads((self.runtime / 'installed-files.json').read_text())
            self.assertIn(str(skill), journal)

    def test_repeat_preserves_unrelated_cache(self):
        self.run_install()
        sentinel = self.runtime / 'cache-sentinel'
        sentinel.write_text('mine')
        self.run_install()
        self.assertEqual(sentinel.read_text(), 'mine')

    def test_refuses_unowned_venv(self):
        (self.runtime / '.venv').mkdir(parents=True)
        with self.assertRaisesRegex(SystemExit, 'unowned'):
            self.run_install()

    def test_refuses_symlink_destination(self):
        self.bin.mkdir(parents=True)
        launcher = self.bin / 'agentic-llm'
        launcher.symlink_to(self.home / 'absent')
        with self.assertRaisesRegex(SystemExit, 'symlink'):
            self.run_install('--check')

    def test_refuses_modified_managed_file(self):
        self.run_install()
        launcher = self.bin / 'agentic-llm'
        launcher.write_text('personal edits')
        with self.assertRaisesRegex(SystemExit, 'preserve existing file'):
            self.run_install('--check')

    def test_check_is_read_only(self):
        self.run_install('--check')
        self.assertFalse(self.runtime.exists())
        self.assertFalse(self.bin.exists())
        self.assertFalse(self.skills.exists())

    def test_refuses_modified_skill_before_build(self):
        self.run_install()
        skill = self.skills / 'local-llm/SKILL.md'
        skill.write_text('personal edits')
        with self.assertRaisesRegex(SystemExit, 'preserve existing file'):
            self.run_install('--check')
        self.assertEqual(skill.read_text(), 'personal edits')

    def test_direct_install_then_media_install_share_skill_files(self):
        with patch.object(Path, 'home', return_value=self.home), \
                patch.object(sys, 'argv', ['install_llm']), \
                patch.object(installer, 'ROOT', ROOT), \
                patch.object(installer, 'check_prerequisites'), \
                patch.object(installer, 'build_llm_runtime', side_effect=self.build):
            installer.main()
        with patch.object(Path, 'home', return_value=self.home), \
                patch.object(sys, 'argv', ['install_runtime']), \
                patch.object(media_installer, 'check_prerequisites'), \
                patch.object(media_installer, 'build_runtime', return_value=(b'native fixture', '')):
            media_installer.main()
        for name in ('local-llm', 'local-compact', 'local-compact-test'):
            skill = self.skills / name / 'SKILL.md'
            self.assertEqual(skill.read_bytes(), (ROOT / 'skills' / name / 'SKILL.md').read_bytes())
            for runtime in (self.runtime, self.home / '.local/share/agentic-media'):
                journal = json.loads((runtime / 'installed-files.json').read_text())
                self.assertIn(str(skill), journal)

    def test_media_install_then_direct_install_share_skill_files(self):
        with patch.object(Path, 'home', return_value=self.home), \
                patch.object(sys, 'argv', ['install_runtime']), \
                patch.object(media_installer, 'check_prerequisites'), \
                patch.object(media_installer, 'build_runtime', return_value=(b'native fixture', '')):
            media_installer.main()
        with patch.object(Path, 'home', return_value=self.home), \
                patch.object(sys, 'argv', ['install_llm']), \
                patch.object(installer, 'ROOT', ROOT), \
                patch.object(installer, 'check_prerequisites'), \
                patch.object(installer, 'build_llm_runtime', side_effect=self.build):
            installer.main()
        for name in ('local-llm', 'local-compact', 'local-compact-test'):
            skill = self.skills / name / 'SKILL.md'
            self.assertEqual(skill.read_bytes(), (ROOT / 'skills' / name / 'SKILL.md').read_bytes())

    def test_environment_override_selects_separate_runtime(self):
        custom = self.home / 'custom llm runtime'
        with patch.dict(os.environ, {'AGENTIC_LLM_HOME': str(custom)}):
            self.run_install()
        self.assertTrue((custom / 'installed-files.json').is_file())
        self.assertFalse(self.runtime.exists())
        self.assertIn(str(custom), (self.bin / 'agentic-llm').read_text())

    def test_environment_override_cannot_reuse_media_runtime(self):
        media = self.home / '.local/share/agentic-media'
        with patch.dict(os.environ, {'AGENTIC_LLM_HOME': str(media)}):
            with self.assertRaisesRegex(SystemExit, 'separate'):
                self.run_install()

    def test_failed_build_can_retry_without_adopting_venv(self):
        def interrupted(runtime):
            (runtime / '.venv').mkdir()
            raise RuntimeError('sync interrupted')
        with patch.object(Path, 'home', return_value=self.home), \
                patch.object(sys, 'argv', ['install_llm']), \
                patch.object(installer, 'ROOT', self.source), \
                patch.object(installer, 'check_prerequisites'), \
                patch.object(installer, 'build_llm_runtime', side_effect=interrupted):
            with self.assertRaisesRegex(RuntimeError, 'interrupted'):
                installer.main()
        self.run_install()
        self.assertTrue((self.bin / 'agentic-llm').exists())


class InstallShellTests(unittest.TestCase):
    def test_llm_preflight_conflict_stops_before_media_install(self):
        with tempfile.TemporaryDirectory() as name:
            temp = Path(name)
            fake_python = temp / 'python3'
            log = temp / 'calls.jsonl'
            fake_python.write_text(f'#!{sys.executable}\nimport json, os, sys\n'
                                   'with open(os.environ["CALL_LOG"], "a") as f:\n'
                                   '    f.write(json.dumps(sys.argv[1:]) + "\\n")\n'
                                   'if sys.argv[1].endswith("install_lock.py"):\n'  # the real lock runs the rest
                                   f'    os.execv({sys.executable!r}, [{sys.executable!r}] + sys.argv[1:])\n'
                                   'if sys.argv[1].endswith("install_llm.py") and "--check" in sys.argv:\n'
                                   '    sys.exit(7)\n')
            fake_python.chmod(0o755)
            fake_uv(temp, fake_python)
            env = dict(os.environ, PATH=f'{temp}:{os.environ["PATH"]}', CALL_LOG=str(log))
            result = subprocess.run(['bash', str(ROOT / 'install.sh'), '--llm',
                                     '--bin-dir', str(temp / 'bin')], env=env,
                                    capture_output=True, text=True)
            self.assertNotEqual(result.returncode, 0)
            calls = [json.loads(line) for line in log.read_text().splitlines()]
            calls = [c for c in calls if not c[0].endswith('install_lock.py')]
            self.assertEqual(len(calls), 2)
            self.assertTrue(calls[0][0].endswith('install_runtime.py'))
            self.assertTrue(calls[1][0].endswith('install_llm.py'))
            self.assertIn('--check', calls[0])
            self.assertIn('--check', calls[1])

    def test_llm_rejects_shared_runtime_override(self):
        with tempfile.TemporaryDirectory() as name:
            result = subprocess.run(['bash', str(ROOT / 'install.sh'), '--llm',
                                     '--runtime', name, '--check'], capture_output=True, text=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn('separate', result.stderr)

    def test_default_routes_to_media_only_and_llm_flag_routes_to_both(self):
        with tempfile.TemporaryDirectory() as name:
            temp = Path(name)
            fake_python = temp / 'python3'
            log = temp / 'calls.jsonl'
            fake_python.write_text(f'#!{sys.executable}\nimport json, os, sys\n'
                                   'with open(os.environ["CALL_LOG"], "a") as f:\n'
                                   '    f.write(json.dumps(sys.argv[1:]) + "\\n")\n')
            fake_python.chmod(0o755)
            fake_uv(temp, fake_python)
            env = dict(os.environ, PATH=f'{temp}:{os.environ["PATH"]}', CALL_LOG=str(log))
            subprocess.run(['bash', str(ROOT / 'install.sh'), '--check'], env=env, check=True)
            self.assertEqual(len(log.read_text().splitlines()), 1)
            self.assertIn('install_runtime.py', log.read_text())
            log.unlink()
            subprocess.run(['bash', str(ROOT / 'install.sh'), '--llm', '--check',
                            '--bin-dir', str(temp / 'bin')], env=env, check=True)
            calls = [json.loads(line) for line in log.read_text().splitlines()]
            calls = [c for c in calls if not c[0].endswith('install_lock.py')]
            self.assertEqual(len(calls), 2)
            self.assertTrue(calls[0][0].endswith('install_runtime.py'))
            self.assertTrue(calls[1][0].endswith('install_llm.py'))
            self.assertEqual(calls[0][1:], calls[1][1:])

    def test_a_plain_install_says_when_the_model_runtime_is_behind(self):
        text = (ROOT / 'install.sh').read_text()
        start = text.index('elif [[ -x "${AGENTIC_LLM_HOME')
        step = 'say() { shift; echo "$@"; }\nif false; then :\n' + text[start:text.index('\nfi\n', start) + 4]
        with tempfile.TemporaryDirectory() as name:
            root, llm = Path(name) / 'repo', Path(name) / 'llm'
            (root / 'bin').mkdir(parents=True)
            shutil.copy(ROOT / 'bin/python_floor.py', root / 'bin')
            (root / 'requirements-llm.lock').write_text('mlx-lm==2.0 \\\n    --hash=sha256:0\n')
            package = llm / '.venv/lib/python3.13/site-packages/mlx_lm-1.9.dist-info'
            run = lambda: subprocess.run(['bash', '-euc', step], capture_output=True, text=True, check=True,
                                         env={**os.environ, 'PY': sys.executable, 'ROOT': str(root),
                                              'AGENTIC_LLM_HOME': str(llm)}).stdout
            self.assertEqual(run(), '')  # not installed
            package.mkdir(parents=True)
            (llm / '.venv/bin').mkdir()
            (llm / '.venv/bin/python').symlink_to(sys.executable)
            self.assertIn('packages missing or different: 1)', run())
            self.assertIn('./install.sh --llm', run())
            package.rename(package.with_name('mlx_lm-2.0.dist-info'))
            self.assertEqual(run(), '')


if __name__ == '__main__':
    unittest.main()
