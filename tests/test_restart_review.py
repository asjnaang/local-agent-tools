"""Failing tests from review: the restart window must come from what the session records, not only its peak."""
import json, os, subprocess, sys, tempfile, unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "bin" / "agentic_usage.py"


def codex_restart(base, contexts, window):
    repo = base / "work" / "app"
    (repo / ".git").mkdir(parents=True)
    items = [{"type": "session_meta", "payload": {"id": "s", "timestamp": "2026-11-20T00:00:00Z", "cwd": str(repo)}}]
    for n, size in enumerate(contexts):
        items += [{"type": "response_item", "payload": {"type": "function_call", "name": "shell", "call_id": f"c{n}",
                   "arguments": json.dumps({"command": ["cat", str(repo / f"f{n}.py")]})}},
                  {"type": "response_item", "payload": {"type": "function_call_output", "call_id": f"c{n}", "output": "ok"}},
                  {"type": "event_msg", "payload": {"type": "token_count", "info": {
                      "last_token_usage": {"input_tokens": size}, "model_context_window": window}}}]
    log = base / "codex" / "r.jsonl"
    log.parent.mkdir(parents=True)
    log.write_text("".join(json.dumps(i) + "\n" for i in items))
    env = {k: v for k, v in os.environ.items() if k != "AGENTIC_CONTEXT_WINDOW"}
    env["AGENTIC_USAGE_DIR"] = str(base / "store")
    out = subprocess.run([sys.executable, str(SCRIPT), "retro", "--json", "--harness", "codex", "--codex-dir",
                          str(log.parent), "--claude-dir", str(base / "n"), "--grok-dir", str(base / "n"),
                          "--session", str(log)], capture_output=True, text=True, env=env, check=True)
    return json.loads(out.stdout)["restart"]


class RecordedWindowTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_codex_session_near_its_recorded_window_is_told_to_compact(self):
        restart = codex_restart(self.base, [25000, 120000, 230000], 258400)  # 89% of the real window
        self.assertEqual((restart["window"], restart["move"]), (258400, "compact"))

    def test_codex_session_at_half_its_recorded_window_stays(self):
        restart = codex_restart(self.base, [25000, 100000, 140000], 258400)  # 54%
        self.assertEqual((restart["window"], restart["move"]), (258400, "stay"))


if __name__ == "__main__":
    unittest.main()
