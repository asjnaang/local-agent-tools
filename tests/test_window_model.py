"""The window comes from the session's model when the log records it; the peak is only a fallback."""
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


class ModelWindowTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.claude = self.base / "claude"

    def session(self, name, contexts, model=None, branches=None, files=None):
        items = []
        for n, context in enumerate(contexts):
            message = {"id": f"{name}-{n}", "usage": {"input_tokens": context}, "content": [
                {"type": "tool_use", "id": f"{name}{n}", "name": "Read", "input": {"file_path": files[n] if files else f"/w/f{n}.py"}}]}
            if model:
                message["model"] = model
            record = {"type": "assistant", "cwd": "/w", "message": message}
            if branches:
                record["gitBranch"] = branches[n]
            items.append(record)
            items.append({"type": "user", "message": {"content": [
                {"type": "tool_result", "tool_use_id": f"{name}{n}", "content": "o" * 40}]}})
        write_jsonl(self.claude / f"proj/{name}.jsonl", items)

    def calls(self, name, steps):
        """steps: (context, tool, input) per request, so a test can mix Read, Write and Bash calls."""
        items = []
        for n, (context, tool, args) in enumerate(steps):
            items.append({"type": "assistant", "cwd": "/w", "message": {"id": f"{name}-{n}", "usage": {"input_tokens": context},
                          "content": [{"type": "tool_use", "id": f"{name}{n}", "name": tool, "input": args}]}})
            items.append({"type": "user", "message": {"content": [
                {"type": "tool_result", "tool_use_id": f"{name}{n}", "content": "o" * 40}]}})
        write_jsonl(self.claude / f"proj/{name}.jsonl", items)

    def ramp(self, n):
        return [25000 + 45000 * i // (n - 1) for i in range(n)]

    def restart(self, name, **env):
        run = subprocess.run([sys.executable, str(SCRIPT), "retro", "--harness", "claude", "--json",
                              "--claude-dir", str(self.claude), "--codex-dir", str(self.base / "x"),
                              "--grok-dir", str(self.base / "y"), "--session", name],
                             capture_output=True, text=True, env={**os.environ, **env})
        self.assertEqual(run.returncode, 0, run.stderr)
        return json.loads(run.stdout)["restart"]

    def test_a_1m_model_at_a_quarter_of_its_window_is_not_flagged_though_the_peak_fits_200k(self):
        self.session("big-quarter", [25000 + 225000 * i // 19 for i in range(20)], model="claude-opus-5")
        r = self.restart("big-quarter")   # peak 250K = 25% of 1M
        self.assertEqual((r["window"], r["window_source"], r["move"]), (1000000, "model", "stay"))

    def test_a_1m_model_recorded_small_is_not_treated_as_a_200k_window(self):
        self.session("big-small", [25000 + 125000 * i // 19 for i in range(20)], model="claude-sonnet-5")
        r = self.restart("big-small")     # peak 150K = 75% of 200K, 15% of 1M
        self.assertEqual((r["window"], r["move"]), (1000000, "stay"))

    def test_a_200k_model_at_60_percent_is_flagged(self):
        self.session("small-60", [25000 + 95000 * i // 19 for i in range(20)], model="claude-haiku-4-5-20251001")
        r = self.restart("small-60")
        self.assertEqual((r["window"], r["window_source"], r["move"]), (200000, "model", "compact"))

    def test_the_1m_suffix_and_an_unknown_model(self):
        self.session("suffix", [25000 + 125000 * i // 19 for i in range(20)], model="claude-opus-4-8[1m]")
        self.session("unknown", [25000 + 125000 * i // 19 for i in range(20)], model="some-other-model")
        self.assertEqual(self.restart("suffix")["window"], 1000000)
        r = self.restart("unknown")
        self.assertEqual((r["window"], r["window_source"]), (200000, "peak"))

    def test_a_declared_window_beats_the_model(self):
        self.session("declared", [25000 + 125000 * i // 19 for i in range(20)], model="claude-opus-5")
        r = self.restart("declared", AGENTIC_CONTEXT_WINDOW="200000")
        self.assertEqual((r["window"], r["window_source"]), (200000, "declared"))

    def test_a_new_branch_in_the_same_repo_is_a_phase_change(self):
        contexts = [25000 + 45000 * i // 11 for i in range(12)]
        self.session("branch", contexts, branches=["main"] * 6 + ["feature-x"] * 6)
        r = self.restart("branch")
        self.assertEqual((r["move"], r["from"], r["to"]), ("fresh", "main", "feature-x"))

    def test_returning_to_the_earlier_branch_is_not_a_phase_change(self):
        contexts = [25000 + 45000 * i // 17 for i in range(18)]
        self.session("back", contexts, branches=["main"] * 6 + ["feature-x"] * 6 + ["main"] * 6)
        self.assertEqual(self.restart("back")["move"], "stay")

    def test_a_new_topic_with_no_file_overlap_in_the_same_repo_is_a_phase_change(self):
        contexts = [25000 + 45000 * i // 11 for i in range(12)]
        self.session("topic", contexts, files=[f"/w/billing/b{i}.py" for i in range(6)]
                     + [f"/w/search/s{i}.py" for i in range(6)])
        r = self.restart("topic")
        self.assertEqual((r["move"], r["from"], r["to"], r["request"]), ("fresh", "billing", "search", 7))

    def test_a_later_topic_that_returns_to_earlier_files_is_not_a_phase_change(self):
        contexts = [25000 + 45000 * i // 17 for i in range(18)]
        files = ([f"/w/billing/b{i}.py" for i in range(6)] + [f"/w/search/s{i}.py" for i in range(6)]
                 + ["/w/billing/b1.py"] * 6)
        self.session("topic-back", contexts, files=files)
        self.assertEqual(self.restart("topic-back")["move"], "stay")

    def test_a_new_folder_in_the_same_files_of_one_module_is_not_a_topic(self):
        contexts = [25000 + 45000 * i // 11 for i in range(12)]
        self.session("same", contexts, files=[f"/w/billing/b{i}.py" for i in range(12)])
        self.assertEqual(self.restart("same")["move"], "stay")

    def test_writes_to_harness_scratch_or_temp_folders_are_not_a_new_topic(self):
        work = [("Read", {"file_path": f"/w/billing/b{i}.py"}) for i in range(6)]
        for scratch in ("/private/tmp/claude-501/-w/0ba1/scratchpad", "/tmp", "/var/folders/gn/xy/T/agentic-runs"):
            with self.subTest(scratch=scratch):
                name = "scratch" + str(abs(hash(scratch)))
                notes = [("Write", {"file_path": f"{scratch}/n{i}.md", "content": "x"}) for i in range(6)]
                self.calls(name, [(c, *step) for c, step in zip(self.ramp(12), work + notes)])
                self.assertEqual(self.restart(name)["move"], "stay")

    def test_writes_to_agent_state_under_home_are_not_a_new_topic(self):
        work = [("Read", {"file_path": f"/w/billing/b{i}.py"}) for i in range(6)]
        notes = [("Write", {"file_path": f"/h/.claude/projects/p/memory/m{i}.md", "content": "x"}) for i in range(6)]
        self.calls("state", [(c, *step) for c, step in zip(self.ramp(12), work + notes)])
        self.assertEqual(self.restart("state", HOME="/h")["move"], "stay")

    def hop_session(self, name, first, second):
        repo = self.base / name
        (repo / ".git").mkdir(parents=True)
        hops = [("Bash", {"command": f'cd "{repo}/{first}" && make part{i}'}) for i in range(6)]
        hops += [("Bash", {"command": f'cd "{repo}/{second}" && make part{i}'}) for i in range(6)]
        self.calls(name, [(c, *step) for c, step in zip(self.ramp(12), hops)])
        return self.restart(name)

    def test_a_cd_into_an_unexpanded_shell_variable_is_not_a_place(self):
        self.assertEqual(self.hop_session("var", "web", "$S/base")["move"], "stay")

    def test_a_cd_between_real_subfolders_of_the_repo_is_still_seen(self):
        r = self.hop_session("sub", "web", "search")
        self.assertEqual((r["move"], r["from"], r["to"]), ("fresh", "web", "search"))

    def test_writes_to_a_real_new_folder_still_count_after_scratch_is_ignored(self):
        work = [("Read", {"file_path": f"/w/billing/b{i}.py"}) for i in range(6)]
        other = [("Write", {"file_path": f"/w/search/s{i}.py", "content": "x"}) for i in range(6)]
        self.calls("real", [(c, *step) for c, step in zip(self.ramp(12), work + other)])
        r = self.restart("real")
        self.assertEqual((r["move"], r["from"], r["to"]), ("fresh", "billing", "search"))

    def test_a_cd_to_a_home_relative_path_resolves_under_home(self):
        repo = self.base / "home/app"
        (repo / ".git").mkdir(parents=True)
        hops = [("Bash", {"command": f"cd ~/app/web && make part{i}"}) for i in range(6)]
        hops += [("Bash", {"command": f"cd ~/app/search && make part{i}"}) for i in range(6)]
        self.calls("tilde", [(c, *step) for c, step in zip(self.ramp(12), hops)])
        r = self.restart("tilde", HOME=str(self.base / "home"))
        self.assertEqual((r["move"], r["from"], r["to"]), ("fresh", "web", "search"))


if __name__ == "__main__":
    unittest.main()
