"""Restart advice from Codex and Grok logs: relative paths, unknown costs and recorded windows."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SCRIPT = Path(__file__).resolve().parents[1] / "bin/agentic_usage.py"


def write_jsonl(path, items):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(json.dumps(i) for i in items) + "\n")


class HarnessRestartTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.repo = self.base / "repo"
        (self.repo / ".git").mkdir(parents=True)

    def codex(self, name, contexts, patches, window=None):
        """One request per patch; each patch edits one file named relative to the session folder."""
        items = [{"type": "session_meta", "payload": {"id": name, "cwd": str(self.repo), "timestamp": "2026-11-20T00:00:00Z",
                                                      "git": {"branch": "main"}}}]
        for n, (context, path) in enumerate(zip(contexts, patches)):
            info = {"last_token_usage": {"input_tokens": context}}
            if window:
                info["model_context_window"] = window
            items.append({"type": "event_msg", "payload": {"type": "token_count", "info": info}})
            patch = f"*** Begin Patch\n*** Update File: {path}\n@@\n-a\n+b\n*** End Patch\n"
            items.append({"type": "response_item", "payload": {"type": "custom_tool_call", "call_id": f"c{n}",
                                                               "name": "apply_patch", "input": patch}})
            items.append({"type": "response_item", "payload": {"type": "custom_tool_call_output", "call_id": f"c{n}",
                                                               "output": "Success"}})
        write_jsonl(self.base / f"codex/2026/11/20/{name}.jsonl", items)

    def grok(self, name, paths):
        folder = self.base / "grok" / str(self.repo).replace("/", "%2F") / name
        items = []
        for n, path in enumerate(paths):
            items.append({"type": "assistant", "tool_calls": [{"id": f"g{n}", "function": {
                "name": "edit_file", "arguments": json.dumps({"path": path, "content": "x"})}}]})
            items.append({"type": "tool_result", "tool_call_id": f"g{n}", "content": "ok"})
        write_jsonl(folder / "chat_history.jsonl", items)

    def retro(self, harness, name, **env):
        run = subprocess.run([sys.executable, str(SCRIPT), "retro", "--harness", harness, "--json",
                              "--claude-dir", str(self.base / "x"), "--codex-dir", str(self.base / "codex"),
                              "--grok-dir", str(self.base / "grok"), "--session", name],
                             capture_output=True, text=True, env={**os.environ, **env})
        self.assertEqual(run.returncode, 0, run.stderr)
        return json.loads(run.stdout)

    def ramp(self, n, top=70000):
        return [25000 + (top - 25000) * i // (n - 1) for i in range(n)]

    def test_codex_relative_patch_paths_show_a_change_of_work(self):
        self.codex("moved", self.ramp(12), [f"billing/b{i}.py" for i in range(6)] + [f"search/s{i}.py" for i in range(6)])
        r = self.retro("codex", "moved")["restart"]
        self.assertEqual((r["move"], r["from"], r["to"]), ("fresh", "billing", "search"))

    def test_codex_relative_patches_in_one_folder_stay(self):
        self.codex("same", self.ramp(12), [f"billing/b{i}.py" for i in range(12)])
        self.assertEqual(self.retro("codex", "same")["restart"]["move"], "stay")

    def test_a_phase_change_with_no_context_sizes_is_reported_with_an_unknown_cost(self):
        repo = str(self.repo)
        self.grok("g1", [f"{repo}/billing/b{i}.py" for i in range(6)] + [f"{repo}/search/s{i}.py" for i in range(6)])
        out = self.retro("grok", "g1")
        self.assertEqual(out["restart"]["move"], "stay")
        rows = [f for f in out["findings"] if f["finding"] == "context_restart"]
        self.assertEqual(len(rows), 1)
        self.assertIn("unknown", rows[0]["examples"][0])

    def test_one_topic_with_no_context_sizes_reports_nothing(self):
        self.grok("g2", [f"{self.repo}/billing/b{i}.py" for i in range(12)])
        out = self.retro("grok", "g2")
        self.assertFalse([f for f in out["findings"] if f["finding"] == "context_restart"])

    def test_a_small_saving_is_not_described_as_missing_sizes(self):
        self.codex("small", [30000] * 12, [f"billing/b{i}.py" for i in range(6)] + [f"search/s{i}.py" for i in range(6)])
        r = self.retro("codex", "small")["restart"]
        self.assertEqual(r["move"], "stay")
        self.assertNotIn("no context sizes", r["reason"])

    def test_a_recorded_window_wins_over_the_current_setting(self):
        self.codex("win", self.ramp(12, top=230000), [f"billing/b{i}.py" for i in range(12)], window=258400)
        r = self.retro("codex", "win", AGENTIC_CONTEXT_WINDOW="1m")["restart"]
        self.assertEqual((r["window"], r["window_source"], r["move"]), (258400, "recorded", "compact"))


if __name__ == "__main__":
    unittest.main()
