"""Definition-level reads must find the right span, stay bounded and fail clearly."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "bin"))
sys.path.insert(0, str(ROOT / "benchmarks"))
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


HAS_AST_GREP = bool(shutil.which("ast-grep"))
REF_SAMPLES = {  # one definition and two calls each, beside a string, a comment and a property look-alike
    "a.kt": "class Cart {\n    fun applyDiscount(p: Int): Int = p\n}\nfun total(c: Cart): Int {\n"
            "    // applyDiscount in a comment\n    val s = \"applyDiscount\"\n    val r = c.applyDiscount\n"
            "    return c.applyDiscount(1) + applyDiscount(2)\n}\n",
    "a.ts": "export function applyDiscount(p: number) { return p; }\nfunction total(c: any) {\n"
            "  // applyDiscount in a comment\n  const s = 'applyDiscount';\n  const r = c.applyDiscount;\n"
            "  return c.applyDiscount(1) + applyDiscount(2);\n}\n",
    "a.tsx": "const applyDiscount = (p: number) => p;\nfunction View() {\n  const s = 'applyDiscount';\n"
             "  return <b>{applyDiscount(1)}{props.applyDiscount}{x.applyDiscount(2)}</b>;\n}\n",
    "a.js": "class Cart {\n  applyDiscount(p) { return p; }\n}\nfunction total(c) {\n"
            "  /* applyDiscount */ const r = c.applyDiscount;\n  return c.applyDiscount(1) + new Cart().applyDiscount(2);\n}\n",
    "a.swift": "struct Cart {\n    func applyDiscount(p: Int) -> Int { return p }\n}\nfunc total(c: Cart) -> Int {\n"
               "    // applyDiscount in a comment\n    let s = \"applyDiscount\"\n    let r = c.applyDiscount\n"
               "    let a = c.applyDiscount(p: 1)\n    return a + applyDiscount(p: 2)\n}\n",
}


@unittest.skipUnless(HAS_AST_GREP, "ast-grep not installed")
class RefsTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.dir = Path(temp.name)

    def refs(self, *args):
        result = run("refs", *args, cwd=self.dir)
        self.assertIn(result.returncode, (0, 1), result.stderr)
        return result

    def test_two_calls_on_one_line_print_once_with_a_count(self):
        (self.dir / "m.py").write_text("def clip(x):\n    return x\n\n\ndef run():\n    return clip(clip(1))\n")
        out = self.refs("clip", ".").stdout
        self.assertEqual(out.count("m.py:6"), 1, out)
        self.assertIn("(2 calls)", out)
        self.assertEqual(len(json.loads(self.refs("clip", ".", "--json").stdout)["calls"]), 2)  # JSON keeps each

    def test_python_definitions_and_calls_with_enclosing_function_and_no_look_alikes(self):
        from code_fixture import DECOYS, write_repo
        facts = write_repo(self.dir, modules=10, filler=2)
        result = self.refs(facts["name"], ".")
        self.assertEqual(result.returncode, 0)
        for path, line, enclosing in facts["definitions"] + facts["calls"]:
            self.assertIn(f"{path}:{line}", result.stdout)
        for _, _, caller in facts["calls"]:
            self.assertIn(caller, result.stdout)
        for decoy in DECOYS + ["import apply_discount"]:
            self.assertNotIn(decoy, result.stdout)
        data = json.loads(self.refs(facts["name"], ".", "--json").stdout)
        # By name, not resolved: same-name methods, a shadowing local and an unrelated module are listed too.
        by_name_defs = sum("def" in kind for _, _, kind in facts["by_name"])
        self.assertEqual(len(data["definitions"]), 1 + by_name_defs)
        self.assertGreater(len(data["calls"]), len(facts["calls"]))
        self.assertEqual(data["engine"], "ast-grep")
        self.assertGreater(data["other_mentions"], 0)  # imports, attributes, keyword arguments: counted, not listed

    def test_kotlin_typescript_tsx_javascript_and_swift(self):
        for name, source in REF_SAMPLES.items():
            (self.dir / name).write_text(source)
            data = json.loads(self.refs("applyDiscount", name, "--json").stdout)
            self.assertEqual(len(data["definitions"]), 1, (name, data))
            self.assertEqual(len(data["calls"]), 2, (name, data))
            texts = " ".join(c["text"] for c in data["calls"])
            self.assertNotIn("comment", texts, name)
            self.assertNotIn("'applyDiscount'", texts, name)
            self.assertNotIn('"applyDiscount"', texts, name)
        self.assertIn("in total", self.refs("applyDiscount", "a.kt").stdout)

    def test_name_only_in_strings_and_comments_is_no_match(self):
        (self.dir / "m.py").write_text('# apply_discount later\nx = "apply_discount"\n')
        result = self.refs("apply_discount", ".")
        self.assertEqual(result.returncode, 1)
        self.assertIn("No definition or call", result.stdout)
        self.assertIn("rg -n -w apply_discount", result.stdout)

    def test_absent_name_and_missing_path(self):
        (self.dir / "m.py").write_text("def f():\n    return 1\n")
        self.assertEqual(self.refs("absent", ".").returncode, 1)
        self.assertEqual(run("refs", "f", "nope", cwd=self.dir).returncode, 2)
        bad = run("refs", "K.m", ".", cwd=self.dir)
        self.assertEqual(bad.returncode, 2)
        self.assertIn("plain name", bad.stderr)

    def test_huge_result_is_bounded_with_a_truncation_notice(self):
        (self.dir / "m.py").write_text("def f():\n    pass\n" + "".join(f"def g{i}():\n    f()\n" for i in range(300)))
        result = self.refs("f", ".", "--limit", "10")
        self.assertEqual(result.returncode, 0)
        self.assertEqual(result.stdout.count("m.py:"), 10)
        self.assertIn("291 more; narrow PATH or raise --limit", result.stdout)
        data = json.loads(self.refs("f", ".", "--limit", "10", "--json").stdout)
        self.assertTrue(data["truncated"])
        self.assertEqual(data["total"], 301)

    def test_code_in_other_languages_is_named_and_prose_is_not(self):
        (self.dir / "m.py").write_text("def f():\n    pass\n\nf()\n")
        (self.dir / "x.go").write_text("package x\nfunc g() { f() }\n")
        (self.dir / "README.md").write_text("Call f() first.\n")
        (self.dir / "conf.json").write_text('{"f": 1}\n')
        result = self.refs("f", ".")
        self.assertEqual(result.returncode, 0)
        self.assertIn("1 file in unsupported languages not searched: x.go", result.stdout)
        self.assertNotIn("README.md", result.stdout)
        self.assertNotIn("conf.json", result.stdout)

    def test_jsx_elements_are_calls_of_a_component(self):
        (self.dir / "v.tsx").write_text(
            "export function Foo() { return null; }\n"
            "export function View() { return <div><Foo /><Foo></Foo>{Foo()}<ui.Foo /></div>; }\n")
        data = json.loads(self.refs("Foo", ".", "--json").stdout)
        self.assertEqual(len(data["calls"]), 4, data)
        (self.dir / "w.jsx").write_text("function Foo() { return null; }\nconst v = <Foo />;\n")
        self.assertEqual(len(json.loads(self.refs("Foo", "w.jsx", "--json").stdout)["calls"]), 1)

    def test_decorators_callable_references_and_function_valued_members(self):
        (self.dir / "d.py").write_text("def foo(f):\n    return f\n\n@foo\ndef g():\n    pass\n")
        (self.dir / "d.ts").write_text("function foo(t: any) {}\nclass C {\n  @foo\n  m() {}\n}\n")
        (self.dir / "d.kt").write_text("fun foo() = 1\nval a = ::foo\nval b = A::foo\n")
        (self.dir / "d.js").write_text("const o = { foo: function () {} };\nclass K {\n  foo = () => 1;\n}\n")
        kinds = {}
        for name in ("d.py", "d.ts", "d.kt", "d.js"):
            data = json.loads(self.refs("foo", name, "--json").stdout)
            kinds[name] = sorted(r["kind"] for r in data["definitions"] + data["calls"])
        self.assertEqual(kinds, {"d.py": ["def", "ref"], "d.ts": ["def", "ref"], "d.kt": ["def", "ref", "ref"],
                                 "d.js": ["def", "def"]})

    def test_a_minified_line_shows_the_call_site(self):
        (self.dir / "app.js").write_text("function f() {}\n" + "var a=1;" * 200 + "f(42);" + "var b=2;" * 200 + "\n")
        call = json.loads(self.refs("f", ".", "--json").stdout)["calls"][0]
        self.assertIn("f(42)", call["text"])
        self.assertLess(len(call["text"]), 200)

    def test_skipped_directories_are_skipped_with_or_without_rg(self):
        (self.dir / "m.py").write_text("def f():\n    pass\n")
        for skipped in ("build", "node_modules"):
            (self.dir / skipped).mkdir()
            (self.dir / skipped / "gen.py").write_text("f()\n")
        result = self.refs("f", ".")
        self.assertNotIn("gen.py", result.stdout)

    def test_definitions_name_their_class(self):
        (self.dir / "m.py").write_text("class Ledger:\n    def f(self):\n        pass\n")
        self.assertIn("Ledger.f", self.refs("f", ".").stdout)


def fake_tool(directory, name, script):
    directory.mkdir(exist_ok=True)
    (directory / name).write_text("#!/bin/sh\n" + script)
    (directory / name).chmod(0o755)
    if shutil.which("rg") and not (directory / "rg").exists():
        os.symlink(shutil.which("rg"), directory / "rg")
    return str(directory)


class RefsWithoutAstGrepTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.dir = Path(temp.name)
        (self.dir / "m.py").write_text("def f():\n    pass\n\nf()\n")
        (self.dir / "a.ts").write_text("function alpha() {}\n")

    def run_with(self, path, *args):
        return subprocess.run([sys.executable, str(SCRIPT), *args], cwd=self.dir, capture_output=True, text=True,
                              env={"PATH": path})

    def test_an_sg_that_is_not_ast_grep_is_ignored(self):
        # Linux ships `sg` as newgrp: it must neither answer refs nor label an outline as ast-grep.
        path = fake_tool(self.dir / "bin", "sg", "echo \"sg: unrecognized option '$2'\" >&2\nexit 1\n")
        result = self.run_with(path, "refs", "f", ".")
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertIn("ast-grep", result.stderr)
        self.assertEqual(json.loads(self.run_with(path, "outline", "a.ts", "--json").stdout)["engine"],
                         "heuristic (approximate)")

    def test_ast_grep_output_that_is_not_json_is_an_error(self):
        path = fake_tool(self.dir / "bin", "ast-grep", "echo 'error: something broke' >&2\nexit 1\n")
        result = self.run_with(path, "refs", "f", ".")
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertIn("ast-grep", result.stderr)

    def test_missing_ast_grep_is_a_clear_error_not_an_empty_result(self):
        with tempfile.TemporaryDirectory() as temp:
            (Path(temp) / "m.py").write_text("def f():\n    pass\n\nf()\n")
            result = subprocess.run([sys.executable, str(SCRIPT), "refs", "f", "."], cwd=temp, capture_output=True,
                                    text=True, env={"PATH": temp})
        self.assertEqual(result.returncode, 2)
        self.assertEqual(result.stdout, "")
        self.assertIn("ast-grep", result.stderr)
        self.assertIn("rg -n -w f", result.stderr)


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


def run_bytes(*args, cwd):
    return subprocess.run([sys.executable, str(SCRIPT), "diff", *args], cwd=cwd, capture_output=True)


class DiffEdgeTests(unittest.TestCase):
    """Content `diff` must neither change nor let past its budget: line endings, separators, merges."""

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.dir = Path(temp.name)
        git(self.dir, "init", "-q", "-b", "main")

    def commit(self, name, data, message):
        (self.dir / name).write_bytes(data)
        git(self.dir, "add", "-A")
        git(self.dir, "commit", "-q", "-m", message)

    def conflict(self, name, base, side, main):
        self.commit(name, base, "base")
        git(self.dir, "checkout", "-q", "-b", "side")
        self.commit(name, side, "side")
        git(self.dir, "checkout", "-q", "main")
        self.commit(name, main, "main")
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", "merge", "side"],
                       cwd=self.dir, capture_output=True)

    def test_crlf_to_lf_change_stays_visible(self):
        self.commit("w.txt", b"x\r\ny\r\n", "crlf")
        (self.dir / "w.txt").write_bytes(b"x\ny\n")
        out = run_bytes("w.txt", cwd=self.dir)
        self.assertEqual(out.returncode, 0, out.stderr)
        lines = out.stdout.decode().split("\n")
        self.assertIn("-x^M", lines)  # without a visible mark the -x/+x pair looks identical
        self.assertIn("+x", lines)
        self.assertNotIn(b"\r", out.stdout)  # a raw CR is dropped by text readers; the mark replaces it
        self.assertIn("carriage return", out.stdout.decode())

    def test_form_feed_and_line_separator_do_not_split_a_diff_line(self):
        self.commit("f.py", "a\x0cb\nc\u2028d\nend\n".encode(), "ff")
        (self.dir / "f.py").write_bytes("a\x0cb\nc\u2028d\nEND\n".encode())
        out = run_bytes("f.py", cwd=self.dir).stdout.decode()
        lines = out.split("\n")
        self.assertIn(" a\x0cb", lines)
        self.assertIn(" c\u2028d", lines)

    def test_conflicted_file_respects_max_lines_and_hunks(self):
        self.conflict("c.txt", "".join(f"{i}\n" for i in range(500)).encode(),
                      "".join(f"{i} side\n" for i in range(500)).encode(),
                      "".join(f"{i} main\n" for i in range(500)).encode())
        out = run_bytes("c.txt", "--max-lines", "20", cwd=self.dir)
        self.assertEqual(out.returncode, 0, out.stderr)
        text = out.stdout.decode()
        self.assertLess(len(text.splitlines()), 40, "combined diff ignored --max-lines")
        self.assertIn("1 hunk", text)
        self.assertIn("not shown", text)
        self.assertIn("U  ", text)
        one = run_bytes("c.txt", "--hunk", "1", "--max-lines", "30", cwd=self.dir).stdout.decode()
        self.assertLess(len(one.splitlines()), 40)
        self.assertIn("975 more lines not shown", one)

    def test_merge_commit_range_lists_files_instead_of_a_traceback(self):
        self.conflict("m.txt", b"0\n", b"side\n", b"main\n")
        git(self.dir, "checkout", "--theirs", "m.txt")
        git(self.dir, "add", "m.txt")
        git(self.dir, "commit", "-q", "-m", "merge")
        out = run_bytes("--rev", "HEAD^!", cwd=self.dir)
        self.assertNotIn(b"Traceback", out.stderr)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn(b"m.txt", out.stdout)
        self.assertNotIn(b"Traceback", run_bytes("m.txt", "--rev", "HEAD^!", cwd=self.dir).stderr)

    def test_path_starting_with_a_dash_after_double_dash(self):
        self.commit("-dash.txt", b"a\n", "base")
        (self.dir / "-dash.txt").write_bytes(b"b\n")
        out = run_bytes("--", "-dash.txt", cwd=self.dir)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn(b"+b", out.stdout)

    def test_max_lines_and_limit_below_one_are_rejected(self):
        self.commit("a.txt", b"a\n", "base")
        (self.dir / "a.txt").write_bytes(b"b\n")
        for flag in ("--max-lines", "--limit"):
            out = run_bytes("a.txt", flag, "0", cwd=self.dir)
            self.assertEqual(out.returncode, 2, flag)
            self.assertIn(b"at least 1", out.stderr)

    def test_untracked_files_are_counted_not_hidden(self):
        self.commit("a.txt", b"a\n", "base")
        (self.dir / "new.txt").write_bytes(b"n\n")
        empty = run_bytes(cwd=self.dir)
        self.assertEqual(empty.returncode, 1)
        self.assertIn(b"1 untracked file", empty.stdout)
        (self.dir / "a.txt").write_bytes(b"b\n")
        self.assertIn(b"1 untracked file", run_bytes(cwd=self.dir).stdout)
        self.assertNotIn(b"untracked", run_bytes("--staged", cwd=self.dir).stdout)

    def test_copied_file_is_listed_as_a_copy_and_found_by_its_own_name(self):
        source = "".join(f"line {i}\n" for i in range(40)).encode()
        self.commit("orig.py", source, "base")
        (self.dir / "orig.py").write_bytes(source + b"tail\n")
        (self.dir / "copy.py").write_bytes(source)
        git(self.dir, "add", "-A")
        listing = run_bytes("--staged", cwd=self.dir).stdout.decode()
        self.assertIn("orig.py -> copy.py", listing)
        self.assertRegex(listing, r"C\d+ ")
        self.assertIn("+tail", run_bytes("orig.py", "--staged", cwd=self.dir).stdout.decode())

    def test_file_view_drops_redundant_git_header_lines_but_keeps_meaningful_ones(self):
        self.commit("a.txt", b"a\n", "base")
        (self.dir / "a.txt").write_bytes(b"b\n")
        (self.dir / "a.txt").chmod(0o755)
        out = run_bytes("a.txt", cwd=self.dir).stdout.decode()
        self.assertNotIn("diff --git", out)
        self.assertNotIn("\nindex ", out)
        self.assertNotIn("+++ b/", out)
        self.assertIn("new mode 100755", out)

    def test_truncated_view_maps_every_hidden_hunk_by_its_context(self):
        body = "".join(f"def handle_{i}():\n" + "    pass\n" * 8 + "    return 0\n" for i in range(60))
        self.commit("big.py", body.encode(), "base")
        (self.dir / "big.py").write_bytes(body.replace("return 0", "return 1").encode())
        out = run_bytes("big.py", "--max-lines", "16", cwd=self.dir).stdout.decode()
        self.assertIn("60 hunks", out)
        self.assertRegex(out, r"hunk 58 .*def handle_57")  # git names each hunk by the enclosing def
        self.assertIn("+    return 1", run_bytes("big.py", "--hunk", "58", cwd=self.dir).stdout.decode())

if __name__ == "__main__":
    unittest.main()


class SearchTests(unittest.TestCase):
    """`search` ranks definitions by a description; results follow the files, never a stale cache."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)
        self.cache = self.tmp / "cache"
        self.env = {**os.environ, "XDG_CACHE_HOME": str(self.cache)}
        self.repo = self.tmp / "repo"
        self.repo.mkdir()

    def search(self, *args, cwd=None):
        proc = subprocess.run([sys.executable, str(SCRIPT), "search", *args], cwd=cwd or self.repo,
                              capture_output=True, text=True, env=self.env)
        return proc

    def found(self, query, *paths):
        proc = self.search("--json", query, *(paths or ["."]))
        if proc.returncode == 1:
            return []
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return [(r["path"], r["name"]) for r in json.loads(proc.stdout)["results"]]

    def write(self, name, text, bump=0):
        path = self.repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        stat = path.stat()
        os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns + bump))
        return path

    def test_description_finds_the_definition_by_split_and_stemmed_words(self):
        self.write("a.py", "def join_hyphenated_words(text):\n    return text.replace('-\\n', '')\n\n"
                           "def unrelated():\n    return 1\n")
        self.assertEqual(self.found("joining words that were hyphenated")[0], ("a.py", "join_hyphenated_words"))

    def test_edits_renames_and_deletions_are_seen_after_a_cached_search(self):
        path = self.write("a.py", "def foo():\n    return 'widget'\n")
        self.assertEqual(self.found("widget"), [("a.py", "foo")])
        self.write("a.py", "def bar():\n    return 'widget'\n", bump=10_000_000)
        self.assertEqual(self.found("widget"), [("a.py", "bar")])
        path.unlink()
        self.assertEqual(self.search("widget").returncode, 1)

    def test_fresh_and_cached_runs_agree(self):
        self.write("a.py", "def load_settings():\n    '''Read settings from disk.'''\n")
        self.write("b.py", "def save_settings():\n    '''Write settings to disk.'''\n")
        first = self.search("--json", "read settings").stdout
        self.assertTrue(any(self.cache.rglob("*.json")))
        self.assertEqual(self.search("--json", "read settings").stdout, first)

    def test_two_files_with_the_same_name_are_separate_results(self):
        self.write("one/a.py", "def load():\n    return 'config file'\n")
        self.write("two/a.py", "def load():\n    return 'config file'\n")
        self.assertEqual(sorted(self.found("load config file")), [("one/a.py", "load"), ("two/a.py", "load")])

    def test_an_exact_name_ranks_its_definition_first(self):
        self.write("a.py", "def check_endpoint(url):\n    return url\n")
        self.write("b.py", "def caller():\n" + "    check_endpoint(1)  # check endpoint again\n" * 30)
        self.assertEqual(self.found("check_endpoint"), [("a.py", "check_endpoint")])
        proc = self.search("check_endpoint")
        self.assertIn("callers: agentic-code refs check_endpoint", proc.stdout)
        self.assertEqual(len(proc.stdout.splitlines()), 3)

    def test_methods_are_their_own_results_and_a_class_keeps_only_its_own_lines(self):
        self.write("a.py", "class Store:\n    '''Keeps records.'''\n    def flush_rows(self):\n"
                           "        return 'flush'\n")
        found = self.found("flush rows")
        self.assertEqual(found[0], ("a.py", "Store.flush_rows"))
        self.assertNotIn(("a.py", "Store"), found)

    def test_output_is_bounded_and_names_one_matching_line(self):
        for i in range(20):
            self.write(f"m{i}.py", f"def parse_{i}():\n    return 'parse the header {'x' * 400}'\n")
        proc = self.search("--limit", "3", "parse header")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        lines = proc.stdout.splitlines()
        self.assertEqual(len(lines), 1 + 3 * 2)
        self.assertTrue(lines[0].startswith("3 of 20 matching definitions"))
        self.assertTrue(all(len(line) < 260 for line in lines))

    def test_broken_and_other_language_files_still_search_and_prose_is_skipped(self):
        self.write("broken.py", "def half_written(:\n    return 'gizmo'\n")
        self.write("a.js", "function renderGizmo() {\n  return 'gizmo';\n}\n")
        self.write("notes.md", "gizmo gizmo gizmo\n")
        found = self.found("gizmo")
        self.assertIn(("a.js", "renderGizmo"), found)
        self.assertNotIn("notes.md", [p for p, _ in found])

    def test_empty_or_stop_word_queries_are_errors_and_no_match_exits_one(self):
        self.write("a.py", "def foo():\n    return 1\n")
        for query in ("", "the of and"):
            proc = self.search(query)
            self.assertEqual(proc.returncode, 2)
            self.assertIn("no searchable words", proc.stderr)
        self.assertEqual(self.search("zebra").returncode, 1)
        self.assertEqual(self.search("foo", "missing-dir").returncode, 2)

    def test_cache_is_keyed_by_resolved_root_and_survives_corruption_and_no_write_access(self):
        self.write("x/src/a.py", "def alpha():\n    return 'beacon'\n")
        self.write("y/src/b.py", "def beta():\n    return 'beacon'\n")
        self.assertEqual(self.found("beacon", "x/src"), [("x/src/a.py", "alpha")])
        proc = self.search("--json", "beacon", "src", cwd=self.repo / "y")
        self.assertEqual([(r["path"], r["name"]) for r in json.loads(proc.stdout)["results"]], [("src/b.py", "beta")])
        for cache in self.cache.rglob("*.json"):
            cache.write_text("{not json")
        self.assertEqual(self.found("beacon", "x/src"), [("x/src/a.py", "alpha")])
        blocked = self.tmp / "blocked"
        blocked.write_text("a file where the cache folder would go")
        self.env["XDG_CACHE_HOME"] = str(blocked)
        self.assertEqual(self.found("beacon", "x/src"), [("x/src/a.py", "alpha")])

    def test_ranking_needs_no_sqlite_and_parses_as_python_3_9(self):
        import ast
        source = SCRIPT.read_text()
        ast.parse(source, feature_version=(3, 9))
        self.assertNotIn("sqlite", source)
