import importlib.util
import json
import re
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import textwrap
import unittest
from unittest import mock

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
            js = (Path(d) / 'report-data.js').read_text()
            self.assertTrue(js.startswith('window.BENCH_REPORT = '))
            self.assertEqual(text, (ROOT / 'benchmarks/report_page/report.html').read_text())
            self.assertIn('traps', data['suites'])
            self.assertEqual({c['name']: c['s'] for c in data['suites']['traps']['cases']},
                             {'a': 'pass', 'b': 'fail', 'c': 'skip'})
            titles = [s['title'] for s in data['suggestions']]
            self.assertTrue(any('still fail' in t for t in titles), titles)
            self.assertTrue(any('skipped' in t for t in titles), titles)
            self.assertIn('report.html', lines)
            self.assertIn('summarise', lines)
            for private in (str(Path.home()), socket.gethostname()):
                if len(private) > 3:
                    self.assertNotIn(private, text)
                    self.assertNotIn(private, json.dumps(data))


def model_row(model, seconds, cases, prompt='p1', suite_hash='s1', repeat=2, runtime='rt'):
    return {'suite': 'ask', 'date': '2026-01-02', 'commit': 'abc', 'model': model, 'repeat': repeat,
            'suite_hash': suite_hash, 'config': {'prompt_hash': prompt, 'suite_hash': suite_hash, 'runtime': runtime},
            'passed': sum(cases.values()), 'total': len(cases), 'seconds': seconds, 'regressions': [],
            'cases': {n: {'ok': ok, 'passes': repeat if ok else 0, 'seconds': 1} for n, ok in cases.items()}}


class PromotionTests(unittest.TestCase):
    """The rule on the report page: same suite and prompt, two runs a side, keep every pass, at most 1.25x
    slower, and better at something."""

    def verdict(self, rows):
        # These rules apply to runs whose setup was checked; unchecked runs get no verdict (test_bench_recipe).
        report = load('report_promote', 'benchmarks/report.py')
        norm = [report.norm_row(i, {'verified': True, **r}) for i, r in enumerate(rows)]
        return report.verdict('ask', norm, 'D', 'C')

    def test_faster_with_same_facts_promotes(self):
        both = {'a': True, 'b': True}
        v = self.verdict([model_row('D', 100, both), model_row('D', 100, both),
                          model_row('C', 70, both), model_row('C', 72, both)])
        self.assertEqual(v['verdict'], 'promote', v)

    def test_twelve_percent_faster_holds(self):
        both = {'a': True}
        v = self.verdict([model_row('D', 100, both), model_row('D', 100, both),
                          model_row('C', 88, both), model_row('C', 88, both)])
        self.assertEqual(v['verdict'], 'hold', v)

    def test_losing_a_case_keeps_default(self):
        v = self.verdict([model_row('D', 100, {'a': True, 'b': True}), model_row('D', 100, {'a': True, 'b': True}),
                          model_row('C', 50, {'a': True, 'b': False}), model_row('C', 50, {'a': True, 'b': False})])
        self.assertEqual(v['verdict'], 'keep default', v)

    def test_one_run_a_side_needs_runs(self):  # a row with --repeat 2 counts as two runs
        v = self.verdict([model_row('D', 100, {'a': True}, repeat=1), model_row('C', 50, {'a': True}, repeat=1)])
        self.assertEqual(v['verdict'], 'needs runs', v)

    def test_different_prompt_is_not_comparable(self):
        v = self.verdict([model_row('D', 100, {'a': True}), model_row('D', 100, {'a': True}),
                          model_row('C', 50, {'a': True}, prompt='p2'), model_row('C', 50, {'a': True}, prompt='p2')])
        self.assertEqual(v['verdict'], 'not comparable', v)

    def test_a_speed_gain_inside_the_noise_holds(self):  # 20 % faster, but the default's own runs differ by 40 s
        both = {'a': True}
        v = self.verdict([model_row('D', 80, both), model_row('D', 120, both),
                          model_row('C', 80, both), model_row('C', 82, both)])
        self.assertEqual(v['verdict'], 'hold', v)

    def test_one_saved_row_a_side_shows_no_spread_so_no_speed_win(self):
        both = {'a': True}
        v = self.verdict([model_row('D', 100, both, repeat=4), model_row('C', 50, both, repeat=4)])
        self.assertEqual(v['verdict'], 'hold', v)

    def test_only_the_latest_config_of_a_model_counts(self):  # an old slow runtime must not flatter the candidate
        both = {'a': True}
        v = self.verdict([model_row('D', 300, both, runtime='old'), model_row('D', 300, both, runtime='old'),
                          model_row('D', 100, both, runtime='new'), model_row('D', 101, both, runtime='new'),
                          model_row('C', 98, both), model_row('C', 99, both)])
        self.assertEqual(v['verdict'], 'hold', v)
        self.assertEqual(v['default']['seconds'], 101, v)

    def test_page_is_split_into_tabs_with_the_answers_first(self):
        page = (ROOT / 'benchmarks/report_page/report.html').read_text()
        tabs = re.findall(r'role="tab" id="t-(\w+)" data-panel="\1" aria-controls="p-\1"[^>]*class="(hot|deep)"', page)
        panels = re.findall(r'<section class="panel" id="p-(\w+)" role="tabpanel" aria-labelledby="t-\1" data-panel="\1"', page)
        self.assertEqual([t for t, _ in tabs], panels)  # one tab per section, same order
        kinds = [k for _, k in tabs]
        self.assertEqual(kinds, sorted(kinds, key=lambda k: k != 'hot'))  # hot tabs in front, details behind
        self.assertEqual(tabs[:3], [('summary', 'hot'), ('live', 'hot'), ('promote', 'hot')])
        self.assertIn('Details</span>', page)
        self.assertEqual(page.count('<h2 id='), len(panels))  # no section left outside a tab
        for name in ('promote', 'cases', 'advice', 'live'):
            self.assertIn(f"'{name}'", page)  # an overview answer opens each of these tabs

    def test_long_commands_scroll_in_their_box_on_a_narrow_window(self):
        # A flex item keeps its content width unless min-width is 0: at 600 px a long command widened the page.
        page = (ROOT / 'benchmarks/report_page/report.html').read_text()
        rule = re.search(r'\.cmd code \{([^}]*)\}', page).group(1)
        self.assertIn('overflow-x:auto', rule)
        self.assertIn('min-width:0', rule)
        item = re.search(r'\.advice li \{([^}]*)\}', page).group(1)  # a grid item sizes to its content the same way
        self.assertIn('min-width:0', item)

    def test_symbols_on_colored_chips_stay_readable_in_both_themes(self):
        # White on the bright dark-mode greens and reds was ~2:1; chips use --on, dark text in dark mode.
        page = (ROOT / 'benchmarks/report_page/report.html').read_text()

        def lum(hexc):
            c = [int(hexc[i:i + 2], 16) / 255 for i in (1, 3, 5)]
            r, g, b = [v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4 for v in c]
            return 0.2126 * r + 0.7152 * g + 0.0722 * b
        for theme in (page.split('@media (prefers-color-scheme: dark)')[0], page.split('@media (prefers-color-scheme: dark)')[1]):
            var = dict(re.findall(r'--([\w-]+):(#[0-9a-fA-F]{6})', theme.split('}')[0] if theme is not page else theme))
            on = lum(var['on'])
            for tone in ('good', 'bad', 'warn', 'run', 'skip', 'accent'):
                if tone in var:
                    a, b = sorted((on, lum(var[tone])))
                    self.assertGreaterEqual((b + 0.05) / (a + 0.05), 4.5, f'--on on --{tone}')
        for rule in ('.ic {', '.badge.bad {', '.advice li::before {'):
            self.assertIn('color:var(--on)', page[page.index(rule):].split('}')[0])

    def test_page_loads_nothing_from_the_network(self):
        page = (ROOT / 'benchmarks/report_page/report.html').read_text()
        self.assertNotRegex(page, r'(src|href)="(https?:)?//')
        self.assertIn("load('report-data.js'", page)
        self.assertIn("load('live/live.js'", page)


class StackTests(unittest.TestCase):
    """Each model row shows the whole stack it ran on (engine, server command, config file, what was sent), names
    no folder, and its next command repeats the checked config file."""

    def setUp(self):
        self.report = load('report_stack', 'benchmarks/report.py')

    def checked_row(self, model, recipe='m.json'):
        row = model_row(model, 10, {'a': True})
        row['config'].update({'engine': 'llama.cpp', 'engine_version': 'b1', 'recipe': recipe, 'recipe_hash': 'h1',
                              'server_cmd': 'llama-server -m /srv/models/x.gguf --model=/opt/m/y.gguf -c 4096',
                              'eyes_model': '/srv/hub/models--org--Eyes-4bit/snapshots/abc123',
                              'n_ctx': 4096})
        row['sent'] = [{'model': model, 'temperature': 0, 'max_tokens': 200},
                       {'model': model + ':alias', 'temperature': 0, 'max_tokens': 200}]
        row['verified'] = True
        return row

    def test_stack_names_files_not_folders_and_drops_repeated_requests(self):
        st = self.report.stack_of(self.checked_row('C'))
        self.assertEqual(st['server'], 'llama-server -m x.gguf --model=y.gguf -c 4096')
        self.assertEqual(st['eyes_model'], 'org/Eyes-4bit')
        self.assertEqual(st['sent'], [{'temperature': 0, 'max_tokens': 200}])  # model id dropped, duplicate merged
        self.assertNotIn('/srv/', json.dumps(st))
        self.assertIsNone(self.report.stack_of(model_row('C', 10, {'a': True})))  # saved before configs were checked

    def test_next_command_repeats_the_config_file_and_setup(self):
        row = self.report.norm_row(0, {**self.checked_row('C'), 'setup': {'id': 's', 'name': 'round 1'}})
        cmd = self.report.record_cmd('ask', 'C', row, 'D')
        self.assertIn('--recipe benchmarks/models/m.json', cmd)
        self.assertIn('--setup "round 1"', cmd)
        self.assertIn('--runtime "rt"', cmd)
        self.assertTrue(cmd.endswith('--against D'))

    def test_a_suite_without_a_checked_run_borrows_the_checked_config(self):
        suites = {'ask': {'kind': 'model', 'rows': [self.report.norm_row(i, {**r, 'verified': True}) for i, r in
                                                       enumerate([self.checked_row('D', 'd.json'), self.checked_row('D', 'd.json'),
                                                                  self.checked_row('C'), self.checked_row('C')])]},
                  'ui': {'kind': 'model', 'rows': [self.report.norm_row(i, r) for i, r in
                                                   enumerate([model_row('D', 10, {'a': True}), model_row('C', 10, {'a': True})])]}}
        p = self.report.promotions(suites, 'D')[0]
        ui = [s for s in p['suites'] if s['suite'] == 'ui'][0]
        self.assertEqual(ui['verdict'], 'unverified')
        self.assertIn('--recipe benchmarks/models/m.json', ui['next'])

    def test_the_default_is_the_model_that_runs_not_the_rosters_pick(self):
        servers = [{'models': ['never measured']}, {'models': ['runs']}]
        self.assertEqual(self.report.in_use(servers, {'runs', 'older'}), 'runs')
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(self.report, 'HISTORY', Path(tmp)):
            self.assertIsNone(self.report.in_use([], {'runs'}))  # nothing serves: the roster's pick stands in
            (Path(tmp) / 'report.json').write_text('{"running": "runs"}')
            self.assertEqual(self.report.in_use([], {'runs'}), 'runs')  # its server is off for a while
            self.assertIsNone(self.report.in_use([], {'other'}))
        hw, sw = {'ram_gb': 64}, {'servers': servers}
        suites = {'ask': {'rows': [self.report.norm_row(0, model_row('runs', 10, {'a': True}))]}}
        jobs = {r['task']: r['model'] for r in self.report.roles(hw, sw, suites, 'runs')}
        self.assertEqual(jobs['agent'], 'runs')
        self.assertNotEqual(jobs['vision'], 'runs')  # no saved picture run of it: the roster's pick stays

    def test_a_model_that_passes_more_but_loses_a_case_is_not_called_worse(self):
        def row(i, m, seconds, cases):
            return self.report.norm_row(i, {**model_row(m, seconds, cases), 'verified': True, 'repeat': 2})
        rows = [row(0, 'D', 10, {'a': True, 'b': False, 'c': False}), row(1, 'C', 30, {'a': False, 'b': True, 'c': True})]
        got = self.report.verdict('ask', rows, 'D', 'C')
        self.assertEqual(got['verdict'], 'keep default')
        self.assertIn('Passes 1 more in total, but loses 1 case the default passes. It also takes 3.0× as long.', got['why'])

    def test_other_test_versions_compare_only_when_checked_as_equal(self):
        rows = [self.report.norm_row(i, {**model_row(m, 10, {'a': True}), 'suite_hash': h, 'verified': True, 'repeat': 2,
                                         'config': {'prompt_hash': 'p', 'suite_hash': h}}) for i, (m, h) in enumerate([('D', 'old'), ('C', 'new')])]
        self.assertEqual(self.report.verdict('ui', rows, 'D', 'C')['verdict'], 'not comparable')
        same = {('ui', 'old', 'p'): ('new', 'p', 'only a comment changed')}
        got = self.report.verdict('ui', rows, 'D', 'C', same)
        self.assertNotEqual(got['verdict'], 'not comparable')
        self.assertIn('only a comment changed', [c['detail'] for c in got['checks']])
        self.assertEqual(self.report.verdict('eyes', rows, 'D', 'C', same)['verdict'], 'not comparable')  # named for one suite only

    def test_page_shows_the_stack_under_each_model_and_verdict(self):
        page = (ROOT / 'benchmarks/report_page/report.html').read_text()
        self.assertIn("stackBox(g.stack, 'How it ran'", page)
        self.assertIn("stackBox(s.default_stack, 'How the default ran'", page)
        self.assertIn("stackBox(s.candidate_stack, 'How this model ran'", page)


class VersionTests(unittest.TestCase):
    def test_setup_stamp_names_the_version_and_keeps_candidates_in_one_round(self):
        record = load('record_stamp', 'benchmarks/record.py')
        a = record.setup_stamp('2026-12 candidates', 64, 'a/model', 'mlx')
        b = record.setup_stamp('2026-12 candidates', 64, 'b/model', 'llama.cpp')
        c = record.setup_stamp('2027-01 candidates', 64, 'a/model', 'mlx')
        self.assertEqual(a['id'], b['id'])
        self.assertNotEqual(a['id'], c['id'])
        self.assertEqual(a['tested'], 'a/model')
        self.assertIn('agent', a['picks'])

    def views(self, rows, default='D', same=None):
        with tempfile.TemporaryDirectory() as d:
            old = os.environ.get('AGENTIC_BENCH_DIR')
            os.environ['AGENTIC_BENCH_DIR'] = d
            try:
                report = load('report_views', 'benchmarks/report.py')
                (Path(d) / 'ask.jsonl').write_text(''.join(json.dumps(r) + '\n' for r in rows))
                return report, report.suite_views(default, same)
            finally:
                if old is None:
                    os.environ.pop('AGENTIC_BENCH_DIR')
                else:
                    os.environ['AGENTIC_BENCH_DIR'] = old

    def advice(self, report, suites):
        latest = {s: v['rows'][v['shown']] for s, v in suites.items()}
        raw = {s: {'regressions': [], 'cases': {}} for s in latest}
        return [x['title'] for x in report.suggest({'ram_gb': 64, 'apple_silicon': False, 'free_disk_gb': 500}, {'servers': [], 'drivers': {k: True for k in report.DRIVERS}}, raw, {}, 'abc', suites)
                if x['title'].startswith('Local model: cited answers')]

    def test_a_model_suite_is_judged_by_the_default_not_the_newest_candidate(self):
        # A candidate that ran last and failed must not make the default's suite look broken.
        report, suites = self.views([model_row('D', 10, {'a': True, 'b': True}), model_row('C', 10, {'a': True, 'b': False})])
        v = suites['ask']
        self.assertEqual(v['rows'][v['shown']]['model'], 'D')
        self.assertEqual({c['name']: c['s'] for c in v['cases']}, {'a': 'pass', 'b': 'pass'})
        self.assertEqual(self.advice(report, suites), [])

    def test_the_default_is_shown_when_a_candidate_ran_on_a_newer_test_version(self):
        rows = [model_row('D', 10, {'a': True, 'b': True}), model_row('C', 10, {'a': True, 'b': False}, suite_hash='s2')]
        for same in (None, {('ask', 's1', 'p1'): ('s2', 'p1', 'same cases')}):
            v = self.views(rows, same=same)[1]['ask']
            self.assertEqual(v['rows'][v['shown']]['model'], 'D')
        v = self.views(rows[1:])[1]['ask']  # never measured here: the only run there is
        self.assertEqual(v['rows'][v['shown']]['model'], 'C')

    def test_the_earlier_run_is_found_on_a_version_checked_as_equal(self):
        rows = [model_row('D', 10, {'a': True}), model_row('D', 10, {'a': True}, suite_hash='s2')]
        self.assertIsNone(self.views(rows)[1]['ask']['prev'])
        self.assertEqual(self.views(rows, same={('ask', 's1', 'p1'): ('s2', 'p1', 'same cases')})[1]['ask']['prev'], 0)

    def test_one_missed_try_is_unsteady_and_two_in_a_row_got_worse(self):
        good, bad = (model_row('D', 10, {'a': ok}, repeat=1) for ok in (True, False))
        state = lambda *rows: self.views(list(rows))[1]['ask']['cases'][0]['state']  # noqa: E731
        self.assertEqual([state(good), state(good, bad), state(good, bad, bad), state(bad, bad)], [None, 'flaky', 'worse', 'never'])
        self.assertEqual(state(good, bad, model_row('C', 10, {'a': False}, repeat=1)), 'flaky')  # another model's miss does not count
        self.assertEqual(state(good, model_row('D', 10, {'a': False})), 'worse')  # one run of two tries, both missed

    def test_the_owners_choice_per_job_is_read_and_a_broken_file_is_ignored(self):
        with tempfile.TemporaryDirectory() as d, unittest.mock.patch.dict(os.environ, AGENTIC_BENCH_DIR=d):
            report, path = load('report_choice', 'benchmarks/report.py'), Path(d) / 'decisions.json'
            self.assertIsNone(report.decisions())
            for text in ('{', '[]', '{"jobs": [{"job": "x"}]}', '{"jobs": [3]}', '{"jobs": []}'):
                path.write_text(text)
                self.assertIsNone(report.decisions(), text)
            path.write_text(json.dumps({'date': '2026-01-02', 'jobs': [{'job': 'Clicks', 'use': 'D', 'why': 'faster', 'extra': 1}]}))
            self.assertEqual(report.decisions(), {'date': '2026-01-02', 'summary': '', 'jobs': [{'job': 'Clicks', 'use': 'D', 'why': 'faster', 'sure': ''}]})

    def test_never_passed_counts_only_this_models_own_runs(self):
        report, suites = self.views([model_row('C', 10, {'a': True, 'b': True}), model_row('D', 10, {'a': True, 'b': False})])
        self.assertEqual({c['name']: c['never'] for c in suites['ask']['cases']}, {'a': False, 'b': True})
        self.assertEqual(self.advice(report, suites), ['Local model: cited answers: 1 case not passed yet'])

    def test_advice_tells_an_unsteady_case_from_one_that_got_worse(self):
        flaky = model_row('D', 10, {'a': True, 'b': False})
        flaky['cases']['b']['passes'] = 1  # passed one of its two repeats
        report, suites = self.views([flaky])
        self.assertEqual(self.advice(report, suites), ['Local model: cited answers: 1 unsteady case'])
        report, suites = self.views([model_row('D', 10, {'a': True, 'b': True}), flaky])
        self.assertEqual(self.advice(report, suites), ['Local model: cited answers: 1 unsteady case'])
        report, suites = self.views([model_row('D', 10, {'a': True, 'b': True}), model_row('D', 10, {'a': True, 'b': False})])
        self.assertEqual(self.advice(report, suites), ['Local model: cited answers: 1 case got worse in the last run'])

    def test_a_suite_is_not_too_easy_when_the_default_skipped_cases(self):
        row = model_row('D', 10, {'a': True, 'b': True, 'c': True})
        row['cases']['c'] = {'ok': True, 'skipped': True, 'passes': 0, 'seconds': 0}
        row['passed'], row['total'] = 2, 2
        report, suites = self.views([row])
        self.assertEqual(report.saturated(suites, 'D'), [])
        report, suites = self.views([model_row('D', 10, {'a': True, 'b': True})])
        self.assertEqual(len(report.saturated(suites, 'D')), 1)
        rows, same = [model_row('D', 10, {'a': True}), model_row('C', 10, {'a': True}, suite_hash='s2')], {('ask', 's1', 'p1'): ('s2', 'p1', 'same cases')}
        report, suites = self.views(rows, same=same)
        self.assertEqual(report.saturated(suites, 'D'), [])  # the newer tests may be harder
        self.assertEqual(len(report.saturated(suites, 'D', same)), 1)  # unless they were checked as equal

    def test_report_tells_never_passed_from_got_worse_and_groups_versions(self):
        with tempfile.TemporaryDirectory() as d:
            old = os.environ.get('AGENTIC_BENCH_DIR')
            os.environ['AGENTIC_BENCH_DIR'] = d
            try:
                report = load('report_versions', 'benchmarks/report.py')
                rows = [model_row('D', 10, {'a': True, 'b': True, 'c': False}), model_row('D', 10, {'a': False, 'b': False, 'c': False})]
                rows[1]['setup'] = {'id': 'abc12345', 'name': 'round 2', 'picks': {'agent': 'D'}}
                (Path(d) / 'ask.jsonl').write_text(''.join(json.dumps(r) + '\n' for r in rows))
                suites = report.suite_views()
                sets = report.setups(suites)
            finally:
                if old is None:
                    os.environ.pop('AGENTIC_BENCH_DIR')
                else:
                    os.environ['AGENTIC_BENCH_DIR'] = old
            self.assertEqual({c['name']: c['never'] for c in suites['ask']['cases']}, {'a': False, 'b': False, 'c': True})
            self.assertEqual({g['id'] for g in sets}, {'abc12345', 'before-versions'})
            self.assertEqual([g['name'] for g in sets if g['id'] == 'abc12345'], ['round 2'])


if __name__ == '__main__':
    unittest.main()
