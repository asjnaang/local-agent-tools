import importlib.util
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('check_leaks', ROOT / 'scripts/check-leaks.py')
leaks = importlib.util.module_from_spec(spec)
spec.loader.exec_module(leaks)


class CheckLeaks(unittest.TestCase):
    def test_machine_terms_cover_this_machine_without_common_words(self):
        labels = dict(leaks.machine_terms())
        self.assertIn('home folder', labels)
        for rx in labels.values():
            self.assertNotRegex('user admin root', rx)

    def test_commit_message_with_machine_detail_is_blocked(self):
        fake = [('serial number', r'(?<![\w-])ABC123XYZ(?![\w-])')]
        with patch.object(leaks, 'machine_terms', return_value=fake), tempfile.NamedTemporaryFile('w', suffix='.txt') as f:
            f.write('Fix guard\n\nMeasured on ABC123XYZ\n# comment lines are ignored ABC123XYZ\n')
            f.flush()
            with patch('sys.argv', ['x', '--message', f.name]):
                self.assertEqual(leaks.main(), 1)
            f.seek(0)
            f.truncate()
            f.write('Fix guard\n')
            f.flush()
            with patch('sys.argv', ['x', '--message', f.name]):
                self.assertEqual(leaks.main(), 0)

    def test_staged_local_only_folder_is_blocked(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            subprocess.run(['git', 'init', '-q', str(repo)], check=True)
            (repo / 'temp').mkdir()
            (repo / 'temp/run.jsonl').write_text('{}\n')
            (repo / 'ok.md').write_text('fine\n')
            subprocess.run(['git', '-C', str(repo), 'add', '-f', 'temp/run.jsonl', 'ok.md'], check=True)
            with patch.object(leaks, 'ROOT', repo):
                problems = leaks.staged([], ())
        self.assertEqual(problems, ['temp/run.jsonl: local-only folder; results, logs and builds stay out of git'])


if __name__ == '__main__':
    unittest.main()
