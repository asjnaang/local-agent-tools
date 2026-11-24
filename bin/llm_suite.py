"""Run and compare compact fixtures without invoking cloud providers."""

import hashlib
import importlib.metadata
import json
import platform
import re
import shutil
import sys
import time
from pathlib import Path

from llm_compact import compact
from llm_common import hub_cache
from llm_eval import score_files
from llm_roster import local_snapshot

SCHEMA = "compact-suite/v1"


def _slug(value: str) -> str:
    slug = re.sub(r"[^A-Za-z0-9._-]+", "-", value.replace("/", "--")).strip(".-")
    if not slug or slug in {".", ".."}:
        raise ValueError("invalid provider, model or run name")
    return slug[:120]


def _file(suite: Path, relative: str) -> Path:
    if not isinstance(relative, str):
        raise ValueError("suite paths must be text")
    path = (suite / relative).resolve()
    if not path.is_relative_to(suite.resolve()):
        raise ValueError(f"path outside suite: {relative}")
    if not path.is_file():
        raise ValueError(f"missing suite file: {relative}")
    return path


def load_suite(suite: Path) -> list[dict]:
    data = json.loads(_file(Path(suite), "cases.json").read_text())
    if not isinstance(data, dict) or data.get("schema") != SCHEMA or not isinstance(data.get("cases"), list):
        raise ValueError("invalid compact suite manifest")
    cases = data["cases"]
    names = []
    for case in cases:
        if not isinstance(case, dict) or not all(key in case for key in ("id", "chat", "expected")):
            raise ValueError("invalid compact suite case")
        case_id = case["id"]
        if not isinstance(case_id, str) or not re.fullmatch(r"[a-z0-9][a-z0-9_-]*", case_id):
            raise ValueError("invalid compact suite case id")
        if not isinstance(case.get("attachments", []), list):
            raise ValueError("attachments must be a list")
        names.append(case_id)
    if len(set(names)) != len(names) or not names:
        raise ValueError("suite needs unique cases")
    return cases


def assemble_case(suite: Path, case: dict) -> dict:
    suite = Path(suite)
    paths = [case["chat"], case["expected"], *case.get("attachments", [])]
    if case.get("notes"):
        paths.append(case["notes"])
    files = {relative: _file(suite, relative) for relative in paths}
    hashes = {relative: hashlib.sha256(path.read_bytes()).hexdigest() for relative, path in files.items()}
    transcript = files[case["chat"]].read_text()
    for relative in case.get("attachments", []):
        transcript += f"\n\n--- File: {relative} ---\n" + files[relative].read_text()
    notes = files[case["notes"]].read_text() if case.get("notes") else ""
    return {"transcript": transcript, "notes": notes, "source_hashes": hashes}


def _fingerprint(inputs: list[tuple[dict, dict]]) -> str:
    payload = {case["id"]: data["source_hashes"] for case, data in inputs}
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()


def _new_run(out_root: Path, provider: str, model: str, run_id: str) -> Path:
    path = Path(out_root) / _slug(provider) / _slug(model) / _slug(run_id)
    path.mkdir(parents=True, exist_ok=False)
    return path


def _save_inputs(case_dir: Path, data: dict) -> tuple[Path, Path | None]:
    case_dir.mkdir()
    transcript = case_dir / "input.txt"
    transcript.write_text(data["transcript"])
    notes = None
    if data["notes"]:
        notes = case_dir / "notes.txt"
        notes.write_text(data["notes"])
    (case_dir / "source.json").write_text(json.dumps({"source_hashes": data["source_hashes"]}, indent=2) + "\n")
    return transcript, notes


def _summary(run_dir: Path, provider: str, model: str, run_id: str,
             fingerprint: str, cases: list[dict], provenance: str) -> dict:
    matched = sum(case["score"]["matched"] for case in cases)
    normalized_matched = sum(case["score"]["normalized_matched"] for case in cases)
    expected = sum(case["score"]["expected_count"] for case in cases)
    result = {"schema": "compact-run/v1", "provider": provider, "model": model,
              "run_id": run_id, "suite_fingerprint": fingerprint,
              "input_provenance": provenance, "cases": cases,
              "matched": matched, "expected_count": expected,
              "exact_recall": round(matched / expected, 4) if expected else 1.0,
              "normalized_matched": normalized_matched,
              "normalized_recall": round(normalized_matched / expected, 4) if expected else 1.0,
              "passed": all(case["score"]["passed"] for case in cases),
              "note": "Fixture scores are not frontier quality or cloud-token savings."}
    (run_dir / "summary.json").write_text(json.dumps(result, indent=2) + "\n")
    return result


def run_suite(suite: Path, out_root: Path, model: str, run_id: str, generate_fn=None) -> dict:
    inputs = [(case, assemble_case(suite, case)) for case in load_suite(suite)]
    run_dir = _new_run(out_root, "local", model, run_id)
    results = []
    for case, data in inputs:
        case_dir = run_dir / case["id"]
        transcript, notes = _save_inputs(case_dir, data)
        started = time.perf_counter()
        compact(transcript, case_dir / "output", notes_path=notes,
                model_id=model, generate_fn=generate_fn)
        elapsed = round(time.perf_counter() - started, 3)
        score = score_files(case_dir / "output/compact.json", _file(Path(suite), case["expected"]))
        (case_dir / "score.json").write_text(json.dumps(score, indent=2) + "\n")
        results.append({"id": case["id"], "score": score, "wall_seconds": elapsed})
    result = _summary(run_dir, "local", model, run_id, _fingerprint(inputs), results,
                      "runner assembled inputs and invoked the cached local model")
    snapshot = local_snapshot(model, hub_cache())
    try:
        mlx_version = importlib.metadata.version("mlx-lm")
    except importlib.metadata.PackageNotFoundError:
        mlx_version = None
    result["model_revision"] = snapshot.name if snapshot else None
    result["environment"] = {"machine": platform.machine(), "system": platform.system(),
                             "python": sys.version.split()[0], "mlx_lm": mlx_version}
    (run_dir / "summary.json").write_text(json.dumps(result, indent=2) + "\n")
    return result


def import_suite(suite: Path, input_dir: Path, out_root: Path,
                 provider: str, model: str, run_id: str) -> dict:
    inputs = [(case, assemble_case(suite, case)) for case in load_suite(suite)]
    run_dir = _new_run(out_root, provider, model, run_id)
    results = []
    for case, data in inputs:
        case_dir = run_dir / case["id"]
        _save_inputs(case_dir, data)
        output = case_dir / "output"
        output.mkdir()
        source = Path(input_dir) / f"{case['id']}.json"
        shutil.copyfile(source, output / "compact.json")
        score = score_files(output / "compact.json", _file(Path(suite), case["expected"]))
        (case_dir / "score.json").write_text(json.dumps(score, indent=2) + "\n")
        item = {"id": case["id"], "score": score}
        usage_file = Path(input_dir) / f"{case['id']}.usage.json"
        if usage_file.is_file():
            usage = json.loads(usage_file.read_text())
            if not isinstance(usage, dict):
                raise ValueError("usage file must contain a JSON object")
            shutil.copyfile(usage_file, case_dir / "usage.json")
            item["usage"] = usage
        results.append(item)
    return _summary(run_dir, provider, model, run_id, _fingerprint(inputs), results,
                    "imported artifacts; runner cannot verify what the provider saw")


def compare_runs(run_dirs: list[Path]) -> dict:
    if len(run_dirs) < 2:
        raise ValueError("compare requires at least two runs")
    summaries = [json.loads((Path(folder) / "summary.json").read_text()) for folder in run_dirs]
    if len({item["suite_fingerprint"] for item in summaries}) != 1:
        raise ValueError("runs have different suite inputs")
    return {"suite_fingerprint": summaries[0]["suite_fingerprint"],
            "runs": [{"provider": item["provider"], "model": item["model"],
                      "run_id": item["run_id"], "exact_recall": item["exact_recall"],
                      "normalized_recall": item.get("normalized_recall"),
                      "passed": item["passed"], "cases": item["cases"]} for item in summaries],
            "note": "Compare exact fixture facts; provider usage is present only when supplied."}
