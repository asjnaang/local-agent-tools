"""One-shot local mlx-lm JSON generation."""

import json
import re
from functools import lru_cache

from llm_common import hub_cache
from llm_roster import local_snapshot


def chat_prompt(tokenizer, messages: list[dict]) -> str:
    return tokenizer.apply_chat_template(messages, add_generation_prompt=True, tokenize=False,
                                         enable_thinking=False)


def parse_json_object(text: str) -> dict:
    """The JSON object in a reply: exact JSON first, then the lenient shared parser
    (think blocks, fences, surrounding prose). Never executes the text."""
    value = text.strip()
    fenced = re.fullmatch(r"```(?:json)?\s*([\s\S]*?)\s*```", value, flags=re.IGNORECASE)
    if fenced:
        value = fenced.group(1)
    try:
        result = json.loads(value)
    except ValueError:
        from llm_client import parse_json_reply
        return parse_json_reply(text)
    if not isinstance(result, dict):
        raise ValueError("model response must be a JSON object")
    return result


@lru_cache(maxsize=1)
def _load_snapshot(path: str):
    try:
        from mlx_lm import load
    except ImportError as exc:
        raise RuntimeError("mlx-lm is unavailable; run ./install.sh --llm") from exc
    return load(path)


def _mlx_generate(prompt: str, model_id: str, max_tokens: int = 1024) -> str:
    snapshot = local_snapshot(model_id, hub_cache())
    if snapshot is None:
        raise RuntimeError(f"Model absent from Hub cache: {model_id}. Run agentic-llm models --id {model_id} --apply")
    try:
        from mlx_lm import generate
        from mlx_lm.sample_utils import make_sampler
    except ImportError as exc:
        raise RuntimeError("mlx-lm is unavailable; run ./install.sh --llm") from exc
    model, tokenizer = _load_snapshot(str(snapshot))
    formatted = chat_prompt(tokenizer, [{"role": "user", "content": prompt}])
    return generate(model, tokenizer, prompt=formatted, max_tokens=max_tokens,
                    sampler=make_sampler(temp=0.0), verbose=False)


def generate_json(prompt: str, model_id: str, max_tokens: int = 1024,
                  generate_fn=None, tokenizer=None, repairs: int = 1, validate=None) -> dict:
    """Generate, parse (and `validate`, which raises ValueError), feeding the error back for up to
    `repairs` (0-3) rounds."""
    if not 1 <= max_tokens <= 4096:
        raise ValueError("max_tokens must be in 1..4096")
    if not 0 <= repairs <= 3:
        raise ValueError("repairs must be in 0..3")
    fn = generate_fn or _mlx_generate
    current = prompt
    for attempt in range(repairs + 1):
        result = fn(current, model_id, max_tokens=max_tokens)
        try:
            value = result if isinstance(result, dict) else parse_json_object(result)
        except (ValueError, TypeError) as error:
            reason = str(error)[:200]
            current = (prompt + "\nYour previous output was not a valid JSON object (" + reason
                       + "). Return only one valid JSON object.")
            continue
        try:
            if validate:
                validate(value)
            return value
        except (ValueError, TypeError) as error:
            reason = str(error)[:200]
        current = (prompt + "\nYour previous output was rejected (" + reason
                   + "). Return only one JSON object with exactly the keys and types shown.")
    raise ValueError(f"model output was rejected after {repairs} repair round(s): {reason}")
