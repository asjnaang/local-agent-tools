"""`agentic-code diagrams` renders the Mermaid blocks of a plan and fails clearly before a reader sees a broken one."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "bin/agentic_code.py"
DIAGRAM_OK = "graph TD\n  A[Start] --> B[End]\n"
DIAGRAM_BAD = "graph TD\n  A[Start --> B[End\n  C -->\n"
FAKE_MMDC = """#!/bin/sh
# Stand-in for mermaid-cli: fails on BROKEN, a browser problem on NOBROWSER, hangs on HANG.
while [ $# -gt 0 ]; do
  case "$1" in -i) in="$2"; shift;; -o) out="$2"; shift;; -p) cp "$2" "$FAKE_CONFIG_LOG"; shift;; esac
  shift
done
if grep -q HANG "$in"; then sleep 30 & echo $! > "$FAKE_CONFIG_LOG.child"; sleep 20; fi
if grep -q NOBROWSER "$in"; then
  echo "Error: Browser was not found at the configured executablePath (/x)" >&2
  echo "    at ChromeLauncher.launch (file:///x.js:1:1)" >&2
  exit 1
fi
if grep -q ERRSVG "$in"; then  # what mmdc does for a bad pie, radar or treemap: exit 0, error diagram
  echo '<svg aria-roledescription="error"><text class="error-text">Syntax error in text</text></svg>' > "$out"
  exit 0
fi
if grep -q WORDSVG "$in"; then  # a good diagram whose label says error
  echo '<svg aria-roledescription="flowchart-v2"><text>error budget</text></svg>' > "$out"
  exit 0
fi
if grep -q BROKEN "$in"; then
  printf '\\nError: Parse error on line 2:\\n...BROKEN\\n---^\\nExpecting SQE, got SQS\\nParser.parseError (https://x.invalid/y.mjs:1:1)\\n    at #evaluate (file:///z.js:1:1)\\n' >&2
  exit 1
fi
echo '<svg/>' > "$out"
"""


def plan(*blocks, fence="```"):
    parts = ["# Plan\n"]
    for index, body in enumerate(blocks, 1):
        parts.append(f"Step {index}.\n\n{fence}mermaid\n{body}{fence}\n")
    return "\n".join(parts)


class FenceTests(unittest.TestCase):
    def blocks(self, text):
        sys.path.insert(0, str(ROOT / "bin"))
        import agentic_code
        return agentic_code.mermaid_blocks(text.splitlines())

    def test_fences_in_a_quote_a_deep_list_item_and_after_a_bom_are_found(self):
        for text in ("> Note:\n>\n> ```mermaid\n> graph TD\n>   A --> B\n> ```\n",
                     "1. Step\n\n    ```mermaid\n    graph TD\n      A --> B\n    ```\n",
                     "\ufeff```mermaid\ngraph TD\n  A --> B\n```\n"):
            with self.subTest(text=text[:12]):
                found = self.blocks(text)
                self.assertEqual(len(found), 1)
                self.assertEqual(found[0][1][0].strip(), "graph TD")
                self.assertFalse(any(line.lstrip().startswith(">") for line in found[0][1]))

    def test_a_mermaid_fence_shown_inside_another_code_block_is_not_a_diagram(self):
        self.assertEqual(self.blocks("````markdown\n```mermaid\ngraph TD\n```\n````\n"), [])


class DiagramTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.dir = Path(temp.name)
        self.bin = self.dir / "bin"
        self.bin.mkdir()
        mmdc = self.bin / "mmdc"
        mmdc.write_text(FAKE_MMDC)
        mmdc.chmod(0o755)
        self.chrome = self.dir / "chrome"
        self.chrome.write_text("")
        self.config_log = self.dir / "config.json"

    def run_check(self, *args, path=None, chrome=True):
        env = {k: v for k, v in os.environ.items() if k != "PUPPETEER_EXECUTABLE_PATH"}
        env["PATH"] = f"{self.bin}{os.pathsep}/usr/bin{os.pathsep}/bin" if path is None else path
        env["FAKE_CONFIG_LOG"] = str(self.config_log)
        env["HOME"] = str(self.dir / "home")  # never the mmdc a real profile install put in the user's home
        if chrome:
            env["PUPPETEER_EXECUTABLE_PATH"] = str(self.chrome)
        return subprocess.run([sys.executable, str(SCRIPT), "diagrams", *args], cwd=self.dir,
                              env=env, capture_output=True, text=True)

    def write(self, name, text):
        (self.dir / name).write_text(text)
        return name

    def test_an_error_diagram_drawn_with_exit_0_is_a_failure(self):
        self.write("pie.md", plan("pie\n  ERRSVG\n"))
        result = self.run_check("pie.md")
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("block 1 FAILED", result.stdout)
        self.assertIn("Syntax error in text", result.stdout)

    def test_a_good_diagram_that_mentions_error_still_passes(self):
        self.write("ok.md", plan("graph TD\n  A[WORDSVG error budget] --> B\n"))
        result = self.run_check("ok.md")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("block 1 ok", result.stdout)

    def test_broken_block_among_good_ones_fails_with_its_line_and_checks_every_block(self):
        self.write("plan.md", plan(DIAGRAM_OK, DIAGRAM_BAD + "BROKEN\n", DIAGRAM_OK))
        result = self.run_check("plan.md")
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("plan.md:5 block 1 ok", result.stdout)
        self.assertIn("plan.md:12 block 2 FAILED", result.stdout)
        self.assertIn("Parse error on line 2 (plan.md:14)", result.stdout)
        self.assertIn("plan.md:21 block 3 ok", result.stdout)
        self.assertIn("1 of 3 failed", result.stdout)
        self.assertNotIn("at #evaluate", result.stdout)
        self.assertNotIn("parseError", result.stdout)

    def test_every_block_valid_exits_zero(self):
        self.write("plan.md", plan(DIAGRAM_OK, DIAGRAM_OK))
        result = self.run_check("plan.md")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("2 mermaid blocks, all render", result.stdout)

    def test_puppeteer_config_points_at_the_chosen_browser(self):
        self.write("plan.md", plan(DIAGRAM_OK))
        self.assertEqual(self.run_check("plan.md").returncode, 0)
        self.assertEqual(json.loads(self.config_log.read_text())["executablePath"], str(self.chrome))

    def test_no_blocks_is_not_a_failure_and_needs_no_renderer(self):
        self.write("plan.md", "# Plan\n\n```python\nprint(1)\n```\n")
        result = self.run_check("plan.md", path="/usr/bin:/bin", chrome=False)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("no mermaid blocks", result.stdout)

    def test_missing_renderer_gives_the_install_hint(self):
        self.write("plan.md", plan(DIAGRAM_OK))
        result = self.run_check("plan.md", path="/usr/bin:/bin")
        self.assertEqual(result.returncode, 2)
        self.assertIn("mmdc not found", result.stderr)
        self.assertIn("agentic-tools install --profile diagrams --apply", result.stderr)

    def test_missing_browser_gives_the_override_hint(self):
        self.write("plan.md", plan(DIAGRAM_OK))
        from unittest import mock
        sys.path.insert(0, str(ROOT / "bin"))
        import agentic_code
        env = {k: v for k, v in os.environ.items() if k != "PUPPETEER_EXECUTABLE_PATH"}
        env["PATH"] = f"{self.bin}{os.pathsep}/usr/bin{os.pathsep}/bin"  # the fake mmdc, so the browser check runs
        with mock.patch.dict(os.environ, env, clear=True), \
                mock.patch.object(agentic_code, "CHROME_CANDIDATES", ()), \
                mock.patch("sys.stderr") as stderr:
            code = agentic_code.main(["diagrams", str(self.dir / "plan.md")])
        self.assertEqual(code, 2)
        written = "".join(call.args[0] for call in stderr.write.call_args_list)
        self.assertIn("PUPPETEER_EXECUTABLE_PATH", written)

    def test_browser_launch_failure_is_a_tool_error_not_a_syntax_error(self):
        self.write("plan.md", plan(DIAGRAM_OK + "NOBROWSER\n"))
        result = self.run_check("plan.md")
        self.assertEqual(result.returncode, 2)
        self.assertIn("Browser was not found", result.stderr)
        self.assertNotIn("FAILED", result.stdout)

    def test_renderer_that_hangs_times_out_as_a_tool_error(self):
        self.write("plan.md", plan(DIAGRAM_OK + "HANG\n"))
        result = self.run_check("plan.md", "--timeout", "1")
        self.assertEqual(result.returncode, 2)
        self.assertIn("timed out", result.stderr)
        child = Path(str(self.config_log) + ".child")
        if child.is_file():  # the browser stand-in mmdc started must be gone too
            pid = int(child.read_text())
            time.sleep(0.2)
            with self.assertRaises(ProcessLookupError):
                os.kill(pid, 0)

    def test_unclosed_fence_is_reported_as_broken(self):
        self.write("plan.md", "# Plan\n\n```mermaid\ngraph TD\n  A --> B\n")
        result = self.run_check("plan.md")
        self.assertEqual(result.returncode, 1)
        self.assertIn("plan.md:3 block 1 FAILED: fence never closed", result.stdout)

    def test_tilde_and_indented_fences_count_but_quoted_examples_do_not(self):
        quoted = ("Docs show the syntax:\n\n````markdown\n```mermaid\nBROKEN\n```\n````\n\n"
                  "```mermaid-live\nBROKEN\n```\n\n   ~~~mermaid\n" + DIAGRAM_OK + "   ~~~\n")
        self.write("plan.md", quoted)
        result = self.run_check("plan.md")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("1 mermaid block, all render", result.stdout)

    def test_several_files_and_a_missing_file(self):
        self.write("a.md", plan(DIAGRAM_OK))
        self.write("b.md", plan(DIAGRAM_OK + "BROKEN\n"))
        result = self.run_check("a.md", "b.md")
        self.assertEqual(result.returncode, 1)
        self.assertIn("a.md:", result.stdout)
        self.assertIn("b.md:5 block 1 FAILED", result.stdout)
        missing = self.run_check("a.md", "gone.md")
        self.assertEqual(missing.returncode, 2)
        self.assertIn("gone.md", missing.stderr)

    def test_empty_file_has_no_blocks(self):
        self.write("empty.md", "")
        self.assertIn("no mermaid blocks", self.run_check("empty.md").stdout)


MMDC = shutil.which("mmdc") or (Path.home() / ".local/share/agentic-tools/diagrams/node_modules/.bin/mmdc").is_file()


# Opt-in: it starts a real headless Chrome, which the default suite never does (macOS asks for data access).
@unittest.skipUnless(os.environ.get("AGENTIC_REAL_RENDER") == "1" and MMDC and (os.environ.get("PUPPETEER_EXECUTABLE_PATH") or any(
    Path(p).exists() for p in ("/usr/bin/google-chrome", "/usr/bin/chromium",
                               "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"))),
                     "set AGENTIC_REAL_RENDER=1; needs mermaid-cli and a Chrome or Chromium")
class RealRendererTests(unittest.TestCase):
    def test_real_mermaid_catches_the_syntax_error_a_reader_would_find(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "plan.md"
            path.write_text(plan(DIAGRAM_OK, DIAGRAM_BAD))
            result = subprocess.run([sys.executable, str(SCRIPT), "diagrams", str(path)],
                                    capture_output=True, text=True)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("block 1 ok", result.stdout)
        self.assertIn("block 2 FAILED", result.stdout)
        self.assertIn("Parse error on line 2", result.stdout)


if __name__ == "__main__":
    unittest.main()
