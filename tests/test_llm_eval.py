"""Offline exact-fact checks for saved compact artifacts."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "bin"))
import llm_eval
import llm


class CompactEvaluation(unittest.TestCase):
    def setUp(self):
        self.expected = {"goal": "ship local compact", "next_action": "verify output",
                         "decisions": ["keep the ledger"], "constraints": ["no downloads"],
                         "files_touched": ["src/app.py"], "test_status": "pass"}
        self.actual = {**self.expected, "decisions": [{"text": "keep the ledger", "why": ""}],
                       "gaps": []}

    def test_exact_recovery_scores_all_expected_fields(self):
        result = llm_eval.score(self.actual, self.expected)
        self.assertTrue(result["passed"])
        self.assertEqual(result["matched"], result["expected_count"])
        self.assertEqual(result["missing"], {})
        self.assertEqual(result["unexpected"], {})

    def test_missing_and_unexpected_facts_are_separate(self):
        actual = {**self.actual, "constraints": [], "files_touched": ["src/invented.py"],
                  "gaps": ["missing_constraint"]}
        result = llm_eval.score(actual, self.expected)
        self.assertFalse(result["passed"])
        self.assertEqual(result["missing"]["constraints"], ["no downloads"])
        self.assertEqual(result["missing"]["files_touched"], ["src/app.py"])
        self.assertEqual(result["unexpected"]["files_touched"], ["src/invented.py"])
        self.assertEqual(result["gaps"], ["missing_constraint"])

    def test_normalized_recall_only_relaxes_case_spacing_and_terminal_punctuation(self):
        actual = {**self.actual, "goal": "Ship  local compact.",
                  "next_action": "Verify output.",
                  "decisions": [{"text": "Keep the ledger.", "why": ""}],
                  "constraints": ["No downloads."],
                  "files_touched": ["src/APP.py"]}
        result = llm_eval.score(actual, self.expected)
        self.assertEqual(result["matched"], 1)
        self.assertEqual(result["normalized_matched"], 5)
        self.assertEqual(result["normalized_recall"], 0.8333)

    def test_cli_scores_files_without_model(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            actual = folder / "compact.json"
            expected = folder / "expected.json"
            actual.write_text(json.dumps(self.actual))
            expected.write_text(json.dumps(self.expected))
            self.assertEqual(llm.main(["eval", "--compact", str(actual), "--expected", str(expected)]), 0)
