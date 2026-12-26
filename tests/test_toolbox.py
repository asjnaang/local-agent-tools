"""Public catalog behavior and selective installation boundaries."""
import importlib.util
import json
import shutil
import os
from pathlib import Path
import os
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / 'bin/toolbox.py'


class ToolboxCLITests(unittest.TestCase):
    def run_cli(self, *args):
        return subprocess.run([sys.executable, str(CLI), *args], capture_output=True, text=True)

    def run_bare(self, *args):  # a Mac with none of the tools on PATH, and an empty state folder
        state = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, state)
        return subprocess.run([sys.executable, str(CLI), *args, '--state-dir', state], capture_output=True,
                              text=True, env={**os.environ, 'PATH': '/nonexistent'})

    def test_copyleft_media_tools_need_an_explicit_flag(self):
        plain = json.loads(self.run_bare('install', '--profile', 'media').stdout)
        planned = {s['argv'][-1] for s in plain['steps']}
        self.assertIn('homebrew/core/qpdf', planned)
        self.assertFalse({'homebrew/core/ffmpeg', 'homebrew/core/mupdf-tools', 'homebrew/core/poppler'} & planned)
        self.assertTrue([m for m in plain['manual'] if m.startswith('ffmpeg ')], plain['manual'])
        both = json.loads(self.run_bare('install', '--profile', 'media', '--copyleft').stdout)
        self.assertIn('homebrew/core/ffmpeg', {s['argv'][-1] for s in both['steps']})

    def test_setup_plans_every_offered_profile_once(self):
        plan = json.loads(self.run_bare('setup').stdout)
        self.assertEqual([g['profile'] for g in plan['groups']],
                         ['core', 'code', 'data', 'media', 'browser', 'mcp', 'benchmark'])
        keys = [s.get('profile') or s['argv'][-1] for s in plan['steps']]
        self.assertEqual(len(keys), len(set(keys)))
        self.assertEqual({t['id'] for t in plan['copyleft_skipped']}, {'mutool', 'pdftotext', 'ffmpeg', 'ffprobe'})
        self.assertFalse([m for m in plan['manual'] if m.startswith('agentic-')])
        self.assertEqual(plan['missing_managers'], ['brew', 'npm'])
        added = {t['id'] for g in plan['groups'] for t in g['add']}
        self.assertTrue({'ripgrep', 'ruff', 'duckdb', 'tesseract', 'agent-browser'} <= added)

    def test_setup_apply_skips_steps_whose_manager_is_missing(self):
        done = self.run_bare('setup', '--apply')
        result = json.loads(done.stdout)
        self.assertEqual(done.returncode, 1)  # nothing was installed, so it is not a success
        self.assertTrue(result['applied'])
        self.assertTrue(result['results'])
        self.assertTrue(all(r.get('skipped') for r in result['results']))

    def test_query_mlx_lists_local_llm_entries(self):
        p = self.run_cli('list', '--query', 'mlx', '--limit', '50')
        self.assertEqual(p.returncode, 0, p.stderr)
        ids = {row['id'] for row in json.loads(p.stdout)['tools']}
        self.assertTrue({'mlx-lm', 'agentic-llm'} <= ids)

    def test_agent_browser_is_pinned_in_browser_profile(self):
        p = self.run_cli('show', 'agent-browser')
        self.assertEqual(p.returncode, 0, p.stderr)
        shown = json.loads(p.stdout)
        tool = shown['tool']
        self.assertEqual(tool['node_profile'], 'browser')
        self.assertNotIn('formula', tool)
        self.assertIn('snapshot -i', shown['recipe'])
        package = json.loads((ROOT / 'skills/local-agent-tools/references/browser/package.json').read_text())
        lock = json.loads((ROOT / 'skills/local-agent-tools/references/browser/package-lock.json').read_text())
        self.assertEqual(package['dependencies']['agent-browser'], '0.43.0')
        self.assertEqual(lock['packages']['node_modules/agent-browser']['version'], '0.43.0')
        self.assertIn('integrity', lock['packages']['node_modules/agent-browser'])

    def test_playwright_test_is_pinned_with_the_profile_playwright(self):
        # Project suites require('@playwright/test') for expect(); it must match the profile's playwright.
        p = self.run_cli('show', 'playwright-test')
        self.assertEqual(p.returncode, 0, p.stderr)
        shown = json.loads(p.stdout)
        self.assertEqual(shown['tool']['node_profile'], 'browser')
        self.assertIn('PLAYWRIGHT_MODULE', shown['recipe'])
        package = json.loads((ROOT / 'skills/local-agent-tools/references/browser/package.json').read_text())
        lock = json.loads((ROOT / 'skills/local-agent-tools/references/browser/package-lock.json').read_text())['packages']
        pinned = package['dependencies']['@playwright/test']
        self.assertEqual(lock['node_modules/@playwright/test']['version'], pinned)
        runtime = lock.get('node_modules/@playwright/test/node_modules/playwright') or lock['node_modules/playwright']
        self.assertEqual(runtime['version'], pinned)  # expect() and chromium come from the same release
        self.assertIn('integrity', lock['node_modules/@playwright/test'])

    def test_show_mlx_lm_explains_presence_and_download_boundary(self):
        p = self.run_cli('show', 'mlx-lm')
        self.assertEqual(p.returncode, 0, p.stderr)
        shown = json.loads(p.stdout)
        self.assertIn('presence is not readiness', shown['recipe'].casefold())
        self.assertIn('--apply', shown['recipe'])
        self.assertNotIn('formula', shown['tool'])

    def test_bounded_search_and_continuation(self):
        p = self.run_cli('list', '--profile', 'code', '--limit', '1')
        self.assertEqual(p.returncode, 0, p.stderr)
        d = json.loads(p.stdout)
        self.assertEqual(len(d['tools']), 1)
        self.assertTrue(d['truncated'])
        self.assertEqual(d['next_offset'], 1)
        p = self.run_cli('list', '--query', 'structural')
        self.assertEqual([x['id'] for x in json.loads(p.stdout)['tools']], ['ast-grep'])

    def test_list_defaults_to_five_summaries(self):
        p = self.run_cli('list')
        self.assertEqual(p.returncode, 0, p.stderr)
        d = json.loads(p.stdout)
        self.assertEqual(len(d['tools']), 5)
        self.assertGreater(d['total'], 5)
        self.assertTrue(d['truncated'])
        self.assertEqual(d['next_offset'], 5)
        for tool in d['tools']:
            self.assertEqual(set(tool), {'id', 'purpose', 'profiles'})

    def test_query_matches_capability_aliases(self):
        cases = {
            'json': {'jq', 'python', 'duckdb'},
            'yaml': {'yq'},
            'toml': {'yq'},
            'pdf': {'mutool', 'pdftotext', 'qpdf', 'ocrmypdf', 'agentic-media'},
            'ocr': {'tesseract', 'ocrmypdf', 'agentic-media'},
            'video': {'ffmpeg', 'ffprobe'},
            'transcode': {'ffmpeg'},
            'docx': {'pandoc'},
            'archive': {'7z'},
            'desktop': {'cua-driver'},
            'computer use': {'cua-driver'},
            'screenshot': {'agent-browser'},
            'accessibility': {'agent-browser'},
            'page text': {'agent-browser'},
        }
        for query, expected in cases.items():
            with self.subTest(query=query):
                p = self.run_cli('list', '--query', query, '--limit', '50')
                self.assertEqual(p.returncode, 0, p.stderr)
                found = {x['id'] for x in json.loads(p.stdout)['tools']}
                self.assertTrue(expected <= found, f'{query}: missing {expected - found} in {found}')

    def test_show_and_doctor_declare_requires(self):
        shown = self.run_cli('show', 'ocrmypdf')
        self.assertEqual(shown.returncode, 0, shown.stderr)
        tool = json.loads(shown.stdout)['tool']
        self.assertEqual(tool['requires'], ['ocrmypdf', 'tesseract'])
        self.assertIn('tesseract', tool['requires'])
        checked = self.run_cli('doctor', '--profile', 'media')
        self.assertEqual(checked.returncode, 0, checked.stderr)
        rows = {t['id']: t for t in json.loads(checked.stdout)['tools']}
        self.assertEqual(rows['ocrmypdf']['requires'], ['ocrmypdf', 'tesseract'])
        self.assertEqual(rows['ffmpeg']['requires'], ['ffmpeg'])

    def test_alternatives_index_pandoc_and_7z_without_installing(self):
        p = self.run_cli('list', '--profile', 'alternatives', '--limit', '50')
        self.assertEqual(p.returncode, 0, p.stderr)
        rows = {t['id']: t for t in json.loads(p.stdout)['tools']}
        self.assertIn('pandoc', rows)
        self.assertIn('7z', rows)
        catalog = json.loads((ROOT / 'skills/local-agent-tools/references/catalog.json').read_text())
        indexed = {t['id']: t for t in catalog['tools']}
        for tool_id in ('pandoc', '7z'):
            tool = indexed[tool_id]
            self.assertIn('alternatives', tool['profiles'])
            self.assertNotIn('formula', tool)
            self.assertNotIn('node_profile', tool)
            preview = self.run_cli('install', '--profile', 'alternatives')
            self.assertEqual(preview.returncode, 0, preview.stderr)
            self.assertNotIn(tool_id, str(json.loads(preview.stdout)['steps']))

    def test_desktop_profile_indexes_cua_driver_without_installing(self):
        p = self.run_cli('list', '--profile', 'desktop', '--limit', '50')
        self.assertEqual(p.returncode, 0, p.stderr)
        ids = {row['id'] for row in json.loads(p.stdout)['tools']}
        self.assertEqual(ids, {'cua-driver'})
        shown = self.run_cli('show', 'cua-driver')
        self.assertEqual(shown.returncode, 0, shown.stderr)
        payload = json.loads(shown.stdout)
        self.assertEqual(payload['tool']['recipe'], 'computer-use.md')
        self.assertNotIn('formula', payload['tool'])
        self.assertNotIn('node_profile', payload['tool'])
        preview = self.run_cli('install', '--profile', 'desktop')
        self.assertEqual(preview.returncode, 0, preview.stderr)
        preview_data = json.loads(preview.stdout)
        self.assertEqual(preview_data['steps'], [])

    def test_unknown_and_invalid_bounds_fail(self):
        for args in [('show', '../nope'), ('list', '--profile', 'nope'),
                     ('list', '--limit', '0'), ('list', '--offset', '-1')]:
            with self.subTest(args=args):
                p = self.run_cli(*args)
                self.assertNotEqual(p.returncode, 0)
                self.assertTrue(json.loads(p.stdout)['error'])

    def test_single_recipe_and_optional_local_intelligence(self):
        p = self.run_cli('show', 'fm')
        self.assertEqual(p.returncode, 0, p.stderr)
        d = json.loads(p.stdout)
        self.assertIn('--model system', d['recipe'])
        self.assertIn('modelNotReady', d['recipe'])
        self.assertLess(len(d['recipe']), 10000)

    def test_install_preview_does_not_create_destinations(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / 'new data'
            p = self.run_cli('install', '--profile', 'browser', '--state-dir', str(target))
            self.assertEqual(p.returncode, 0, p.stderr)
            d = json.loads(p.stdout)
            self.assertFalse(d['applied'])
            self.assertIn('--ignore-scripts', str(d['steps']))
            self.assertFalse(target.exists())

    def test_mermaid_cli_is_an_opt_in_pinned_profile_that_never_downloads_a_browser(self):
        shown = json.loads(self.run_cli('show', 'mermaid-cli').stdout)
        self.assertEqual(shown['tool']['node_profile'], 'diagrams')
        self.assertEqual(shown['tool']['profiles'], ['diagrams'])
        self.assertIn('agentic-code diagrams', shown['recipe'])
        package = json.loads((ROOT / 'skills/local-agent-tools/references/diagrams/package.json').read_text())
        self.assertEqual(package['dependencies'], {'@mermaid-js/mermaid-cli': '12.2.0'})
        with tempfile.TemporaryDirectory() as tmp:
            bare = {'PATH': '/usr/bin:/bin', 'HOME': tmp}  # no mmdc on PATH: the install step must be offered
            preview = json.loads(subprocess.run(
                [sys.executable, str(CLI), 'install', '--profile', 'diagrams', '--state-dir', str(Path(tmp) / 's')],
                capture_output=True, text=True, env=bare).stdout)
        self.assertFalse(preview['applied'])
        self.assertIn('--ignore-scripts', str(preview['steps']))
        core = json.loads(self.run_cli('install', '--profile', 'core').stdout)
        self.assertNotIn('mermaid', str(core))

    def test_catalog_links_and_exact_node_versions(self):
        data = ROOT / 'skills/local-agent-tools/references'
        catalog = json.loads((data / 'catalog.json').read_text())
        ids = [t['id'] for t in catalog['tools']]
        self.assertEqual(len(ids), len(set(ids)))
        for t in catalog['tools']:
            self.assertTrue((data / t['recipe']).is_file(), t['id'])
            self.assertTrue(t['source'].startswith('https://'))
            self.assertTrue(t['requires'], t['id'])
            if t.get('python_module'):  # a Python package: no executable, present when its module imports
                self.assertEqual(t['executables'], [], t['id'])
                self.assertEqual(t['requires'], [t['python_module']], t['id'])
                self.assertTrue(t['python_lock'].startswith('requirements-'), t['id'])
            else:
                self.assertIn(t['executables'][0], t['requires'], t['id'])
            self.assertTrue(all(isinstance(name, str) and name for name in t['requires']), t['id'])
            aliases = t.get('aliases', [])
            self.assertIsInstance(aliases, list, t['id'])
            self.assertTrue(all(isinstance(name, str) and name for name in aliases), t['id'])
        for name in ('browser', 'mcp', 'diagrams'):
            package = json.loads((data / name / 'package.json').read_text())
            lock = json.loads((data / name / 'package-lock.json').read_text())
            for dep, version in package['dependencies'].items():
                self.assertRegex(version, r'^\d+\.\d+\.\d+$')
                self.assertEqual(lock['packages']['node_modules/' + dep]['version'], version)
                self.assertIn('integrity', lock['packages']['node_modules/' + dep])


class ToolboxSafetyTests(unittest.TestCase):
    def setUp(self):
        spec = importlib.util.spec_from_file_location('toolbox', CLI)
        self.module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.module)

    def test_doctor_only_checks_paths(self):
        with patch.object(self.module.subprocess, 'run', side_effect=AssertionError('executed')), \
                patch.object(self.module.shutil, 'which', return_value=None):
            d = self.module.doctor(self.module.load_catalog(), 'code', Path('/nonexistent'))
        self.assertTrue(all(t['path'] is None for t in d['tools']))
        self.assertIn('readiness', d['note'])

    def test_missing_manager_fails_before_creating_state(self):
        with tempfile.TemporaryDirectory() as tmp:
            state = Path(tmp) / 'not created'
            with patch.object(self.module.shutil, 'which', return_value=None), \
                    patch.object(sys, 'argv', ['toolbox', 'install', '--profile', 'browser',
                                              '--apply', '--state-dir', str(state)]):
                with self.assertRaisesRegex(ValueError, 'Missing npm'):
                    self.module.main()
            self.assertFalse(state.exists())

    def test_node_install_refuses_unmanaged_and_symlink_directories(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            profile = root / 'browser'
            profile.mkdir()
            (profile / 'node_modules').mkdir()
            with self.assertRaisesRegex(ValueError, 'unmanaged'):
                self.module.prepare_node('browser', root)
            (profile / 'node_modules').rmdir()
            profile.rmdir()
            profile.symlink_to(root, target_is_directory=True)
            with self.assertRaisesRegex(ValueError, 'symlink'):
                self.module.prepare_node('browser', root)

    def test_failed_install_preserves_exit_and_log(self):
        with tempfile.TemporaryDirectory() as tmp:
            with patch.object(self.module.subprocess, 'run', return_value=subprocess.CompletedProcess([], 7)):
                result = self.module.apply_steps([{'argv': ['false'], 'kind': 'brew'}], Path(tmp))
            self.assertEqual(result['exit_code'], 7)
            self.assertTrue(Path(result['results'][0]['log']).exists())

    def test_interrupted_node_preparation_is_retryable_and_preserves_edits(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            original = self.module.write_atomic
            def interrupt(path, content):
                if path.name == 'package-lock.json':
                    raise OSError('simulated interruption')
                original(path, content)
            with patch.object(self.module, 'write_atomic', side_effect=interrupt):
                with self.assertRaisesRegex(OSError, 'simulated'):
                    self.module.prepare_node('browser', root)
            self.module.prepare_node('browser', root)
            package = root / 'browser/package.json'
            package.write_text('personal edit')
            with self.assertRaisesRegex(ValueError, 'Preserve modified'):
                self.module.prepare_node('browser', root)

    def test_failed_npm_with_executable_links_still_requires_retry(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            def incomplete(*args, **kwargs):
                command = root / 'browser/node_modules/.bin/playwright-cli'
                command.parent.mkdir(parents=True)
                command.write_text('#!/bin/sh\nexit 0\n')
                command.chmod(0o755)
                return subprocess.CompletedProcess([], 7)
            step = {'argv': ['npm', 'ci'], 'kind': 'npm', 'profile': 'browser'}
            with patch.object(self.module.subprocess, 'run', side_effect=incomplete):
                result = self.module.apply_steps([step], root)
            self.assertEqual(result['exit_code'], 7)
            with patch.object(self.module.shutil, 'which', return_value=None):
                steps, _ = self.module.install_steps(self.module.load_catalog(), 'browser', root)
            self.assertEqual(len(steps), 1)
            with patch.object(self.module.subprocess, 'run', return_value=subprocess.CompletedProcess([], 0)):
                self.module.apply_steps(steps, root)
            self.assertFalse((root / 'browser/.agentic-pending.json').exists())


    def test_npm_profiles_install_from_their_own_folder(self):
        # npm 11 rejects `npm ci --prefix DIR` run from another folder ("Missing: diagrams@1.0.0 from lock
        # file"), so a fresh browser, mcp or diagrams install failed. npm runs inside the profile folder.
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for profile in ('browser', 'mcp', 'diagrams'):
                with self.subTest(profile=profile), patch.object(self.module.shutil, 'which', return_value=None):
                    steps, _ = self.module.install_steps(self.module.load_catalog(), profile, root)
                    npm = [s for s in steps if s['kind'] == 'npm']
                    self.assertTrue(npm)
                    self.assertNotIn('--prefix', npm[0]['argv'])
                    with patch.object(self.module.subprocess, 'run',
                                      return_value=subprocess.CompletedProcess([], 0)) as run:
                        self.module.apply_steps(npm, root)
                    self.assertEqual(Path(run.call_args.kwargs['cwd']), root / profile)


    def test_agent_browser_is_linked_onto_path_without_touching_user_files(self):
        # The browser recipe names `agent-browser`, but it lived only inside the profile folder: agents that
        # typed the bare name got "command not found" (9 times in 6 local sessions).
        with tempfile.TemporaryDirectory() as tmp:
            root, bindir = Path(tmp) / 'state', Path(tmp) / 'bin'
            def npm(*a, **k):
                command = root / 'browser/node_modules/.bin/agent-browser'
                command.parent.mkdir(parents=True, exist_ok=True)
                command.write_text('#!/bin/sh\nexit 0\n')
                command.chmod(0o755)
                return subprocess.CompletedProcess([], 0)
            with patch.dict(os.environ, {'AGENTIC_BIN_DIR': str(bindir)}), \
                    patch.object(self.module.subprocess, 'run', npm):
                self.module.apply_steps([{'argv': ['npm', 'ci'], 'kind': 'npm', 'profile': 'browser'}], root)
                link = bindir / 'agent-browser'
                self.assertEqual(link.resolve(), (root / 'browser/node_modules/.bin/agent-browser').resolve())
                link.unlink()
                link.write_text('my own wrapper')  # a user's file is never replaced
                self.module.apply_steps([{'argv': ['npm', 'ci'], 'kind': 'npm', 'profile': 'browser'}], root)
                self.assertEqual(link.read_text(), 'my own wrapper')

    def test_media_helpers_install_by_formula_and_copyleft_needs_a_yes(self):
        from unittest.mock import patch
        catalog = self.module.load_catalog()
        with tempfile.TemporaryDirectory() as tmp, patch.object(self.module.shutil, 'which', return_value=None):
            steps, manual = self.module.install_steps(catalog, 'media', Path(tmp))
            argv = [s['argv'][-1] for s in steps]
            self.assertIn('homebrew/core/ocrmypdf', argv)
            self.assertNotIn('homebrew/core/ffmpeg', argv)
            self.assertTrue(any(m.startswith('ffmpeg (LGPL/GPL') for m in manual))
            steps, _ = self.module.install_steps(catalog, 'media', Path(tmp), copyleft=True)
            self.assertIn('homebrew/core/ffmpeg', [s['argv'][-1] for s in steps])

    def test_yq_installs_with_the_data_profile_and_is_routed_by_the_data_recipe(self):
        catalog = self.module.load_catalog()
        tool = next(t for t in catalog['tools'] if t['id'] == 'yq')
        self.assertEqual((tool['profiles'], tool['recipe'], tool['formula']), (['data'], 'data.md', 'yq'))
        with tempfile.TemporaryDirectory() as tmp, patch.object(self.module.shutil, 'which', return_value=None):
            steps, _ = self.module.install_steps(catalog, 'data', Path(tmp))
        self.assertIn('homebrew/core/yq', [s['argv'][-1] for s in steps])
        recipe = (ROOT / 'skills/local-agent-tools/references/data.md').read_text()
        self.assertRegex(recipe, r'(?m)^yq .*(yaml|toml)')

    def test_installed_profile_with_an_older_lock_is_updated(self):
        # Executables present is not enough: a committed lock change must reach the installed profile.
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with patch.object(self.module.subprocess, 'run', return_value=subprocess.CompletedProcess([], 0)):
                self.module.apply_steps([{'argv': ['npm', 'ci'], 'kind': 'npm', 'profile': 'browser'}], root)
            for name in ('agent-browser', 'playwright-cli', 'playwright'):
                command = root / 'browser/node_modules/.bin' / name
                command.parent.mkdir(parents=True, exist_ok=True)
                command.write_text('#!/bin/sh\nexit 0\n')
                command.chmod(0o755)
            with patch.object(self.module.shutil, 'which', return_value=None):
                self.assertEqual(self.module.install_steps(self.module.load_catalog(), 'browser', root)[0], [])
                lock = root / 'browser/package-lock.json'
                lock.write_bytes(lock.read_bytes().replace(b'"lockfileVersion"', b'"name0": 0, "lockfileVersion"', 1))
                marker = root / 'browser/.agentic-profile.json'  # an older managed lock, not a user edit
                marker.write_text(json.dumps({**json.loads(marker.read_text()), 'package-lock.json':
                                              self.module.hashlib.sha256(lock.read_bytes()).hexdigest()}))
                steps, _ = self.module.install_steps(self.module.load_catalog(), 'browser', root)
            self.assertEqual([s['profile'] for s in steps], ['browser'])

class PythonProfileTests(unittest.TestCase):
    """Optional Python packages (trafilatura) install into the agentic-media runtime only when asked for."""
    PROFILE, LOCK, PACKAGE, WORDS = 'web', 'requirements-web.lock', 'trafilatura', ['web', 'html']

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(__import__('shutil').rmtree, self.tmp)

    def cli(self, *args, runtime=True):
        home = self.tmp / 'media'
        if runtime:
            (home / '.venv/bin').mkdir(parents=True, exist_ok=True)
            (home / '.venv/bin/python').write_text('#!/bin/sh\nexit 1\n')
            (home / '.venv/bin/python').chmod(0o755)
        env = {**__import__('os').environ, 'AGENTIC_MEDIA_HOME': str(home)}
        state = ['--state-dir', str(self.tmp / 'state')] if args[0] == 'install' else []
        return subprocess.run([sys.executable, str(CLI), *args, *state], capture_output=True, text=True, env=env)

    def test_profile_previews_a_hashed_install_into_the_media_runtime(self):
        out = json.loads(self.cli('install', '--profile', self.PROFILE).stdout)
        self.assertFalse(out['applied'])
        argv = out['steps'][0]['argv']
        self.assertEqual(argv[:5], ['uv', 'pip', 'install', '--quiet', '--require-hashes'])
        self.assertEqual(Path(argv[argv.index('--python') + 1]), self.tmp / 'media/.venv/bin/python')
        self.assertEqual(Path(argv[argv.index('-r') + 1]).name, self.LOCK)
        self.assertTrue(Path(argv[argv.index('-r') + 1]).is_file())

    def test_without_the_media_runtime_the_profile_says_what_to_install_first(self):
        out = json.loads(self.cli('install', '--profile', self.PROFILE, runtime=False).stdout)
        self.assertEqual(out['steps'], [])
        self.assertIn('run ./install.sh first', out['manual'][0])

    def test_default_media_profile_installs_no_python_packages(self):
        out = json.loads(self.cli('install', '--profile', 'media').stdout)
        self.assertNotIn('pip', [step['kind'] for step in out['steps']])

    def test_presence_means_the_runtime_can_import_the_module(self):
        spec = importlib.util.spec_from_file_location('toolbox_under_test', CLI)
        toolbox = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(toolbox)
        self.assertTrue(toolbox.module_present(sys.executable, 'json'))
        self.assertFalse(toolbox.module_present(sys.executable, 'no_such_module_for_test'))
        self.assertFalse(toolbox.module_present(self.tmp / 'missing/python', 'json'))

    def test_catalog_finds_the_tool_by_its_search_words(self):
        for word in self.WORDS:
            found = json.loads(self.cli('list', '--query', word).stdout)['tools']
            self.assertIn(self.PACKAGE, [t['id'] for t in found], word)


if __name__ == '__main__':
    unittest.main()



class OfficeProfileTests(PythonProfileTests):
    """The same rules for the office profile (markitdown)."""
    PROFILE, LOCK, PACKAGE = 'office', 'requirements-office.lock', 'markitdown'
    WORDS = ['docx', 'pptx', 'xlsx', 'epub', 'office']

class BrowserRecipeTests(unittest.TestCase):
    """State first must not hide a visual defect: the recipe keeps a screenshot route for it."""

    def test_visual_questions_still_go_to_an_element_screenshot(self):
        text = (ROOT / "skills/local-agent-tools/references/browser.md").read_text()
        state = text.index("State before pixels")
        for phrase in ("A screenshot only for a visual question", "overlay covers it", "clipped",
                       "State and pixels disagree", "screenshot CSS FILE"):
            self.assertGreater(text.find(phrase), state, phrase)


class IdentityTests(unittest.TestCase):
    """A name another project also installs (python-yq's `yq`) is not the catalog's tool."""

    def executable_with(self, help_text):
        spec = importlib.util.spec_from_file_location('toolbox_identity', CLI)
        toolbox = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(toolbox)
        with tempfile.TemporaryDirectory() as tmp:
            fake = Path(tmp) / 'yq'
            fake.write_text(f'#!/bin/sh\necho "{help_text}"\n')
            fake.chmod(0o755)
            catalog = json.loads((ROOT / 'skills/local-agent-tools/references/catalog.json').read_text())
            tool = next(t for t in catalog['tools'] if t['id'] == 'yq')
            with patch.dict('os.environ', {'PATH': tmp}):
                return toolbox.executable(tool, Path(tmp))

    def test_python_yq_on_path_is_not_taken_for_mikefarah_yq(self):
        self.assertIsNone(self.executable_with('yq 3.4.3'))

    def test_mikefarah_yq_with_the_merge_option_is_found(self):
        self.assertTrue(self.executable_with('See https://mikefarah.gitbook.io/yq/ ... '
                                             '--yaml-fix-merge-anchor-to-spec[=true|false]  Fix merge anchor'))

    def test_an_older_mikefarah_yq_without_the_merge_option_is_not_taken(self):
        # the yaml recipe passes --yaml-fix-merge-anchor-to-spec; an older yq 4 would reject the query
        self.assertIsNone(self.executable_with('See https://mikefarah.gitbook.io/yq/ ... --output-format string'))
