"""benchmarks/checkup.py: suggestions follow the hardware and results, the report stays local and escaped."""
import importlib.util
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location('checkup', ROOT / 'benchmarks/checkup.py')
checkup = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(checkup)

ROSTER = [{'hf_id': 'text-8b', 'role': None, 'min_ram_gb': 24, 'disk_gb': 4.6},
          {'hf_id': 'agent-35b', 'role': 'agent', 'min_ram_gb': 48, 'disk_gb': 23.0},
          {'hf_id': 'eyes-27b', 'role': 'vision', 'min_ram_gb': 32, 'disk_gb': 16.0}]


def facts(**over):
    f = {'date': '2026-12-17T09:00:00', 'commit': 'abc1234', 'os': 'macOS 26.1', 'system': 'Darwin', 'arch': 'arm64',
         'apple_silicon': True, 'chip': 'Apple M-series', 'cores': 12, 'ram_gb': 64, 'disk_free_gb': 300,
         'python': '3.12.1', 'gpus': [], 'tools': {'rg': True, 'ffmpeg': True, 'brew': True, 'yq': True},
         'commands': {'agentic-run': True}, 'catalog': {'ast-grep': True, 'yq': True},
         'ready': [{'item': 'launchers', 'ok': True, 'status': 'ready'}], 'agents': ['claude'],
         'agent_skills': [], 'agent_skill_failures': [],
         'models': {'recommended': {'compact': {'recommended': 'text-8b'}, 'agent': {'recommended': 'agent-35b'},
                                    'vision': {'recommended': 'eyes-27b'}},
                    'want': ['text-8b', 'agent-35b', 'eyes-27b'], 'present': [], 'servers': [], 'roster': ROSTER}}
    for key, value in over.items():
        if key in f['models'] and key != 'roster':
            f['models'][key] = value
        else:
            f[key] = value
    return f


def results(**over):
    r = {'savings': {'rows': [{'task': 'Failing test run', 'missing': []}]}}
    r.update(over)
    return r


def titles(s):
    return [x['title'] for x in s]


class SuggestTest(unittest.TestCase):
    def test_big_mac_without_models_is_offered_the_roster_set_with_its_size(self):
        s = checkup.suggest(facts(), results())
        add = next(x for x in s if x['title'].startswith('Add the on-device models'))
        self.assertEqual(add['level'], 'gain')
        self.assertIn('64 GB', add['title'])
        self.assertIn('44 GB', add['why'])  # 4.6 + 23 + 16
        self.assertIn('--llm --models', add['do'])
        self.assertNotIn('fix', [x['level'] for x in s])

    def test_too_little_disk_warns_instead_of_offering_a_download(self):
        s = checkup.suggest(facts(disk_free_gb=30), results())
        self.assertIn('Free disk space before adding models', titles(s))
        self.assertFalse(any(t.startswith('Add the on-device models') for t in titles(s)))

    def test_small_mac_keeps_models_off(self):
        s = checkup.suggest(facts(ram_gb=8, want=[]), results())
        self.assertIn('Keep local models off on this Mac', titles(s))

    def test_linux_gets_no_mlx_advice(self):
        s = checkup.suggest(facts(system='Linux', apple_silicon=False, arch='x86_64', ram_gb=32,
                                  gpus=['GPU A, 24 GB'], tools={'rg': True, 'ffmpeg': True}), results())
        self.assertFalse(any('on-device models' in t or 'eyes model' in t for t in titles(s)), titles(s))

    def test_server_and_run_advice_is_left_to_the_report(self):
        servers = [{'url': 'http://127.0.0.1:1234/v1', 'label': 'LM Studio', 'models': ['tiny-1b']}]
        for f in (facts(present=['text-8b', 'agent-35b', 'eyes-27b']),
                  facts(present=['text-8b', 'agent-35b', 'eyes-27b'], servers=servers)):
            for t in titles(checkup.suggest(f, results())):
                self.assertFalse(t.startswith(('Start the local model server', 'Serve the model', 'Measure your')), t)

    def test_broken_install_is_a_fix_ranked_first(self):
        bad = [{'item': 'launchers', 'ok': False, 'status': 'needs attention', 'detail': 'agentic-run missing'}]
        s = checkup.suggest(facts(ready=bad, present=['text-8b', 'agent-35b', 'eyes-27b']), results())
        self.assertEqual(s[0]['level'], 'fix')
        self.assertEqual(s[0]['do'], 'agentic-ready --repair')
        self.assertIn('agentic-run missing', s[0]['why'])

    def test_missing_ast_grep_names_the_savings_task_it_cost(self):
        lost = {'task': 'Find every caller of a function across a 42-file repo', 'missing': ['a.py:4']}
        res = results(savings={'rows': [lost]})
        s = checkup.suggest(facts(catalog={'ast-grep': False, 'yq': True}, tools={'rg': True, 'ffmpeg': True}), res)
        tip = next(x for x in s if x['title'].startswith('Add ast-grep'))
        self.assertIn('every caller', tip['why'])
        self.assertIn('ast-grep.github.io', tip['do'])  # no Homebrew: the upstream install page

    def test_nothing_installed_says_install(self):
        s = checkup.suggest(facts(commands={'agentic-run': False}), results())
        self.assertEqual(s[0]['do'], './install.sh')


def fake_savings_row():
    row = {'suite': 'savings', 'date': '2026-12-23', 'commit': 'abc1234', 'passed': 1, 'total': 2, 'score_tokens': 20,
           'before_tokens': 2000, 'saved_pct': '99.0%', 'seconds': 0.1, 'regressions': [],
           'cases': {'Failing test run': {'ok': True, 'tokens': 10, 'before': 1000, 'missing': []},
                     'Find every caller': {'ok': False, 'tokens': 10, 'before': 1000, 'missing': ['a.py:4']}}}
    with (checkup.OUT / 'savings.jsonl').open('a') as fh:
        fh.write(json.dumps(row) + '\n')
    return row


class ReportTest(unittest.TestCase):
    """The checkup writes no page of its own: its rows and findings land on report.py's one page."""

    def run_main(self, tmp, f, record=0, savings=fake_savings_row, regressions=None):
        def run_record(suite):
            if regressions is not None or record == 0:  # like record.py: a finished run always saves its row
                row = {'suite': suite, 'date': '2026-12-23', 'commit': 'abc1234', 'passed': 0, 'total': 1,
                       'score_tokens': 1, 'regressions': regressions or [],
                       'cases': {'image: clear text': {'ok': False, 'tokens': 1}}}
                with (checkup.OUT / f'{suite}.jsonl').open('a') as fh:
                    fh.write(json.dumps(row) + '\n')
            return record
        with mock.patch.object(checkup, 'OUT', Path(tmp)), mock.patch.dict(os.environ, {'AGENTIC_BENCH_DIR': tmp}), \
             mock.patch.object(checkup, 'gather', return_value=f), \
             mock.patch.object(checkup, 'save_savings', side_effect=savings), \
             mock.patch.object(checkup, 'run_record', side_effect=run_record), \
             mock.patch('sys.stdout'), mock.patch('sys.stderr'):
            return checkup.main(['--no-open', '--quick'])

    def test_a_benchmark_that_did_not_finish_is_a_fix_and_exits_1(self):
        for record, savings in ((None, fake_savings_row), (2, fake_savings_row), (0, lambda: None)):
            with tempfile.TemporaryDirectory() as tmp:
                code = self.run_main(tmp, facts(), record=record, savings=savings)
                data = json.loads((Path(tmp) / 'report.json').read_text())
            self.assertEqual(code, 1)
            self.assertIn('did not finish', data['suggestions'][0]['title'])

    def test_a_regression_exits_1_without_a_fix(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(self.run_main(tmp, facts(), record=1, regressions=['code: x: passed in the reference, fails now']), 1)
            data = json.loads((Path(tmp) / 'report.json').read_text())
        self.assertFalse(any('did not finish' in t for t in titles(data['suggestions'])))

    def test_exit_1_without_a_saved_row_did_not_finish(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(self.run_main(tmp, facts(), record=1), 1)
            data = json.loads((Path(tmp) / 'report.json').read_text())
        self.assertIn('did not finish', data['suggestions'][0]['title'])

    def test_a_suite_that_crashed_did_not_finish(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(self.run_main(tmp, facts(), record=1, regressions=['suite exited 2: no such file']), 1)
            data = json.loads((Path(tmp) / 'report.json').read_text())
        self.assertIn('did not finish', data['suggestions'][0]['title'])

    def test_no_report_means_no_checkup_marker(self):
        broken = mock.Mock(write=mock.Mock(side_effect=OSError('disk full')))
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(checkup, '_module', return_value=broken):
            with self.assertRaises(OSError):
                self.run_main(tmp, facts())
            self.assertFalse((Path(tmp) / 'checkup-latest.json').exists())

    def test_a_failed_open_is_not_called_opened(self):
        with mock.patch.object(checkup.shutil, 'which', return_value='/usr/bin/open'), \
             mock.patch.object(checkup.platform, 'system', return_value='Darwin'), \
             mock.patch.object(checkup.subprocess, 'run', return_value=mock.Mock(returncode=1)):
            self.assertFalse(checkup.open_report('x'))

    def test_ripgrep_advice_needs_homebrew_to_say_brew(self):
        for brew, start in ((True, 'brew install ripgrep'), (False, 'install it from https://')):
            s = checkup.suggest(facts(tools={'rg': False, 'ffmpeg': True, 'yq': True, 'brew': brew}), results())
            self.assertTrue(next(x for x in s if x['title'] == 'Install ripgrep')['do'].startswith(start))

    def test_a_case_that_never_passed_here_is_no_regression(self):
        never = 'image: clear text: fails with no reference pass'
        for rows, code in (([never], 0), ([never, 'code: x: passed in the reference, fails now'], 1)):
            with tempfile.TemporaryDirectory() as tmp:
                self.assertEqual(self.run_main(tmp, facts(), record=1, regressions=rows), code)

    def test_benchmarks_use_the_installed_ocr_when_the_checkout_has_none(self):
        with tempfile.TemporaryDirectory() as tmp:
            checkout, runtime = Path(tmp) / 'checkout', Path(tmp) / 'runtime'
            installed = runtime / 'bin/native-vision'
            installed.parent.mkdir(parents=True)
            env = {'AGENTIC_MEDIA_HOME': str(runtime)}
            with mock.patch.object(checkup, 'ROOT', checkout), mock.patch.dict(os.environ, env):
                os.environ.pop('AGENTIC_MEDIA_NATIVE', None)
                checkup.use_installed_ocr()
                self.assertNotIn('AGENTIC_MEDIA_NATIVE', os.environ)  # nothing installed: the cases really fail
                installed.write_text('x')
                checkup.use_installed_ocr()
                self.assertEqual(os.environ.pop('AGENTIC_MEDIA_NATIVE'), str(installed))
                (checkout / 'artifacts').mkdir(parents=True)
                (checkout / 'artifacts/native-vision').write_text('x')
                checkup.use_installed_ocr()
                self.assertNotIn('AGENTIC_MEDIA_NATIVE', os.environ)  # the checkout's own build is what it measures

    def test_record_failure_is_caught(self):
        with mock.patch.object(checkup.subprocess, 'run', side_effect=checkup.subprocess.TimeoutExpired('x', 1)), \
             mock.patch('sys.stderr'):
            self.assertIsNone(checkup.run_record('traps'))

    def test_report_ignores_a_corrupt_or_old_checkup_file(self):
        report = checkup._module('report', ROOT / 'benchmarks/report.py')
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(report, 'HISTORY', Path(tmp)):
            path = Path(tmp) / 'checkup-latest.json'
            path.write_text('not json')
            self.assertEqual(report.checkup_suggestions(), [])
            path.write_text(json.dumps({'suggestions': [{'level': 'gain', 'title': 'Add yq', 'why': 'w', 'do': 'd'}]}))
            self.assertEqual(report.checkup_suggestions(), [(4, 'Add yq', 'w', 'd')])
            os.utime(path, (0, 0))
            self.assertEqual(report.checkup_suggestions(), [])

    def test_main_writes_one_report_with_the_checkup_findings(self):
        with tempfile.TemporaryDirectory() as tmp:
            code = self.run_main(tmp, facts())
            names = sorted(p.name for p in Path(tmp).iterdir())
            data = json.loads((Path(tmp) / 'report.json').read_text())
        self.assertEqual(code, 0)
        for name in ('checkup-latest.json', 'report-data.js', 'report.html', 'report.json', 'savings.jsonl'):
            self.assertIn(name, names)
        self.assertNotIn('checkups.jsonl', names)
        self.assertIn('savings', data['suites'])
        found = titles(data['suggestions'])
        self.assertTrue(any(t.startswith('Add the on-device models') for t in found), found)
        lost = next(x for x in data['suggestions'] if x['title'].startswith('Tokens saved'))
        self.assertEqual(lost['command'], 'agentic-checkup')
        self.assertIn('Find every caller', lost['because'])

    def test_a_broken_install_exits_1_and_tops_the_report(self):
        bad = [{'item': 'launchers', 'ok': False, 'status': 'needs attention', 'detail': 'agentic-run missing'}]
        with tempfile.TemporaryDirectory() as tmp:
            code = self.run_main(tmp, facts(ready=bad))
            data = json.loads((Path(tmp) / 'report.json').read_text())
        self.assertEqual(code, 1)
        self.assertEqual(data['suggestions'][0]['command'], 'agentic-ready --repair')

    def test_results_folder_is_gitignored(self):
        self.assertIn('temp/', (ROOT / '.gitignore').read_text().splitlines())
        self.assertEqual(checkup.OUT, checkup.results_dir())
        if 'AGENTIC_BENCH_DIR' not in os.environ:
            self.assertEqual(checkup.OUT.parts[-2:], ('temp', 'benchmarks'))


class NudgeTest(unittest.TestCase):
    def test_agentic_ready_nudges_until_a_recent_report_exists(self):
        import sys
        sys.path.insert(0, str(ROOT / 'bin'))
        import agentic_ready
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(agentic_ready, 'repo', return_value=Path(tmp)), \
                mock.patch.dict(os.environ, {'AGENTIC_BENCH_DIR': tmp}):
            self.assertIn('agentic-checkup', agentic_ready.checkup_tip())
            (Path(tmp) / 'report.html').write_text('x')  # a record.py run alone does not count as a checkup
            self.assertIn('agentic-checkup', agentic_ready.checkup_tip())
            done = Path(tmp) / 'checkup-latest.json'
            done.write_text('{}')
            self.assertEqual(agentic_ready.checkup_tip(), '')
            os.utime(done, (0, 0))  # a checkup older than 30 days nudges again
            self.assertIn('agentic-checkup', agentic_ready.checkup_tip())

    def test_install_ends_by_suggesting_the_checkup(self):
        tail = (ROOT / 'install.sh').read_text().split('say ok "All set."', 1)[1]
        self.assertIn('agentic-checkup', tail.splitlines()[1])


if __name__ == '__main__':
    unittest.main()
