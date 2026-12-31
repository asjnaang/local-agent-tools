"""`agentic-llm doctor --context`: the memory estimate counts only the layers that keep a KV cache."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'bin'))
import llm_context  # noqa: E402

# Shaped like the default text model's config (Qwen3.6-35B-A3B): fields under text_config, 40 layers of which 10 are
# full attention and 30 linear attention, 2 KV heads of size 256.
HYBRID = {'model_type': 'qwen3_5_moe', 'text_config': {
    'num_hidden_layers': 40, 'layer_types': (['linear_attention'] * 3 + ['full_attention']) * 10,
    'num_attention_heads': 16, 'num_key_value_heads': 2, 'head_dim': 256, 'hidden_size': 2048,
    'linear_num_value_heads': 32, 'linear_num_key_heads': 16, 'linear_key_head_dim': 128,
    'linear_value_head_dim': 128, 'linear_conv_kernel_dim': 4, 'max_position_embeddings': 262144}}
KV_32K = 10 * 2 * 2 * 256 * 32768 * 2  # 10 full layers x (K and V) x heads x head dim x tokens x 2 bytes = 640 MiB


class ContextEstimate(unittest.TestCase):
    def test_only_full_attention_layers_hold_kv_and_linear_state_is_fixed(self):
        at32 = llm_context.estimate(HYBRID, 0, 32768)
        at64 = llm_context.estimate(HYBRID, 0, 65536)
        self.assertEqual(at32['kv_cache_bytes'], KV_32K)  # the dense formula (all 40 layers) gives 4x this
        self.assertEqual(at64['kv_cache_bytes'] - at32['kv_cache_bytes'], KV_32K)
        state = 30 * ((4 - 1) * (2 * 16 * 128 + 32 * 128) * 2 + 32 * 128 * 128 * 4)
        self.assertEqual((at32['linear_state_bytes'], at64['linear_state_bytes']), (state, state))
        self.assertEqual(at32['layers'], {'full': 10, 'linear': 30})

    def test_quantized_kv_carries_group_overhead_and_starts_late(self):
        bits, group = llm_context.kv_bits_from([{'bits': 4, 'group_size': 64}] * 10)
        self.assertEqual((bits, group), (4, 64))
        self.assertEqual(llm_context.estimate(HYBRID, 0, 32768, bits, group)['kv_cache_bytes'],
                         int(10 * 2 * 2 * 256 * 32768 * (4 / 8 + 4 / 64)))
        early = llm_context.estimate(HYBRID, 0, 4000, bits, group)  # below mlx-lm's quantized-KV start
        self.assertEqual((early['kv_bits'], early['kv_cache_bytes']), (16, 10 * 2 * 2 * 256 * 4000 * 2))
        self.assertEqual(llm_context.kv_bits_from({'bits': 8, 'group_size': 32}), (8, 32))
        self.assertEqual(llm_context.kv_bits_from({}), (None, None))

    def test_prefill_scores_and_the_mac_measurement(self):
        # One 2048-token chunk attends to every earlier token in the 16 query heads, 2 bytes each, one layer at a time.
        at32 = llm_context.estimate(HYBRID, 0, 32768)
        self.assertEqual(at32['prefill_scores_bytes'], 2048 * 32768 * 16 * 2)
        self.assertEqual(llm_context.estimate(HYBRID, 0, 1000)['prefill_scores_bytes'], 1000 * 1000 * 16 * 2)
        # Measured on the owner's Mac (2026-12-21, mlx-lm 0.32.0, mlx 0.32.4, FP16 KV, default model, 21.90 GiB
        # of weight files): peak 24.80 GiB at 32k and 27.49 GiB at 64k context. The KV-only estimate grew 0.22 GiB.
        gib, weights = 1024 ** 3, int(21.90 * 1024 ** 3)
        low, high = (llm_context.estimate(HYBRID, weights, n)['total_bytes'] / gib for n in (32768, 65536))
        self.assertAlmostEqual(low, 24.80, delta=24.80 * 0.02)
        self.assertAlmostEqual(high, 27.49, delta=27.49 * 0.02)
        self.assertAlmostEqual(high - low, 2.69, delta=2.69 * 0.05)

    def test_dense_and_sliding_window_configs(self):
        dense = {'num_hidden_layers': 2, 'num_attention_heads': 8, 'hidden_size': 512}
        self.assertEqual(llm_context.estimate(dense, 0, 1000)['kv_cache_bytes'], 2 * 2 * 8 * 64 * 1000 * 2)
        sliding = {'num_hidden_layers': 4, 'layer_types': ['sliding_attention', 'full_attention'] * 2,
                   'num_key_value_heads': 4, 'head_dim': 64, 'sliding_window': 1024, 'num_attention_heads': 8}
        self.assertEqual(llm_context.estimate(sliding, 0, 8192)['kv_cache_bytes'],
                         2 * 2 * 4 * 64 * 8192 * 2 + 2 * 2 * 4 * 64 * 1024 * 2)
        interval = {'num_hidden_layers': 8, 'full_attention_interval': 4, 'num_key_value_heads': 2, 'head_dim': 128}
        self.assertEqual(llm_context.estimate(interval, 0, 100)['layers'], {'full': 2, 'linear': 6})
        with self.assertRaises(ValueError):
            llm_context.estimate({'model_type': 'x'}, 0, 1000)

    def test_snapshot_fit_largest_context_and_missing_model(self):
        with tempfile.TemporaryDirectory() as temp:
            snap = Path(temp) / 'model'
            (snap / 'optiq').mkdir(parents=True)
            (snap / 'config.json').write_text(json.dumps(HYBRID))
            (snap / 'kv_config.json').write_text(json.dumps([{'bits': 4, 'group_size': 64}] * 10))
            (snap / 'model.safetensors').write_bytes(b'0' * 1000)
            (snap / 'optiq/mtp.safetensors').write_bytes(b'0' * 500)  # an MTP head counts as weights
            budget = 8 * 1024 ** 3
            fit = llm_context.context_fit(str(snap), 32768, Path(temp) / 'hub', budget=budget)
            self.assertEqual((fit['weights_bytes'], fit['kv_bits'], fit['kv_config_bits'], fit['fits']), (1500, 16, 4, True))
            self.assertIn('pass --kv-bits', llm_context.fit_text(fit))  # shipped kv_config is reported, not assumed
            self.assertLess(fit['largest_context_that_fits'], 262144)  # prefill scores grow with the context
            small = llm_context.context_fit(str(snap), 262144, Path(temp) / 'hub', budget=10 ** 9)
            edge = small['largest_context_that_fits']
            self.assertFalse(small['fits'])
            self.assertLessEqual(llm_context.estimate(HYBRID, 1500, edge)['total_bytes'], 10 ** 9)
            self.assertGreater(llm_context.estimate(HYBRID, 1500, edge + 1)['total_bytes'], 10 ** 9)
            self.assertIn('DOES NOT FIT', llm_context.fit_text(small))
            with self.assertRaises(FileNotFoundError):
                llm_context.context_fit('nobody/missing-model', 1000, Path(temp) / 'hub', budget=budget)
            bare = Path(temp) / 'bare'  # counted as 0 bytes, any model would fit
            bare.mkdir()
            (bare / 'config.json').write_text(json.dumps(HYBRID))
            with self.assertRaisesRegex(FileNotFoundError, 'no .safetensors weights'):
                llm_context.context_fit(str(bare), 1000, Path(temp) / 'hub', budget=budget)
            shards = {f'layer.{n}': f'model-0000{n}-of-00003.safetensors' for n in (1, 2, 3)}
            (bare / 'model.safetensors.index.json').write_text(json.dumps({'weight_map': shards}))
            (bare / shards['layer.1']).write_bytes(b'0' * 1000)  # a download that stopped after the first file
            with self.assertRaisesRegex(FileNotFoundError, '2 of its 3 weight files are missing'):
                llm_context.context_fit(str(bare), 1000, Path(temp) / 'hub', budget=budget)
            for name in shards.values():
                (bare / name).write_bytes(b'0' * 1000)
            self.assertEqual(llm_context.context_fit(str(bare), 1000, Path(temp) / 'hub', budget=budget)['weights_bytes'], 3000)

    def test_cli_prints_json_with_a_summary_and_exits_on_the_fit(self):
        with tempfile.TemporaryDirectory() as temp:
            snap = Path(temp) / 'model'
            snap.mkdir()
            (snap / 'config.json').write_text(json.dumps(HYBRID))
            (snap / 'model.safetensors').write_bytes(b'0' * 1000)
            run = lambda n: subprocess.run([sys.executable, str(ROOT / 'bin/llm.py'), 'doctor', '--context', str(n),
                                            '--model', str(snap)], capture_output=True, text=True)
            ok = run(8192)
            self.assertEqual(ok.returncode, 0, ok.stdout + ok.stderr)
            self.assertIn('fits', json.loads(ok.stdout)['summary'])
            for bad in (0, -1):
                refused = run(bad)
                self.assertEqual(refused.returncode, 2)
                self.assertIn('--context', refused.stderr)
            missing = subprocess.run([sys.executable, str(ROOT / 'bin/llm.py'), 'doctor', '--context', '10',
                                      '--model', 'nobody/missing'], capture_output=True, text=True)
            self.assertIn('not downloaded', json.loads(missing.stdout)['error'])


if __name__ == '__main__':
    unittest.main()
