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
    r = {'savings': {'rows': [{'task': 'Failing test run', 'before': 1000, 'after': 10, 'saved_pct': 99.0, 'note': ''}],
                     'total': {'task': 'All tasks', 'before': 1000, 'after': 10, 'saved_pct': 99.0, 'note': ''}},
         'suites': [{'suite': 'efficiency', 'passed': 2, 'total': 2, 'seconds': 1.0,
                     'cases': {'a': {'ok': True, 'tokens': 5}, 'b': {'ok': True, 'tokens': 7}}}]}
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

    def test_linux_gets_server_advice_not_mlx(self):
        s = checkup.suggest(facts(system='Linux', apple_silicon=False, arch='x86_64', ram_gb=32,
                                  gpus=['GPU A, 24 GB'], tools={'rg': True, 'ffmpeg': True}), results())
        tip = next(x for x in s if 'local model server' in x['title'])
        self.assertIn('Ollama', tip['why'])
        self.assertIn('GPU A', tip['why'])
        self.assertFalse(any('on-device models' in t for t in titles(s)))

    def test_models_present_but_no_server(self):
        s = checkup.suggest(facts(present=['text-8b', 'agent-35b', 'eyes-27b']), results())
        self.assertIn('Start the local model server', titles(s))

    def test_server_with_another_model_is_pointed_at_the_roster_pick(self):
        servers = [{'url': 'http://127.0.0.1:1234/v1', 'label': 'LM Studio', 'models': ['tiny-1b']}]
        s = checkup.suggest(facts(present=['text-8b', 'agent-35b', 'eyes-27b'], servers=servers), results())
        serve = next(x for x in s if x['title'].startswith('Serve the model'))
        self.assertIn('agent-35b', serve['do'])
        self.assertIn('Measure your local model too', titles(s))

    def test_broken_install_and_lost_fact_are_fixes_ranked_first(self):
        bad = [{'item': 'launchers', 'ok': False, 'status': 'needs attention', 'detail': 'agentic-run missing'}]
        res = results(suites=[{'suite': 'efficiency', 'passed': 1, 'total': 2, 'seconds': 1,
                               'cases': {'a': {'ok': True}, 'pdf keeps page': {'ok': False}}}])
        s = checkup.suggest(facts(ready=bad, present=['text-8b', 'agent-35b', 'eyes-27b']), res)
        self.assertEqual([x['level'] for x in s[:2]], ['fix', 'fix'])
        self.assertIn('agentic-ready --repair', [x['do'] for x in s])
        self.assertIn('pdf keeps page', s[1]['why'])

    def test_trap_failures_are_info_and_skips_point_at_ffmpeg(self):
        res = results(suites=[{'suite': 'traps', 'passed': 1, 'total': 2, 'seconds': 1,
                               'cases': {'x': {'ok': False}, 'video: steady': {'ok': False, 'skipped': True}}}])
        s = checkup.suggest(facts(tools={'rg': True, 'ffmpeg': False, 'brew': True}), res)
        self.assertEqual(next(x for x in s if 'traps' in x['title'])['level'], 'info')
        self.assertIn('brew install ffmpeg', next(x for x in s if 'ffmpeg' in x['title'])['do'])

    def test_missing_ast_grep_names_the_savings_task_it_cost(self):
        lost = {'task': 'Find every caller of a function across a 42-file repo', 'before': 2011, 'after': 2011,
                'saved_pct': 0.0, 'note': "(missing ['a.py:4'])"}
        res = results(savings={'rows': [lost], 'total': lost})
        s = checkup.suggest(facts(catalog={'ast-grep': False, 'yq': True}, tools={'rg': True, 'ffmpeg': True}), res)
        tip = next(x for x in s if x['title'].startswith('Add ast-grep'))
        self.assertIn('every caller', tip['why'])
        self.assertIn('ast-grep.github.io', tip['do'])  # no Homebrew: the upstream install page

    def test_nothing_installed_says_install(self):
        s = checkup.suggest(facts(commands={'agentic-run': False}), results())
        self.assertEqual(s[0]['do'], './install.sh')


class ReportTest(unittest.TestCase):
    def test_parse_savings_reads_the_markdown_table(self):
        text = ('| Task | Without the tools | With the tools | Saved |\n| --- | ---: | ---: | ---: |\n'
                '| Failing test run, 1,500 tests | 18,413 | 143 | 99.2% |\n'
                "| Read one job | 124 | 124 | 0.0% (missing ['x']) |\n"
                '| **All tasks** | **18,537** | **267** | **98.5%** |\n')
        out = checkup.parse_savings(text)
        self.assertEqual(len(out['rows']), 2)
        self.assertEqual(out['rows'][0]['before'], 18413)
        self.assertIn('missing', out['rows'][1]['note'])
        self.assertEqual(out['total']['saved_pct'], 98.5)

    def test_report_escapes_text_and_lists_suggestions(self):
        f = facts(chip='<script>alert(1)</script>')
        page = checkup.render(f, results(), checkup.suggest(f, results()), [])
        self.assertNotIn('<script>alert', page)
        self.assertIn('Add the on-device models', page)
        self.assertIn('99.0%', page)
        self.assertIn('nothing was uploaded', page)

    def test_main_writes_report_and_history_under_the_bench_dir_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.object(checkup, 'OUT', Path(tmp)), \
                 mock.patch.object(checkup, 'gather', return_value=facts()), \
                 mock.patch.object(checkup, 'run_savings', return_value=results()['savings']), \
                 mock.patch.object(checkup, 'run_tool_suite', return_value=results()['suites'][0]), \
                 mock.patch('sys.stdout'), mock.patch('sys.stderr'):
                code = checkup.main(['--no-open', '--quick'])
                checkup.main(['--no-open', '--quick'])
            self.assertEqual(code, 0)
            self.assertEqual(sorted(p.name for p in Path(tmp).iterdir()),
                             ['checkup-latest.json', 'checkups.jsonl', 'report.html'])
            history = (Path(tmp) / 'checkups.jsonl').read_text().splitlines()
            self.assertEqual(len(history), 2)
            self.assertEqual(json.loads(history[0])['saved_pct'], 99.0)
            self.assertIn('Earlier checkups', (Path(tmp) / 'report.html').read_text())

    def test_results_folder_is_gitignored(self):
        self.assertIn('temp/', (ROOT / '.gitignore').read_text().splitlines())
        self.assertEqual(checkup.OUT, Path(os.environ.get('AGENTIC_BENCH_DIR') or ROOT / 'temp/benchmarks'))


class NudgeTest(unittest.TestCase):
    def test_agentic_ready_nudges_until_a_recent_report_exists(self):
        import sys
        sys.path.insert(0, str(ROOT / 'bin'))
        import agentic_ready
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(agentic_ready, 'repo', return_value=Path(tmp)), \
                mock.patch.dict(os.environ, {'AGENTIC_BENCH_DIR': tmp}):
            self.assertIn('agentic-checkup', agentic_ready.checkup_tip())
            report = Path(tmp) / 'report.html'
            report.write_text('x')
            self.assertEqual(agentic_ready.checkup_tip(), '')
            os.utime(report, (0, 0))  # a report older than 30 days nudges again
            self.assertIn('agentic-checkup', agentic_ready.checkup_tip())

    def test_install_ends_by_suggesting_the_checkup(self):
        tail = (ROOT / 'install.sh').read_text().split('say ok "All set."', 1)[1]
        self.assertIn('agentic-checkup', tail.splitlines()[1])


if __name__ == '__main__':
    unittest.main()
