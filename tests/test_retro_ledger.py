"""The retro accounts for a whole session of any agent, and its lessons are kept once."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "bin"))
import agentic_usage as usage  # noqa: E402
import retro_ledger as ledger  # noqa: E402
import retro_lessons as lessons  # noqa: E402

SCRIPT = ROOT / "bin/agentic_usage.py"
SECRET = "private words of the user"


def at(minute, second=0):
    return f"2026-11-20T{10 + minute // 60:02d}:{minute % 60:02d}:{second:02d}Z"


def write(path, items):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(i) + "\n" for i in items))


class Case(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.env = {**os.environ, "AGENTIC_STATE_DIR": str(self.base / "state"), "AGENTIC_USAGE_DIR": str(self.base / "state")}

    def run_usage(self, *args, code=0):
        dirs = [x for name in ("claude", "codex", "grok", "gemini") for x in (f"--{name}-dir", str(self.base / name))]
        result = subprocess.run([sys.executable, str(SCRIPT), *args, *dirs],
                                capture_output=True, text=True, env=self.env)
        self.assertEqual(result.returncode, code, result.stderr)
        self.assertNotIn(SECRET, result.stdout + result.stderr)
        return result

    def retro(self, *args):
        return json.loads(self.run_usage("retro", "--json", *args).stdout)

    def finding(self, report, name):
        return next((f for f in report["findings"] if f["finding"] == name), None)

    def claude(self, name, steps, folder="claude/proj", day="2026-11-20", **extra):
        """steps: ("user", text), ("note", text), or (context, read, written, tool, args, output, wait seconds)."""
        items, minute, number = [], 0, 0
        for step in steps:
            minute += 1
            if step[0] in ("user", "note"):
                items.append({"type": "user", "timestamp": at(minute), "cwd": "/w/x", **extra, "message": {"content": step[1]}})
                continue
            number += 1
            context, read, out, tool, args, output, wait = step
            usage = {"input_tokens": context - read, "cache_read_input_tokens": read, "output_tokens": out}
            call = {"type": "tool_use", "id": f"{name}{number}", "name": tool, "input": args}
            for blocks, written in (([{"type": "text", "text": SECRET}], 1), ([call], out)):  # streamed: logged twice
                items.append({"type": "assistant", "timestamp": at(minute), "cwd": "/w/x", **extra, "message": {
                    "id": f"{name}-m{number}", "model": "claude-x", "usage": {**usage, "output_tokens": written}, "content": blocks}})
            items.append({"type": "user", "timestamp": at(minute + wait // 60, wait % 60), "cwd": "/w/x", **extra, "message": {
                "content": [{"type": "tool_result", "tool_use_id": f"{name}{number}", "content": output}]}})
        for item in items:
            item["timestamp"] = day + item["timestamp"][10:]
        write(self.base / folder / f"{name}.jsonl", items)


class LedgerTests(Case):
    def test_every_token_is_counted_once_and_sub_agents_belong_to_their_parent(self):
        self.claude("main", [("user", f"do it, {SECRET}"), (1000, 0, 50, "Bash", {"command": "python3 a.py"}, "x" * 400, 5),
                             (1500, 1000, 70, "Bash", {"command": "python3 b.py"}, "y", 5)])
        # Newer than its parent: it must not be taken for the latest session.
        self.claude("agent-1", [(90_000, 0, 10, "Bash", {"command": "rg x"}, "z", 1),
                                (95_000, 90_000, 20, "Bash", {"command": "rg y"}, "z", 1)],
                    folder="claude/proj/main/subagents", isSidechain=True, sessionId="main")
        os.utime(self.base / "claude/proj/main.jsonl", (1, 1))
        report = self.retro()
        self.assertEqual(report["session"]["id"], "main")
        self.assertEqual(report["ledger"]["main"], {"requests": 2, "sent": 2500, "read": 1000, "new": 1500, "out": 120})
        helpers = report["ledger"]["sub_agents"]
        self.assertEqual((helpers["count"], helpers["sent"], helpers["new"], helpers["out"]), (1, 185_000, 95_000, 30))
        self.assertEqual(self.finding(report, "sub_agents")["cost"], 185_030)
        where = report["ledger"]["where"]
        self.assertEqual(sum(where[k] for k in ("fixed_start", "tool_output", "own_writing", "other")), 2500)
        self.assertEqual(self.retro("--session", "agent-1")["session"]["id"], "agent-1")  # still there when asked for

    def test_mistakes_inside_sub_agents_are_named(self):
        self.claude("main", [("user", "go"), (1000, 0, 1, "Bash", {"command": "python3 a.py"}, "x", 1)])
        self.claude("agent-1", [(1000, 0, 1, "Bash", {"command": "cat big.py"}, "x" * 8000, 1)], folder="claude/proj/main/subagents")
        self.assertEqual(self.retro()["sub_agent_findings"], {"whole_file_reads": 1})
        self.assertIn("inside sub-agents: whole_file_reads 1x", self.run_usage("retro").stdout)

    def test_without_a_local_model_the_user_is_asked_before_a_cloud_model_reads_anything(self):
        call = (1000, 0, 1, "Bash", {"command": "python3 a.py"}, "x", 1)
        self.claude("s", [("user", "first task"), call, ("user", "the header is blue again"), call])
        self.env["LOCAL_LLM_URL"] = "http://127.0.0.1:9/v1"
        first = self.run_usage("retro", "--ask-local")
        self.assertIn("Ask the user", first.stderr)
        self.assertIn("spent", first.stdout)  # the rest of the report does not need a model
        packet = self.base / "packet.txt"
        self.assertNotIn("blue", self.run_usage("retro", "--packet", str(packet)).stdout)
        self.assertIn("header is blue", packet.read_text())
        self.assertNotIn("first task", packet.read_text())
        report = self.retro("--corrections", "2,9")
        self.assertEqual(self.finding(report, "possible_corrections")["count"], 1)

    def test_lessons_are_saved_where_there_is_no_file_lock(self):
        with mock.patch.dict(sys.modules, fcntl=None):  # Windows
            with lessons.changing(self.base / "notes" / "lessons.json") as kept:
                kept["a"] = {"do": "b"}
        self.assertEqual(lessons.load(self.base / "notes" / "lessons.json"), {"a": {"do": "b"}})

    def test_the_cost_of_a_large_context(self):
        call = lambda context: (context, 0, 1, "Bash", {"command": "python3 a.py"}, "x", 1)
        self.claude("s", [("user", "go"), call(40_000), call(140_000), call(200_000), call(300_000)])
        for window, over in (("200k", (140_000, 200_000, 300_000)), ("400k", (300_000,)), ("1m", ())):  # past 60% of each
            self.env["AGENTIC_CONTEXT_WINDOW"] = window
            self.assertEqual(self.retro()["above_fresh_start"], sum(sent - 44_000 for sent in over))  # 4,000 for a hand-off

    def test_work_is_charged_to_the_message_that_started_it(self):
        step = (1000, 900, 10, "Bash", {"command": "python3 a.py"}, "x", 1)
        self.claude("s", [("user", "first"), step, step, ("note", "<task-notification> done"), step,
                          ("user", "I didn't ask you to stop. " + SECRET), step])
        report = self.retro()
        spent = sorted((t["message"], t["requests"], t["sent"]) for t in report["ledger"]["costly_messages"])
        self.assertEqual(spent, [(1, 3, 3000), (2, 1, 1000)])
        found = self.finding(report, "owner_corrections")
        self.assertEqual(found["count"], 1)
        self.assertIn("after request 3 (the work before it: 3 requests, 3K tokens)", found["examples"][0])

    def test_many_small_reads_and_lookups_one_by_one(self):
        read = lambda n: (20_000, 19_000, 10, "Bash", {"command": f"cd /w/x; sed -n {n},{n + 60}p src/f{n}.py"}, "c" * 4000, 1)
        self.claude("s", [("user", "go"), *[read(n) for n in range(16)]])
        report = self.retro()
        self.assertEqual(self.finding(report, "many_small_reads")["count"], 16)
        self.assertEqual(self.finding(report, "many_small_reads")["certainty"], "check")
        self.assertEqual(self.finding(report, "one_lookup_per_request")["cost"], 15 * 20_000)
        self.claude("few", [("user", "go"), *[read(n) for n in range(3)]])
        self.assertEqual(self.retro("--session", "few")["findings"], [])

    def test_cache_rebuild_needs_a_lost_cache_not_a_compaction(self):
        call = lambda context, read: (context, read, 10, "Bash", {"command": "python3 a.py"}, "x", 1)
        self.claude("s", [("user", "go"), call(90_000, 0), call(91_000, 90_000), call(92_000, 5_000)])
        self.assertIsNone(self.finding(self.retro(), "cache_rebuilds"))  # a minute later: a model switch, not a pause
        pause = [("note", "<task-notification>")] * 5
        self.claude("s", [("user", "go"), call(90_000, 0), call(91_000, 90_000), *pause, call(92_000, 5_000)])
        self.assertEqual(self.finding(self.retro(), "cache_rebuilds")["cost"], 87_000)
        path = self.base / "claude/proj/s.jsonl"
        lines = path.read_text().splitlines()
        lines.insert(-3, json.dumps({"type": "system", "subtype": "compact_boundary", "timestamp": at(4)}))
        path.write_text("\n".join(lines) + "\n")
        self.assertIsNone(self.finding(self.retro(), "cache_rebuilds"))

    def test_long_waits_leave_out_tools_that_wait_for_someone(self):
        self.claude("s", [("user", "go"), (10, 0, 1, "Bash", {"command": "python3 slow.py"}, "x", 600),
                          (10, 0, 1, "AskUserQuestion", {}, "x", 900)])
        report = self.retro()
        self.assertEqual((self.finding(report, "long_waits")["count"], self.finding(report, "long_waits")["secs"]), (1, 600))

    def test_instructions_an_agent_must_read_are_not_waste(self):
        self.claude("s", [("user", "go"), (10, 0, 1, "Read", {"file_path": "/w/x/SKILL.md"}, "x" * 8000, 1),
                          (10, 0, 1, "Read", {"file_path": "/w/x/notes.md"}, "x" * 8000, 1)])
        self.assertEqual(self.finding(self.retro(), "whole_file_reads")["examples"], ["notes.md"])

    def test_the_costliest_sessions_are_reviewed_together(self):
        for name, size in (("small", 1000), ("big", 50_000), ("mid", 9000)):
            self.claude(name, [("user", "go"), (size, 0, 1, "Bash", {"command": "cat big.py"}, "x" * 8000, 1)])
        self.claude("agent-9", [(10, 0, 1, "Bash", {"command": "ls"}, "x", 1)], folder="claude/proj/mid/subagents")
        report = self.retro("--since", "2026-01-01", "--top", "2")
        self.assertEqual([s["id"] for s in report["sessions"]], ["big", "mid"])
        self.assertEqual((report["available"], report["sessions"][1]["sub_agents"]), (3, 1))
        self.assertEqual(self.finding(report, "whole_file_reads")["sessions"], 2)
        self.assertEqual(self.retro("--since", "2999-01-01")["available"], 0)


class OtherAgentTests(Case):
    def test_codex(self):
        def count(sent, cached, out, total):
            return {"type": "event_msg", "timestamp": at(2), "payload": {"type": "token_count", "info": {
                "total_token_usage": {"total_tokens": total},
                "last_token_usage": {"input_tokens": sent, "cached_input_tokens": cached, "output_tokens": out}}}}
        def log(name, parent=None):
            source = {"subagent": {"thread_spawn": {"parent_thread_id": parent}}} if parent else "cli"
            say = lambda text: {"type": "response_item", "timestamp": at(1), "payload": {
                "type": "message", "role": "user", "content": [{"type": "input_text", "text": text}]}}
            write(self.base / f"codex/2026/{name}.jsonl", [
                {"type": "session_meta", "payload": {"id": name, "cwd": "/w/x", "timestamp": at(0), "source": source}},
                say("<environment_context>x</environment_context>"), say("go"),
                {"type": "response_item", "timestamp": at(1), "payload": {"type": "function_call", "call_id": "c", "name": "shell",
                                                                          "arguments": '{"command": "python3 a.py"}'}},
                {"type": "response_item", "timestamp": at(6), "payload": {"type": "function_call_output", "call_id": "c",
                                                                          "output": "x"}},
                count(1000, 600, 30, 1030), count(1000, 600, 30, 1030), count(1200, 1000, 40, 2270)])
        log("parent")
        log("child", parent="parent")
        report = self.retro("--harness", "codex")
        self.assertEqual(report["session"]["id"], "parent")
        main = report["ledger"]["main"]  # the repeated count is one request, not two
        self.assertEqual((main["requests"], main["sent"], main["read"], main["new"], main["out"]), (2, 2200, 1600, 600, 70))
        self.assertEqual(report["ledger"]["sub_agents"]["sent"], 2200)
        self.assertEqual(report["ledger"]["time"]["in_tools"], 300)
        self.assertEqual([t["message"] for t in report["ledger"]["costly_messages"]], [1])

    def test_grok(self):
        folder = self.base / "grok/%2Fw%2Fx/g1"
        call = lambda n: {"type": "assistant", "content": "", "model_id": "grok-x", "tool_calls": [
            {"id": f"c{n}", "name": "run_terminal_cmd", "arguments": '{"command": "python3 a.py"}'}]}
        write(folder / "chat_history.jsonl", [
            {"type": "user", "content": [{"type": "text", "text": "<user_info>x</user_info>"}]},
            {"type": "user", "content": [{"type": "text", "text": "<user_query>go</user_query>"}]},
            call(1), {"type": "tool_result", "tool_call_id": "c1", "content": "x"},
            {"type": "user", "synthetic_reason": "task_completed", "content": [{"type": "text", "text": "done"}]},
            call(2), {"type": "tool_result", "tool_call_id": "c2", "content": "x"}])
        write(folder / "updates.jsonl", [{"params": {"update": {"sessionUpdate": "tool_call", "toolCallId": f"c{n}"},
                                                     "_meta": {"totalTokens": n * 1000, "agentTimestampMs": 1.79e12}}} for n in (1, 2)])
        write(folder / "events.jsonl", [{"type": "tool_completed", "tool_call_id": "c1", "duration_ms": 200_000}])
        (folder / "usage.json").write_text(json.dumps({"session": {"inputTokens": 3100, "cachedReadTokens": 900, "outputTokens": 55}}))
        report = self.retro("--harness", "grok")
        self.assertEqual(report["ledger"]["main"], {"requests": 2, "sent": 3100, "read": 900, "new": 2200, "out": 55})
        self.assertEqual(report["session"]["peak"], 2000)
        self.assertEqual([(t["message"], t["requests"]) for t in report["ledger"]["costly_messages"]], [(1, 2)])
        self.assertEqual(self.finding(report, "long_waits")["secs"], 200)

    def gemini(self, name, folder, **head):
        reply = lambda out, calls: {"id": "m2", "type": "gemini", "timestamp": at(2), "model": "gemini-x", "content": SECRET,
                                    "tokens": {"input": 5000, "cached": 4000, "output": out, "thoughts": 5, "total": 1}, "toolCalls": calls}
        done = {"id": "t", "name": "run_shell_command", "args": {"command": "cat big.py"}, "timestamp": at(2),
                "result": [{"functionResponse": {"response": {"output": "x" * 8000}}}]}
        messages = [{"id": "m1", "type": "user", "timestamp": at(1), "content": [{"text": "go"}]}, reply(1, []), reply(20, [done])]
        return {"sessionId": name, "startTime": at(0), **head}, messages, self.base / "gemini/proj/chats" / folder

    def test_gemini_both_file_formats_and_a_sub_agent(self):
        head, messages, chats = self.gemini("g1", "")
        write(chats / "session-1.jsonl", [head, *messages, {"$rewindTo": "m2"}])  # what was undone was still paid for
        (self.base / "gemini/proj/.project_root").write_text("/w/x\n")
        head, messages, chats = self.gemini("g2", "g1", kind="subagent")
        write(chats / "g2.jsonl", [head, *messages])
        report = self.retro("--harness", "gemini", "--cwd", "/w/x")
        self.assertEqual(report["session"]["id"], "g1")
        self.assertEqual(report["ledger"]["main"], {"requests": 1, "sent": 5000, "read": 4000, "new": 1000, "out": 25})
        self.assertEqual(report["ledger"]["sub_agents"]["sent"], 5000)
        self.assertEqual(self.finding(report, "whole_file_reads")["examples"], ["big.py"])
        head, messages, chats = self.gemini("old", "")
        (chats / "session-0.json").write_text(json.dumps({**head, "messages": messages[:1] + messages[2:]}))
        self.assertEqual(self.retro("--harness", "gemini", "--session", "old")["ledger"]["main"]["sent"], 5000)

    def test_any_other_agent_through_the_neutral_log(self):
        log = self.base / "mine.jsonl"
        write(log, [{"type": "session", "id": "o1", "cwd": "/w/x", "start": at(0)}, {"type": "user", "text": "go", "time": at(1)},
                    {"type": "request", "sent": 4000, "cached": 1000, "written": 9, "model": "m", "time": at(1)},
                    {"type": "tool", "name": "shell", "args": {"command": "cat big.py"}, "output": "x" * 8000, "seconds": 240},
                    {"type": "sub_agent", "id": "h", "requests": 3, "sent": 200_000, "cached": 0, "written": 5}])
        report = self.retro("--log", str(log))
        self.assertEqual((report["session"]["harness"], report["ledger"]["main"]["new"]), ("other", 3000))
        self.assertEqual({f["finding"] for f in report["findings"]}, {"whole_file_reads", "sub_agents", "long_waits"})
        write(log, [{"type": "request"}, {"type": "tool", "name": "shell", "args": {"command": "cat big.py"}, "output": "x" * 8000}])
        self.assertIn("records no input sizes", self.run_usage("retro", "--log", str(log)).stdout)


class ClassifierTests(unittest.TestCase):
    def test_corrections_and_their_look_alikes(self):
        for text in ("How many times I have to tell you.", "I didn't ask you to stop anything", "I already told you to use rg",
                     "that's not what I asked", "Stop burning the tokens", "you didn't follow the plan", "you ignored the rules",
                     "why did you delete the file?", "Are you being token efficient?", "You are lying to my face",
                     "don't keep doing those things", "Again, I'm stressing on being smart", "[Request interrupted by user]"):
            self.assertTrue(ledger.CORRECTION.search(text), text)
        for text in ("Stop the server and run the tests again", "Tell me why the build is wrong", "What did you find?",
                     "you can stop when it is done", "Why does the parser skip lines?", "I asked the vendor about it",
                     "Fix the bug where users never see the error", "Are you able to read PDFs?", "Do not delete the branch",
                     "Can you check the last run again?", "I want you to follow the guide"):
            self.assertFalse(ledger.CORRECTION.search(text), text)

    def test_a_correction_inside_a_paste_or_code_is_not_the_users(self):
        pasted = 'Summarize this <pasted_content id="1"> you ignored me </pasted_content id="1">'
        self.assertFalse(ledger.CORRECTION.search(ledger.owner_text(pasted)))
        self.assertFalse(ledger.CORRECTION.search(ledger.owner_text("Translate\n```\nyou ignored me\n```")))
        only = '<pasted_content id="1"> you ignored me </pasted_content id="1">'
        self.assertTrue(ledger.CORRECTION.search(ledger.owner_text(only)))

    def item(self, command, tool="Bash"):
        return {"tool": tool, "command": command}

    def test_file_text_and_its_look_alikes(self):
        for command in ("cat a.py", "cd /x && sed -n 1,20p a.py", "git show HEAD:a.py", "x=1; head -40 a.py | cut -c1-9"):
            self.assertTrue(ledger.shows_file(self.item(command)), command)
        for command in ("cat > a.py <<'E'\ncat b.py\nE", "ls | head -5", "tail -5 run.log", "git show --stat HEAD", "rg 'cat a.py' b",
                        "sed -i s/a/b/ a.py", "python3 a.py | tail -3"):
            self.assertFalse(ledger.shows_file(self.item(command)), command)

    def test_a_build_tool_named_in_a_pattern_is_not_a_build(self):
        for command in ("npm test", "cd /x && ./gradlew test", "bash -lc 'cd x; npm test'", "python3 -m pytest 'a|b'"):
            self.assertTrue(usage.runs_test_or_build(command), command)
        for command in ("git branch -r | grep -i 'agp\\|java\\|gradle'", 'rg "npm run|make|pytest" docs',
                        "python3 - <<'E'\nimport x\npytest\nE", "ls make-demo"):
            self.assertFalse(usage.runs_test_or_build(command), command)

    def test_lookups_change_nothing(self):
        for command in ("rg -n x src | head", "git log --oneline -3 2>/dev/null", "cd /x; ls; wc -l a", "gh pr view 3", "git -C /x status"):
            self.assertTrue(ledger.only_looks(self.item(command)), command)
        for command in ("rg x > out.txt", "git commit -m 'git log'", "find . -delete", "python3 a.py", "ls && rm a", "gh pr merge 3"):
            self.assertFalse(ledger.only_looks(self.item(command)), command)

    def test_the_local_models_picks_are_bounded(self):
        turns = [{"i": 0, "auto": False, "text": f"message {n}", "time": ""} for n in range(20)]
        asked = []
        def ask(prompt):
            asked.append(prompt)
            return 'Sure: {"corrections": [1, 3, 99, "x"]}'
        self.assertEqual(ledger.possible_corrections({"turns": turns}, ask), {3})  # never the first, or one it was not shown
        self.assertEqual(len(asked), 2)
        with self.assertRaises(ValueError):
            ledger.possible_corrections({"turns": turns}, lambda prompt: "none of them")


class LessonTests(Case):
    def session(self, name, command="cat big.py"):
        self.claude(name, [("user", "go"), (10, 0, 1, "Bash", {"command": command}, "x" * 8000, 1)])

    def stored(self):
        return json.loads((self.base / "state/lessons.json").read_text())

    def test_a_repeat_raises_the_count(self):
        self.session("one")
        self.session("two")
        for name in ("one", "one", "two"):
            done = self.run_usage("retro", "--session", name, "--learn", "whole_file_reads").stdout
        self.assertEqual(done, "lesson repeated: whole_file_reads (seen in 2 sessions)\n")  # not the report again
        self.assertEqual(list(self.stored()), ["whole_file_reads"])
        self.run_usage("lessons", "--guard", "whole_file_reads", "read hook")
        listed = self.run_usage("lessons").stdout
        self.assertIn("guard: read hook", listed)
        self.assertEqual(listed.count("whole_file_reads"), 1)

    def test_a_guard_is_asked_for_only_when_the_note_came_first(self):
        kept = {}
        lessons.record(kept, "abc", "Run the narrow check first", "s1", "codex", "2020-01-01T00:00:00Z")
        lessons.record(kept, "abc", "Run the narrow check first", "s2", "claude", "2020-01-02T00:00:00Z")
        self.assertEqual(lessons.next_step(kept["abc"]), "seen in 2 sessions")  # both ran before anyone wrote it down
        lessons.record(kept, "abc", "Run the narrow check first", "s3", "grok", "2999-01-01T00:00:00Z")
        self.assertIn("seen in 3 sessions, 1 after it was noted", lessons.next_step(kept["abc"]))
        self.assertEqual(kept["abc"]["harnesses"], ["claude", "codex", "grok"])

    def test_saving_a_retro_without_lessons_writes_no_lessons_file(self):
        self.session("one")
        self.run_usage("retro", "--save")
        self.assertFalse((self.base / "state/lessons.json").exists())

    def test_only_a_finding_of_that_session_can_be_learned(self):
        self.session("one")
        self.assertIn("cannot learn retries", self.run_usage("retro", "--learn", "retries", code=2).stderr)
        self.assertFalse((self.base / "state/lessons.json").exists())

    def test_a_costly_session_teaches_the_rule_not_its_numbers(self):
        self.claude("big", [("user", "go"), (250_000, 0, 1, "Bash", {"command": "python3 a.py"}, "x", 1)])
        self.run_usage("retro", "--learn", "costly_session")
        self.assertNotRegex(self.stored()["costly_session"]["do"], r"\d")

    def test_a_lesson_that_held_leaves_the_short_list(self):
        self.session("one")
        self.run_usage("retro", "--session", "one", "--learn", "whole_file_reads")
        quiet = (10, 0, 1, "Bash", {"command": "python3 x.py"}, "x", 1)
        for name, length in (("a", 20), ("b", 20), ("tiny", 2), ("c", 20)):
            self.assertFalse(lessons.holding(self.stored()["whole_file_reads"]), name)
            self.claude(name, [("user", "go"), *[quiet] * length], day="2999-01-01")
            self.run_usage("retro", "--session", name, "--save")
        self.assertTrue(lessons.holding(self.stored()["whole_file_reads"]))
        self.assertNotIn("whole_file_reads:", self.run_usage("lessons").stdout)
        self.session("back")
        self.run_usage("retro", "--session", "back", "--learn", "whole_file_reads")
        self.assertIn("whole_file_reads:", self.run_usage("lessons").stdout)

    def test_a_lesson_in_the_same_words_is_questioned_not_merged(self):
        add = lambda key, text, name, *more, **kw: self.run_usage("lessons", "--add", key, "--do", text, "--session", name, *more, **kw).stdout
        always = "Run tests through agentic-run before every commit"
        never = "Never run tests on real data through agentic-run"
        add("quiet-tests", always, "s1")
        self.assertIn("not added: quiet-tests may already say this", add("real-data", never, "s2", code=1))
        self.assertEqual(list(self.stored()), ["quiet-tests"])
        self.assertIn("repeated: quiet-tests", add("quiet-tests", always, "s2"))
        self.assertIn("new: real-data", add("real-data", never, "s2", "--new"))
        self.run_usage("lessons", "--add", "abc", "--do", "run it", code=2)  # without a session it cannot be counted

    def test_one_session_is_counted_once_whichever_command_records_it(self):
        self.session("01a2afbb-e116-7e43-9fac-0f0819936b3b")
        self.session("01a2afbb-e999-7e43-9fac-0f0819936b3b")  # started within the same minute
        self.run_usage("retro", "--session", "01a2afbb-e116", "--learn", "whole_file_reads")
        again = self.run_usage("lessons", "--add", "whole_file_reads", "--do", "x", "--session", "01a2afbb-e116-7e").stdout
        self.assertEqual(again, "lesson known: whole_file_reads\n")
        self.assertIn("several sessions", self.run_usage("lessons", "--add", "abc", "--do", "x", "--session", "01a2", code=2).stderr)
        other = self.run_usage("lessons", "--add", "whole_file_reads", "--do", "x", "--session", "01a2afbb-e999").stdout
        self.assertEqual(other, "lesson repeated: whole_file_reads (seen in 2 sessions)\n")  # both ran before the note

    def test_a_session_is_clean_only_of_what_its_log_can_show_after_the_note(self):
        kept = {k: {"do": k, "noted": "2026-01-02T00:00:00", "sessions": {"x": ""}, "harnesses": [], "clean": [], "guard": ""}
                for k in ("cache_rebuilds", "retries")}
        blind = {"calls": [{"i": 1, "sent": 5, "read": None, "time": "t"}], "events": [{"wait": 1}]}
        checked = set(kept) - ledger.unseen_findings(blind)
        lessons.note_clean(kept, "old", "2026-01-01T00:00:00Z", 50, set(), checked)
        self.assertEqual(kept["retries"]["clean"], [])
        lessons.note_clean(kept, "new", "2026-01-03T00:00:00Z", 50, set(), checked)
        self.assertEqual((kept["retries"]["clean"], kept["cache_rebuilds"]["clean"]), (["new"], []))

    def test_two_agents_with_other_temporary_folders_keep_each_others_lessons(self):
        code = ("import sys, time; sys.path.insert(0, sys.argv[1]); import retro_lessons as r\n"
                "with r.changing(sys.argv[2]) as kept: time.sleep(0.4); r.record(kept, sys.argv[3], 'text ' + sys.argv[3], 's', 'x')")
        running = []
        for name in ("one", "two"):
            (self.base / name).mkdir()
            running.append(subprocess.Popen([sys.executable, "-c", code, str(ROOT / "bin"), str(self.base / "state/lessons.json"), name],
                                            env={**os.environ, "TMPDIR": str(self.base / name)}))
        self.assertEqual([p.wait(30) for p in running], [0, 0])
        self.assertEqual(sorted(self.stored()), ["one", "two"])
        self.assertEqual(os.listdir(self.base / "state"), ["lessons.json"])

    def test_personal_paths_and_a_damaged_file_are_refused(self):
        self.run_usage("lessons", "--add", "abc", "--session", "s", "--do", f"look in {Path.home()}/x", code=2)
        (self.base / "state").mkdir()
        (self.base / "state/lessons.json").write_text("{broken")
        self.assertIn("nothing was changed", self.run_usage("lessons", "--add", "abc", "--session", "s", "--do", "run it", code=1).stderr)
        self.assertEqual((self.base / "state/lessons.json").read_text(), "{broken")


if __name__ == "__main__":
    unittest.main()
