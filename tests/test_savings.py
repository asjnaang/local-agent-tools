import os
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class SavingsTest(unittest.TestCase):
    def test_every_task_keeps_its_facts_and_reads_less(self):
        r = subprocess.run([sys.executable, str(ROOT / 'benchmarks/savings.py')], capture_output=True, text=True,
                           timeout=300, env={**os.environ, 'AGENTIC_SAVINGS_NO_BROWSER': '1'})
        self.assertIn('dashboard row skipped', r.stderr)  # the suite never starts a real Chrome
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        rows = [line for line in r.stdout.splitlines() if line.startswith('| ') and '%' in line]
        self.assertGreaterEqual(len(rows), 4, r.stdout)
        for row in rows:
            self.assertNotIn('missing', row)
            before, after = (int(c.strip(' *').replace(',', '')) for c in row.split('|')[2:4])
            self.assertLess(after, before, row)

    def test_counts_do_not_depend_on_the_checkout_or_temp_path(self):
        import os, tempfile
        outputs = []
        with tempfile.TemporaryDirectory() as base:
            for name in ('t', 't' * 60):
                os.mkdir(os.path.join(base, name))
                outputs.append(subprocess.run([sys.executable, str(ROOT / 'benchmarks/savings.py')], capture_output=True,
                                              text=True, timeout=300, env={**os.environ, 'AGENTIC_SAVINGS_NO_BROWSER': '1', 'TMPDIR': os.path.join(base, name)}).stdout)
        self.assertEqual(outputs[0], outputs[1])


if __name__ == '__main__':
    unittest.main()
