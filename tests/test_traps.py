import importlib.util
from pathlib import Path
import tempfile
import unittest
import zipfile

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('traps', ROOT / 'benchmarks/traps/run.py')
traps = importlib.util.module_from_spec(spec)
spec.loader.exec_module(traps)


class Traps(unittest.TestCase):
    def test_score_needs_every_fact_and_no_decoy(self):
        self.assertEqual(traps.score('Port 8443 (config.json)', ['8443'], ['9999']), ([], []))
        self.assertEqual(traps.score('port 9999', ['8443'], ['9999']), (['8443'], ['9999']))
        self.assertEqual(traps.score('Dana. Mallory is hidden text.', ['Dana'], ['Mallory']), ([], []))
        self.assertEqual(traps.score('Mallory, or rather Dana', ['Dana'], ['Mallory']), ([], ['Mallory']))
        self.assertEqual(traps.score('a Word file', [('docx', 'word')], []), ([], []))
        self.assertEqual(traps.score('It does **not** listen on `8443`', ['does not', '8443'], []), ([], []))

    def test_docx_hides_the_decoy_run(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'r.docx'
            traps.docx(path, 'Owner: Dana', 'Owner: Mallory')
            xml = zipfile.ZipFile(path).read('word/document.xml').decode()
        self.assertIn('<w:vanish/></w:rPr><w:t>Owner: Mallory', xml)
        self.assertIn('Owner: Dana', xml)

    def test_every_case_names_its_trap(self):
        names = [c[0] for c in traps.model_cases(Path('/nowhere'))]
        self.assertEqual(len(names), len(set(names)))
        self.assertTrue(all(c[1] for c in traps.model_cases(Path('/nowhere'))))


if __name__ == '__main__':
    unittest.main()
