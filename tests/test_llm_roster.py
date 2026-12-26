import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "bin"))
import llm_roster
from llm_common import hub_cache

class RosterTests(unittest.TestCase):
    def test_hub_cache_honors_hf_home_and_xdg_precedence(self):
        with patch.dict(os.environ, {"HF_HUB_CACHE": "/tmp/hub-direct", "HF_HOME": "/tmp/hf-home",
                                     "XDG_CACHE_HOME": "/tmp/xdg"}):
            self.assertEqual(hub_cache(), Path("/tmp/hub-direct"))
        env = {k: v for k, v in os.environ.items() if k not in ("HF_HUB_CACHE", "HUGGINGFACE_HUB_CACHE", "HF_HOME", "XDG_CACHE_HOME")}
        with patch.dict(os.environ, {**env, "HF_HOME": "/tmp/hf-home"}, clear=True):
            self.assertEqual(hub_cache(), Path("/tmp/hf-home/hub"))
        with patch.dict(os.environ, {**env, "XDG_CACHE_HOME": "/tmp/xdg"}, clear=True):
            self.assertEqual(hub_cache(), Path("/tmp/xdg/huggingface/hub"))

    def test_ram_falls_back_to_sysconf_when_sysctl_is_blocked(self):
        # Sandboxed agents get "Operation not permitted" from sysctl; RAM must not read as 0.
        blocked = type("R", (), {"returncode": 1, "stdout": "", "stderr": "Operation not permitted"})()
        sizes = {"SC_PAGE_SIZE": 16384, "SC_PHYS_PAGES": 64 * 1024 ** 3 // 16384}
        with patch.object(llm_roster.subprocess, "run", return_value=blocked), \
             patch.object(llm_roster.os, "sysconf", side_effect=sizes.__getitem__):
            self.assertEqual(llm_roster.detect_ram_gb(), 64)

    def test_64gb_compact_picks_14b_not_32b(self):
        self.assertEqual(llm_roster.recommend(64, "compact"), {"recommended": "mlx-community/Qwen3-14B-4bit", "optional_quality": "mlx-community/Qwen3-32B-4bit"})
        quality = next(m for m in llm_roster.load_roster()["models"] if m["hf_id"].endswith("32B-4bit"))
        self.assertLessEqual(quality["min_ram_gb"], 64)

    def test_qwen36_optiq_is_optional_and_never_default(self):
        roster = llm_roster.load_roster()
        candidate = next(m for m in roster["models"] if m["hf_id"] == "mlx-community/Qwen3.6-27B-OptiQ-4bit")
        self.assertEqual(candidate["role"], "optional")
        self.assertEqual(candidate["mtp_runtime"], "optiq serve")
        self.assertEqual(llm_roster.recommend(64, "compact", roster)["recommended"],
                         "mlx-community/Qwen3-14B-4bit")

    def test_seeing_models_follow_ram_and_never_fall_back(self):
        self.assertEqual(llm_roster.recommend(32, "vision")["recommended"], "mlx-community/Holo4-27B-4bit")
        self.assertIsNone(llm_roster.recommend(24, "vision")["recommended"])
        self.assertEqual(llm_roster.recommend(48, "video")["recommended"], "mlx-community/Qwen3.6-35B-A3B-4bit")
        self.assertIn("48 GB", llm_roster.recommend(32, "video")["note"])

    def test_recommended_set_by_ram(self):
        self.assertEqual(llm_roster.recommended_set(8), [])
        self.assertEqual(llm_roster.recommended_set(16), ["mlx-community/Qwen3-4B-4bit"])
        self.assertEqual(llm_roster.recommended_set(32), ["mlx-community/Qwen3-8B-4bit", "mlx-community/Holo4-27B-4bit"])
        big = llm_roster.recommended_set(64)
        self.assertEqual(len(big), len(set(big)))
        self.assertIn("mlx-community/Qwen3.6-35B-A3B-4bit", big)

    def test_32gb_picks_8b(self):
        self.assertEqual(llm_roster.recommend(32, "classify")["recommended"], "mlx-community/Qwen3-8B-4bit")

    def test_model_present_false_for_empty_cache(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertFalse(llm_roster.model_present("mlx-community/Qwen3-14B-4bit", Path(tmp)))

    def test_partial_repo_dir_is_not_present(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "models--mlx-community--Qwen3-14B-4bit").mkdir()
            self.assertFalse(llm_roster.model_present("mlx-community/Qwen3-14B-4bit", Path(tmp)))

    def test_complete_snapshot_resolves_to_local_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            snap = Path(tmp) / "models--mlx-community--Qwen3-14B-4bit/snapshots/abc"
            snap.mkdir(parents=True)
            for name in ("config.json", "tokenizer.json", "model.safetensors"):
                (snap / name).write_text("fixture")
            self.assertEqual(llm_roster.local_snapshot("mlx-community/Qwen3-14B-4bit", Path(tmp)), snap.resolve())

    def test_doctor_does_not_create_hub_dirs(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {"HF_HUB_CACHE": tmp}):
            before = list(Path(tmp).iterdir())
            doc = llm_roster.doctor()
            self.assertIn("mlx_lm_venv", doc)
            self.assertIn(doc["unmanaged_mlx_lm"], {"absent", "broken", "ok"})
            self.assertEqual(list(Path(tmp).iterdir()), before)
            self.assertFalse(doc.get("downloaded"))


class MemoryGuardTests(unittest.TestCase):
    def test_refuses_a_model_that_would_swap_and_warns_when_tight(self):
        import llm_common
        with patch.object(llm_common, "memory_gb", return_value=(20.0, 15.0)), \
             patch.object(llm_common, "memory_users", return_value="Android emulator 7 GB"), \
             patch.dict(os.environ, {"AGENTIC_MEMORY_FORCE": ""}):
            with self.assertRaisesRegex(RuntimeError, "needs about 25 GB; 20 GB is available and 15 GB is already in swap"):
                llm_common.memory_guard(25, "the vision model")
            self.assertIn("tight", llm_common.memory_guard(18, "the vision model"))
            self.assertIsNone(llm_common.memory_guard(10, "the vision model"))
            with patch.dict(os.environ, {"AGENTIC_MEMORY_FORCE": "1"}):
                self.assertIn("tight", llm_common.memory_guard(25, "the vision model"))

    def test_unreadable_memory_never_blocks(self):
        import llm_common
        with patch.object(llm_common, "memory_gb", return_value=(0.0, 0.0)):
            self.assertIsNone(llm_common.memory_guard(25, "x"))


class SystemPythonTests(unittest.TestCase):
    @unittest.skipUnless(Path("/usr/bin/python3").exists(), "no system python3")
    def test_install_sh_memory_probe_runs_on_system_python(self):
        # install.sh's ram_gb() runs this with the system python3 (3.9 on a new Mac) and prints 0
        # when the import fails, so 3.10-only syntax anywhere in the import chain hides the RAM.
        import subprocess
        line = next(l for l in (ROOT / "install.sh").read_text().splitlines() if l.startswith("ram_gb()"))
        code = line.split('python3 -c "', 1)[1].split('"', 1)[0]
        done = subprocess.run(["/usr/bin/python3", "-c", code, str(ROOT / "bin")],
                              capture_output=True, text=True, timeout=30)
        self.assertEqual(done.returncode, 0, done.stderr[-400:])
        if sys.platform == "darwin":
            self.assertGreater(float(done.stdout.strip()), 0)


class SplashBuildTests(unittest.TestCase):
    CACHE = Path('/cache')

    def command(self, ram):
        from unittest.mock import patch
        entry = llm_roster.splash_entry(ram_gb=ram)
        with patch.object(Path, 'is_file', return_value=True):
            return entry, llm_roster.splash_command(entry, self.CACHE, 'splash', '9000')

    def test_64_gb_gets_exactly_the_command_it_was_tested_with(self):
        entry, cmd = self.command(64)
        snap = self.CACHE / 'models--unsloth--Qwen4-35B-A3B-GGUF/snapshots/3260a77d6f04ad2a5b227b1915b6a1d148140fad'
        draft = self.CACHE / 'models--incoai--Qwen4-35B-A3B-DFlash2/snapshots/c5a9152602aa9af9165e518f1df3aa09688217fe'
        self.assertEqual(cmd, ['splash', 'serve', '--model', 'unsloth/Qwen4-35B-A3B-GGUF:UD-Q4_K_XL',
                               '--model-dir', str(snap / 'UD-Q4_K_XL/Qwen4-35B-A3B-UD-Q4_K_XL-00001-of-00002.gguf'),
                               '--draft-model', str(draft), '--offline', '--mmproj', str(snap / 'mmproj-F16.gguf'), '--no-webui',
                               '--max-context', '64K', '--default-reasoning-effort', 'none',
                               '--host', '127.0.0.1', '--port', '9000'])
        self.assertIn('long', entry['jobs'])

    def test_an_install_without_the_image_file_still_serves_text(self):
        from unittest.mock import patch
        entry = llm_roster.splash_entry(ram_gb=64)
        with patch.object(Path, 'is_file', lambda path: path.name != 'mmproj-F16.gguf'):
            cmd = llm_roster.splash_command(entry, self.CACHE, 'splash', '9000')
        self.assertIn('--language-only', cmd)
        self.assertNotIn('--mmproj', cmd)

    def test_36_to_63_gb_get_the_smaller_build_with_its_context_and_memory_cap(self):
        for ram in (36, 48):
            entry, cmd = self.command(ram)
            self.assertEqual(entry['served_id'], 'unsloth/Qwen4-35B-A3B-GGUF:UD-IQ4_XS', ram)
            self.assertEqual(cmd[cmd.index('--max-context') + 1], '32K')
            self.assertEqual(cmd[cmd.index('--max-memory') + 1], '24G')
            self.assertTrue(cmd[cmd.index('--model-dir') + 1].endswith('UD-IQ4_XS-00001-of-00002.gguf'))
            self.assertLess(entry['jobs']['long']['max_tokens'], 32768 // 2)  # leaves room for the history
            self.assertIn('--language-only', cmd)  # images are untested under its memory cap

    def test_below_every_build_the_smallest_is_offered(self):
        self.assertEqual(llm_roster.splash_entry(ram_gb=24)['served_id'], 'unsloth/Qwen4-35B-A3B-GGUF:UD-IQ4_XS')

    def test_36_gb_runs_the_agent_model_and_32_gb_the_text_model(self):
        self.assertEqual(llm_roster.recommend(36, 'agent')['recommended'], 'mlx-community/Qwen3.6-35B-A3B-OptiQ-4bit')
        self.assertEqual(llm_roster.recommend(32, 'agent')['recommended'], 'mlx-community/Qwen3-8B-4bit')

