"""Repeatable, local-only compact comparison runs."""
import json
import io
import platform
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "bin"))
import llm_suite
import llm


class CompactSuite(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.suite = self.root / "cases"
        case = self.suite / "feature"
        case.mkdir(parents=True)
        (case / "chat.md").write_text("Goal: ship a feature.\nDecision: Keep local evidence.\n"
                                       "Touched src/app.py.\nNext: review output.\n")
        (case / "test.log").write_text("2 tests passed\n")
        (case / "src").mkdir()
        (case / "src/app.py").write_text("print('fixture')\n")
        (case / "expected.json").write_text(json.dumps({
            "goal": "ship a feature.", "next_action": "review output.",
            "decisions": ["Keep local evidence."], "constraints": [],
            "files_touched": ["src/app.py"], "test_status": "pass"}))
        (self.suite / "cases.json").write_text(json.dumps({"schema": "compact-suite/v1", "cases": [
            {"id": "feature", "chat": "feature/chat.md", "notes": "feature/test.log",
             "attachments": ["feature/src/app.py"], "expected": "feature/expected.json"}]}))

    def test_assemble_case_reads_chat_files_and_log_with_hashes(self):
        case = llm_suite.load_suite(self.suite)[0]
        assembled = llm_suite.assemble_case(self.suite, case)
        self.assertIn("Goal: ship a feature.", assembled["transcript"])
        self.assertIn("print('fixture')", assembled["transcript"])
        self.assertIn("2 tests passed", assembled["notes"])
        self.assertEqual(len(assembled["source_hashes"]), 4)

    def test_rejects_suite_path_escape(self):
        (self.suite / "cases.json").write_text(json.dumps({"schema": "compact-suite/v1", "cases": [
            {"id": "feature", "chat": "../../secret", "expected": "feature/expected.json"}]}))
        with self.assertRaisesRegex(ValueError, "outside suite"):
            llm_suite.assemble_case(self.suite, llm_suite.load_suite(self.suite)[0])

    def test_run_import_compare_keep_provider_outputs_separate(self):
        def stub(prompt, model_id, max_tokens=1024):
            return {"facts": [], "decisions": [], "constraints": [], "files": [], "questions": []}
        root = self.root / "runs"
        local = llm_suite.run_suite(self.suite, root, "org/model", "run-1", generate_fn=stub)
        self.assertEqual(local["provider"], "local")
        self.assertTrue(local["passed"])
        self.assertEqual(local["environment"]["machine"], platform.machine())
        self.assertIn("model_revision", local)
        self.assertEqual(local["normalized_recall"], 1.0)
        local_dir = root / "local/org--model/run-1"
        saved = local_dir / "feature/output/compact.json"
        self.assertTrue(saved.is_file())
        self.assertIn("source_hashes", json.loads((local_dir / "feature/source.json").read_text()))
        with self.assertRaises(FileExistsError):
            llm_suite.run_suite(self.suite, root, "org/model", "run-1", generate_fn=stub)
        imports = self.root / "imports"
        imports.mkdir()
        (imports / "feature.json").write_bytes(saved.read_bytes())
        (imports / "feature.usage.json").write_text('{"input_tokens": 500, "output_tokens": 100}')
        cloud = llm_suite.import_suite(self.suite, imports, root, "claude", "sonnet", "run-1")
        self.assertEqual(cloud["provider"], "claude")
        self.assertTrue((root / "claude/sonnet/run-1/feature/output/compact.json").is_file())
        self.assertEqual(cloud["cases"][0]["usage"]["input_tokens"], 500)
        compared = llm_suite.compare_runs([local_dir, root / "claude/sonnet/run-1"])
        self.assertEqual(len(compared["runs"]), 2)
        self.assertEqual(compared["runs"][0]["exact_recall"], 1.0)
        self.assertEqual(compared["runs"][0]["normalized_recall"], 1.0)

    def test_cli_imports_saved_compact_without_model(self):
        imports = self.root / "imports"
        imports.mkdir()
        expected = json.loads((self.suite / "feature/expected.json").read_text())
        (imports / "feature.json").write_text(json.dumps({**expected,
            "decisions": [{"text": "Keep local evidence.", "why": ""}], "gaps": []}))
        output = io.StringIO()
        with redirect_stdout(output):
            code = llm.main(["benchmark", "import", "--suite", str(self.suite),
                             "--input-dir", str(imports), "--out", str(self.root / "runs"),
                             "--provider", "claude", "--model", "test-model", "--run-id", "run-1"])
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(output.getvalue())["provider"], "claude")

    def test_messy_suite_keeps_gold_out_of_model_input(self):
        suite = ROOT / "benchmarks/compact/cases/messy"
        cases = llm_suite.load_suite(suite)
        self.assertEqual({case["id"] for case in cases},
                         {"design-reversal", "ci-sequence", "tool-output-injection"})
        for case in cases:
            assembled = llm_suite.assemble_case(suite, case)
            expected = json.loads((suite / case["expected"]).read_text())
            self.assertEqual(set(expected), {"goal", "next_action", "decisions",
                                             "constraints", "files_touched", "test_status"})
            self.assertNotIn('"expected_count"', assembled["transcript"])
            self.assertNotIn(case["expected"], assembled["transcript"])
            self.assertTrue((suite / case["id"] / "review.md").is_file())
        ci = next(case for case in cases if case["id"] == "ci-sequence")
        self.assertGreater(len(llm_suite.assemble_case(suite, ci)["transcript"]), 12000)
