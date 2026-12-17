"""Homebrew package: the formula, its entry point, and the stable path setup records."""
import importlib.util
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PKG = ROOT / 'packaging/homebrew'
ENTRY = PKG / 'local-agent-tools'


def load_installer():
    spec = importlib.util.spec_from_file_location('install_runtime_brew', ROOT / 'bin/install_runtime.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class FormulaTest(unittest.TestCase):
    def test_formula_fields(self):
        text = (PKG / 'local-agent-tools.rb').read_text()
        for needed in ('class LocalAgentTools < Formula', 'depends_on "uv"', 'depends_on arch: :arm64',
                       'LAT_ROOT:    opt_libexec', 'head "https://github.com/asjnaang/local-agent-tools.git"',
                       'test do'):
            self.assertIn(needed, text)

    @unittest.skipUnless(shutil.which('ruby'), 'ruby not installed')
    def test_formula_parses(self):
        result = subprocess.run(['ruby', '-c', str(PKG / 'local-agent-tools.rb')], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)


class EntryTest(unittest.TestCase):
    def run_entry(self, *args):
        env = dict(os.environ, LAT_ROOT=str(ROOT), LAT_VERSION='9.9.9')
        return subprocess.run([str(ENTRY), *args], capture_output=True, text=True, env=env, timeout=20)

    def test_version_and_help(self):
        self.assertEqual(self.run_entry('--version').stdout.strip(), 'local-agent-tools 9.9.9')
        self.assertIn('local-agent-tools setup', self.run_entry('help').stdout)

    def test_unknown_command(self):
        result = self.run_entry('frobnicate')
        self.assertEqual(result.returncode, 2)
        self.assertIn('Unknown command', result.stderr)


class StableRootTest(unittest.TestCase):
    def setUp(self):
        self.saved = os.environ.get('AGENTIC_SOURCE_ROOT')
        self.installer = load_installer()

    def tearDown(self):
        if self.saved is None:
            os.environ.pop('AGENTIC_SOURCE_ROOT', None)
        else:
            os.environ['AGENTIC_SOURCE_ROOT'] = self.saved

    def test_link_to_this_checkout_is_kept(self):
        with tempfile.TemporaryDirectory() as tmp:
            link = Path(tmp) / 'opt-libexec'
            link.symlink_to(ROOT)
            os.environ['AGENTIC_SOURCE_ROOT'] = str(link)
            self.assertEqual(self.installer.stable_root(ROOT), link)

    def test_other_folder_is_ignored(self):
        with tempfile.TemporaryDirectory() as tmp:
            os.environ['AGENTIC_SOURCE_ROOT'] = tmp
            self.assertEqual(self.installer.stable_root(ROOT), ROOT)

    def test_unset_is_the_checkout(self):
        os.environ.pop('AGENTIC_SOURCE_ROOT', None)
        self.assertEqual(self.installer.stable_root(ROOT), ROOT)


if __name__ == '__main__':
    unittest.main()
