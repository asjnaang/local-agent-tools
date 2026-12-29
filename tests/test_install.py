"""Installer safety contracts; compiler/package work is isolated from file checks."""
import hashlib
import importlib.util
import json
import os
import re
from pathlib import Path
import subprocess
import sys
import sysconfig
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('install_runtime', ROOT / 'bin/install_runtime.py')
installer = importlib.util.module_from_spec(spec)
spec.loader.exec_module(installer)


class InstallTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.home = Path(self.temp.name).resolve()
        self.runtime = self.home / '.local/share/agentic-media'
        self.bin = self.home / '.local/bin'
        self.skills = self.home / '.agents/skills'

    def run_install(self, *extra):
        with patch.object(Path, 'home', return_value=self.home), \
                patch.object(sys, 'argv', ['install_runtime', *extra]), \
                patch.object(installer, 'check_prerequisites'), \
                patch.object(installer, 'build_runtime', side_effect=self.build):
            installer.main()

    def test_a_skill_that_uses_the_media_shorthand_defines_it(self):
        users = {path: text for path in (ROOT / 'skills').glob('*/SKILL.md') if re.search(r'`M [a-z]', text := path.read_text())}
        self.assertIn(ROOT / 'skills/local-agent-tools/SKILL.md', users)
        self.assertEqual([path.parent.name for path, text in users.items()
                          if not re.search(r'agentic-media` \(`M`\)|`M` is `~/\.local/bin/agentic-media`', text)], [])

    def test_every_skill_is_mirrored_only_into_present_harnesses(self):
        (self.home / '.claude').mkdir()
        self.run_install()
        mirror = self.home / '.claude/skills'
        for name in installer.SKILLS:
            self.assertEqual((mirror / name / 'SKILL.md').read_text(), (self.skills / name / 'SKILL.md').read_text())
        # Relative links from the entry skill must resolve inside the mirror too.
        self.assertTrue((mirror / 'local-agent-tools/references/code.md').is_file())
        self.assertTrue((mirror / 'local-compact-test/cases/README.md').is_file())
        # Every skill another installed skill links to must be installed too.
        for name in installer.SKILLS:
            for link in re.findall(r'\]\((\.\./[^)#\s]+)', (mirror / name / 'SKILL.md').read_text()):
                self.assertTrue((mirror / name / link).exists(), f'{name}: {link}')
        self.assertFalse((self.home / '.grok').exists())  # absent harnesses are not created

    def test_harnesses_reading_a_covered_folder_get_no_duplicate_copy(self):
        for name in ('.codex', '.gemini', '.grok'):
            (self.home / name).mkdir()
        self.run_install()  # Codex/Gemini read ~/.agents/skills; Grok alone needs its own copy
        self.assertTrue((self.home / '.grok/skills/token-retro/SKILL.md').is_file())
        for name in ('.codex/skills', '.gemini/skills'):
            self.assertFalse((self.home / name).exists())
        (self.home / '.claude').mkdir()
        self.run_install()  # Grok also reads ~/.claude/skills, so its old copy is pruned
        self.assertTrue((self.home / '.claude/skills/token-retro/SKILL.md').is_file())
        self.assertFalse((self.home / '.grok/skills/token-retro').exists())
        self.assertTrue((self.home / '.grok/skills').is_dir())  # the harness folder itself stays

    def test_prune_keeps_user_edited_copies(self):
        (self.home / '.grok').mkdir()
        self.run_install()
        edited = self.home / '.grok/skills/token-retro/SKILL.md'
        edited.write_text('user edit')
        (self.home / '.claude').mkdir()
        self.run_install()
        self.assertEqual(edited.read_text(), 'user edit')

    def build(self, runtime):
        python = runtime / '.venv/bin/python'
        python.parent.mkdir(parents=True, exist_ok=True)
        python.symlink_to(sys.executable) if not python.exists() else None
        return b'compiled native fixture', ''

    def managed(self):
        runtime = self.runtime
        runtime.mkdir(parents=True)
        old_skill = self.skills / 'pdf-efficient/SKILL.md'
        old_skill.parent.mkdir(parents=True)
        old_skill.write_text('previous managed workflow')
        launcher = self.bin / 'agentic-media'
        launcher.parent.mkdir(parents=True)
        launcher.write_text('previous managed launcher')
        hashes = {str(p): hashlib.sha256(p.read_bytes()).hexdigest() for p in [old_skill, launcher]}
        (runtime / 'installed-files.json').write_text(json.dumps(hashes))
        (runtime / 'pages.sqlite3').write_bytes(b'cache sentinel')
        return runtime, old_skill, launcher

    def test_fresh_install_and_repeat_preserve_cache(self):
        self.run_install()
        entry = self.skills / 'local-agent-tools/SKILL.md'
        self.assertIn('name: local-agent-tools', entry.read_text())
        self.assertTrue((self.skills / 'local-llm/SKILL.md').is_file())
        self.assertTrue((self.skills / 'local-compact/SKILL.md').is_file())
        self.assertTrue((self.skills / 'local-compact-test/SKILL.md').is_file())
        self.assertTrue((self.skills / 'local-compact-test/cases/cases.json').is_file())
        self.assertIn('name: changelog', (self.skills / 'changelog/SKILL.md').read_text())
        self.assertTrue((self.skills / 'changelog/changelog.py').is_file())
        self.assertTrue((self.skills / 'changelog/changelog_render.py').is_file())
        self.assertTrue((self.skills / 'changelog/changelog_history.py').is_file())
        self.assertTrue(os.access(self.bin / 'agentic-changelog', os.X_OK))
        help_text = subprocess.run([str(self.bin / 'agentic-changelog'), '--help'],
                                   capture_output=True, text=True)
        self.assertEqual(help_text.returncode, 0, help_text.stderr)
        self.assertIn('rotate', help_text.stdout)
        self.assertTrue((self.skills / 'computer-use/SKILL.md').is_file())
        self.assertIn('cua-driver', (self.skills / 'computer-use/SKILL.md').read_text())
        self.assertTrue(os.access(self.bin / 'computer-use', os.X_OK))
        self.assertIn('name: token-retro', (self.skills / 'token-retro/SKILL.md').read_text())
        demo = self.skills / 'make-demo-video'
        self.assertIn('name: make-demo-video', (demo / 'SKILL.md').read_text())
        for part in ('scripts/demo-engine.cjs', 'scripts/assemble.py', 'scripts/qa_frames.py',
                     'references/pipeline.md', 'examples/datasette/tour.cjs'):
            self.assertTrue((demo / part).is_file(), part)
        self.assertTrue((self.skills / 'leak-check' / 'SKILL.md').is_file())
        self.assertTrue((self.skills / 'privacy-cleanup' / 'SKILL.md').is_file())
        for command in ('agentic-run', 'agentic-code', 'agentic-usage', 'agentic-leaks', 'agentic-rules-bench',
                        'agentic-scout'):
            self.assertTrue(os.access(self.bin / command, os.X_OK), command)
            usage = subprocess.run([str(self.bin / command), '--help'], capture_output=True, text=True)
            self.assertEqual(usage.returncode, 0, usage.stderr)
        self.assertFalse((self.home / '.local/share/agentic-llm').exists())
        self.assertTrue(os.access(self.bin / 'agentic-media', os.X_OK))
        cache = self.runtime / 'cache-sentinel'
        cache.write_text('keep')
        self.run_install()
        self.assertEqual(cache.read_text(), 'keep')
        self.assertTrue((self.runtime / 'installed-files.json').exists())

    def test_check_does_not_create_destinations(self):
        self.run_install('--check')
        self.assertFalse(self.runtime.exists())
        self.assertFalse(self.bin.exists())
        self.assertFalse(self.skills.exists())

    def test_catalog_launcher_and_references_install_with_spaces(self):
        bindir = self.home / 'bin with spaces'
        skills = self.home / 'skills with spaces'
        self.run_install('--bin-dir', str(bindir), '--skills-dir', str(skills))
        command = bindir / 'agentic-tools'
        self.assertTrue(os.access(command, os.X_OK))
        result = subprocess.run([str(command), 'show', 'ast-grep'], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        data = json.loads(result.stdout)
        self.assertIn('Structural', data['tool']['purpose'])
        self.assertTrue(Path(data['recipe_path']).is_relative_to(skills))
        self.assertTrue((skills / 'local-agent-tools/references/mcp/package-lock.json').is_file())
        self.assertIn(str(command), (skills / 'local-agent-tools/SKILL.md').read_text())

    def test_modified_catalog_recipe_stops_preflight_before_build(self):
        self.run_install()
        recipe = self.skills / 'local-agent-tools/references/code.md'
        recipe.write_text('personal recipe')
        with self.assertRaisesRegex(SystemExit, 'preserve existing file'):
            self.run_install('--check')
        self.assertEqual(recipe.read_text(), 'personal recipe')

    def test_managed_upgrade_preserves_cache_and_updates_owned_files(self):
        runtime, skill, launcher = self.managed()
        self.run_install()
        self.assertEqual((runtime / 'pages.sqlite3').read_bytes(), b'cache sentinel')
        self.assertIn('agentic-media', skill.read_text())
        self.assertNotEqual(launcher.read_text(), 'previous managed launcher')

    def test_customized_managed_skill_blocks_all_writes(self):
        runtime, skill, launcher = self.managed()
        skill.write_text('personal changes')
        before = launcher.read_bytes()
        with self.assertRaisesRegex(SystemExit, 'Conflict'):
            self.run_install()
        self.assertEqual(skill.read_text(), 'personal changes')
        self.assertEqual(launcher.read_bytes(), before)
        self.assertFalse((runtime / '.venv').exists())

    def test_unowned_and_symlink_destinations_are_preserved(self):
        self.bin.mkdir(parents=True)
        target = self.bin / 'agentic-media'
        target.write_text('unrelated tool')
        with self.assertRaisesRegex(SystemExit, 'Conflict'):
            self.run_install('--check')
        target.unlink()
        target.symlink_to(self.home / 'absent')
        with self.assertRaisesRegex(SystemExit, 'Conflict'):
            self.run_install('--check')
        self.assertTrue(target.is_symlink())

    def test_a_skill_folder_linked_to_the_users_copy_is_left_alone_and_the_rest_installs(self):
        # The owner keeps make-demo-video in a private repo and links it in; an install must neither
        # stop at that link nor write or prune through it.
        import io, shutil
        from contextlib import redirect_stderr
        (self.home / '.claude').mkdir()
        self.run_install()
        for skills in (self.skills, self.home / '.claude/skills'):
            private = self.home / 'private' / skills.parent.name / 'make-demo-video'
            shutil.copytree(skills / 'make-demo-video', private)  # identical, as on the owner's machine
            shutil.rmtree(skills / 'make-demo-video')
            (skills / 'make-demo-video').symlink_to(private, target_is_directory=True)
        before = {p: p.read_bytes() for p in (self.home / 'private').rglob('*') if p.is_file()}
        stale = self.skills / 'pdf-efficient/SKILL.md'
        stale.write_bytes(stale.read_bytes().replace(b'pdf', b'PDF', 1))  # an outdated managed copy
        manifest = json.loads((self.runtime / 'installed-files.json').read_text())
        manifest[str(stale)] = installer.sha(stale.read_bytes())
        (self.runtime / 'installed-files.json').write_text(json.dumps(manifest))
        err = io.StringIO()
        with redirect_stderr(err):
            self.run_install()
        self.assertIn('make-demo-video', err.getvalue())  # said, not silent
        self.assertEqual(stale.read_bytes(), (ROOT / 'skills/pdf-efficient/SKILL.md').read_bytes())
        self.assertTrue((self.skills / 'make-demo-video').is_symlink())
        self.assertEqual({p: p.read_bytes() for p in (self.home / 'private').rglob('*') if p.is_file()}, before)
        manifest = json.loads((self.runtime / 'installed-files.json').read_text())
        self.assertFalse([k for k in manifest if '/make-demo-video/' in k])  # never claimed, never uninstalled

    def test_agent_setup_and_agent_usage_launchers_install_with_templates(self):
        self.run_install()
        for command in ('agent-setup', 'agent-usage'):
            self.assertTrue(os.access(self.bin / command, os.X_OK), command)
            usage = subprocess.run([str(self.bin / command), '--help'], capture_output=True, text=True)
            self.assertEqual(usage.returncode, 0, usage.stderr)
        self.assertIn('retro', usage.stdout)  # agent-usage is the agentic-usage analyzer
        project = self.home / 'new project'
        project.mkdir()
        init = subprocess.run([str(self.bin / 'agent-setup'), 'init', str(project)],
                              capture_output=True, text=True)
        self.assertEqual(init.returncode, 0, init.stderr)
        self.assertEqual((project / 'AGENTS.md').read_bytes(),
                         (ROOT / 'templates/project/AGENTS.md').read_bytes())

    def test_ui_commands_run_from_an_unrelated_folder(self):
        self.run_install()
        elsewhere = self.home / 'some other project'
        elsewhere.mkdir()
        (elsewhere / 'scripts').mkdir()  # a same-named script here must not be the one that runs
        (elsewhere / 'scripts/local-web-agent.py').write_text('raise SystemExit("wrong script")\n')
        for command in ('agentic-ask', 'agentic-web-sweep', 'agentic-web-agent', 'agentic-ui-agent', 'agentic-long',
                        'agentic-challenge'):
            self.assertTrue(os.access(self.bin / command, os.X_OK), command)
            usage = subprocess.run([str(self.bin / command), '--help'], cwd=elsewhere,
                                   capture_output=True, text=True, timeout=30)
            self.assertEqual(usage.returncode, 0, command + ': ' + usage.stderr)
            self.assertIn('usage', usage.stdout.lower(), command)
        self.assertTrue(os.access(self.runtime / 'scripts/ask-local.sh', os.X_OK))
        router = (self.skills / 'local-agent-tools/references/browser.md').read_text()
        self.assertIn('agentic-web-agent --url', router)
        self.assertNotIn('scripts/local-web-agent.py', router)

    def test_symlinked_launcher_is_refused(self):
        self.bin.mkdir(parents=True)
        (self.bin / 'agent-setup').symlink_to(self.home / 'elsewhere/agent-setup.py')
        with self.assertRaisesRegex(SystemExit, 'Conflict'):
            self.run_install('--check')
        self.assertTrue((self.bin / 'agent-setup').is_symlink())

    def test_custom_destinations(self):
        runtime = self.home / 'runtime with spaces'
        bindir = self.home / 'commands with spaces'
        skills = self.home / 'shared skills'
        self.run_install('--runtime', str(runtime), '--bin-dir', str(bindir), '--skills-dir', str(skills))
        self.assertTrue((skills / 'local-agent-tools/SKILL.md').exists())
        # Execute the real generated launcher and check the selected cache root.
        env = {k: v for k, v in os.environ.items() if not k.startswith('AGENTIC_MEDIA_')}
        env['PYTHONPATH'] = sysconfig.get_path('purelib')
        result = subprocess.run([str(bindir / 'agentic-media'), 'doctor'], env=env,
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)['cache'], str(runtime))

    def test_failed_dependency_setup_can_be_retried(self):
        def fail(runtime):
            (runtime / '.venv').mkdir()
            raise RuntimeError('dependency sync interrupted')
        with patch.object(installer, 'build_runtime', side_effect=fail), \
                patch.object(installer, 'check_prerequisites'), \
                patch.object(Path, 'home', return_value=self.home), \
                patch.object(sys, 'argv', ['install_runtime']):
            with self.assertRaisesRegex(RuntimeError, 'interrupted'):
                installer.main()
        self.run_install()
        self.assertTrue((self.bin / 'agentic-media').exists())

    def test_interrupted_file_update_can_recover_without_adopting_edits(self):
        self.run_install()
        write_record = installer.write_record
        def fail_final(path, data):
            if path.name == 'installed-files.json' and path.with_name('pending-files.json').exists():
                raise OSError('manifest commit interrupted')
            write_record(path, data)
        with patch.object(installer, 'write_record', side_effect=fail_final), \
                patch.object(installer, 'build_runtime', return_value=(b'new native build', '')):
            # Do not use run_install here: that helper supplies its own build double.
            with patch.object(Path, 'home', return_value=self.home), \
                    patch.object(sys, 'argv', ['install_runtime']), \
                    patch.object(installer, 'check_prerequisites'):
                with self.assertRaisesRegex(OSError, 'interrupted'):
                    installer.main()
        native = self.runtime / 'bin/native-vision'
        self.assertEqual(native.read_bytes(), b'new native build')
        native.write_bytes(b'personal native edits')
        with self.assertRaisesRegex(SystemExit, 'Conflict'):
            self.run_install('--check')
        native.write_bytes(b'new native build')
        replace = installer.os.replace
        def interrupt_files(source, destination):
            if str(destination).endswith('/bin/media.py'):
                raise OSError('file update interrupted again')
            replace(source, destination)
        with patch.object(installer.os, 'replace', side_effect=interrupt_files), \
                patch.object(installer, 'build_runtime', return_value=(b'different retry build', '')), \
                patch.object(Path, 'home', return_value=self.home), \
                patch.object(sys, 'argv', ['install_runtime']), \
                patch.object(installer, 'check_prerequisites'):
            with self.assertRaisesRegex(OSError, 'interrupted again'):
                installer.main()
        self.assertEqual(native.read_bytes(), b'new native build')
        self.run_install()
        self.assertFalse((self.runtime / 'pending-files.json').exists())

    def test_symlink_inside_runtime_is_rejected(self):
        self.runtime.mkdir(parents=True)
        elsewhere = self.home / 'elsewhere'
        elsewhere.mkdir()
        (self.runtime / 'bin').symlink_to(elsewhere, target_is_directory=True)
        with self.assertRaisesRegex(SystemExit, 'symlink'):
            self.run_install('--check')
        self.assertEqual(list(elsewhere.iterdir()), [])


class ConfigurationTests(unittest.TestCase):
    def base(self, **settings):
        env = {k: v for k, v in os.environ.items() if k != 'AGENTIC_MEDIA_HOME'}
        env.update(settings, PYTHONPATH=str(ROOT / 'bin'))
        return subprocess.check_output([sys.executable, '-c', 'from media_common import BASE; print(BASE)'],
                                       env=env, text=True).strip()

    def test_agentic_override_and_default(self):
        self.assertEqual(self.base(AGENTIC_MEDIA_HOME='/tmp/new'), '/tmp/new')
        self.assertTrue(self.base().endswith('/.local/share/agentic-media'))


class OptionalPythonProfileTests(unittest.TestCase):
    def test_reinstall_keeps_installed_optional_packages(self):
        """uv pip sync removes anything not in the lock it is given, so installed profile locks go in too."""
        import importlib.util
        spec = importlib.util.spec_from_file_location('installer_extras', ROOT / 'bin/install_runtime.py')
        installer = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(installer)
        with patch.object(installer.toolbox, 'module_present', side_effect=lambda py, mod: mod == 'trafilatura'):
            locks = installer.installed_extra_locks(Path('/runtime/python'))
        self.assertEqual([p.name for p in locks], ['requirements-web.lock'])
        with patch.object(installer.toolbox, 'module_present', side_effect=lambda py, mod: mod in ('trafilatura', 'markitdown')):
            locks = installer.installed_extra_locks(Path('/runtime/python'))
        self.assertEqual(sorted(p.name for p in locks), ['requirements-office.lock', 'requirements-web.lock'])
        with patch.object(installer.toolbox, 'module_present', return_value=False):
            self.assertEqual(installer.installed_extra_locks(Path('/runtime/python')), [])


if __name__ == '__main__':
    unittest.main()


class PrerequisiteTests(unittest.TestCase):
    """Only Command Line Tools and uv are hard requirements, each reported with its fix; OCR is optional."""

    def test_missing_tools_are_listed_with_their_fix(self):
        with patch.object(installer.platform, 'system', return_value='Darwin'), \
             patch.object(installer.platform, 'machine', return_value='arm64'), \
             patch.object(installer, 'command_line_tools', return_value=False), \
             patch.object(installer.shutil, 'which', return_value=None):
            with self.assertRaises(SystemExit) as raised:
                installer.check_prerequisites()
        message = str(raised.exception)
        self.assertIn('xcode-select --install', message)
        self.assertIn('brew install uv', message)
        self.assertNotIn('3.12', message)

    def test_older_macos_installs_without_ocr(self):
        with patch.object(installer.platform, 'system', return_value='Darwin'), \
             patch.object(installer.platform, 'mac_ver', return_value=('15.6', ('', '', ''), '')):
            supported, why = installer.ocr_support()
        self.assertFalse(supported)
        self.assertIn('macOS 26', why)

    def test_linux_needs_only_uv(self):
        with patch.object(installer.platform, 'system', return_value='Linux'), \
             patch.object(installer.platform, 'machine', return_value='x86_64'), \
             patch.object(installer, 'command_line_tools', return_value=False), \
             patch.object(installer.shutil, 'which', return_value='/usr/bin/uv'):
            installer.check_prerequisites()  # no Apple tools asked for
        with patch.object(installer.platform, 'system', return_value='Linux'), \
             patch.object(installer.shutil, 'which', return_value=None):
            with self.assertRaises(SystemExit) as raised:
                installer.check_prerequisites()
        self.assertIn('astral.sh/uv/install.sh', str(raised.exception))
        self.assertNotIn('xcode-select', str(raised.exception))

    def test_linux_skips_native_ocr(self):
        with patch.object(installer.platform, 'system', return_value='Linux'):
            supported, why = installer.ocr_support()
        self.assertFalse(supported)
        self.assertIn('macOS only', why)

    def test_intel_mac_and_windows_still_refused(self):
        for system, machine in (('Darwin', 'x86_64'), ('Windows', 'AMD64')):
            with patch.object(installer.platform, 'system', return_value=system), \
                 patch.object(installer.platform, 'machine', return_value=machine):
                with self.assertRaises(SystemExit) as raised:
                    installer.check_prerequisites()
            self.assertIn('Apple Silicon Macs and Linux', str(raised.exception))
