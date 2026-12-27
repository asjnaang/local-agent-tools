"""Check usage aggregation from fixture Claude and Codex logs."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SCRIPT = Path(__file__).resolve().parents[1] / "bin/agentic_usage.py"
SECRET = "private prompt text"


def write_jsonl(path, items):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(json.dumps(i) if isinstance(i, dict) else i for i in items) + "\n")


class UsageTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        base = Path(temp.name)
        self.claude, self.codex, self.grok = base / "claude", base / "codex", base / "grok"
        session = self.grok / "%2Fw%2Fgrok" / "g1"
        session.mkdir(parents=True)
        (session / "usage.json").write_text(json.dumps({"session": {
            "inputTokens": 500, "cachedReadTokens": 200, "outputTokens": 40, "modelCalls": 3,
            "primaryModelId": "grok-x"}}))
        (session / "summary.json").write_text(json.dumps({"created_at": "2026-11-18T00:00:00Z"}))
        write_jsonl(session / "chat_history.jsonl", [
            {"type": "assistant", "content": SECRET, "tool_calls": [
                {"id": "t1", "function": {"name": "read_file", "arguments": "{\"target_file\": \"a\"}"}}]},
            {"type": "tool_result", "tool_call_id": "t1", "content": "x" * 400},
            {"type": "assistant", "content": "done"}])

        def assistant(mid, out, stamp="2026-11-19T10:00:00Z", cwd="/w/app"):
            return {"type": "assistant", "sessionId": "s1", "timestamp": stamp, "cwd": cwd,
                    "message": {"id": mid, "model": "claude-x", "content": SECRET,
                                "usage": {"input_tokens": 10, "cache_read_input_tokens": 100,
                                          "cache_creation_input_tokens": 5, "output_tokens": out}}}
        write_jsonl(self.claude / "proj/s1.jsonl", [
            {"type": "user", "message": {"content": SECRET}},
            assistant("m1", 1), assistant("m1", 7),  # streamed duplicate; last wins
            "not json", assistant("m2", 3)])
        write_jsonl(self.claude / "proj/s1/subagents/a.jsonl", [assistant("m3", 2)])
        write_jsonl(self.codex / "2026/11/01/rollout.jsonl", [
            {"type": "session_meta", "payload": {"id": "c1", "cwd": "/w/other",
                                                 "timestamp": "2026-11-01T09:00:00Z"}},
            {"type": "turn_context", "payload": {"model": "gpt-x", "effort": "low"}},
            {"type": "event_msg", "payload": {"type": "token_count", "info": {"total_token_usage": {
                "input_tokens": 50, "cached_input_tokens": 20, "output_tokens": 4}}}},
            {"type": "event_msg", "payload": {"type": "token_count", "info": {"total_token_usage": {
                "input_tokens": 90, "cached_input_tokens": 60, "output_tokens": 9}}}}])

    def run_usage(self, *extra, command="summary"):
        result = subprocess.run(
            [sys.executable, str(SCRIPT), command, "--claude-dir", str(self.claude),
             "--codex-dir", str(self.codex), "--grok-dir", str(self.grok), *extra],
            capture_output=True, text=True, check=True)
        self.assertNotIn(SECRET, result.stdout + result.stderr)
        return result.stdout

    def test_aggregates_dedupes_streamed_messages_and_includes_subagents(self):
        data = json.loads(self.run_usage("--json", "--sessions", "5"))["harnesses"]
        self.assertEqual(data["claude"]["sessions"], 1)
        self.assertEqual(data["claude"]["turns"]["total"], 3)
        self.assertEqual(data["claude"]["output"]["total"], 12)
        self.assertEqual(data["claude"]["input"]["total"], 30)
        self.assertEqual(data["codex"]["input"]["total"], 30)  # uncached = 90 - 60
        self.assertEqual(data["codex"]["cache_read"]["total"], 60)
        self.assertEqual(data["codex"]["output"]["total"], 9)

    def test_filters_by_date_and_directory(self):
        since = json.loads(self.run_usage("--json", "--since", "2026-11-10"))["harnesses"]
        self.assertEqual(list(since), ["claude", "grok"])
        scoped = json.loads(self.run_usage("--json", "--cwd", "/w/other"))["harnesses"]
        self.assertEqual(list(scoped), ["codex"])

    def test_text_output_and_empty_match(self):
        self.assertIn("claude", self.run_usage())
        self.assertIn("No sessions matched", self.run_usage("--since", "2027-01-01"))


class ToolAttributionTests(unittest.TestCase):
    def setUp(self):
        UsageTests.setUp(self)
        wrapped = 'text(await tools.exec_command({cmd:"cd /w && sed -n 1,80p big.py"}))'
        write_jsonl(self.codex / "2026/11/02/rollout-tools.jsonl", [
            {"type": "session_meta", "payload": {"cwd": "/w/tools", "timestamp": "2026-11-02T00:00:00Z"}},
            {"type": "response_item", "payload": {"type": "custom_tool_call", "call_id": "c1",
                                                  "name": "exec", "input": wrapped}},
            {"type": "response_item", "payload": {"type": "custom_tool_call_output", "call_id": "c1",
                                                  "output": "y" * 4000}},
            *[{"type": "event_msg", "payload": {"type": "token_count"}}] * 3,
            {"type": "compacted", "payload": {}},
            *[{"type": "event_msg", "payload": {"type": "token_count"}}] * 5,
            {"type": "response_item", "payload": {"type": "custom_tool_call", "call_id": "c2",
                                                  "name": "exec",
                                                  "input": 'tools.view_image({path:"/tmp/a.png"})'}},
            {"type": "response_item", "payload": {"type": "custom_tool_call_output", "call_id": "c2",
                                                  "output": "data:image/png;base64,AAAA"}},
            {"type": "event_msg", "payload": {"type": "token_count"}}])
        write_jsonl(self.claude / "proj/tools.jsonl", [
            {"type": "assistant", "cwd": "/w/app", "timestamp": "2026-11-19T00:00:00Z",
             "message": {"id": "a1", "content": [{"type": "tool_use", "id": "u1", "name": "Bash",
                                                  "input": {"command": "git status --short"}}]}},
            {"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "u1",
                                                      "content": "z" * 800}]}},
            {"type": "assistant", "message": {"id": "a2", "content": []}}])

    run_usage = UsageTests.run_usage

    def test_ranks_commands_and_stops_rereads_at_compaction(self):
        rows = {r["kind"]: r for r in json.loads(self.run_usage("--json", command="tools"))["rows"]}
        self.assertEqual(rows["sed"]["emitted"], 1000)           # 4000 chars / 4
        self.assertEqual(rows["sed"]["reread"], 1000 * 3)         # re-sent until compaction
        self.assertEqual(rows["view_image"]["emitted"], 1500)     # images use a fixed estimate
        self.assertEqual(rows["git status"]["reread"], 200 * 1)   # re-sent in the one later request
        self.assertEqual(rows["read_file"]["calls"], 1)           # Grok tool calls

    def test_repeats_finds_jobs_redone_across_sessions_and_skips_ad_hoc(self):
        import importlib.util
        from unittest.mock import patch
        spec = importlib.util.spec_from_file_location("agent_usage_r", SCRIPT)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)

        def session(n):
            cmds = [f"adb -s emulator-{n} shell dumpsys activity | rg Resumed",
                    f"adb -s emulator-{n} shell dumpsys activity | rg Resumed",
                    "python3 - <<'EOF'\nprint(1)\nEOF", "agentic-run -- make"]
            events = [module.event(i, "Bash", {"command": c}, "out") for i, c in enumerate(cmds)]
            for e in events:
                e["reread"] = e["tokens"]
            return {"harness": "claude", "id": str(n), "events": events}
        with patch.object(module, "tool_sessions", lambda args, cwd: [session(5554), session(5556)]):
            report = module.repeats_report(None, None)
        self.assertEqual([r["pattern"] for r in report["commands"]],
                         ["adb -s emulator-N shell dumpsys activity | rg Resumed"])
        self.assertEqual(report["commands"][0]["sessions"], 2)

    def test_command_names_ignore_wrappers_and_mentions(self):
        sys.path.insert(0, str(SCRIPT.parent))
        import importlib.util
        spec = importlib.util.spec_from_file_location("agent_usage", SCRIPT)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        command = "sed -n '10,20p' sample.py"
        wrapped = 'tools.exec_command({cmd:"' + command + '"})'
        self.assertEqual(module.describe("exec", wrapped), ("sed", command))
        for wrapper, expected in [
            ('tools.exec_command({cmd:"rg needle', ('rg', 'rg needle')),
            (r'tools.exec_command({cmd:"cd x\nrg foo"})', ('rg', 'cd x\nrg foo')),
            (r'tools.exec_command({cmd:"rg \"two words\" file"})', ('rg', 'rg "two words" file')),
            (r'tools.exec_command({cmd:"rg a\\nb file"})', ('rg', r'rg a\nb file')),
        ]:
            with self.subTest(wrapper=wrapper):
                self.assertEqual(module.describe('exec', wrapper), expected)
        kind = module.command_kind
        self.assertEqual(kind("Bash", {"command": "f=$(ls -t x | head -1); jq . $f"}), "ls")
        self.assertEqual(kind("Bash", {"command": "for f in a b; do cat $f; done"}), "cat")
        self.assertEqual(kind("Bash", {"command": "python3 - <<'EOF'\n# view_image\nEOF"}), "python3")

    def test_grok_summary_and_filters(self):
        data = json.loads(self.run_usage("--json", "--harness", "grok"))["harnesses"]["grok"]
        self.assertEqual((data["input"]["total"], data["cache_read"]["total"]), (300, 200))
        tools = json.loads(self.run_usage("--json", "--cwd", "/w/tools", command="tools"))
        self.assertEqual({r["kind"] for r in tools["rows"]}, {"sed", "view_image"})


if __name__ == "__main__":
    unittest.main()


class RetroTests(unittest.TestCase):
    """retro must name avoidable patterns without leaking content, and compare runs."""

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.claude = self.base / "claude"
        self.store = self.base / "store"

    def session(self, name, cwd="/w/retro", calls=None, one_request=False):
        calls = calls or [("Bash", {"command": "cat big_module.py"}, "x" * 8000),
                 ("Read", {"file_path": "/w/retro/notes.md"}, "n" * 400),
                 ("Read", {"file_path": "/w/retro/notes.md"}, "n" * 400),
                 ("Read", {"file_path": "/w/retro/notes.md"}, "n" * 400),
                 ("Bash", {"command": "python3 -m pytest tests"}, "t" * 4000),
                 ("WebFetch", {"url": "https://example.invalid/docs"}, "w" * 24000),
                 ("Bash", {"command": "ls -la /private"}, "Operation not permitted"),
                 ("Bash", {"command": "ls -la /private"}, "Operation not permitted"),
                 ("Bash", {"command": "ls -la /private"}, "Operation not permitted"),
                 ("Bash", {"command": "agentic-code symbol parse src"}, "y" * 24000)]
        items = []
        for number, (tool, arguments, output, *secs) in enumerate(calls):
            items.append({"type": "assistant", "cwd": cwd, "timestamp": "2026-11-20T00:00:00Z",
                          "message": {"id": f"{name}-0" if one_request else f"{name}-{number}", "usage": {"input_tokens": 10},
                                      "content": [{"type": "text", "text": SECRET},
                                                  {"type": "tool_use", "id": f"{name}{number}",
                                                   "name": tool, "input": arguments}]}})
            items.append({"type": "user", "timestamp": f"2026-11-20T00:{(secs or [0])[0] // 60:02d}:{(secs or [0])[0] % 60:02d}Z",
                          "message": {"content": [
                {"type": "tool_result", "tool_use_id": f"{name}{number}", "content": output}]}})
        items.append({"type": "assistant", "message": {"id": f"{name}-end", "content": []}})
        write_jsonl(self.claude / f"proj/{name}.jsonl", items)

    def retro(self, *extra):
        env = {**os.environ, "AGENTIC_USAGE_DIR": str(self.store), "AGENTIC_STATE_DIR": str(self.store)}
        result = subprocess.run([sys.executable, str(SCRIPT), "retro", "--harness", "claude",
                                 "--claude-dir", str(self.claude), "--codex-dir", str(self.base / "x"),
                                 "--grok-dir", str(self.base / "y"), *extra],
                                capture_output=True, text=True, env=env)
        self.assertNotIn(SECRET, result.stdout + result.stderr)
        return result

    def test_names_avoidable_patterns_and_ignores_local_tools(self):
        self.session("s1")
        data = json.loads(self.retro("--json").stdout)
        names = {f["finding"] for f in data["findings"]}
        self.assertTrue({"whole_file_reads", "repeated_reads", "raw_test_build", "web_pages",
                         "large_outputs", "retries", "sandbox_denials"} <= names, names)
        whole = next(f for f in data["findings"] if f["finding"] == "whole_file_reads")
        self.assertEqual(whole["examples"], ["big_module.py"])
        large = next(f for f in data["findings"] if f["finding"] == "large_outputs")
        self.assertNotIn("agentic-code", large["examples"])  # local tool output is not a mistake
        self.assertEqual(data["wins"], [])  # nothing measurable was saved: no praise
        self.assertEqual(data["local_tools"], {"agentic-code": 1})

    def test_names_media_and_local_model_mistakes(self):
        calls = [("Bash", {"command": "adb -s emulator-5554 exec-out screencap -p > /w/a.png"}, ""),
                 ("Read", {"file_path": "/w/a.png"}, [{"type": "image", "source": {"data": "A" * 9000}}]),
                 ("Bash", {"command": "agentic-media text /w/b.png"}, "Sign in"),
                 ("Read", {"file_path": "/w/b.png"}, [{"type": "image", "source": {"data": "A" * 9000}}]),
                 ("Bash", {"command": "ffmpeg -i rec.mp4 -vf fps=1 f%03d.png"}, ""),
                 ("Bash", {"command": "pdftotext timeline.pdf -"}, "p" * 100),
                 ("Bash", {"command": "python3 -m mlx_lm.generate --model m --prompt hi"}, ""),
                 ("Bash", {"command": "agentic-llm doctor"}, "{}"),
                 ("Bash", {"command": "agentic-llm doctor"}, "{}"),
                 ("Bash", {"command": "agentic-llm eyes start"}, "No Metal device available"),
                 ("Bash", {"command": "agentic-llm eyes start"}, "{}")]
        self.session("m1", calls=calls)
        data = json.loads(self.retro("--json").stdout)
        found = {f["finding"]: f for f in data["findings"]}
        self.assertTrue({"images", "raw_device_capture", "raw_video", "raw_pdf", "duplicate_model",
                         "repeated_doctor", "local_tool_errors", "eyes_left_running"} <= set(found), set(found))
        self.assertEqual(found["images"]["examples"], ["a.png"])  # b.png was OCR'd first: not a mistake
        self.assertEqual(found["local_tool_errors"]["examples"], ["agentic-llm eyes start: sandbox_gpu"])
        self.assertLess(found["images"]["tokens"], 1600)  # an image, not its base64 length

    def test_retro_flags_raw_ocr_except_the_documented_second_readings(self):
        skills = SCRIPT.parents[1] / "skills"
        image_doc = (skills / "image-efficient/SKILL.md").read_text()
        crop = next(part for part in image_doc.split("`") if part.startswith("tesseract "))
        table_doc = (skills / "local-agent-tools/references/scanned-tables.md").read_text()
        table = table_doc.split("```sh\n", 1)[1].split("\n```", 1)[0]
        self.session("ocr", calls=[("Bash", {"command": command}, "") for command in
                                  (crop, table, "tesseract whole.png stdout",
                                   'python3 -m mlx_vlm.generate --model other --image page.png')])
        found = {row["finding"]: row for row in json.loads(self.retro("--json").stdout)["findings"]}
        self.assertEqual(found["raw_ocr"]["count"], 1)
        self.assertEqual(found["duplicate_model"]["count"], 1)

    def test_save_records_history_and_next_retro_compares(self):
        self.session("s1")
        self.assertEqual(self.retro("--save").returncode, 0)
        os.utime(self.claude / "proj/s1.jsonl", (1, 1))  # make the next session the latest
        self.session("s2")
        text = self.retro().stdout
        self.assertIn("previous retro", text)
        self.assertIn("fix:", text)
        self.assertEqual(len((self.store / "retros.jsonl").read_text().splitlines()), 1)

    def test_unwritable_history_still_prints_report(self):
        self.session("s1")
        self.store.mkdir()
        self.store.chmod(0o500)  # like a sandbox that cannot write the history folder
        self.addCleanup(self.store.chmod, 0o700)
        result = self.retro("--save")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("fix:", result.stdout)

    def test_missing_session_fails_clearly(self):
        result = self.retro("--session", "nope")
        self.assertEqual(result.returncode, 1)
        self.assertIn("No matching session", result.stderr)

    def test_names_only_large_measured_wins(self):
        cwd = self.base / "work"
        cwd.mkdir()
        for name, size in (("big.py", 120000), ("small.py", 8000), ("undone.py", 120000)):
            (cwd / name).write_text("x" * size)
        (cwd / "run.log").write_text("l" * 120000)
        (cwd / "doc.pdf").write_bytes(b"%PDF-1.4\n" + b"1 0 obj << /Type /Page >> endobj\n" * 20
                                      + b"2 0 obj << /Type /Pages >> endobj\n")
        calls = [("Bash", {"command": f"cd {cwd} && agentic-code outline big.py"}, "o" * 400),
                 ("Read", {"file_path": f"{cwd}/big.py", "offset": 10, "limit": 40}, "r" * 800),
                 ("Read", {"file_path": f"{cwd}/small.py", "offset": 1, "limit": 10}, "s" * 100),
                 ("Read", {"file_path": f"{cwd}/undone.py", "offset": 1, "limit": 10}, "u" * 100),
                 ("Read", {"file_path": f"{cwd}/undone.py"}, "u" * 120000),  # read whole anyway
                 ("Bash", {"command": "agentic-run -- make test"}, f"PASS exit=0 1.0s lines=900 log={cwd}/run.log"),
                 ("Bash", {"command": "agentic-media search doc.pdf 'refund'"}, "p" * 2000)]
        calls += [("Bash", {"command": f"agentic-media text shot{n}.png"}, "Sign in") for n in range(3)]
        self.session("w1", cwd=str(cwd), calls=calls)
        data = json.loads(self.retro("--json").stdout)
        wins = {row["win"]: row for row in data["wins"]}
        self.assertEqual(set(wins), {"targeted_reads", "run_logs", "pdf_pages"})  # 3 images: too small
        self.assertEqual(wins["targeted_reads"]["examples"], ["big.py"])
        self.assertEqual(wins["targeted_reads"]["saved"], 30000 - 100 - 200)
        self.assertEqual(wins["pdf_pages"]["saved"], 20 * 1500 - 500)
        self.assertGreater(wins["run_logs"]["saved"], 29000)
        self.assertEqual([r["win"] for r in data["wins"]], ["run_logs", "targeted_reads", "pdf_pages"])  # largest first
        text = self.retro("--save").stdout
        self.assertIn("worked well", text)
        self.assertIn("keep:", text)
        saved = json.loads((self.store / "retros.jsonl").read_text().splitlines()[-1])
        self.assertEqual(sorted(saved["wins"]), ["pdf_pages", "run_logs", "targeted_reads"])


    def test_costs_blame_only_the_tool_itself(self):
        """Traps that look like local-tool harm but are not: a denied permission, a test that failed
        under agentic-run, a slow test run, and a search whose output merely quotes a tool error."""
        cwd = self.base / "work"
        cwd.mkdir()
        (cwd / "big.py").write_text("x" * 120000)
        (cwd / "shot.png").write_bytes(b"\x89PNG")
        self.session("ok", cwd=str(cwd), calls=[
            ("Bash", {"command": "agentic-media text shot.png"}, "Permission for this command was denied"),
            ("Bash", {"command": "agentic-run -- make test"}, f"FAILED exit=1 0.1s lines=4 log={cwd}/run.log"),
            ("Bash", {"command": "agentic-run -- python3 -m pytest"}, "ok exit=0 300.0s lines=9", 300),
            ("Bash", {"command": 'rg -n "command not found: agentic-run" bin'},
             "zsh: command not found: agentic-run --"),
            ("Bash", {"command": "./install.sh --llm && agentic-llm status"}, "install_rc=0 No vision model yet"),
            ("Bash", {"command": f"cd {cwd} && agentic-code outline big.py"}, "o" * 400, 2)])
        data = json.loads(self.retro("--json").stdout)
        self.assertEqual(data["costs"], [])
        self.assertEqual(data["net"]["verdict"], "net_positive")
        self.assertNotIn("cost the session", self.retro().stdout)

    def test_costs_name_measured_harm_as_plainly_as_wins(self):
        cwd = self.base / "work"
        cwd.mkdir()
        (cwd / "shot.png").write_bytes(b"\x89PNG")
        (cwd / "photo.png").write_bytes(b"\x89PNG")
        (cwd / "small.py").write_text("s" * 400)
        self.session("bad", cwd=str(cwd), calls=[
            ("Bash", {"command": "agentic-run -- make"}, "zsh: command not found: agentic-run"),
            ("Bash", {"command": "agentic-llm eyes look a.png"},
             '{"error": "the vision model needs about 19 GB; 18 GB is available"}', 5),
            ("Bash", {"command": f"cd {cwd} && agentic-media text shot.png"}, '{"elapsed_ms": 20000, "text": "' + "t" * 1970 + '"}'),
            ("Read", {"file_path": f"{cwd}/shot.png"}, "image"),
            ("Bash", {"command": f"cd {cwd} && agentic-code outline small.py"}, "o" * 2000),
            ("Bash", {"command": f"cd {cwd} && agentic-media look photo.png"}, '{"elapsed_s": 90, "a": "cat"}')])
        data = json.loads(self.retro("--json").stdout)
        found = {row["cost"]: row for row in data["costs"]}
        self.assertEqual(set(found), {"tool_unavailable", "local_runtime_refused", "redone_raw",
                                      "costlier_than_raw", "slow_for_little"})
        self.assertEqual(found["redone_raw"]["examples"], ["shot.png"])
        self.assertEqual(found["costlier_than_raw"]["tokens"], 500 - 100)
        self.assertEqual(data["net"]["saved"], 1500 - 7)  # the slow look still kept the image out
        self.assertEqual(data["net"]["verdict"], "mixed")  # fewer tokens, but two minutes lost
        self.assertEqual(data["net"]["lost_secs"], 110)  # tool-reported time only
        text = self.retro("--save").stdout
        self.assertIn("cost the session", text)
        self.assertIn("-> mixed", text)
        saved = json.loads((self.store / "retros.jsonl").read_text().splitlines()[-1])
        self.assertEqual(saved["net"]["verdict"], "mixed")
        self.session("worse", cwd=str(cwd), calls=[
            ("Bash", {"command": f"cd {cwd} && agentic-media text shot.png"}, "t" * 2000),
            ("Read", {"file_path": f"{cwd}/shot.png"}, "image")])
        self.assertEqual(json.loads(self.retro("--json", "--session", "worse").stdout)["net"]["verdict"],
                         "net_negative")

    def test_costs_read_bash_errors_and_ignore_permission_waits(self):
        """bash words a missing command differently from zsh; a permission prompt's wait is not the
        tool's time."""
        cwd = self.base / "work"
        cwd.mkdir()
        (cwd / "shot.png").write_bytes(b"\x89PNG")
        self.session("bash", cwd=str(cwd), calls=[
            ("Bash", {"command": "agentic-run -- make"}, "bash: agentic-run: command not found"),
            ("Bash", {"command": f"cd {cwd} && agentic-media look shot.png"}, "a cat", 300)])
        found = {row["cost"] for row in json.loads(self.retro("--json", "--session", "bash").stdout)["costs"]}
        self.assertEqual(found, {"tool_unavailable"})

    def test_a_raw_read_before_the_local_step_in_one_request_is_not_a_redo(self):
        cwd = self.base / "work"
        cwd.mkdir()
        (cwd / "shot.png").write_bytes(b"\x89PNG")
        self.session("parallel", cwd=str(cwd), one_request=True, calls=[
            ("Read", {"file_path": f"{cwd}/shot.png"}, "image"),
            ("Bash", {"command": f"cd {cwd} && agentic-media text shot.png"}, "t" * 40)])
        self.assertEqual(json.loads(self.retro("--json", "--session", "parallel").stdout)["costs"], [])

    def test_parallel_calls_are_not_redos_and_tool_output_text_is_not_a_failure(self):
        """Calls issued in one message were chosen together, whatever order the results came in.
        Text a local tool recognized or found (OCR, search hits) is its answer, not its error."""
        cwd = self.base / "work"
        cwd.mkdir()
        (cwd / "shot.png").write_bytes(b"\x89PNG")
        self.session("parallel2", cwd=str(cwd), one_request=True, calls=[
            ("Bash", {"command": f"cd {cwd} && agentic-media text shot.png"}, "t" * 40),
            ("Read", {"file_path": f"{cwd}/shot.png"}, "image")])
        self.assertEqual(json.loads(self.retro("--json", "--session", "parallel2").stdout)["costs"], [])
        self.session("ocrtext", cwd=str(cwd), calls=[
            ("Bash", {"command": f"cd {cwd} && agentic-media text shot.png"},
             json.dumps({"text": "Settings\nNo vision model\nNo Metal device available " + "x" * 30000}, indent=2)),
            ("Bash", {"command": "agentic-media search 'Model absent' --limit 3"},
             '{"hits": [{"page": 2, "text": "Model absent from Hub cache"}]}')])
        data = json.loads(self.retro("--json", "--session", "ocrtext").stdout)
        self.assertFalse({"tool_unavailable", "local_runtime_refused"} & {row["cost"] for row in data["costs"]})
        self.assertNotIn("local_tool_errors", {row["finding"] for row in data["findings"]})

    def test_findings_ignore_error_text_that_is_only_displayed(self):
        """Reading code, tests or diffs that quote an error is not that error happening. Found
        in a real retro: 3 of 4 findings came from fixtures and source shown with sed, git diff,
        agentic-code, and an rg pattern containing "make-demo"."""
        quoted = 'calls = [("ls", "ls: /private: Operation not permitted")]\n' + "q" * 400
        self.session("quoted", calls=[
            ("Bash", {"command": "sed -n 180,240p tests/test_usage.py"}, quoted),
            ("Bash", {"command": "git diff main -- bin tests"}, "+  ls: /private: Operation not permitted\n" + "d" * 400),
            ("Bash", {"command": "agentic-code symbol native_binary bin/media_local.py"},
             "    25      raise RuntimeError('On-device OCR is not installed on this Mac')"),
            ("Bash", {"command": "rg -n 'check-change|make-demo' skills"}, "r" * 4000),
            ("Bash", {"command": "git status -sb; rg -n 'make-demo' x | head"}, "s" * 4000),
            ("Bash", {"command": "for s in x; do echo \"== $s\"; git log -S\"$s\"; done"},
             '== "Operation not permitted" in text\n7a1d801 Initial release'),
            ("Bash", {"command": "S=$(rg -n '^def retro' bin/u.py | cut -d: -f1); sed -n \"$S,+9p\" bin/u.py"},
             '    "denied": "Operation not permitted" in said,'),
            ("Bash", {"command": "python3 - <<'EOF'\nrun('agentic-llm eyes start')\nEOF"}, "ok"),
            ("Bash", {"command": "cat build.log"}, "error: Operation not permitted\nfatal: cannot open x\n" + "l" * 400)])
        quiet = {row["finding"] for row in json.loads(self.retro("--json", "--session", "quoted").stdout)["findings"]}
        self.assertFalse(quiet & {"sandbox_denials", "local_tool_errors", "raw_test_build", "eyes_left_running"},
                         quiet)
        self.session("real", calls=[
            ("Bash", {"command": "ls -la /private"}, "ls: /private: Operation not permitted"),
            ("Bash", {"command": "cat /private/var/db/x | head"}, "cat: /private/var/db/x: Operation not permitted"),
            ("Bash", {"command": "cd app && make test"}, "m" * 4000),
            ("Bash", {"command": "./gradlew assembleDebug 2>&1"}, "g" * 4000),
            ("Bash", {"command": "agentic-llm eyes start"}, '{\n  "error": "No Metal device available"\n}')])
        found = {row["finding"] for row in json.loads(self.retro("--json", "--session", "real").stdout)["findings"]}
        self.assertTrue({"sandbox_denials", "local_tool_errors", "raw_test_build"} <= found, found)
        self.session("zsh", calls=[("Bash", {"command": "agentic-llm eyes start"},
                                    "(eval):1: command not found: agentic-llm")])
        found = {row["finding"] for row in json.loads(self.retro("--json", "--session", "zsh").stdout)["findings"]}
        self.assertIn("local_tool_errors", found)  # zsh prefixes its own errors like an rg hit

    def test_masked_gate_is_flagged_only_when_it_gates_an_action(self):
        self.session("gate", calls=[
            ("Bash", {"command": "python3 -m pytest 2>&1 | tail -3 && git commit -m x"}, "1 failed"),
            ("Bash", {"command": "python3 -m pytest 2>&1 | tail -3"}, "1 failed"),  # read, not gated
            ("Bash", {"command": "make test | tail -3 && git commit -m x  # pipefail should be on"}, "1 failed"),
            ("Bash", {"command": "set -euo pipefail\nmake test | tail -3 && git push"}, "ok"),
            ("Bash", {"command": "set -o pipefail; make test | tail -3 && git push"}, "ok"),
            ("Bash", {"command": "make test > log; rc=$?; tail -5 log; exit $rc"}, "ok"),
            ("Bash", {"command": "cat > t.py <<'EOF'\nrun('pytest | tail -1 && git commit')\nEOF\npython3 t.py"}, "ok"),
            ("Bash", {"command": 'rg -n "agentic-media text" docs'}, "docs/a.md:1: agentic-media text")])
        data = json.loads(self.retro("--json").stdout)
        gates = [row for row in data["findings"] if row["finding"] == "masked_gate"]
        self.assertEqual([g["count"] for g in gates], [2])  # a comment naming pipefail does not set it
        self.assertEqual(data["local_tools"], {})  # a search naming a tool is not a use of it

    def test_no_local_use_gets_no_verdict(self):
        self.session("none", calls=[("Read", {"file_path": "/w/retro/a.md"}, "a" * 400)])
        data = json.loads(self.retro("--json").stdout)
        self.assertEqual((data["costs"], data["net"]["verdict"]), ([], "no_local_use"))
        self.assertNotIn("local tools net", self.retro().stdout)


class SessionBudgetTests(unittest.TestCase):
    """retro advises a restart by the model window and by changed work, never by a request count."""

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.claude = self.base / "claude"
        self.repos = {}
        for name in ("app", "api", "docs"):
            (self.base / "code" / name / ".git").mkdir(parents=True)
            self.repos[name] = self.base / "code" / name

    def session(self, name, steps, junk=()):
        """steps: (context tokens, repo name or None, tool output size) per request."""
        items = list(junk)
        for number, (context, repo, size) in enumerate(steps):
            args = {"file_path": str(self.repos[repo] / f"src/f{number}.py")} if repo else {"command": "true"}
            usage = {"input_tokens": context} if context is not None else None
            message = {"id": f"{name}-{number}", "content": [
                {"type": "tool_use", "id": f"{name}{number}", "name": "Read" if repo else "Bash", "input": args}]}
            if usage:
                message["usage"] = usage
            items.append({"type": "assistant", "cwd": str(self.base / "code/app"), "timestamp": "2026-11-20T00:00:00Z",
                          "message": message})
            items.append({"type": "user", "message": {"content": [
                {"type": "tool_result", "tool_use_id": f"{name}{number}", "content": "o" * size}]}})
        write_jsonl(self.claude / f"proj/{name}.jsonl", items)

    def advice(self, name, **env):
        run = subprocess.run([sys.executable, str(SCRIPT), "retro", "--harness", "claude", "--json",
                              "--claude-dir", str(self.claude), "--codex-dir", str(self.base / "x"),
                              "--grok-dir", str(self.base / "y"), "--session", name],
                             capture_output=True, text=True, env={**os.environ, **env})
        self.assertEqual(run.returncode, 0, run.stderr)
        data = json.loads(run.stdout)
        return data["restart"], {f["finding"] for f in data["findings"]}

    def ramp(self, start, end, count, repo="app"):
        return [(start + (end - start) * i // (count - 1), repo, 40) for i in range(count)]

    def test_long_session_on_one_task_below_the_ceiling_is_left_alone(self):
        self.session("long", self.ramp(25000, 110000, 200))
        restart, findings = self.advice("long")
        self.assertEqual(restart["move"], "stay")
        self.assertEqual((restart["window"], restart["ceiling"], restart["context_now"]), (200000, 120000, 110000))
        self.assertNotIn("context_restart", findings)
        self.assertNotIn("long_session", findings)

    def test_short_session_that_changes_repo_is_flagged_at_the_switch_with_both_costs(self):
        steps = self.ramp(25000, 40000, 6) + self.ramp(45000, 70000, 6, repo="api")
        self.session("switch", steps)
        restart, findings = self.advice("switch")
        self.assertEqual(restart["move"], "fresh")
        self.assertEqual((restart["from"], restart["to"], restart["request"]), ("app", "api", 7))
        self.assertEqual((restart["context_now"], restart["restart_estimate"], restart["saving_per_request"]),
                         (70000, 29000, 41000))
        self.assertIn("context_restart", findings)

    def test_one_stray_read_in_another_repo_is_not_a_new_phase(self):
        steps = self.ramp(25000, 70000, 10)
        steps[6] = (steps[6][0], "docs", 40)
        self.session("stray", steps)
        self.assertEqual(self.advice("stray")[0]["move"], "stay")

    def test_a_phase_change_that_saves_little_is_not_worth_a_restart(self):
        steps = self.ramp(25000, 30000, 4) + self.ramp(30000, 40000, 4, repo="api")
        self.session("small", steps)
        restart, _ = self.advice("small")
        self.assertEqual((restart["move"], restart["saving_per_request"]), ("stay", 11000))

    def test_a_long_session_whose_later_phases_return_to_the_same_files_is_not_a_phase_change(self):
        steps = []
        for repo in ("app", "api", "app", "api", "app"):
            steps += self.ramp(30000 + len(steps) * 500, 30000 + (len(steps) + 5) * 500, 6, repo=repo)
        self.session("lookalike", steps)
        restart, findings = self.advice("lookalike")
        self.assertEqual(restart["move"], "stay")
        self.assertNotIn("context_restart", findings)

    def test_the_ceiling_follows_the_window_not_one_number_for_all_models(self):
        self.session("million", self.ramp(25000, 250000, 30))   # past 200K: a 1M window, ceiling 600K
        self.session("small", self.ramp(25000, 120000, 30))     # inside 200K: ceiling 120K, reached exactly
        self.session("below", self.ramp(25000, 119999, 30))
        million, small, below = (self.advice(n)[0] for n in ("million", "small", "below"))
        self.assertEqual((million["window"], million["ceiling"], million["move"]), (1000000, 600000, "stay"))
        self.assertEqual((small["window"], small["ceiling"], small["move"]), (200000, 120000, "compact"))
        self.assertEqual(below["move"], "stay")

    def test_a_declared_window_replaces_the_inferred_one(self):
        self.session("declared", self.ramp(25000, 150000, 30))
        self.assertEqual(self.advice("declared")[0]["move"], "compact")
        restart, _ = self.advice("declared", AGENTIC_CONTEXT_WINDOW="1000000")
        self.assertEqual((restart["window"], restart["move"]), (1000000, "stay"))
        ignored, _ = self.advice("declared", AGENTIC_CONTEXT_WINDOW="lots")
        self.assertEqual(ignored["window"], 200000)

    def test_phase_change_in_a_long_context_beats_compacting(self):
        steps = self.ramp(25000, 140000, 12) + self.ramp(140000, 150000, 6, repo="api")
        self.session("both", steps)
        restart, _ = self.advice("both")
        self.assertEqual(restart["move"], "fresh")

    def test_sessions_without_usage_or_paths_still_report_and_malformed_lines_are_skipped(self):
        self.session("bare", [(None, None, 40)] * 5, junk=["{not json", '"a string"', "[]"])
        restart, findings = self.advice("bare")
        self.assertEqual((restart["move"], restart["context_now"], restart["saving_per_request"]), ("stay", None, None))
        self.assertNotIn("context_restart", findings)

    def test_without_context_sizes_a_phase_change_is_not_advised_fresh_because_the_saving_is_unknown(self):
        self.session("grok-like", [(None, "app", 40)] * 4 + [(None, "api", 40)] * 4)
        restart, _ = self.advice("grok-like")
        self.assertEqual((restart["move"], restart["saving_per_request"]), ("stay", None))
        self.assertEqual((restart["from"], restart["to"]), ("app", "api"))

    def test_text_report_names_the_move_and_both_costs(self):
        self.session("text", self.ramp(25000, 40000, 6) + self.ramp(45000, 70000, 6, repo="api"))
        run = subprocess.run([sys.executable, str(SCRIPT), "retro", "--harness", "claude",
                              "--claude-dir", str(self.claude), "--codex-dir", str(self.base / "x"),
                              "--grok-dir", str(self.base / "y"), "--session", "text"],
                             capture_output=True, text=True)
        self.assertIn("context 70,000 now, about 29,000 after a fresh start", run.stdout)
        self.assertIn("start a fresh session", run.stdout)

    def test_costly_session_below_the_quality_ceiling_is_flagged_separately_with_its_saving(self):
        self.session("costly", self.ramp(25000, 300000, 40))   # peak 300K on a 1M window: ceiling 600K
        restart, findings = self.advice("costly")
        data = json.loads(self.retro_json("costly"))
        costly = data["costly"]
        self.assertEqual(restart["move"], "stay")
        self.assertIn("costly_session", findings)
        self.assertNotIn("context_restart", findings)
        self.assertTrue(costly["flagged"])
        self.assertEqual((costly["peak"], costly["threshold"]), (300000, 200000))
        self.assertEqual(costly["reread_total"], data["reread_total"])
        self.assertEqual(costly["saving_per_request"], restart["saving_per_request"])
        self.assertEqual(costly["saving_per_request"], 300000 - 29000)

    def retro_json(self, name, **env):
        run = subprocess.run([sys.executable, str(SCRIPT), "retro", "--harness", "claude", "--json",
                              "--claude-dir", str(self.claude), "--codex-dir", str(self.base / "x"),
                              "--grok-dir", str(self.base / "y"), "--session", name],
                             capture_output=True, text=True, env={**os.environ, **env})
        self.assertEqual(run.returncode, 0, run.stderr)
        return run.stdout

    def test_exactly_200k_peak_is_not_costly_and_just_above_is(self):
        self.session("edge", self.ramp(25000, 200000, 20))
        self.session("over", self.ramp(25000, 200001, 20))
        self.assertNotIn("costly_session", self.advice("edge")[1])
        self.assertIn("costly_session", self.advice("over")[1])

    def test_a_session_without_recorded_context_is_never_called_costly(self):
        self.session("grok-like", [(None, "app", 8000)] * 40)
        data = json.loads(self.retro_json("grok-like"))
        self.assertFalse(data["costly"]["flagged"])
        self.assertNotIn("costly_session", {f["finding"] for f in data["findings"]})

    def test_no_double_finding_when_context_restart_already_advises(self):
        self.session("one-task", self.ramp(25000, 250000, 40))  # ceiling of the 200K window is 120K: compact
        restart, findings = self.advice("one-task", AGENTIC_CONTEXT_WINDOW="200000")
        self.assertEqual(restart["window"], 200000)
        self.session("switch", self.ramp(25000, 250000, 12) + self.ramp(250000, 300000, 12, repo="api"))
        switch, switched = self.advice("switch")
        self.assertEqual(restart["move"], "compact")
        self.assertEqual(switch["move"], "fresh")
        for names in (findings, switched):
            self.assertIn("context_restart", names)
            self.assertNotIn("costly_session", names)

    def test_the_costly_threshold_is_overridable_like_the_window(self):
        self.session("mid", self.ramp(25000, 250000, 30))
        self.assertIn("costly_session", self.advice("mid")[1])
        self.assertNotIn("costly_session", self.advice("mid", AGENTIC_COSTLY_PEAK="400000")[1])
        self.assertIn("costly_session", self.advice("mid", AGENTIC_COSTLY_PEAK="lots")[1])

    def test_costly_text_report_names_the_cost_and_the_saving(self):
        self.session("costly-text", self.ramp(25000, 300000, 40))
        run = subprocess.run([sys.executable, str(SCRIPT), "retro", "--harness", "claude",
                              "--claude-dir", str(self.claude), "--codex-dir", str(self.base / "x"),
                              "--grok-dir", str(self.base / "y"), "--session", "costly-text"],
                             capture_output=True, text=True)
        self.assertIn("- costly_session", run.stdout)
        self.assertIn("re-read", run.stdout)
        self.assertIn("saves about 271,000 tokens per request", run.stdout)


class ClassifierTests(unittest.TestCase):
    """Each detector on the exact text, so a retro total with thresholds cannot hide a wrong call."""

    @classmethod
    def setUpClass(cls):
        sys.path.insert(0, str(SCRIPT.parent))
        import agentic_usage
        cls.u = agentic_usage

    def test_text_a_local_tool_returned_is_not_its_failure(self):
        u = self.u
        self.assertEqual(u.own_failure("agentic-media", "agentic-media text shot.png",
                                       '{"text": "Settings\\nNo vision model"}'), "")
        self.assertEqual(u.own_failure("agentic-media", "agentic-media search 'Model absent'",
                                       '{"hits": [{"text": "Model absent from Hub cache"}]}'), "")
        self.assertEqual(u.own_failure("agentic-llm", "agentic-llm eyes start",
                                       '{"error": "No Metal device available"}'), "local_runtime_refused")
        self.assertEqual(u.own_failure("agentic-run", "agentic-run -- make",
                                       "zsh: command not found: agentic-run"), "tool_unavailable")
        # agentic-run numbers the error lines of what it ran; that is a failure, not a quoted listing
        self.assertEqual(u.own_failure("agentic-run", "agentic-run -- python3 bin/llm_generate.py",
                                       'FAILED exit=1 0.1s lines=1 log=x\n      1: {"error": "Model absent from Hub cache: m"}'),
                         "tool_unavailable")

    def test_pipefail_counts_only_when_set(self):
        gate = lambda c: bool(u.masked_gate(c))
        u = self.u
        self.assertTrue(gate("make test | tail -3 && git commit -m x  # pipefail should be on"))
        self.assertTrue(gate("echo pipefail; make test | tail -3 && git push"))
        self.assertFalse(gate("set -euo pipefail\nmake test | tail -3 && git push"))
        self.assertFalse(gate("set -o pipefail; make test | tail -3 && git push"))

    def test_displayed_error_and_fatal_lines_are_not_the_reader_failing(self):
        u = self.u
        self.assertEqual(u.reported("Bash", "cat build.log", "error: Operation not permitted\nfatal: x"), "")
        self.assertIn("Operation not permitted",
                      u.reported("Bash", "cat /p/x", "cat: /p/x: Operation not permitted"))
        self.assertIn("fatal: bad revision", u.reported("Bash", "git show nope:x", "fatal: bad revision 'nope'"))


class WhereTests(unittest.TestCase):
    """Field reports and fix logs name the repo, path, branch and agent, never the remote owner."""

    def run_where(self, folder, home, *extra, **env):
        base = {k: v for k, v in os.environ.items()
                if k not in ("CLAUDECODE", "CODEX_THREAD_ID", "CODEX_SANDBOX", "GEMINI_CLI",
                             "AGENTIC_IMPROVEMENT_REPOS", "LOCAL_AGENT_TOOLS_ENV")}
        base.update(HOME=str(home), **env)
        return subprocess.run([sys.executable, str(SCRIPT), "where", str(folder), *extra], env=base,
                              capture_output=True, text=True, check=True)

    def make_repo(self, home, name="code/demo-repo"):
        repo = home / name
        (repo / "src").mkdir(parents=True)
        git = ["git", "-C", str(repo)]
        subprocess.run([*git, "init", "-q", "-b", "feature/x"], check=True)
        subprocess.run([*git, "remote", "add", "origin", "git@example.com:secret-owner/demo-repo.git"],
                       check=True)
        return repo

    def test_improvement_repo_names_repo_path_branch_and_harness_without_remote_owner(self):
        with tempfile.TemporaryDirectory() as temp:
            home = Path(temp).resolve()
            repo = self.make_repo(home)
            line = self.run_where(repo / "src", home, CLAUDECODE="1",
                                  AGENTIC_IMPROVEMENT_REPOS=str(repo)).stdout.strip()
            self.assertEqual(line, "Where: demo-repo · ~/code/demo-repo (in src) · branch feature/x · claude")
            settings = home / "env"
            settings.write_text(f"export AGENTIC_IMPROVEMENT_REPOS={home}/elsewhere:{repo}\n")
            info = json.loads(self.run_where(repo, home, "--json", "--harness", "grok",
                                             LOCAL_AGENT_TOOLS_ENV=str(settings)).stdout)
            self.assertEqual((info["repo"], info["path"], info["harness"], info["improvement"]),
                             ("demo-repo", "~/code/demo-repo", "grok", True))
            self.assertNotIn("secret-owner", line + json.dumps(info))

    def test_working_repo_shows_only_a_generic_kind_and_the_harness(self):
        with tempfile.TemporaryDirectory() as temp:
            home = Path(temp).resolve()
            repo = self.make_repo(home, "code/secret-product")
            line = self.run_where(repo / "src", home, CLAUDECODE="1").stdout.strip()
            self.assertEqual(line, "Where: <generic project kind> · claude")
            line = self.run_where(repo, home, "--kind", "an Android exploration launcher",
                                  CODEX_THREAD_ID="t1").stdout.strip()
            self.assertEqual(line, "Where: an Android exploration launcher · codex")
            info = json.loads(self.run_where(repo, home, "--json", CLAUDECODE="1").stdout)
            self.assertFalse(info["improvement"])
            for leak in ("secret-product", "feature/x", "secret-owner", "code/"):
                self.assertNotIn(leak, line + json.dumps(info))

    def test_the_tools_own_checkout_counts_as_an_improvement_repo(self):
        with tempfile.TemporaryDirectory() as temp:
            info = json.loads(self.run_where(SCRIPT.parent, Path(temp).resolve(), "--json").stdout)
            self.assertTrue(info["improvement"])
            self.assertEqual(info["repo"], SCRIPT.resolve().parents[1].name)

    def test_an_installed_copy_still_knows_its_source_checkout(self):
        with tempfile.TemporaryDirectory() as temp:
            home = Path(temp).resolve()
            repo = self.make_repo(home, "code/tool-checkout")
            runtime = home / ".local/share/runtime"
            (runtime / "bin").mkdir(parents=True)
            copy = runtime / "bin/agentic_usage.py"
            for name in ("agentic_usage.py", "retro_ledger.py", "retro_lessons.py"):
                (runtime / "bin" / name).write_bytes((SCRIPT.parent / name).read_bytes())
            (runtime / "source-repo").write_text(f"{repo}\n")
            base = {k: v for k, v in os.environ.items()
                    if k not in ("AGENTIC_IMPROVEMENT_REPOS", "LOCAL_AGENT_TOOLS_ENV", "CLAUDECODE")}
            base.update(HOME=str(home), LOCAL_AGENT_TOOLS_ENV=str(home / "none"))
            line = subprocess.run([sys.executable, str(copy), "where", str(repo), "--harness", "codex"],
                                  env=base, capture_output=True, text=True, check=True).stdout.strip()
            self.assertEqual(line, "Where: tool-checkout · ~/code/tool-checkout · branch feature/x · codex")

    def test_a_listed_folder_outside_git_is_named_without_a_branch(self):
        with tempfile.TemporaryDirectory() as temp:
            home = Path(temp).resolve()
            skills = home / ".agents/skills"
            (skills / "token-retro").mkdir(parents=True)
            line = self.run_where(skills / "token-retro", home, "--harness", "grok",
                                  AGENTIC_IMPROVEMENT_REPOS=f"{home}/prompts:{skills}").stdout.strip()
            self.assertEqual(line, "Where: skills · ~/.agents/skills (in token-retro) · grok")

    def test_outside_git_is_treated_as_a_working_folder(self):
        with tempfile.TemporaryDirectory() as temp:
            home = Path(temp).resolve()
            (home / "notes").mkdir()
            line = self.run_where(home / "notes", home, CODEX_THREAD_ID="t1").stdout.strip()
            self.assertEqual(line, "Where: <generic project kind> · codex")


class StateTests(unittest.TestCase):
    def run_state(self, **env):
        base = {k: v for k, v in os.environ.items()
                if k not in ("AGENTIC_STATE_DIR", "AGENTIC_USAGE_DIR", "XDG_STATE_HOME", "LOCAL_AGENT_TOOLS_ENV")}
        base.update(env)
        return subprocess.run([sys.executable, str(SCRIPT), "state", "--json"], env=base,
                              capture_output=True, text=True)

    def test_state_creates_reports_outside_checkout_with_template(self):
        with tempfile.TemporaryDirectory() as temp:
            result = self.run_state(HOME=temp, LOCAL_AGENT_TOOLS_ENV=str(Path(temp) / "none"))
            self.assertEqual(result.returncode, 0, result.stderr)
            paths = json.loads(result.stdout)
            self.assertEqual(paths["state_dir"], str(Path(temp) / "local-agent-tools-notes"))
            reports = Path(paths["field_reports"]).read_text()
            self.assertIn("Template", reports)
            self.assertIn("Where:", reports)
            self.assertIn("Scope:", reports)
            self.assertIn("Trigger:", Path(paths["instincts"]).read_text())
            self.assertTrue((Path(paths["state_dir"]) / "README.md").is_file())
            self.assertTrue(Path(paths["improvements"]).read_text().startswith("date\t"))

    def test_settings_file_and_env_override(self):
        with tempfile.TemporaryDirectory() as temp:
            settings = Path(temp) / "env"
            settings.write_text(f"export AGENTIC_STATE_DIR='{temp}/from-file'\n")
            paths = json.loads(self.run_state(HOME=temp, LOCAL_AGENT_TOOLS_ENV=str(settings)).stdout)
            self.assertEqual(paths["state_dir"], f"{temp}/from-file")
            paths = json.loads(self.run_state(HOME=temp, LOCAL_AGENT_TOOLS_ENV=str(settings),
                                              AGENTIC_STATE_DIR=f"{temp}/from-env").stdout)
            self.assertEqual(paths["state_dir"], f"{temp}/from-env")

    def test_unwritable_state_fails_loudly(self):
        with tempfile.TemporaryDirectory() as temp:
            blocker = Path(temp) / "file"
            blocker.write_text("not a folder")
            result = self.run_state(HOME=temp, AGENTIC_STATE_DIR=str(blocker / "sub"),
                                    LOCAL_AGENT_TOOLS_ENV=str(Path(temp) / "none"))
            self.assertEqual(result.returncode, 1)
            self.assertIn("AGENTIC_STATE_DIR", result.stderr)


class SecretsTests(unittest.TestCase):
    """`secrets` reports keys in what was sent to a model, by place and rule, never the key itself."""

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        base = Path(temp.name)
        self.claude, self.codex, self.grok = base / "claude", base / "codex", base / "grok"
        self.key = "sk-" + "proj-" + "Q7_x-" * 12 + "T3Blbk" + "FJ" + "Z9" * 30  # built here: no key text in the repo
        self.gh = "gh" + "p_" + "A1b2" * 9
        stamp = "2026-12-10T10:00:00Z"
        write_jsonl(self.claude / "proj/s1.jsonl", [
            {"type": "user", "sessionId": "s1", "timestamp": stamp, "cwd": "/w/app",
             "message": {"content": f"use {self.key} please"}},
            "not json",
            {"type": "assistant", "sessionId": "s1", "message": {"model": "claude-x", "content": [
                {"type": "tool_use", "id": "u1", "name": "Bash", "input": {"command": f"curl -H 'Authorization: {self.gh}'"}}]}},
            {"type": "user", "sessionId": "s1", "toolUseResult": {"stdout": self.gh},  # local copy: not sent
             "message": {"content": [{"type": "tool_result", "tool_use_id": "u1", "content": "ok"}]}},
            {"type": "user", "sessionId": "s1", "message": {"content": [
                {"type": "image", "source": {"type": "base64", "data": self.key}}]}}])
        header = "-----BEGIN " + "OPENSSH PRIVATE KEY-----"
        write_jsonl(self.claude / "proj/keys.jsonl", [
            {"type": "user", "sessionId": "k1", "timestamp": stamp, "cwd": "/w/keys",
             "message": {"content": f"docs say a key starts with {header}"}},  # a header alone is not a key
            {"type": "assistant", "sessionId": "k1", "message": {"model": "claude-x", "content": [
                {"type": "text", "text": header + "\n" + "b3BlbnNz" * 8}]}}])
        write_jsonl(self.claude / "proj/old.jsonl", [
            {"type": "user", "sessionId": "old", "timestamp": "2026-01-02T00:00:00Z", "cwd": "/w/app",
             "message": {"content": self.key}}])
        write_jsonl(self.codex / "2026/12/11/rollout.jsonl", [
            {"type": "session_meta", "payload": {"id": "c1", "cwd": "/w/other", "timestamp": "2026-12-11T09:00:00Z"}},
            {"type": "turn_context", "payload": {"model": "gpt-x"}},
            {"type": "response_item", "payload": {"type": "function_call_output", "call_id": "f1",
                                                  "output": f"KEY={self.key}"}},
            {"type": "event_msg", "payload": {"type": "user_message", "message": self.key}}])  # bookkeeping copy
        session = self.grok / "%2Fw%2Fgrok" / "g1"
        write_jsonl(session / "chat_history.jsonl", [
            {"type": "assistant", "content": "x", "tool_calls": [
                {"id": "t1", "function": {"name": "run", "arguments": json.dumps({"env": self.gh})}}]}])
        (session / "summary.json").write_text(json.dumps({"created_at": "2026-12-12T00:00:00Z"}))
        write_jsonl(self.claude / "local/l1.jsonl", [
            {"type": "user", "sessionId": "l1", "timestamp": stamp, "cwd": "/w/local",
             "message": {"content": self.key}},
            {"type": "assistant", "sessionId": "l1", "message": {"model": "qwen3.6-35b-a3b", "content": "ok"}}])
        for path in list(self.claude.rglob("*.jsonl")) + list(self.codex.rglob("*.jsonl")) + [session / "chat_history.jsonl"]:
            os.utime(path, (1797000000, 1797000000))  # 2026-12-13: newer than --since below

    def run_secrets(self, *extra, ok=(0, 1)):
        result = subprocess.run(
            [sys.executable, str(SCRIPT), "secrets", "--claude-dir", str(self.claude),
             "--codex-dir", str(self.codex), "--grok-dir", str(self.grok), *extra],
            capture_output=True, text=True)
        self.assertIn(result.returncode, ok, result.stderr)
        for secret in (self.key, self.gh, self.key[:20], self.gh[:12]):
            self.assertNotIn(secret, result.stdout + result.stderr)
        return result

    def test_finds_keys_in_sent_content_only_with_place_and_rule(self):
        result = self.run_secrets("--since", "2026-12-01", "--json")
        self.assertEqual(result.returncode, 1)
        found = {(f["harness"], f["session"], f["line"], f["where"], f["sent"])
                 for f in json.loads(result.stdout)["findings"]}
        self.assertEqual(found, {
            ("claude", "s1", 1, "user", "cloud model"),
            ("claude", "s1", 3, "tool input", "cloud model"),
            ("codex", "c1", 3, "tool result", "cloud model"),
            ("grok", "g1", 1, "tool input", "cloud model"),
            ("claude", "l1", 1, "user", "likely local model"),
            ("claude", "k1", 2, "assistant", "cloud model")})

    def test_since_and_cwd_filter_and_text_names_the_rotation(self):
        text = self.run_secrets("--since", "2026-12-01").stdout
        self.assertIn("5 key(s) sent to a cloud model, 0 to a local model, 1 to a model whose location the log does not show", text)
        self.assertIn("Rotate each key", text)
        everything = json.loads(self.run_secrets("--since", "2026-01-01", "--json").stdout)["findings"]
        self.assertIn("old", {f["session"] for f in everything})
        local = self.run_secrets("--since", "2026-12-01", "--cwd", "/w/local", ok=(1,))  # a name alone does not prove it ran here
        self.assertIn("(likely local model)", local.stdout)

    def test_only_a_known_local_model_counts_as_local(self):
        def session(name, provider, model):
            path = self.codex / f"{name}.jsonl"
            write_jsonl(path, [
                {"type": "session_meta", "payload": {"id": name, "cwd": "/w/models", "timestamp": "2026-12-11T09:00:00Z",
                                                     **({"model_provider": provider} if provider else {})}},
                {"type": "turn_context", "payload": {"model": model}},
                {"type": "response_item", "payload": {"type": "function_call_output", "call_id": "f", "output": self.key}}])
            os.utime(path, (1797000000, 1797000000))
        for row in (("a", "acme", "custom-model"), ("b", "ollama", "gpt-oss:20b"), ("c", "acme", "qwen3.6-35b-a3b"),
                    ("d", None, "custom-model"), ("e", None, "qwen3.6-35b-a3b"), ("f", "openai", "custom-model"),
                    ("g", ["bad"], "custom-model"), ("h", None, 123)):
            session(*row)
        result = self.run_secrets("--since", "2026-12-01", "--cwd", "/w/models", "--json")
        self.assertEqual({f["session"]: f["sent"] for f in json.loads(result.stdout)["findings"]},
                         {"a": "unrecognized model", "b": "local model", "c": "unrecognized model",
                          "d": "unrecognized model", "e": "likely local model", "f": "cloud model",
                          "g": "unrecognized model", "h": "unrecognized model"})
        for path in self.codex.glob("*.jsonl"):
            if path.stem != "b":
                path.unlink()
        self.assertEqual(self.run_secrets("--since", "2026-12-01", "--cwd", "/w/models").returncode, 0)

    def test_no_logs_or_no_keys_is_a_clean_exit(self):
        empty = subprocess.run([sys.executable, str(SCRIPT), "secrets", "--claude-dir", "/nonexistent",
                                "--codex-dir", "/nonexistent", "--grok-dir", "/nonexistent"],
                               capture_output=True, text=True)
        self.assertEqual(empty.returncode, 0)
        self.assertIn("No keys found", empty.stdout)
