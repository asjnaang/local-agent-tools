"""computer-use CLI: doctor, trial-dir, connect plan, no second MCP."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "computer-use" / "cli.py"


class ComputerUseCliTests(unittest.TestCase):
    def run_cli(self, *args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run([sys.executable, str(CLI), *args], cwd=ROOT, text=True, capture_output=True)

    def test_package_layout_is_visible(self):
        self.assertTrue((ROOT / "computer-use" / "cli.py").is_file())
        self.assertTrue((ROOT / "computer-use" / "README.md").is_file())
        self.assertTrue((ROOT / "computer-use" / "trials").is_dir())
        self.assertTrue((ROOT / "skills/computer-use/SKILL.md").is_file())
        self.assertTrue((ROOT / "skills/local-agent-tools/references/computer-use.md").is_file())
        skill = (ROOT / "skills/computer-use/SKILL.md").read_text()
        self.assertIn("cua-driver", skill)
        self.assertIn("computer-use/cli.py", skill)

    def test_doctor_json(self):
        proc = self.run_cli("doctor")
        payload = json.loads(proc.stdout)
        self.assertEqual(payload["schema"], "computer-use-doctor/v1")
        self.assertFalse(payload["second_mcp"])
        self.assertEqual(payload["trials"], str(ROOT / "computer-use" / "trials"))
        self.assertTrue(payload["skill"].endswith("skills/computer-use/SKILL.md"))

    def test_trial_dir_creates_folder(self):
        proc = self.run_cli("trial-dir")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        payload = json.loads(proc.stdout)
        self.assertTrue(Path(payload["trials"]).is_dir())

    def test_wait_unlock_timeout_zero(self):
        proc = self.run_cli("wait-unlock", "--timeout", "0")
        self.assertEqual(proc.returncode, 2, proc.stderr)
        payload = json.loads(proc.stdout)
        self.assertEqual(payload["schema"], "computer-use-wait-unlock/v1")
        self.assertFalse(payload["unlocked"])
        self.assertEqual(payload["reason"], "timeout")

    def test_connect_plan_does_not_write(self):
        proc = self.run_cli("connect", "--client", "grok")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        payload = json.loads(proc.stdout)
        self.assertFalse(payload["apply"])
        self.assertFalse(payload["second_mcp"])
        self.assertEqual(payload["clients"], ["grok"])

    def test_connect_without_a_client(self):
        for agents in ([], ["codex"], ["claude", "codex", "grok"]):
            with self.subTest(agents=agents), tempfile.TemporaryDirectory() as home:
                for name in agents:
                    (Path(home) / f".{name}").mkdir()
                before = sorted(p.name for p in Path(home).rglob("*"))
                run = lambda *args: subprocess.run([sys.executable, str(CLI), "connect", *args], text=True,
                                                   capture_output=True, env={**os.environ, "HOME": home})
                plan = run()
                self.assertEqual(plan.returncode, 0, plan.stderr)
                self.assertEqual(json.loads(plan.stdout)["clients"], agents)
                applied = run("--apply")
                self.assertEqual(applied.returncode, 2)
                self.assertIn("--client", applied.stderr)
                self.assertEqual(sorted(p.name for p in Path(home).rglob("*")), before)


if __name__ == "__main__":
    unittest.main()
