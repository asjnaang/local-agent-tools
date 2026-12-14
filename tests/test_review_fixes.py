"""Review fixes: declared-window validation, minimum baseline, sidechains, quoted and read-only paths, look-backs."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "bin/agentic_usage.py"
sys.path.insert(0, str(ROOT / "bin"))
import agentic_usage as usage


class ReviewFixTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.claude = self.base / "claude"
        for name in ("app", "api"):
            (self.base / "code" / name / ".git").mkdir(parents=True)

    def session(self, name, steps):
        """steps: dicts with context, and optionally repo, command, sidechain, branch."""
        items = []
        for n, step in enumerate(steps):
            if "command" in step:
                tool, args = "Bash", {"command": step["command"]}
            else:
                tool, args = "Read", {"file_path": str(self.base / "code" / step.get("repo", "app") / f"src/f{n}.py")}
            record = {"type": "assistant", "cwd": str(self.base / "code/app"), "message": {
                "id": f"{name}-{n}", "usage": {"input_tokens": step["context"]},
                "content": [{"type": "tool_use", "id": f"{name}{n}", "name": tool, "input": args}]}}
            if step.get("model"):
                record["message"]["model"] = step["model"]
            if step.get("sidechain"):
                record["isSidechain"] = True
            items.append(record)
            items.append({"type": "user", "message": {"content": [
                {"type": "tool_result", "tool_use_id": f"{name}{n}", "content": "o" * 40}]}})
        path = self.claude / f"proj/{name}.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("\n".join(json.dumps(i) for i in items) + "\n")

    def retro(self, name, **env):
        clean = {k: v for k, v in os.environ.items() if not k.startswith("AGENTIC_CONTEXT_WINDOW")}
        run = subprocess.run([sys.executable, str(SCRIPT), "retro", "--harness", "claude", "--json",
                              "--claude-dir", str(self.claude), "--codex-dir", str(self.base / "x"),
                              "--grok-dir", str(self.base / "y"), "--session", name],
                             capture_output=True, text=True, env={**clean, **env})
        self.assertEqual(run.returncode, 0, run.stderr)
        return json.loads(run.stdout)["restart"], run.stderr

    def ramp(self, start, end, count, **extra):
        return [{"context": start + (end - start) * i // (count - 1), **extra} for i in range(count)]

    def test_declared_window_accepts_k_and_m_and_warns_on_bad_values(self):
        self.session("w", self.ramp(25000, 150000, 10))
        for value, window in (("200k", 200000), ("1m", 1000000), (" 300000 ", 300000)):
            restart, _ = self.retro("w", AGENTIC_CONTEXT_WINDOW=value)
            self.assertEqual((restart["window"], restart["window_source"]), (window, "declared"), value)
        for bad in ("abc", "0", "-5", "1", "200 k b"):
            restart, err = self.retro("w", AGENTIC_CONTEXT_WINDOW=bad)
            self.assertNotEqual(restart["window_source"], "declared", bad)
            self.assertIn("ignoring AGENTIC_CONTEXT_WINDOW", err, bad)

    def test_baseline_is_the_smallest_of_the_first_requests_not_a_resumed_first_one(self):
        steps = [{"context": 150000}] + self.ramp(20000, 40000, 5) + self.ramp(150000, 170000, 6, repo="api")
        self.session("resumed", steps)
        restart, _ = self.retro("resumed")
        self.assertEqual(restart["restart_estimate"], 24000)
        self.assertEqual(restart["move"], "fresh")

    def test_a_sidechain_record_is_not_the_current_context(self):
        self.session("side", self.ramp(25000, 150000, 8) + [{"context": 15000, "sidechain": True}])
        restart, _ = self.retro("side")
        self.assertEqual(restart["context_now"], 150000)

    def test_a_sidechain_model_does_not_widen_the_main_window(self):
        main = self.ramp(25000, 150000, 8, model="claude-sonnet-4-5")
        self.session("mixed", main + [{"context": 15000, "sidechain": True, "model": "claude-opus-5-5"}])
        restart, _ = self.retro("mixed")
        self.assertEqual((restart["window"], restart["window_source"]), (200000, "model"))

    def test_a_quoted_path_with_a_space_is_seen(self):
        spaced = self.base / "code" / "my repo"
        (spaced / ".git").mkdir(parents=True)
        steps = self.ramp(25000, 40000, 6) + [
            {"context": 45000 + 4000 * i, "command": f'cat "{spaced}/f{i}.py"'} for i in range(6)]
        self.session("quoted", steps)
        restart, _ = self.retro("quoted")
        self.assertEqual((restart["move"], restart["to"]), ("fresh", "my repo"))

    def test_read_only_rg_in_another_repo_is_not_a_new_phase(self):
        other = self.base / "code" / "api"
        steps = self.ramp(25000, 60000, 8) + [
            {"context": 62000 + 1000 * i, "command": f"rg -n foo {other}/src"} for i in range(3)]
        self.session("rg", steps)
        restart, _ = self.retro("rg")
        self.assertEqual(restart["move"], "stay")

    def test_one_look_back_read_does_not_hide_the_switch(self):
        steps = self.ramp(25000, 40000, 5) + self.ramp(42000, 50000, 5, repo="api")
        steps += [{"context": 52000}] + self.ramp(54000, 80000, 20, repo="api")
        self.session("lookback", steps)
        restart, _ = self.retro("lookback")
        self.assertEqual((restart["move"], restart["to"]), ("fresh", "api"))

    def test_phase_check_unavailable_when_no_path_resolves(self):
        self.session("nowhere", [{"context": 25000 + 1000 * i, "command": "echo hi"} for i in range(6)])
        restart, _ = self.retro("nowhere")
        self.assertEqual(restart["phase_check"], "unavailable")


if __name__ == "__main__":
    unittest.main()
