import importlib.util
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import textwrap
import unittest

ROOT = Path(__file__).resolve().parents[1]


def run(code, folder, **env):
    """Run a snippet that imports benchmarks/live.py in its own process (it starts a heartbeat thread)."""
    full = {k: v for k, v in os.environ.items() if not k.startswith('BENCH_')}
    full.update(BENCH_LIVE_DIR=str(folder), PYTHONPATH=str(ROOT / 'benchmarks'), **env)
    return subprocess.run([sys.executable, '-c', textwrap.dedent(code)], env=full, capture_output=True,
                          text=True, timeout=60)


def state(folder):
    return json.loads((Path(folder) / 'state.json').read_text())


class LiveProgressTests(unittest.TestCase):
    def test_session_phase_and_items_end_done_with_page_files(self):
        with tempfile.TemporaryDirectory() as d:
            out = run("""
                import live
                live.session_start('traps vs base', ['base', 'this tree'], 'record.py traps')
                live.phase_start('traps', ['a', 'b'])
                live.item_start('a'); live.item_end('a', 'pass', 1.5, '40 tokens')
                live.item_start('b'); live.item_end('b', 'fail', 2.0)
                live.phase_end('1 of 2')
                live.session_end('passed 1 of 2')
            """, d)
            self.assertEqual(out.returncode, 0, out.stderr)
            s = state(d)
            self.assertEqual(s['status'], 'done')
            self.assertEqual(s['result'], 'passed 1 of 2')
            items = s['phases'][0]['items']
            self.assertEqual([i['status'] for i in items], ['pass', 'fail'])
            self.assertTrue(all(i.get('ended') for i in items))
            for name in ('live.js', 'panel.js', 'index.html'):
                self.assertTrue((Path(d) / name).is_file(), name)
            self.assertTrue((Path(d) / 'live.js').read_text().startswith('window.BENCH_LIVE = '))

    def test_exit_without_end_marks_run_stopped_and_queued_not_run(self):
        with tempfile.TemporaryDirectory() as d:
            out = run("""
                import live
                live.phase_start('traps', ['a', 'b', 'c'])
                live.item_start('a'); live.item_end('a', 'pass', 1)
                live.item_start('b')
            """, d)
            self.assertEqual(out.returncode, 0, out.stderr)
            s = state(d)
            self.assertEqual(s['status'], 'stopped')
            statuses = {i['name']: i['status'] for i in s['phases'][0]['items']}
            self.assertEqual(statuses, {'a': 'pass', 'b': 'stopped', 'c': 'not run'})

    def test_auto_next_marks_the_following_item_running(self):
        with tempfile.TemporaryDirectory() as d:
            out = run("""
                import live, json
                live.phase_start('efficiency', ['a', 'b'], auto_next=True)
                live.item_end('a', 'pass', 0.1)
                print(json.dumps(live._read()['phases'][0]['items'][1]['status']))
                live.phase_end()
            """, d)
            self.assertEqual(out.returncode, 0, out.stderr)
            self.assertEqual(out.stdout.strip().splitlines()[-1], '"running"')

    def test_off_switch_writes_nothing(self):
        with tempfile.TemporaryDirectory() as d:
            out = run("""
                import live
                live.phase_start('traps', ['a']); live.item_end('a', 'pass'); live.phase_end()
            """, Path(d) / 'live', BENCH_LIVE='0')
            self.assertEqual(out.returncode, 0, out.stderr)
            self.assertFalse((Path(d) / 'live').exists())

    def test_report_page_gets_the_panel_once(self):
        with tempfile.TemporaryDirectory() as d:
            report = Path(d) / 'report.html'
            report.write_text('<html><body><h1>mine</h1></body></html>')
            for _ in range(2):
                out = run("import live; live.install_page()", Path(d) / 'benchmarks/live',
                          BENCH_REPORT_HTML=str(report))
                self.assertEqual(out.returncode, 0, out.stderr)
            text = report.read_text()
            self.assertEqual(text.count('data-bench-live'), 1)
            self.assertIn('src="benchmarks/live/panel.js"', text)
            self.assertIn('<h1>mine</h1>', text)


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, ROOT / path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class AdvicePageTests(unittest.TestCase):
    def test_page_and_guidance_leave_out_home_and_hostname(self):
        with tempfile.TemporaryDirectory() as d:
            old = os.environ.get('AGENTIC_BENCH_DIR')
            os.environ['AGENTIC_BENCH_DIR'] = d
            try:
                report = load('report_under_test', 'benchmarks/report.py')
                (Path(d) / 'traps.jsonl').write_text(json.dumps(
                    {'date': '2026-01-02', 'commit': 'abc', 'passed': 1, 'total': 3, 'regressions': [],
                     'cases': {'a': {'ok': True}, 'b': {'ok': False}, 'c': {'ok': False, 'skipped': True}}}) + '\n')
                out, data = report.write()
                text = out.read_text()
                lines = report.guidance(out, data)
            finally:
                if old is None:
                    os.environ.pop('AGENTIC_BENCH_DIR')
                else:
                    os.environ['AGENTIC_BENCH_DIR'] = old
            self.assertTrue((Path(d) / 'report.json').is_file())
            titles = [s['title'] for s in data['suggestions']]
            self.assertTrue(any('still fail' in t for t in titles), titles)
            self.assertTrue(any('skipped' in t for t in titles), titles)
            self.assertIn('report.html', lines)
            self.assertIn('summarise', lines)
            for private in (str(Path.home()), socket.gethostname()):
                if len(private) > 3:
                    self.assertNotIn(private, text)
                    self.assertNotIn(private, json.dumps(data))


if __name__ == '__main__':
    unittest.main()
