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


if __name__ == "__main__":
    unittest.main()
