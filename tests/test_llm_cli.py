import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "bin"))
import llm

class CliTests(unittest.TestCase):
    def call(self, argv):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = llm.main(argv)
        return code, json.loads(out.getvalue())

    def test_models_preview_does_not_create_cache_entry(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {"HF_HUB_CACHE": tmp}):
            code, doc = self.call(["models", "--id", "mlx-community/Qwen3-14B-4bit"])
            self.assertEqual(code, 0)
            self.assertFalse(doc["applied"])
            self.assertTrue(any("snapshot_download" in part for part in doc["argv"]))
            self.assertEqual(doc["argv"][0], sys.executable)
            self.assertEqual(list(Path(tmp).iterdir()), [])

    def test_compact_missing_model_names_apply_command(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "t.txt"
            src.write_text("Goal: test")
            with patch.object(llm, "model_present", return_value=False):
                code, doc = self.call(["compact", "--transcript", str(src), "--out", str(Path(tmp) / "out"), "--model", "mlx-community/Qwen3-14B-4bit"])
            self.assertEqual(code, 1)
            self.assertIn("agentic-llm models", doc["error"])
            self.assertIn("--apply", doc["error"])

    def test_compact_cli_with_injected_generate(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "t.txt"
            src.write_text("Goal: test\nNext: done")
            stub = lambda *a, **k: {"facts": ["goal: test"], "files": [], "decisions": [], "constraints": [], "questions": []}
            with patch.object(llm, "model_present", return_value=True), patch.object(llm, "generate_json", side_effect=stub):
                code, doc = self.call(["compact", "--transcript", str(src), "--out", str(Path(tmp) / "out"), "--model", "stub"])
            self.assertEqual(code, 0)
            self.assertTrue(Path(doc["artifact_json"]).is_file())

    def test_generate_redacts_input_before_model_call(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "input.txt"
            src.write_text("password=secret")
            seen = []
            def stub(prompt, model_id, max_tokens=1024, **_kw):
                seen.append(prompt)
                return {"facts": [], "decisions": [], "constraints": [], "files": [], "questions": []}
            with patch.object(llm, "model_present", return_value=True), patch.object(llm, "generate_json", side_effect=stub):
                code, doc = self.call(["generate", "--task", "extract", "--model", "stub", "--input", str(src), "--schema", "extract"])
            self.assertEqual(code, 0)
            self.assertEqual(doc, {"facts": [], "decisions": [], "constraints": [], "files": [], "questions": []})
            self.assertNotIn("secret", seen[0])

    def test_generate_rejects_unknown_schema_before_model_call(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "input.txt"
            src.write_text("hi")
            with patch.object(llm, "model_present", return_value=True), patch.object(llm, "generate_json") as generate:
                code, doc = self.call(["generate", "--task", "extract", "--model", "stub", "--input", str(src), "--schema", "unknown"])
            self.assertEqual(code, 1)
            self.assertIn("unsupported schema", doc["error"])
            self.assertIn("extract", doc["error"])  # the error names the shapes that do work
            generate.assert_not_called()

    def test_generate_schema_defaults_to_the_task_shape(self):
        # A JSON Schema file path is not a shape name; leaving --schema out must just work.
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "input.txt"
            src.write_text("hi")
            reply = {"label": "ok"}
            with patch.object(llm, "model_present", return_value=True), patch.object(llm, "generate_json", return_value=reply):
                code, doc = self.call(["generate", "--task", "classify", "--model", "stub", "--input", str(src)])
            self.assertEqual((code, doc), (0, reply))

    def test_generate_rejects_object_missing_schema_fields(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "input.txt"
            src.write_text("hi")
            with patch.object(llm, "model_present", return_value=True), patch.object(llm, "generate_json", return_value={"ok": True}):
                code, doc = self.call(["generate", "--task", "extract", "--model", "stub", "--input", str(src), "--schema", "extract"])
            self.assertEqual(code, 1)
            self.assertIn("invalid extract response", doc["error"])

    def test_generate_compact_schema_reports_malformed_values_as_json_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "input.txt"
            src.write_text("hi")
            bad = {"schema": "agentic-compact/v1", "goal": "", "test_status": [], "gaps": None}
            with patch.object(llm, "model_present", return_value=True), patch.object(llm, "generate_json", return_value=bad):
                code, doc = self.call(["generate", "--task", "compact-chunk", "--model", "stub",
                                       "--input", str(src), "--schema", "agentic-compact/v1"])
            self.assertEqual(code, 1)
            self.assertIn("invalid agentic-compact/v1 response", doc["error"])
