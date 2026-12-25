import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'bin'))
import model_scout as ms

MAC = {'os': 'Darwin', 'arch': 'arm64', 'chip': 'Apple M-series', 'ram_gb': 64, 'unified_memory': True,
       'gpus': [], 'free_disk_gb': 200, 'formats': ['mlx', 'gguf']}
PC = {'os': 'Linux', 'arch': 'x86_64', 'chip': 'x86', 'ram_gb': 32, 'unified_memory': False,
      'gpus': [{'name': 'card', 'gb': 24}], 'free_disk_gb': 100, 'formats': ['gguf', 'safetensors']}

LIST = [
    {'id': 'org/Agent-30B-A3B', 'pipeline_tag': 'image-text-to-text', 'tags': ['safetensors'],
     'lastModified': '2026-12-01T00:00:00.000Z', 'safetensors': {'total': 30_000_000_000}},
    {'id': 'quanter/Agent-30B-A3B-GGUF', 'pipeline_tag': 'image-text-to-text',
     'tags': ['gguf', 'base_model:quantized:org/Agent-30B-A3B'], 'lastModified': '2026-12-02T00:00:00.000Z'},
    {'id': 'org/Huge-400B-A20B', 'pipeline_tag': 'text-generation', 'tags': ['gguf'], 'lastModified': '2026-12-01T00:00:00.000Z'},
    {'id': 'org/Small-9B-Base', 'pipeline_tag': 'text-generation', 'tags': ['mlx'], 'lastModified': '2026-12-01T00:00:00.000Z'},
    {'id': 'someone/Agent-30B-A3B-abliterated-GGUF', 'pipeline_tag': 'text-generation', 'tags': ['gguf'],
     'lastModified': '2026-12-01T00:00:00.000Z'},
    {'id': 'org/Painter-12B', 'pipeline_tag': 'text-to-image', 'tags': ['safetensors'], 'lastModified': '2026-12-01T00:00:00.000Z'},
    {'id': 'org/Mystery-Mini', 'pipeline_tag': 'text-generation', 'tags': ['mlx'], 'lastModified': '2026-12-01T00:00:00.000Z'},
]


class ScoutTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.ledger = Path(self.tmp.name) / 'seen.json'
        self.hist = Path(self.tmp.name) / 'bench'

    def tearDown(self):
        self.tmp.cleanup()

    def run_scan(self, models=LIST, hw=MAC, keep=0.0, roster=None, show_all=False):
        ledger = ms.load_ledger(self.ledger)
        result = ms.scan(models, hw, ledger, keep, show_all, roster if roster is not None else {}, self.hist)
        ms.save_ledger(ms.remember(ledger, result, 'test'), self.ledger)
        return {r['id']: r for r in result['rows']}, result

    def test_budget_follows_the_machine(self):
        self.assertEqual(ms.budget_gb(MAC), 48.0)
        self.assertEqual(ms.budget_gb(MAC, keep_gb=16), 32.0)
        self.assertEqual(ms.budget_gb(PC), 24)  # the card's memory, not system RAM
        self.assertEqual(ms.budget_gb({**PC, 'gpus': []}), 19.2)

    def test_verdicts(self):
        rows, _ = self.run_scan()
        self.assertEqual(rows['org/Agent-30B-A3B']['verdict'], 'benchmark')  # a quant in the list makes it runnable
        self.assertEqual(rows['org/Agent-30B-A3B']['params_b'], 30.0)
        self.assertEqual(rows['org/Huge-400B-A20B']['verdict'], 'skip')
        self.assertIn('needs about', rows['org/Huge-400B-A20B']['why'])
        self.assertIn('base weights', rows['org/Small-9B-Base']['why'])
        self.assertIn('refusal training removed', rows['someone/Agent-30B-A3B-abliterated-GGUF']['why'])
        self.assertIn('not a job', rows['org/Painter-12B']['why'])
        self.assertEqual(rows['org/Mystery-Mini']['verdict'], 'watch')  # no size: read the card

    def test_keeping_room_for_another_model_turns_a_fit_into_a_skip(self):
        rows, _ = self.run_scan(keep=31)  # 30B at 4 bits needs about 18 GB; 48 - 31 leaves 17
        self.assertEqual(rows['org/Agent-30B-A3B']['verdict'], 'skip')

    def test_no_local_format_on_a_pc_for_mlx_only_builds(self):
        only_mlx = [{'id': 'org/Tiny-4B', 'pipeline_tag': 'text-generation', 'tags': ['mlx'], 'lastModified': 'x'}]
        rows, _ = self.run_scan(only_mlx, hw=PC)
        self.assertEqual(rows['org/Tiny-4B']['verdict'], 'watch')

    def test_second_run_hides_what_did_not_change_and_shows_what_did(self):
        self.run_scan()
        rows, result = self.run_scan()
        self.assertEqual(rows, {})
        self.assertEqual(result['hidden_seen'], len(LIST))
        changed = [dict(LIST[0], lastModified='2026-12-15T00:00:00.000Z')]
        rows, _ = self.run_scan(changed)
        self.assertIn('changed since last look', rows['org/Agent-30B-A3B']['note'])
        self.assertEqual(rows['org/Agent-30B-A3B']['earlier']['verdict'], 'benchmark')
        rows, _ = self.run_scan(show_all=True)
        self.assertEqual(len(rows), len(LIST))

    def test_tried_elsewhere_counts_as_seen_and_marks_other_builds_known(self):
        notes = Path(self.tmp.name) / 'tried.md'
        notes.write_text('Tried: `org/Agent-30B-A3B` (failed the wizard)\n')
        ms.main(['--ledger', str(self.ledger), 'import', str(notes)])
        ledger = json.loads(self.ledger.read_text())
        self.assertEqual(ledger['models']['org/Agent-30B-A3B']['verdict'], 'tried')
        rows, _ = self.run_scan()
        self.assertNotIn('org/Agent-30B-A3B', rows)  # imported today, the repo is older
        self.assertIn('already tried', rows['quanter/Agent-30B-A3B-GGUF']['note'])
        self.assertEqual(rows['quanter/Agent-30B-A3B-GGUF']['verdict'], 'known')
        self.assertEqual(json.loads(self.ledger.read_text())['models']['org/Agent-30B-A3B']['verdict'], 'tried')

    def test_roster_and_benchmark_history_are_known(self):
        self.hist.mkdir()
        (self.hist / 'ui.jsonl').write_text(json.dumps({'model': 'mlx-community/Agent-30B-A3B-4bit'}) + '\n')
        rows, _ = self.run_scan()
        self.assertEqual(rows['org/Agent-30B-A3B']['verdict'], 'known')
        self.assertIn('benchmarked here', rows['org/Agent-30B-A3B']['note'])

    def test_mark_outranks_the_scout(self):
        ms.main(['--ledger', str(self.ledger), 'mark', 'org/Agent-30B-A3B', '--verdict', 'rejected', '--note', 'slow'])
        self.run_scan(show_all=True)
        entry = json.loads(self.ledger.read_text())['models']['org/Agent-30B-A3B']
        self.assertEqual((entry['verdict'], entry['note']), ('rejected', 'slow'))

    def test_plain_text_list_from_a_web_tool(self):
        path = Path(self.tmp.name) / 'list.txt'
        path.write_text('org/Agent-30B-A3B | image-text-to-text\nquanter/Agent-30B-A3B-GGUF | image-text-to-text\n'
                        'see https://huggingface.co/models for more\n')
        models = ms.read_input(path)
        self.assertEqual([m['id'] for m in models], ['org/Agent-30B-A3B', 'quanter/Agent-30B-A3B-GGUF'])
        self.assertEqual(models[1]['tags'], ['gguf'])
        rows, _ = self.run_scan(models)
        self.assertEqual(rows['org/Agent-30B-A3B']['verdict'], 'benchmark')
        report = ms.text_report(ms.scan(models, MAC, {'models': {}}, roster={}, history=self.hist))
        self.assertIn('(+1 other builds)', report)

    def test_network_refusal_says_how_to_go_on(self):
        with patch.object(ms.urllib.request, 'urlopen', side_effect=ms.urllib.error.URLError('403')):
            with self.assertRaises(SystemExit) as stop:
                ms.fetch()
        self.assertIn('--input FILE', str(stop.exception))

    def test_hardware_has_no_names_or_paths(self):
        hw = ms.hardware()
        self.assertEqual(set(hw), {'os', 'arch', 'chip', 'ram_gb', 'unified_memory', 'gpus', 'free_disk_gb',
                                   'formats', 'runtimes'})
        self.assertNotIn(str(Path.home()), json.dumps(hw))

    # ------------------------------------------------ platform-aware browsing

    def test_the_list_read_matches_the_platform(self):
        self.assertEqual(ms.library_for(MAC), 'mlx')
        self.assertEqual(ms.library_for({**PC, 'gpus': []}), 'gguf')
        self.assertIsNone(ms.library_for(PC))  # its own card runs GGUF and safetensors: read everything
        self.assertIsNone(ms.library_for(MAC, 'any'))
        self.assertEqual(ms.library_for(PC, 'mlx'), 'mlx')
        seen = {}

        def fake(req, timeout):
            seen['url'] = req.full_url
            raise ms.urllib.error.URLError('stop')
        with patch.object(ms.urllib.request, 'urlopen', side_effect=fake):
            with self.assertRaises(SystemExit):
                ms.fetch(library='mlx')
        self.assertIn('filter=mlx', seen['url'])  # library=mlx is ignored by the hub since December 2026
        self.assertNotIn('library=mlx', seen['url'])
        self.assertNotIn('usedStorage', seen['url'])  # refused by the hub: HTTP 400 for the whole list

    def test_a_mac_tries_the_mlx_build_of_a_model_first(self):
        family = [
            {'id': 'quanter/Agent-30B-A3B-GGUF', 'pipeline_tag': 'image-text-to-text', 'downloads': 900,
             'tags': ['gguf', 'base_model:quantized:org/Agent-30B-A3B'], 'lastModified': 'x'},
            {'id': 'mlx-org/Agent-30B-A3B-4bit', 'pipeline_tag': 'image-text-to-text', 'downloads': 10,
             'tags': ['mlx', 'base_model:quantized:org/Agent-30B-A3B'], 'lastModified': 'x'},
        ]
        report = ms.text_report(ms.scan(family, MAC, {'models': {}}, roster={}, history=self.hist))
        self.assertIn('- mlx-org/Agent-30B-A3B-4bit (MLX) (+1 other builds)', report)
        report = ms.text_report(ms.scan(family, {**PC, 'gpus': []}, {'models': {}}, roster={}, history=self.hist))
        self.assertIn('- quanter/Agent-30B-A3B-GGUF (GGUF) (+1 other builds)', report)

    def test_size_comes_from_the_download_when_the_name_undercounts(self):
        # a 35B name whose repo also carries a vision tower and a lookup table: 35 GB to load, not 21
        big = {'id': 'mlx-org/New-35B-A3B-4bit', 'pipeline_tag': 'image-text-to-text', 'tags': ['mlx'],
               'lastModified': 'x',
               'safetensors': {'total': 56_000_000_000, 'totalFileSize': 35_200_000_000}, 'config': {'model_type': 'new_moe'}}
        rows, _ = self.run_scan([big])
        self.assertEqual(rows[big['id']]['disk_gb'], 35.2)
        self.assertEqual(rows[big['id']]['need_gb'], 42.2)
        rows, _ = self.run_scan([dict(big, lastModified='y')], keep=16)  # beside a 16 GB eyes model
        self.assertEqual(rows[big['id']]['verdict'], 'skip')
        gguf = {'id': 'q/New-35B-A3B-GGUF', 'pipeline_tag': 'text-generation', 'tags': ['gguf'],
                'usedStorage': 400_000_000_000, 'lastModified': 'x'}
        self.assertIsNone(ms.stored_gb(gguf))  # many quants in one repo
        self.assertEqual(ms.stored_gb({'tags': ['mlx'], 'usedStorage': 35_200_000_000}), 35.2)  # a list saved earlier

    def test_an_mlx_build_the_installed_runtime_cannot_load_waits(self):
        root = Path(self.tmp.name) / 'site'
        (root / 'mlx_lm/models').mkdir(parents=True)
        (root / 'mlx_lm/models/qwen3_moe.py').write_text('')
        (root / 'mlx_lm-0.32.2.dist-info').mkdir()
        (root / 'mlx_vlm/models/qwen3_vl').mkdir(parents=True)
        (root / 'mlx_vlm/models/qwen3_vl/__init__.py').write_text('')
        have = ms.runtimes([root])
        self.assertEqual(have['mlx_lm'], {'version': '0.32.2', 'model_types': ['qwen3_moe']})
        self.assertEqual(have['mlx_vlm']['model_types'], ['qwen3_vl'])
        mac = {**MAC, 'runtimes': have}
        new = {'id': 'mlx-org/Next-30B-A3B-4bit', 'pipeline_tag': 'text-generation', 'tags': ['mlx'],
               'lastModified': 'x', 'safetensors': {'total': 30_000_000_000}, 'config': {'model_type': 'next_moe'}}
        old = dict(new, id='mlx-org/Old-30B-A3B-4bit', config={'model_type': 'qwen3_moe'})
        rows, _ = self.run_scan([new, old], hw=mac)
        self.assertEqual(rows[new['id']]['verdict'], 'watch')
        self.assertIn('cannot load model type next_moe', rows[new['id']]['why'])
        self.assertEqual(rows[old['id']]['verdict'], 'benchmark')
        report = ms.text_report(ms.scan([new], mac, {'models': {}}, roster={}, history=self.hist))
        self.assertIn('MLX servers here: mlx-lm 0.32.2, mlx-vlm ?', report)

    def test_a_model_benchmarked_in_another_format_says_what_a_new_format_can_change(self):
        self.hist.mkdir()
        (self.hist / 'ui.jsonl').write_text(json.dumps({'model': 'quanter/Agent-30B-A3B-GGUF:Q6_K'}) + '\n')
        mlx = [{'id': 'mlx-org/Agent-30B-A3B-4bit', 'pipeline_tag': 'text-generation', 'tags': ['mlx'],
                'lastModified': 'x', 'safetensors': {'total': 30_000_000_000}}]
        rows, _ = self.run_scan(mlx)
        row = rows['mlx-org/Agent-30B-A3B-4bit']
        self.assertEqual(row['verdict'], 'known')  # no loop: the model itself was measured
        self.assertIn('as GGUF only; this MLX build changes speed and memory, rarely which cases pass', row['note'])

    def test_a_saved_mlx_page_marks_every_row_mlx(self):
        path = Path(self.tmp.name) / 'mlx-page.txt'
        path.write_text('org-a/Agent-30B-A3B-oQ4h | image-text-to-text\n')
        ms.main(['--ledger', str(self.ledger), 'scan', '--input', str(path), '--library', 'mlx',
                 '--machine', str(self._machine()), '--no-save', '--roster', str(self._roster())])
        models = ms.tag_library(ms.read_input(path), 'mlx')
        self.assertIn('mlx', models[0]['tags'])
        rows, _ = self.run_scan(models)
        self.assertEqual(rows['org-a/Agent-30B-A3B-oQ4h']['verdict'], 'benchmark')
        rows, _ = self.run_scan([dict(m, lastModified='z') for m in ms.read_input(path)])
        self.assertEqual(rows['org-a/Agent-30B-A3B-oQ4h']['verdict'], 'watch')  # untagged: format unknown

    def _machine(self):
        path = Path(self.tmp.name) / 'machine.json'
        path.write_text(json.dumps(MAC))
        return path

    def _roster(self):
        path = Path(self.tmp.name) / 'roster.json'
        path.write_text(json.dumps({'models': []}))
        return path

    def test_repo_code_and_voice_models_are_flagged(self):
        tts = {'id': 'org/Voice-1B', 'pipeline_tag': 'text-to-speech', 'tags': ['mlx', 'custom_code'],
               'lastModified': 'x', 'safetensors': {'total': 1_100_000_000}}
        rows, _ = self.run_scan([tts])
        self.assertEqual(rows[tts['id']]['job'], ['narrate'])
        self.assertIn('trust remote code', rows[tts['id']]['why'])


if __name__ == '__main__':
    unittest.main()
