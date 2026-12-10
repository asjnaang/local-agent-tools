"""Definition-level reads must find the right span, stay bounded and fail clearly."""
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "bin"))
import agentic_code

SCRIPT = ROOT / "bin/agentic_code.py"
SAMPLES = {
    "a.js": "function alpha(x) {\n  return x;\n}\nclass Beta {\n  gamma() { return 2; }\n}\n"
            "const delta = (y) => {\n  return y;\n};\nconst plain = 3;\n",
    "a.ts": "interface Shape {\n  area(): number;\n}\ntype Id = string;\nfunction alpha() {}\n",
    "a.tsx": "function View() {\n  return null;\n}\n",
    "a.kt": "class Foo {\n    fun bar(): Int {\n        return 1\n    }\n}\nfun top() = 3\n",
    "a.swift": "struct S {\n    func m() {}\n}\nfunc f() {}\n",
    "a.go": "package x\ntype T struct{}\nfunc (t T) M() {}\n",
    "a.rs": "struct S;\nimpl S {\n    fn m(&self) {}\n}\n",
    "A.java": "class C {\n  void m() {}\n}\n",
    "a.sh": "f() {\n  echo hi\n}\n",
    "a.rb": "module M\n  def m; end\nend\n",
    "a.c": "int f(void) { return 0; }\n",
    "a.cpp": "class K { void m(); };\nint f() { return 0; }\n",
}
EXPECTED = {"a.js": {"alpha", "Beta", "gamma", "delta"}, "a.ts": {"Shape", "Id", "alpha"},
            "a.tsx": {"View"}, "a.kt": {"Foo", "bar", "top"}, "a.swift": {"S", "m", "f"},
            "a.go": {"T", "M"}, "a.rs": {"S", "m"}, "A.java": {"C", "m"}, "a.sh": {"f"},
            "a.rb": {"M", "m"}, "a.c": {"f"}, "a.cpp": {"K", "f"}}


def run(*args, cwd):
    return subprocess.run([sys.executable, str(SCRIPT), *args], cwd=cwd, capture_output=True, text=True)


class CodeTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.dir = Path(temp.name)
        (self.dir / "mod.py").write_text(
            "import os\n\n@decorator\ndef top():\n    pass\n\n\nclass K:\n    def m(self):\n"
            + "".join(f"        x{i} = {i}\n" for i in range(30)) + "        return 1\n")

    def test_python_outline_includes_decorators_and_nesting(self):
        data = json.loads(run("outline", "mod.py", "--json", cwd=self.dir).stdout)
        spans = {d["qualified"]: (d["start"], d["end"]) for d in data["definitions"]}
        self.assertEqual(data["engine"], "python-ast")
        self.assertEqual(spans["top"], (3, 5))  # starts at the decorator
        self.assertEqual(spans["K.m"], (9, 40))

    def test_symbol_qualified_name_is_bounded_with_a_continuation_hint(self):
        result = run("symbol", "K.m", ".", "--max-lines", "5", cwd=self.dir)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("mod.py:9-40 def K.m", result.stdout)
        self.assertIn("more lines: sed -n '14,40p'", result.stdout)
        self.assertNotIn("x20 = 20", result.stdout)

    def test_missing_symbol_and_missing_path_exit_codes(self):
        self.assertEqual(run("symbol", "absent", ".", cwd=self.dir).returncode, 1)
        self.assertEqual(run("symbol", "top", "nope", cwd=self.dir).returncode, 2)

    def test_unsupported_language_is_labelled_approximate(self):
        (self.dir / "x.tcl").write_text("def bar\n  body\n")
        self.assertIn("approximate", run("outline", "x.tcl", cwd=self.dir).stdout)

    def test_typed_signatures_name_the_function_not_the_return_type(self):
        self.assertEqual(agentic_code.definition_name("  public static void main(String[] a) {"), "main")
        self.assertEqual(agentic_code.definition_name("int f(void) {"), "f")
        self.assertEqual(agentic_code.definition_name("func (t T) M() {}"), "M")
        self.assertEqual(agentic_code.definition_name("const delta = (y) => {"), "delta")

    @unittest.skipUnless(shutil.which("ast-grep") or shutil.which("sg"), "ast-grep not installed")
    def test_every_language_rule_parses_and_finds_definitions(self):
        for name, source in SAMPLES.items():
            (self.dir / name).write_text(source)
            result = run("outline", name, "--json", cwd=self.dir)
            self.assertEqual(result.returncode, 0, f"{name}: {result.stderr}")
            data = json.loads(result.stdout)
            self.assertEqual(data["engine"], "ast-grep", name)
            self.assertEqual({d["name"] for d in data["definitions"]}, EXPECTED[name], name)


def git(cwd, *args):
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false",
                    *args], cwd=cwd, check=True, capture_output=True)


class DiffTests(unittest.TestCase):
    """`diff` lists every changed file first, then one file or hunk on request, never hiding a change."""

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.dir = Path(temp.name)
        git(self.dir, "init", "-q", "-b", "main")
        (self.dir / "pkg").mkdir()
        for i in range(12):
            (self.dir / "pkg" / f"mod{i:02d}.py").write_text(f"value = {i}\n")
        (self.dir / "old_name.py").write_text("".join(f"line {i}\n" for i in range(30)))
        (self.dir / "gone.txt").write_text("bye\n")
        (self.dir / "logo.bin").write_bytes(b"\x00\x01" * 50)
        git(self.dir, "add", "-A")
        git(self.dir, "commit", "-q", "-m", "base")

    def edit(self, name, text):
        (self.dir / name).write_text(text)

    def test_stat_lists_each_changed_file_with_counts_and_names_the_next_step(self):
        for i in range(12):
            self.edit(f"pkg/mod{i:02d}.py", f"value = {i + 1}\nextra = {i}\n")
        out = run("diff", cwd=self.dir)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("12 files changed, +24 -12", out.stdout)
        self.assertIn("M  +2 -1  pkg/mod07.py", out.stdout)
        self.assertIn("agentic-code diff FILE", out.stdout)
        self.assertNotIn("value = 8", out.stdout)  # no hunks until one file is asked for

    def test_one_file_shows_only_that_files_diff(self):
        self.edit("pkg/mod03.py", "value = 300\n")
        self.edit("pkg/mod04.py", "value = 400\n")
        out = run("diff", "pkg/mod03.py", cwd=self.dir)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("+value = 300", out.stdout)
        self.assertNotIn("400", out.stdout)

    def test_rename_binary_and_deleted_files_are_listed_not_hidden(self):
        (self.dir / "old_name.py").rename(self.dir / "new_name.py")
        (self.dir / "gone.txt").unlink()
        (self.dir / "logo.bin").write_bytes(b"\x02\x03" * 70)
        git(self.dir, "add", "-A")
        out = run("diff", "--staged", cwd=self.dir).stdout
        self.assertIn("R100  +0 -0  old_name.py -> new_name.py", out)
        self.assertIn("D  +0 -1  gone.txt", out)
        self.assertIn("M  binary  logo.bin", out)
        self.assertIn("3 files changed", out)

    def test_renamed_file_is_found_by_either_name_with_its_edits(self):
        (self.dir / "old_name.py").rename(self.dir / "new_name.py")
        self.edit("new_name.py", "".join(f"line {i}\n" for i in range(29)) + "changed\n")
        git(self.dir, "add", "-A")
        for name in ("new_name.py", "old_name.py"):
            out = run("diff", "--staged", name, cwd=self.dir)
            self.assertEqual(out.returncode, 0, out.stderr)
            self.assertIn("rename from old_name.py", out.stdout)
            self.assertIn("+changed", out.stdout)

    def test_binary_file_view_says_it_is_binary(self):
        (self.dir / "logo.bin").write_bytes(b"\x02\x03" * 70)
        out = run("diff", "logo.bin", cwd=self.dir)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("Binary files", out.stdout)

    def test_deleted_file_view_shows_the_removed_lines(self):
        (self.dir / "gone.txt").unlink()
        out = run("diff", "gone.txt", cwd=self.dir)
        self.assertIn("-bye", out.stdout)
        self.assertIn("deleted file mode", out.stdout)

    def test_file_not_in_the_diff_is_a_clear_no_match(self):
        self.edit("pkg/mod01.py", "value = 9\n")
        out = run("diff", "pkg/mod02.py", cwd=self.dir)
        self.assertEqual(out.returncode, 1)
        self.assertIn("pkg/mod02.py is not in this diff", out.stdout)
        self.assertIn("1 changed file", out.stdout)

    def test_empty_diff_says_so_and_points_at_staged_changes(self):
        out = run("diff", cwd=self.dir)
        self.assertEqual(out.returncode, 1)
        self.assertIn("No changes", out.stdout)
        self.edit("pkg/mod01.py", "value = 9\n")
        git(self.dir, "add", "-A")
        out = run("diff", cwd=self.dir)
        self.assertEqual(out.returncode, 1)
        self.assertIn("--staged", out.stdout)

    def test_staged_and_unstaged_are_separate(self):
        self.edit("pkg/mod01.py", "value = 9\n")
        git(self.dir, "add", "-A")
        self.edit("pkg/mod02.py", "value = 8\n")
        unstaged = run("diff", cwd=self.dir).stdout
        staged = run("diff", "--staged", cwd=self.dir).stdout
        self.assertIn("mod02.py", unstaged)
        self.assertNotIn("mod01.py", unstaged)
        self.assertIn("mod01.py", staged)
        self.assertNotIn("mod02.py", staged)

    def test_rev_compares_against_a_commit(self):
        self.edit("pkg/mod01.py", "value = 9\n")
        git(self.dir, "commit", "-q", "-am", "next")
        self.assertEqual(run("diff", cwd=self.dir).returncode, 1)
        out = run("diff", "--rev", "HEAD~1", cwd=self.dir)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("pkg/mod01.py", out.stdout)

    def test_huge_file_is_truncated_with_a_notice_and_hunks_are_addressable(self):
        self.edit("old_name.py", "".join(f"line {i}\n" if i % 10 else f"edited {i}\n" for i in range(30)))
        (self.dir / "big.py").write_text("".join(f"row {i}\n" for i in range(400)))
        git(self.dir, "add", "-N", "big.py")
        out = run("diff", "big.py", "--max-lines", "20", cwd=self.dir)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("+row 0", out.stdout)
        self.assertNotIn("+row 399", out.stdout)
        self.assertRegex(out.stdout, r"\.\.\. \d+ more lines")
        self.assertIn("--max-lines", out.stdout)
        many = run("diff", "old_name.py", cwd=self.dir).stdout
        self.assertIn("3 hunks", many)
        second = run("diff", "old_name.py", "--hunk", "2", cwd=self.dir).stdout
        self.assertIn("edited 10", second)
        self.assertNotIn("edited 20", second)
        self.assertNotIn("edited 0", second)

    def test_hunk_out_of_range_exits_1_and_names_the_count(self):
        self.edit("pkg/mod01.py", "value = 9\n")
        out = run("diff", "pkg/mod01.py", "--hunk", "4", cwd=self.dir)
        self.assertEqual(out.returncode, 1)
        self.assertIn("1 hunk", out.stdout)

    def test_long_paths_are_not_abbreviated_and_long_lines_are_clipped(self):
        deep = "a_very_long_directory_name/another_long_directory_name/third_level_of_nesting/leaf.py"
        (self.dir / deep).parent.mkdir(parents=True)
        (self.dir / deep).write_text("x = '" + "y" * 600 + "'\n")
        git(self.dir, "add", "-N", deep)
        self.assertIn(deep, run("diff", cwd=self.dir).stdout)
        shown = run("diff", deep, cwd=self.dir).stdout
        self.assertIn("chars]", shown)
        self.assertLess(max(len(line) for line in shown.splitlines()), 300)

    def test_file_list_is_capped_with_a_count_of_the_rest(self):
        for i in range(12):
            self.edit(f"pkg/mod{i:02d}.py", "changed\n")
        out = run("diff", "--limit", "5", cwd=self.dir).stdout
        self.assertIn("12 files changed", out)
        self.assertIn("... 7 more files", out)

    def test_outside_a_repository_is_an_error(self):
        with tempfile.TemporaryDirectory() as plain:
            out = run("diff", cwd=plain)
        self.assertEqual(out.returncode, 2)
        self.assertIn("not a git repository", out.stderr)


if __name__ == "__main__":
    unittest.main()
