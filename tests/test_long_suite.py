"""The long jobs: the reference solution passes every hidden test, the start does not, and a broken file scores nothing."""
import importlib.util
from pathlib import Path
import shutil
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'bin'))
spec = importlib.util.spec_from_file_location('long_run', ROOT / 'benchmarks/long/run.py')
suite = importlib.util.module_from_spec(spec)
spec.loader.exec_module(suite)


class LongSuite(unittest.TestCase):
    def folder(self, job, *parts):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        out = Path(tmp.name) / job
        for part in parts:
            shutil.copytree(suite.HERE / job / part, out, dirs_exist_ok=True)
        return out

    def test_the_reference_passes_everything_and_the_start_does_not(self):
        for job in suite.JOBS:
            with self.subTest(job=job):
                passed, total, failed = suite.score(job, self.folder(job, 'start', 'ref'))
                self.assertEqual((passed, failed), (total, []))
                self.assertGreater(total, 15)
                self.assertLess(suite.score(job, self.folder(job, 'start'))[0], total / 2)

    def test_a_folder_that_cannot_be_loaded_says_so(self):
        folder = self.folder('bugs', 'start', 'ref')
        (folder / 'shop/pricing.py').write_text('def broken(:\n')
        passed, _, failed = suite.score('bugs', folder)
        self.assertEqual(passed, 0)
        self.assertTrue(failed)

    @unittest.skipUnless(shutil.which('sandbox-exec'), 'needs the macOS sandbox')
    def test_the_model_cannot_read_the_hidden_tests(self):
        folder = self.folder('bugs', 'start').resolve()
        suite.agent.profile = suite.closed_profile
        self.addCleanup(setattr, suite.agent, 'profile', suite.open_profile)
        code, out = suite.agent.run_command(f'cat {suite.HERE}/bugs/hidden.py', folder)
        self.assertNotEqual(code, 0)
        self.assertNotIn('def test', out)


if __name__ == '__main__':
    unittest.main()
