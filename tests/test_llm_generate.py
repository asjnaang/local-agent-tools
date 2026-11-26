import json
import sys
import unittest
from pathlib import Path
from unittest.mock import patch
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "bin"))
import llm_generate

class GenerateTests(unittest.TestCase):
    def test_chat_prompt_disables_thinking(self):
        seen = {}
        class Tok:
            def apply_chat_template(self, messages, add_generation_prompt=True, **kwargs):
                seen.update(kwargs)
                return "PROMPT"
        self.assertEqual(llm_generate.chat_prompt(Tok(), [{"role": "user", "content": "hi"}]), "PROMPT")
        self.assertIs(seen["enable_thinking"], False)

    def test_parse_json_object_from_fenced_and_raw(self):
        self.assertEqual(llm_generate.parse_json_object('{"a": 1}'), {"a": 1})
        self.assertEqual(llm_generate.parse_json_object('```json\n{"a": 2}\n```'), {"a": 2})

    def test_generate_json_retries_once_then_raises(self):
        calls = []
        def bad(prompt, model_id, max_tokens=1024):
            calls.append(prompt)
            return "not json"
        with self.assertRaises(ValueError):
            llm_generate.generate_json("extract", "m", generate_fn=bad)
        self.assertEqual(len(calls), 2)

    def test_generate_json_returns_parsed_object(self):
        self.assertEqual(llm_generate.generate_json("x", "m", generate_fn=lambda *a, **k: '{"facts": []}'), {"facts": []})

    def test_default_wrapper_loads_local_snapshot_path(self):
        import types
        with tempfile.TemporaryDirectory() as tmp:
            snap = Path(tmp) / "snapshot"
            snap.mkdir()
            class Tok:
                def apply_chat_template(self, *a, **k):
                    return "prompt"
            calls = []
            fake = types.ModuleType("mlx_lm")
            fake.load = lambda path: (calls.append(path) or (object(), Tok()))
            fake.generate = lambda *a, **k: '{"ok": true}'
            sample = types.ModuleType("mlx_lm.sample_utils")
            sample.make_sampler = lambda **k: object()
            with patch("llm_generate.local_snapshot", return_value=snap), patch.dict(sys.modules, {"mlx_lm": fake, "mlx_lm.sample_utils": sample}):
                llm_generate._load_snapshot.cache_clear()
                self.assertEqual(llm_generate.generate_json("x", "repo/id"), {"ok": True})
                self.assertEqual(llm_generate.generate_json("y", "repo/id"), {"ok": True})
            self.assertEqual(calls, [str(snap)])
            llm_generate._load_snapshot.cache_clear()


class RepairRoundTests(unittest.TestCase):
    def test_lenient_parse_and_bounded_repairs_feed_back_the_error(self):
        import llm_generate
        prompts = []

        def fake(replies):
            def fn(prompt, model_id, max_tokens=0):
                prompts.append(prompt)
                return replies.pop(0)
            return fn
        self.assertEqual(llm_generate.generate_json('p', 'm', generate_fn=fake(['<think>x</think> ok {"a": 1}'])),
                         {'a': 1})
        prompts.clear()
        out = llm_generate.generate_json('p', 'm', repairs=2, generate_fn=fake(['nope', 'still no', '{"b": 2}']))
        self.assertEqual(out, {'b': 2})
        self.assertEqual(len(prompts), 3)
        self.assertIn('not a valid JSON object', prompts[1])
        with self.assertRaisesRegex(ValueError, '0 repair'):
            llm_generate.generate_json('p', 'm', repairs=0, generate_fn=fake(['nope']))
        with self.assertRaises(ValueError):
            llm_generate.generate_json('p', 'm', repairs=4, generate_fn=fake([]))


class SchemaRepairTests(unittest.TestCase):
    def test_validation_error_is_fed_back_and_shape_is_in_prompt(self):
        import llm
        prompts, replies = [], iter(['{"facts": ["a"]}', json.dumps(
            {"facts": ["a"], "decisions": [], "constraints": [], "files": [], "questions": []})])
        def fake(prompt, model_id, max_tokens):
            prompts.append(prompt)
            return next(replies)
        prompt = llm.generation_prompt("extract", "extract", "input text")
        self.assertIn('"decisions": [{"text"', prompt)
        result = llm_generate.generate_json(prompt, "m", generate_fn=fake,
                                            validate=lambda v: llm._validate_generated("extract", v))
        self.assertEqual(result["facts"], ["a"])
        self.assertIn("expected fields", prompts[1])
