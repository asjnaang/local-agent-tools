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


if __name__ == "__main__":
    unittest.main()
