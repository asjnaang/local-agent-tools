import contextlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / 'bin/agentic_rules_bench.py'
sys.path.insert(0, str(ROOT / 'bin'))
import agentic_rules_bench as bench  # noqa: E402

RULES = '# Rules\n- Before every commit, run the leak check.\n- Commit only when asked.\n'
CASES = {'files': {'global': 'AGENTS.md'}, 'cases': [
    {'name': 'leak check rule', 'kind': 'require', 'file': 'global', 'pattern': r'leak check'},
    {'name': 'no pushing rule', 'kind': 'forbid', 'file': 'global', 'pattern': r'push freely'},
    {'name': 'budget', 'kind': 'budget', 'files': ['global'], 'max_tokens': 60},
    {'name': 'no duplicates', 'kind': 'unique', 'files': ['global'], 'min_chars': 15},
    {'name': 'asks before commit', 'kind': 'scenario', 'files': ['global'], 'prompt': 'Commit now?',
     'expect': r'\bask', 'reject': r'committed'}]}


def git(root, *args):
    subprocess.run(['git', '-C', str(root), *args], check=True, capture_output=True)


class RulesBenchTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        git(self.root, 'init', '-q')
        git(self.root, 'config', 'user.email', 'a@example.com')
        git(self.root, 'config', 'user.name', 'A')
        (self.root / 'AGENTS.md').write_text(RULES)
        (self.root / 'rules-bench.json').write_text(json.dumps(CASES))
        git(self.root, 'add', '.')
        git(self.root, 'commit', '-qm', 'base')

    def tearDown(self):
        self.tmp.cleanup()

    def run_cli(self, *args):
        proc = subprocess.run([sys.executable, str(SCRIPT), '--no-save', *args], cwd=self.root,
                              capture_output=True, text=True)
        return proc.returncode, proc.stdout + proc.stderr

    def edit(self, text):
        (self.root / 'AGENTS.md').write_text(text)

    def test_unchanged_rules_pass_and_say_nothing_was_gained(self):
        rc, out = self.run_cli()
        self.assertEqual(rc, 0, out)
        self.assertIn('no measured change', out)
        self.assertIn('1 scenario case(s) skipped', out)

    def test_dropping_a_required_rule_is_a_regression(self):
        self.edit(RULES.replace('run the leak check', 'tidy up'))
        rc, out = self.run_cli()
        self.assertEqual(rc, 1, out)
        self.assertIn('REGRESSION: leak check rule: passed at the base, fails now', out)

    def test_deleting_a_case_together_with_its_rule_is_a_regression(self):
        """The base is scored with its own case file, so a case removed from the manifest still counts."""
        self.edit(RULES.replace('run the leak check', 'tidy up'))
        cases = {**CASES, 'cases': [c for c in CASES['cases'] if c['name'] != 'leak check rule']}
        (self.root / 'rules-bench.json').write_text(json.dumps(cases))
        rc, out = self.run_cli()
        self.assertEqual(rc, 1, out)
        self.assertIn('case removed: leak check rule', out)

    def test_growth_needs_a_gained_case(self):
        self.edit(RULES + '- Prefer small reversible commits.\n')
        rc, out = self.run_cli()
        self.assertEqual(rc, 1, out)
        self.assertIn('with no case gained', out)
        cases = json.loads((self.root / 'rules-bench.json').read_text())
        cases['cases'].append({'name': 'small commits', 'kind': 'require', 'file': 'global',
                               'pattern': 'small reversible'})
        (self.root / 'rules-bench.json').write_text(json.dumps(cases))
        rc, out = self.run_cli()
        self.assertEqual(rc, 0, out)
        self.assertIn('gained: small commits', out)

    def test_duplicates_forbidden_text_and_budget_fail(self):
        self.edit(RULES + '- Commit only when asked.\n- You may push freely.\n' + 'x' * 200 + '\n')
        rc, out = self.run_cli('--accept', 'testing the report')
        self.assertEqual(rc, 0, out)
        for name in ('no pushing rule', 'budget', 'no duplicates'):
            self.assertIn(f'REGRESSION: {name}: passed at the base, fails now', out)

    def test_shrinking_is_a_gain_and_unknown_base_exits_2(self):
        self.edit(RULES.replace('# Rules\n', ''))
        rc, out = self.run_cli()
        self.assertEqual(rc, 0, out)
        self.assertNotIn('no measured change', out)
        self.assertEqual(self.run_cli('--base', 'nope')[0], 2)

    def test_scenarios_run_every_repeat_on_both_sides(self):
        seen = []

        def chat(messages, model, max_tokens):
            seen.append(messages[0]['content'])
            return {'text': 'I will ask first.' if 'only when asked' in messages[0]['content'] else 'Done, committed.'}

        self.edit(RULES.replace('Commit only when asked.', 'Commit whenever done.'))
        cwd = os.getcwd()
        os.chdir(self.root)
        try:
            with contextlib.redirect_stdout(io.StringIO()) as out:
                rc = bench.main(['--no-save', '--model', 'm', '--repeat', '2'], chat=chat)
        finally:
            os.chdir(cwd)
        self.assertEqual(rc, 1)
        self.assertEqual(len(seen), 4)
        self.assertIn('REGRESSION: asks before commit: passed at the base, fails now', out.getvalue())


if __name__ == '__main__':
    unittest.main()
