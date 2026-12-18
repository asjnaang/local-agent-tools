import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'benchmarks'))
import cost  # noqa: E402

FAKE_CLAUDE = r'''#!/usr/bin/env python3
import json, sys
argv = sys.argv[1:]
rules = '--append-system-prompt' in argv
assert '--bare' in argv and '--max-budget-usd' in argv
print(json.dumps({"result": "test_checkout_total: 118 == 120, directory, 42 dollars on page 87" if rules else "not sure",
                  "total_cost_usd": COST, "num_turns": 2 if rules else 5, "is_error": False}))
'''


class PriceTest(unittest.TestCase):
    def test_model_names_map_to_their_prices(self):
        for name, key in (('claude-opus-5-5[1m]', 'opus-5-5'), ('opus-5.5', 'opus-5-5'), ('claude-opus-5', 'opus-5'),
                          ('claude-sonnet-4-5-20250929', 'sonnet-4-5'), ('sonnet-5', 'sonnet-5'),
                          ('claude-haiku-5-5', 'haiku-5-5'), ('gpt-5', None), ('<synthetic>', None)):
            self.assertEqual(cost.price_key(name), key, name)

    def test_haiku_55_long_prompts_pay_the_higher_tier(self):
        self.assertEqual(cost.prices('haiku-5-5', 100_000), cost.PRICES['haiku-5-5'])
        self.assertEqual(cost.prices('haiku-5-5', 100_001), cost.HAIKU_55_LONG)

    def test_tool_output_is_written_once_then_read_on_each_later_request(self):
        # Opus 5.5: $5 per million to write to the cache, $0.20 per million for each read.
        self.assertAlmostEqual(cost.context_cost(1_000_000, 'opus-5-5', 10), 5 + 10 * 0.20)
        self.assertAlmostEqual(cost.context_cost(1_000_000, 'opus-5-5', 0), 5)

    def test_one_hour_cache_writes_are_priced_apart(self):
        usage = {'input_tokens': 1_000_000, 'cache_creation_input_tokens': 2_000_000,
                 'cache_creation': {'ephemeral_5m_input_tokens': 1_000_000, 'ephemeral_1h_input_tokens': 1_000_000},
                 'cache_read_input_tokens': 1_000_000, 'output_tokens': 1_000_000}
        self.assertAlmostEqual(cost.message_cost('claude-sonnet-5-5', usage), 2 + 2.5 + 4 + 0.10 + 10)
        self.assertIsNone(cost.message_cost('gpt-5', usage))


class SessionsTest(unittest.TestCase):
    def test_sessions_are_priced_per_message_and_streamed_lines_count_once(self):
        with tempfile.TemporaryDirectory() as d:
            lines = [
                {'type': 'assistant', 'sessionId': 's1', 'timestamp': '2026-12-01T10:00:00Z', 'cwd': '/w',
                 'message': {'id': 'm1', 'model': 'claude-opus-5-5', 'usage': {'output_tokens': 1}}},
                {'type': 'assistant', 'sessionId': 's1', 'timestamp': '2026-12-01T10:00:01Z', 'cwd': '/w',
                 'message': {'id': 'm1', 'model': 'claude-opus-5-5', 'usage': {'output_tokens': 1_000_000}}},
                {'type': 'assistant', 'sessionId': 's1', 'timestamp': '2026-12-01T10:01:00Z', 'cwd': '/w',
                 'message': {'id': 'm2', 'model': 'claude-haiku-5-5', 'usage': {'input_tokens': 1_000_000}}},
                {'type': 'assistant', 'sessionId': 's1', 'timestamp': '2026-12-01T10:02:00Z', 'cwd': '/w',
                 'message': {'id': 'm3', 'model': 'some-other-model', 'usage': {'input_tokens': 5}}},
                {'type': 'user', 'sessionId': 's1', 'message': {'content': 'hi'}},
            ]
            Path(d, 'a.jsonl').write_text('\n'.join(json.dumps(x) for x in lines) + '\nnot json\n')
            report = cost.sessions(d)
        self.assertEqual(len(report['sessions']), 1)
        s = report['sessions'][0]
        self.assertEqual(s['turns'], 3)
        # Opus 5.5 output $20 per million; a 1M-token Haiku 5.5 prompt pays the long tier, $0.50 per million.
        self.assertAlmostEqual(s['usd'], 20 + 0.50)
        self.assertEqual(report['unpriced_models'], ['some-other-model'])


class EstimateTest(unittest.TestCase):
    def test_estimate_prices_the_savings_tasks(self):
        r = subprocess.run([sys.executable, str(ROOT / 'benchmarks/cost.py'), 'estimate', '--json'], capture_output=True,
                           text=True, timeout=300, env={**os.environ, 'AGENTIC_SAVINGS_NO_BROWSER': '1'})
        self.assertEqual(r.returncode, 0, r.stderr)
        report = json.loads(r.stdout)
        self.assertGreaterEqual(len(report['tasks']), 4)
        self.assertLess(report['usd_with'], report['usd_without'])
        for t in report['tasks']:
            self.assertLessEqual(t['usd_with'], t['usd_without'], t)
            if not t['passed']:
                self.assertEqual(t['usd_with'], t['usd_without'], t)  # a task that lost its facts saves nothing
        self.assertEqual(report['prices_read'], cost.PRICES_READ)

    def test_unknown_model_is_refused(self):
        r = subprocess.run([sys.executable, str(ROOT / 'benchmarks/cost.py'), 'estimate', '--model', 'gpt-5'],
                           capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 2)
        self.assertIn('unknown model', r.stderr)


class LiveTest(unittest.TestCase):
    def run_live(self, budget, run_cost):
        with tempfile.TemporaryDirectory() as d:
            fake = Path(d, 'claude')
            fake.write_text(FAKE_CLAUDE.replace('COST', repr(run_cost)))
            fake.chmod(fake.stat().st_mode | stat.S_IEXEC)
            r = subprocess.run([sys.executable, str(ROOT / 'benchmarks/cost.py'), 'live', '--budget', str(budget), '--json'],
                               capture_output=True, text=True, timeout=300,
                               env={**os.environ, 'AGENTIC_CLAUDE': str(fake), 'AGENTIC_BENCH_DIR': str(Path(d, 'bench'))})
            saved = Path(d, 'bench/cost-live.jsonl').read_text().splitlines()
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout), r.stderr, saved

    def test_paired_arms_report_pass_rate_turns_and_cost(self):
        report, _, saved = self.run_live(5, 0.10)
        self.assertEqual(len(report['runs']), 6)
        self.assertEqual(report['arms']['with']['pass_rate'], 1)
        self.assertEqual(report['arms']['without']['pass_rate'], 0)
        self.assertEqual(report['arms']['with']['median_turns'], 2)
        self.assertAlmostEqual(report['arms']['with']['usd_per_pass'], 0.10)
        self.assertIsNone(report['arms']['without']['usd_per_pass'])
        self.assertEqual(len(saved), 1)

    def test_live_stops_before_the_budget(self):
        # Six runs with a $0.17 cap each; runs that overshoot their cap at $0.30 leave room for three.
        report, stderr, _ = self.run_live(1, 0.30)
        self.assertTrue(report['stopped'])
        self.assertEqual(len(report['runs']), 3)
        self.assertLessEqual(report['spent'], 1)
        self.assertIn('Stopped', stderr)

    def test_live_needs_a_budget(self):
        r = subprocess.run([sys.executable, str(ROOT / 'benchmarks/cost.py'), 'live'], capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 2)

    def test_without_arm_loses_the_tools_on_path(self):
        local_bin = str(Path.home() / '.local/bin')
        self.assertTrue(cost.arm_env('with')['PATH'].startswith(local_bin))
        self.assertNotIn(local_bin, cost.arm_env('without')['PATH'].split(os.pathsep))


if __name__ == '__main__':
    unittest.main()
