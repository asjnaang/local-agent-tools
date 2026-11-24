"""Score saved compact artifacts against explicit expected facts offline."""

import json
from pathlib import Path

SCALARS = ("goal", "next_action", "test_status")
LISTS = ("decisions", "constraints", "files_touched")


def _value(item: object, field: str) -> str:
    if field == "decisions" and isinstance(item, dict):
        item = item.get("text")
    if not isinstance(item, str):
        raise ValueError(f"invalid {field} item: expected text")
    return item.strip()


def _normalized(value: str, field: str) -> str:
    if field in {"files_touched", "test_status"}:
        return value
    return " ".join(value.casefold().rstrip(" .,;:").split())


def score(actual: dict, expected: dict) -> dict:
    """Report exact expected-fact recall and additional facts; no model calls."""
    if not isinstance(actual, dict) or not isinstance(expected, dict):
        raise ValueError("compact and expected must be JSON objects")
    if any(field not in expected for field in (*SCALARS, *LISTS)):
        raise ValueError("expected facts need goal, next_action, test_status, decisions, constraints and files_touched")
    missing, unexpected = {}, {}
    matched = normalized_matched = expected_count = 0
    for field in SCALARS:
        want, got = _value(expected[field], field), _value(actual.get(field, ""), field)
        if want:
            expected_count += 1
            if got == want:
                matched += 1
            else:
                missing[field] = [want]
            if _normalized(got, field) == _normalized(want, field):
                normalized_matched += 1
        if got and got != want:
            unexpected[field] = [got]
    for field in LISTS:
        if not isinstance(expected[field], list) or not isinstance(actual.get(field, []), list):
            raise ValueError(f"invalid {field}: expected a list")
        want = list(dict.fromkeys(_value(item, field) for item in expected[field]))
        got = list(dict.fromkeys(_value(item, field) for item in actual.get(field, [])))
        expected_count += len(want)
        matched += sum(item in got for item in want)
        got_normalized = {_normalized(item, field) for item in got}
        normalized_matched += sum(_normalized(item, field) in got_normalized for item in want)
        absent = [item for item in want if item not in got]
        extra = [item for item in got if item not in want]
        if absent:
            missing[field] = absent
        if extra:
            unexpected[field] = extra
    gaps = actual.get("gaps", [])
    if not isinstance(gaps, list) or any(not isinstance(item, str) for item in gaps):
        raise ValueError("invalid gaps: expected a list of strings")
    return {"passed": not (missing or unexpected or gaps), "matched": matched,
            "normalized_matched": normalized_matched,
            "expected_count": expected_count,
            "exact_recall": round(matched / expected_count, 4) if expected_count else 1.0,
            "normalized_recall": round(normalized_matched / expected_count, 4) if expected_count else 1.0,
            "missing": missing, "unexpected": unexpected, "gaps": gaps,
            "note": "Normalized recall ignores text case, spacing and terminal punctuation only; neither score is frontier quality or token savings."}


def score_files(compact_path: Path, expected_path: Path) -> dict:
    return score(json.loads(compact_path.read_text()), json.loads(expected_path.read_text()))
