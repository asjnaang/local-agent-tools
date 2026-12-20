"""The local LLM guide (docs/learn) keeps its data consistent and its agent reference fresh."""
import importlib.util
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LEARN = ROOT / "docs" / "learn"
_spec = importlib.util.spec_from_file_location("learn_reference", ROOT / "scripts" / "learn-reference.py")
ref = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ref)


class LearnData(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.stack, cls.setups, cls.quiz = ref.load("stack"), ref.load("setups"), ref.load("quiz")
        cls.layers = [layer["id"] for layer in cls.stack["layers"]]
        cls.terms = {term["id"]: term for term in cls.stack["terms"]}

    def test_layers_are_numbered_top_down(self):
        self.assertEqual([layer["n"] for layer in self.stack["layers"]], list(range(len(self.layers), 0, -1)))
        self.assertEqual(len(set(self.layers)), len(self.layers))

    def test_every_term_is_complete_and_placed(self):
        self.assertEqual(len(self.terms), len(self.stack["terms"]), "duplicate term id")
        for term in self.stack["terms"]:
            with self.subTest(term=term["id"]):
                for key in ("name", "one", "detail", "confuse", "kind"):
                    self.assertTrue(term.get(key, "").strip(), key)
                self.assertIn(term["layer"], self.layers)
                for other in term.get("also", []):
                    self.assertIn(other, self.layers)
                    self.assertNotEqual(other, term["layer"])
                self.assertTrue(term["sources"])
                for url in term["sources"]:
                    self.assertRegex(url, r"^https://[^\s]+$")

    def test_every_layer_has_terms(self):
        for layer in self.layers:
            self.assertTrue(any(t["layer"] == layer for t in self.stack["terms"]), layer)

    def test_journey_and_setups_point_at_real_ids(self):
        for step in self.stack["journey"]:
            self.assertIn(step["layer"], self.layers)
        ids = [s["id"] for s in self.setups["setups"]]
        self.assertEqual(len(set(ids)), len(ids))
        for setup in self.setups["setups"]:
            with self.subTest(setup=setup["id"]):
                self.assertTrue(setup["start"] and setup["pitfalls"] and setup["fit"])
                for layer, picks in setup["picks"].items():
                    self.assertIn(layer, self.layers)
                    for term in picks:
                        self.assertIn(term, self.terms)

    def test_quiz_has_ten_per_level_with_the_right_answer_shape(self):
        levels = {level["id"]: level["mode"] for level in self.quiz["levels"]}
        self.assertEqual(set(levels), {"easy", "medium", "hard"})
        questions = self.quiz["questions"]
        self.assertEqual(len({q["id"] for q in questions}), len(questions))
        self.assertEqual(len({q["q"] for q in questions}), len(questions), "duplicate question text")
        for level, mode in levels.items():
            mine = [q for q in questions if q["level"] == level]
            self.assertEqual(len(mine), 10, level)
            for q in mine:
                with self.subTest(question=q["id"]):
                    self.assertEqual(len(set(q["options"])), len(q["options"]))
                    self.assertTrue(all(0 <= i < len(q["options"]) for i in q["answer"]))
                    self.assertEqual(len(set(q["answer"])), len(q["answer"]))
                    if mode == "one":
                        self.assertEqual(len(q["answer"]), 1)
                        self.assertGreaterEqual(len(q["options"]), 4)
                    else:
                        self.assertEqual(len(q["options"]), 6)
                        self.assertTrue(2 <= len(q["answer"]) <= 5)
                    self.assertTrue(q["why"].strip())
                    self.assertIn(q["layer"], self.layers)
                    for term in q["terms"]:
                        self.assertIn(term, self.terms)
                    placed = {layer for t in q["terms"] for layer in [self.terms[t]["layer"], *self.terms[t].get("also", [])]}
                    self.assertIn(q["layer"], placed, "question layer should be one its terms sit in")

    def test_answers_cannot_be_guessed_from_their_shape(self):
        questions = self.quiz["questions"]
        hard = [len(q["answer"]) for q in questions if q["level"] == "hard"]
        for count in set(hard):
            self.assertLessEqual(hard.count(count) / len(hard), 0.4, f"{count} right answers is too common on hard")
        single = [q for q in questions if len(q["answer"]) == 1]
        longest = [q["id"] for q in single
                   if all(len(q["options"][q["answer"][0]]) > len(o) for i, o in enumerate(q["options"]) if i != q["answer"][0])]
        self.assertLessEqual(len(longest) / len(single), 0.4, f"right answer is the longest option in {longest}")
        for q in questions:
            if q["level"] != "hard":
                continue
            right = [len(o) for i, o in enumerate(q["options"]) if i in q["answer"]]
            wrong = [len(o) for i, o in enumerate(q["options"]) if i not in q["answer"]]
            ratio = (sum(right) / len(right)) / (sum(wrong) / len(wrong))
            self.assertLessEqual(ratio, 1.5, f"{q['id']}: right options are {ratio:.1f}x as long as wrong ones")

    def test_reference_is_up_to_date(self):
        self.assertEqual(ref.main(["--check"]), 0)


class LearnPages(unittest.TestCase):
    def test_pages_load_only_local_files_that_exist(self):
        for page in ("index.html", "quiz.html"):
            html = (LEARN / page).read_text(encoding="utf-8")
            for src in re.findall(r'(?:src|href)="([^"#]+)"', html):
                if src.startswith("https://"):
                    continue
                self.assertTrue((LEARN / src).exists(), f"{page}: {src}")
            self.assertNotRegex(html, r'<script[^>]+src="https?://', f"{page} must work offline")

    def test_quiz_shuffles_options_so_the_answer_is_not_always_first(self):
        self.assertIn("shuffle(", (LEARN / "quiz.js").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
