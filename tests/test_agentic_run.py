"""Command summaries must stay bounded without hiding failures."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SCRIPT = Path(__file__).resolve().parents[1] / "bin/agentic_run.py"
NOISY = ("import sys\nfor i in range(300):\n"
         "    print(f'line {i}' + (' ERROR boom' if i in (10, 50, 90, 130, 170, 210) else '')"
         " + (' 0 failed' if i == 20 else ''))\nsys.exit(3)\n")


class RunTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.env = {**os.environ, "AGENTIC_RUN_DIR": temp.name}

    def run_tool(self, *args):
        return subprocess.run([sys.executable, str(SCRIPT), *args], env=self.env,
                              capture_output=True, text=True, timeout=60)

    def test_failure_keeps_exit_code_full_log_and_bounded_summary(self):
        result = self.run_tool("--tail", "5", "--errors", "4", "--json", "--", sys.executable, "-c", NOISY)
        self.assertEqual(result.returncode, 3)
        data = json.loads(result.stdout)
        self.assertEqual(data["exit"], 3)
        self.assertEqual(data["lines"], 300)
        self.assertEqual(len(Path(data["log"]).read_text().splitlines()), 302)  # 2 header lines
        self.assertEqual([t["line"] for t in data["tail"]], [296, 297, 298, 299, 300])
        numbers = [e["line"] for e in data["errors"] if e["line"]]
        self.assertEqual(numbers, [11, 51, 171, 211])  # first and last matches survive the cap
        self.assertNotIn(21, numbers)  # "0 failed" is a counter, not an error

    def test_a_failure_shows_through_a_pipe_and_success_adds_nothing(self):
        def piped(code, pipe, *options):
            command = [sys.executable, str(SCRIPT), *options, "--", "sh", "-c", f"seq 1 90; exit {code}"]
            return subprocess.run(["sh", "-c", f'"$@" {pipe}', "sh", *command], env=self.env, text=True,
                                  stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=60).stdout
        for pipe in ("| tail -2", "| head -2", "| grep nothing", "2>&1 | tail -1", "2>&1 | head -1"):
            with self.subTest(pipe=pipe):
                self.assertIn("FAILED exit=3", piped(3, pipe))
        self.assertEqual(piped(0, "2>&1 | tail -1").strip(), "90: 90")
        self.assertEqual(self.run_tool("--", "true").stderr, "")
        failed = self.run_tool("--json", "--", "false")
        self.assertEqual((json.loads(failed.stdout)["exit"], failed.stderr), (1, ""))
        slow = self.run_tool("--timeout", "1", "--", "sleep", "9")
        self.assertEqual((slow.returncode, slow.stderr), (124, "TIMEOUT exit=124\n"))

    def test_repetitive_passing_lines_in_tail_collapse_but_failure_lines_stay(self):
        suite = ("import sys\nfor i in range(1500): print(f'tests/test_m{i // 50}.py::test_{i} PASSED [{i // 15:3d}%]')\n"
                 "for i in range(8): print(f'E   assert {i} == 120')\n"
                 "print('FAILED tests/test_cart.py::test_total - assert 118 == 120')\nsys.exit(1)\n")
        result = self.run_tool("--json", "--", sys.executable, "-c", suite)
        data = json.loads(result.stdout)
        texts = [t["text"] for t in data["tail"]]
        self.assertLess(len(texts), 20)  # 31 near-identical PASSED lines become first, marker, last
        self.assertTrue(any("similar lines" in t and t.startswith("…") for t in texts), texts)
        for i in range(8):  # error-like lines never collapse, even when they share a shape
            self.assertIn(f"E   assert {i} == 120", texts)
        self.assertIn("FAILED tests/test_cart.py::test_total - assert 118 == 120", texts)
        numbered = [t["line"] for t in data["tail"] if t["line"]]
        self.assertEqual(numbered[-1], 1509)

    def test_gradle_failure_digest_and_junit_cases(self):
        work = Path(self.env["AGENTIC_RUN_DIR"]) / "proj"
        (work / "build/test-results").mkdir(parents=True)
        script = ("import sys, pathlib\n"
                  "print('WARNING: A restricted method has been called')\n"
                  "for i in range(80): print(f'Task :app:step{i}')\n"
                  "print('* What went wrong:'); print('Execution failed for task :app:test.')\n"
                  "print('* Try:'); print('Run with --stacktrace')\n"
                  "pathlib.Path('build/test-results/TEST-a.xml').write_text("
                  "'<testsuite><testcase classname=\"a.WallTest\" name=\"moves\">"
                  "<failure message=\"expected motion\"/></testcase>"
                  "<testcase classname=\"a.WallTest\" name=\"ok\"/></testsuite>')\n"
                  "sys.exit(1)\n")
        result = subprocess.run([sys.executable, str(SCRIPT), "--json", "--", sys.executable, "-c", script],
                                env=self.env, cwd=work, capture_output=True, text=True, timeout=60)
        data = json.loads(result.stdout)
        self.assertEqual(result.returncode, 1)
        self.assertIn("Execution failed for task :app:test.", data["failures"])
        self.assertNotIn("Run with --stacktrace", data["failures"])
        self.assertIn("a.WallTest.moves: expected motion", data["failures"])
        numbers = [t["line"] for t in data["tail"] if t["line"]]
        self.assertEqual(numbers[-1] - numbers[0] + 1, 10)  # a digest shrinks the default tail
        self.assertFalse(any("restricted method" in e["text"] for e in data["errors"]))

    def test_short_output_is_printed_whole(self):
        result = self.run_tool("--", sys.executable, "-c", "print('a'); print('b')")
        self.assertEqual(result.returncode, 0)
        self.assertTrue(result.stdout.startswith("ok exit=0"))
        self.assertIn("1: a", result.stdout)
        self.assertNotIn("last", result.stdout)

    def test_timeout_shell_and_missing_command(self):
        self.assertEqual(self.run_tool("--timeout", "1", "--", "sleep", "5").returncode, 124)
        shell = self.run_tool("--shell", "echo a | tr a b; exit 2")
        self.assertEqual(shell.returncode, 2)
        self.assertIn("1: b", shell.stdout)
        self.assertEqual(self.run_tool("--", "/nonexistent-agentic-run").returncode, 127)

    def test_requires_exactly_one_command_form(self):
        self.assertEqual(self.run_tool("--shell", "true", "--", "true").returncode, 2)
        self.assertEqual(self.run_tool().returncode, 2)


if __name__ == "__main__":
    unittest.main()
