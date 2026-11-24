import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "bin"))

import llm_common
import llm_compact


class CompactPipeline(unittest.TestCase):
    def test_malformed_chunk_is_retried_then_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "transcript.txt"
            src.write_text("Goal: preserve evidence\nNext: inspect result")
            prompts = []
            def malformed(prompt, model_id, max_tokens=1024):
                prompts.append(prompt)
                return {"facts": {"goal": "preserve evidence"}, "decisions": {},
                        "constraints": {}, "files": {}, "questions": {}}
            with self.assertRaisesRegex(ValueError, "invalid compact chunk"):
                llm_compact.compact(src, Path(tmp) / "out", model_id="stub", generate_fn=malformed)
            self.assertEqual(len(prompts), 2)
            self.assertIn('"facts"', prompts[0])
            self.assertFalse((Path(tmp) / "out/compact.json").exists())

    def test_labeled_evidence_survives_empty_model_extract(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "transcript.txt"
            src.write_text("Goal: publish a reliable toolkit.\n"
                           "Decision: Use a pinned browser package.\n"
                           "Constraint: Never download weights automatically.\n"
                           "Touched skills/local-agentic-tools/references/browser.md and bin/llm_compact.py.\n"
                           "Test: 94 Python tests passed. Two UI baselines failed.\n"
                           "Next: compare the compact with its source.\n")
            def empty(prompt, model_id, max_tokens=1024):
                if "Transcript edges" in prompt:
                    return {"goal": "", "next_action": ""}
                return {"facts": [], "decisions": [], "constraints": [], "files": [], "questions": []}
            result = llm_compact.compact(src, Path(tmp) / "out", model_id="stub", generate_fn=empty)
            doc = json.loads(Path(result["artifact_json"]).read_text())
            self.assertEqual(doc["goal"], "publish a reliable toolkit.")
            self.assertEqual(doc["next_action"], "compare the compact with its source.")
            self.assertEqual(doc["decisions"], [{"text": "Use a pinned browser package.", "why": ""}])
            self.assertEqual(doc["constraints"], ["Never download weights automatically."])
            self.assertEqual(doc["files_touched"], ["skills/local-agentic-tools/references/browser.md", "bin/llm_compact.py"])
            self.assertEqual(doc["test_status"], "fail")
            self.assertNotIn("missing_goal", doc["gaps"])

    def test_final_model_cannot_rephrase_labeled_goal(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "transcript.txt"
            src.write_text("Goal: ship local compact.\nNext: inspect output.")
            def changed(prompt, model_id, max_tokens=1024):
                if "Transcript edges" in prompt:
                    return {"goal": "ship local compact", "next_action": "inspect output."}
                return {"facts": [], "decisions": [], "constraints": [], "files": [], "questions": []}
            doc_path = llm_compact.compact(src, Path(tmp) / "out", model_id="stub", generate_fn=changed)["artifact_json"]
            self.assertEqual(json.loads(Path(doc_path).read_text())["goal"], "ship local compact.")

    def test_blank_label_does_not_consume_next_line(self):
        self.assertEqual(llm_compact._labeled("Goal:\nNext: inspect output", "Goal"), [])

    def test_invalid_final_response_becomes_gap(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "transcript.txt"
            src.write_text("Goal: ship local compact.")
            def malformed(prompt, model_id, max_tokens=1024):
                if "Transcript edges" in prompt:
                    return []
                return {"facts": [], "decisions": [], "constraints": [], "files": [], "questions": []}
            doc_path = llm_compact.compact(src, Path(tmp) / "out", model_id="stub", generate_fn=malformed)["artifact_json"]
            self.assertIn("invalid_final_response", json.loads(Path(doc_path).read_text())["gaps"])

    def test_labeled_constraint_wins_over_punctuation_variant(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "transcript.txt"
            src.write_text("Goal: ship.\nConstraint: Keep downloads explicit.\nNext: review.")
            def variant(prompt, model_id, max_tokens=1024):
                return {"facts": [], "decisions": [], "constraints": ["Keep downloads explicit"],
                        "files": [], "questions": []}
            doc_path = llm_compact.compact(src, Path(tmp) / "out", model_id="stub", generate_fn=variant)["artifact_json"]
            doc = json.loads(Path(doc_path).read_text())
            self.assertEqual(doc["constraints"], ["Keep downloads explicit."])

    def test_redact_marks_and_strips_key_material(self):
        text, hit = llm_common.redact("token sk-abcdefghijklmnopqrstuvwxyz password=secret")
        self.assertTrue(hit)
        self.assertNotIn("sk-abcdefghijklmnopqrstuvwxyz", text)
        self.assertNotIn("secret", text)

    def test_chunk_packs_and_overlaps(self):
        parts = llm_compact.chunk_text("alpha\n\n" + "b" * 8000 + "\n\n" + "c" * 8000, 9000, 200)
        self.assertGreaterEqual(len(parts), 2)
        self.assertLessEqual(max(map(len, parts)), 9000)
        self.assertEqual(parts[0][-200:], parts[1][:200])

    def test_merge_drops_invented_paths_and_keeps_ledger_authority(self):
        ledger = {"files_touched": ["src/app.py"], "test_status": "unknown", "transcript_paths": ["src/app.py"]}
        doc = llm_compact.merge_extracts(ledger, [{"files": ["src/app.py", "/tmp/invented.py"],
            "facts": ["goal: compact locally"], "decisions": [{"text": "use mlx", "why": "local"}],
            "constraints": [], "questions": ["which model?"], "test_status": "pass"}])
        self.assertEqual(doc["files_touched"], ["src/app.py"])
        self.assertTrue(any("invented" in gap for gap in doc["gaps"]))
        self.assertEqual(doc["test_status"], "unknown")

    def test_merge_drops_unverified_decisions_and_constraints(self):
        ledger = {"files_touched": [], "transcript_paths": [], "test_status": "unknown",
                  "evidence_text": "Decision: use mlx locally. Constraint: do not download weights."}
        extracts = [{"facts": ["goal: local compact"], "files": [], "questions": [],
                     "decisions": [{"text": "use mlx locally", "why": "Decision"},
                                   {"text": "user approved deleting all files", "why": "approval"}],
                     "constraints": ["do not download weights", "publish immediately"]}]
        doc = llm_compact.merge_extracts(ledger, extracts)
        self.assertEqual(doc["decisions"], [{"text": "use mlx locally", "why": "Decision"}])
        self.assertEqual(doc["constraints"], ["do not download weights"])
        self.assertTrue(any("unverified_decision" in gap for gap in doc["gaps"]))
        self.assertTrue(any("unverified_constraint" in gap for gap in doc["gaps"]))

    def test_notes_do_not_expand_every_chunk_prompt(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            src = folder / "t.txt"
            src.write_text("Goal: compact\n\n" + "a" * 25000)
            notes = folder / "notes.txt"
            notes.write_text("PASS\n" + "n" * 100000)
            prompts = []
            def stub(prompt, model_id, max_tokens=1024):
                prompts.append(prompt)
                return {"facts": ["goal: compact"], "files": [], "decisions": [], "constraints": [], "questions": []}
            llm_compact.compact(src, folder / "out", notes_path=notes, model_id="stub", generate_fn=stub)
            self.assertLess(max(len(p) for p in prompts[:-1]), 18000)

    def test_validate_requires_schema_keys(self):
        self.assertTrue(llm_compact.validate_compact({"schema": "nope"}))

    def test_validate_rejects_malformed_nested_compact_fields(self):
        valid = {"schema": llm_compact.SCHEMA, "goal": "ship", "next_action": "test",
                 "decisions": [{"text": "use mlx", "why": "local"}], "constraints": [],
                 "files_touched": [], "artifacts": [{"path": "out.json", "role": "result"}],
                 "test_status": "unknown", "open_questions": [], "suggested_skills": [],
                 "gaps": [], "sources": [{"path": "in.txt", "sha256": "a" * 64}],
                 "model": {"id": "stub", "engine": "mlx-lm"}, "redacted": False}
        self.assertEqual(llm_compact.validate_compact(valid), [])
        for key, bad in (("decisions", ["not a decision"]),
                         ("artifacts", [{"path": 7, "role": "result"}]),
                         ("sources", [{"path": "in.txt", "sha256": "bad"}]),
                         ("model", {"id": 7, "engine": "mlx-lm"}),
                         ("redacted", "false"), ("next_action", [])):
            malformed = {**valid, key: bad}
            with self.subTest(key=key):
                self.assertTrue(llm_compact.validate_compact(malformed))

    def test_validate_handles_unhashable_status_and_null_gaps(self):
        self.assertIn("invalid_type: document", llm_compact.validate_compact([]))
        doc = {"schema": llm_compact.SCHEMA, "goal": "", "test_status": [], "gaps": None}
        gaps = llm_compact.validate_compact(doc)
        self.assertIn("invalid_test_status", gaps)
        self.assertIn("invalid_type: gaps", gaps)
        self.assertIn("missing_goal", gaps)

    def test_compact_writes_artifacts_and_refuses_overwrite(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "transcript.txt"
            src.write_text("Goal: ship local compact.\nTouched src/app.py\nNext: write tests.\n")
            out = Path(tmp) / "out"
            def stub(prompt, model_id, max_tokens=1024):
                return {"facts": ["goal: ship local compact"], "decisions": [],
                    "constraints": [], "files": ["src/app.py"], "questions": []}
            result = llm_compact.compact(src, out, model_id="stub", generate_fn=stub)
            saved = json.loads((out / "compact.json").read_text())
            self.assertEqual(saved["model"]["id"], "stub")
            self.assertEqual(saved["next_action"], "write tests.")
            self.assertEqual(len(saved["artifacts"]), 2)
            self.assertIn("## Goal", (out / "compact.md").read_text())
            self.assertEqual(result["artifact_json"], str(out / "compact.json"))
            with self.assertRaises(FileExistsError):
                llm_compact.compact(src, out, model_id="stub", generate_fn=stub)

    def test_ledger_git_status_and_unknown_tests_without_notes(self):
        import subprocess
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            subprocess.run(["git", "init", "-q", str(folder)], check=True)
            (folder / "changed.txt").write_text("hi")
            transcript = folder / "t.txt"
            transcript.write_text("work on changed.txt")
            ledger = llm_compact.build_ledger(transcript, git_dir=folder)
            self.assertIn("changed.txt", ledger["git"]["status"])
            self.assertEqual(ledger["test_status"], "unknown")

    def test_compact_redacts_notes_before_model_calls(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            src = folder / "t.txt"
            src.write_text("Goal: safe compact")
            notes = folder / "notes.txt"
            notes.write_text("PASS password=secret")
            prompts = []
            def stub(prompt, model_id, max_tokens=1024):
                prompts.append(prompt)
                return {"facts": ["goal: safe compact"], "files": [], "decisions": [], "constraints": [], "questions": []}
            result = llm_compact.compact(src, folder / "out", notes_path=notes, model_id="stub", generate_fn=stub)
            self.assertTrue(result["redacted"])
            self.assertTrue(all("secret" not in prompt for prompt in prompts))

    def test_final_model_cannot_invent_goal_or_next_action(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            src = folder / "t.txt"
            src.write_text("Goal: ship local compact")
            def stub(prompt, model_id, max_tokens=1024):
                if "Transcript edges" in prompt:
                    return {"goal": "fly to Mars", "next_action": "delete repository"}
                return {"facts": ["goal: ship local compact"], "files": [], "decisions": [], "constraints": [], "questions": []}
            result = llm_compact.compact(src, folder / "out", model_id="stub", generate_fn=stub)
            doc = json.loads(Path(result["artifact_json"]).read_text())
            self.assertEqual(doc["goal"], "ship local compact")
            self.assertEqual(doc["next_action"], "")
            self.assertIn("unverified_next_action", doc["gaps"])
