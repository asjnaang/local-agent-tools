#!/usr/bin/env python3
"""JSON CLI for isolated local mlx-lm transforms."""

import argparse
import json
import sys
from pathlib import Path

from llm_common import hub_cache, llm_home, redact
from llm_context import context_fit, fit_text
from llm_compact import SCHEMA, compact, validate_compact
from llm_eval import score_files
from llm_generate import generate_json
import llm_eyes
from llm_roster import detect_ram_gb, doctor, load_roster, model_present, recommend, recommended_set
from llm_suite import compare_runs, import_suite, run_suite

DEFAULT_SUITE = Path(__file__).resolve().parents[1] / "benchmarks/compact/cases"


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="agentic-llm")
    sub = parser.add_subparsers(dest="command", required=True)
    doc = sub.add_parser("doctor", help="runtime and model checks; with --context, whether that context fits in memory")
    doc.add_argument("--context", type=int, help="tokens to check (prints a memory estimate; exit 1 when it does not fit)")
    doc.add_argument("--model", help="hub id or snapshot folder (default: the agent model the roster recommends here)")
    doc.add_argument("--kv-bits", type=int, choices=[4, 8, 16], help="KV cache bits (default: the model's kv_config.json, else 16)")
    roster = sub.add_parser("roster")
    roster.add_argument("--ram-gb", type=int)
    roster.add_argument("--task", choices=["compact", "extract", "classify", "rewrite", "agent", "vision", "video"], default="compact")
    gen = sub.add_parser("generate")
    gen.add_argument("--task", choices=["extract", "classify", "rewrite", "compact-chunk"], required=True)
    gen.add_argument("--model", required=True)
    gen.add_argument("--input", type=Path, required=True)
    gen.add_argument("--schema", help="output shape name, not a JSON Schema file: extract, compact-chunk, classify, rewrite "
                     f"or {SCHEMA}; default: the --task shape")
    gen.add_argument("--max-tokens", type=int, default=1024)
    com = sub.add_parser("compact")
    com.add_argument("--transcript", type=Path, required=True)
    com.add_argument("--out", type=Path, required=True)
    com.add_argument("--git-dir", type=Path)
    com.add_argument("--notes", type=Path)
    com.add_argument("--model")
    evaluation = sub.add_parser("eval")
    evaluation.add_argument("--compact", type=Path, required=True)
    evaluation.add_argument("--expected", type=Path, required=True)
    benchmark = sub.add_parser("benchmark")
    actions = benchmark.add_subparsers(dest="benchmark_action", required=True)
    run = actions.add_parser("run")
    run.add_argument("--suite", type=Path, default=DEFAULT_SUITE)
    run.add_argument("--out", type=Path, required=True)
    run.add_argument("--model", required=True)
    run.add_argument("--run-id", required=True)
    imported = actions.add_parser("import")
    imported.add_argument("--suite", type=Path, default=DEFAULT_SUITE)
    imported.add_argument("--input-dir", type=Path, required=True)
    imported.add_argument("--out", type=Path, required=True)
    imported.add_argument("--provider", required=True)
    imported.add_argument("--model", required=True)
    imported.add_argument("--run-id", required=True)
    compared = actions.add_parser("compare")
    compared.add_argument("--runs", type=Path, nargs="+", required=True)
    models = sub.add_parser("models")
    models.add_argument("--id")
    models.add_argument("--apply", action="store_true")
    models.add_argument("--recommended", action="store_true",
                        help="every model this Mac's RAM suits: text, agent, vision and video (none under 16 GB)")
    eyes = sub.add_parser("eyes", help="serve the vision model on loopback for UI agents")
    eyes.add_argument("action", choices=["start", "stop", "status"])
    eyes.add_argument("--model")
    eyes.add_argument("--port", type=int)
    return parser


def _require_model(model_id: str) -> None:
    if not model_present(model_id, hub_cache()):
        raise RuntimeError(f"Model absent from Hub cache: {model_id}. Run agentic-llm models --id {model_id} --apply")


_LISTS = ('{"facts": ["one fact per item, from the input"], "decisions": [{"text": "what was decided", '
          '"why": "the stated reason"}], "constraints": ["..."], "files": ["paths named in the input"], '
          '"questions": ["open questions"]}')
SHAPES = {"extract": _LISTS, "compact-chunk": _LISTS, "classify": '{"label": "..."}', "rewrite": '{"text": "..."}'}


def generation_prompt(task: str, schema: str, text: str) -> str:
    """Spell out the exact JSON shape: naming a schema the model has never seen made it guess fields."""
    shape = SHAPES.get(schema)
    rules = ("Reply with exactly one JSON object with these keys and value types, nothing else:\n" + shape +
             "\nUse only the input below. Every list item must be different; use [] when there is nothing for a key."
             if shape else f"Return JSON matching schema {schema}.")
    return f"Task: {task}.\n{rules}\n\nINPUT:\n{text}"


def _validate_generated(schema: str, result: dict) -> None:
    fields = {"extract": {"facts": list, "decisions": list, "constraints": list, "files": list, "questions": list},
              "compact-chunk": {"facts": list, "decisions": list, "constraints": list, "files": list, "questions": list},
              "classify": {"label": str}, "rewrite": {"text": str}}
    if schema == SCHEMA:
        errors = validate_compact(result)
        if errors:
            raise ValueError(f"invalid {schema} response: {', '.join(errors)}")
        return
    if schema not in fields:
        raise ValueError(f"unsupported schema: {schema}; use {', '.join([*fields, SCHEMA])}")
    expected = fields[schema]
    if not isinstance(result, dict) or set(result) != set(expected) or any(not isinstance(result[k], typ) for k, typ in expected.items()):
        raise ValueError(f"invalid {schema} response: expected fields {', '.join(expected)}")
    if schema in {"extract", "compact-chunk"}:
        if any(not isinstance(v, str) for key in ("facts", "constraints", "files", "questions") for v in result[key]):
            raise ValueError(f"invalid {schema} response: lists must contain strings")
        if any(not isinstance(v, dict) or set(v) != {"text", "why"} or
               not all(isinstance(v[k], str) for k in ("text", "why")) for v in result["decisions"]):
            raise ValueError(f"invalid {schema} response: decisions need text and why strings")


def main(argv: list[str] | None = None) -> int:
    try:
        args = _parser().parse_args(argv)
        exit_code = 0
        if args.command == "doctor" and args.context is not None and args.context < 1:
            _parser().error("--context must be 1 or more")
        if args.command == "doctor" and args.context:
            ram = detect_ram_gb()
            model = args.model or recommend(ram, "agent")["recommended"]
            result = context_fit(model, args.context, hub_cache(), args.kv_bits,
                                 llm_home() / ".venv/bin/python", ram)
            result["summary"] = fit_text(result)
            exit_code = 0 if result["fits"] else 1
        elif args.command == "doctor":
            result = doctor()
        elif args.command == "roster":
            result = load_roster()
            ram = args.ram_gb if args.ram_gb is not None else detect_ram_gb()
            result = {**result, "ram_gb": ram, "task": args.task,
                      **recommend(ram, args.task, result)}
        elif args.command == "eval":
            result = score_files(args.compact, args.expected)
            exit_code = 0 if result["passed"] else 2
        elif args.command == "benchmark":
            if args.benchmark_action == "run":
                _require_model(args.model)
                result = run_suite(args.suite, args.out, args.model, args.run_id)
                exit_code = 0 if result["passed"] else 2
            elif args.benchmark_action == "import":
                result = import_suite(args.suite, args.input_dir, args.out,
                                      args.provider, args.model, args.run_id)
                exit_code = 0 if result["passed"] else 2
            else:
                result = compare_runs(args.runs)
        elif args.command == "eyes":
            result = (llm_eyes.start(args.model, args.port) if args.action == "start" else
                      llm_eyes.stop() if args.action == "stop" else llm_eyes.status())
        elif args.command == "models" and args.recommended:
            ram = detect_ram_gb()
            wanted = recommended_set(ram)
            cache = hub_cache()
            sizes = {m["hf_id"]: m["disk_gb"] for m in load_roster()["models"]}
            missing = [m for m in wanted if not model_present(m, cache)]
            result = {"ram_gb": ram, "models": wanted, "missing": missing,
                      "download_gb": round(sum(sizes[m] for m in missing), 1), "applied": False}
            if args.apply and missing:
                from huggingface_hub import snapshot_download
                result["paths"] = {m: str(snapshot_download(repo_id=m, cache_dir=str(cache))) for m in missing}
                result["applied"] = True
        elif args.command == "models":
            roster = load_roster()
            model_id = args.id or recommend(detect_ram_gb(), "compact", roster)["recommended"]
            if model_id not in {m["hf_id"] for m in roster["models"]}:
                raise ValueError(f"model is not in the roster: {model_id}")
            if any(m["hf_id"] == model_id and m.get("files") for m in roster["models"]):
                raise ValueError(f"{model_id} holds many builds; SIDEKICK_ENGINE=splash scripts/local-sidekick.sh setup "
                                 "gets the one needed")
            cache = hub_cache()
            preview = [sys.executable, "-c", "import sys; from huggingface_hub import snapshot_download; snapshot_download(repo_id=sys.argv[1], cache_dir=sys.argv[2])",
                       model_id, str(cache)]
            if args.apply:
                from huggingface_hub import snapshot_download
                path = snapshot_download(repo_id=model_id, cache_dir=str(cache))
                result = {"applied": True, "hf_id": model_id, "path": str(path), "argv": preview}
            else:
                result = {"applied": False, "hf_id": model_id, "argv": preview}
        elif args.command == "generate":
            args.schema = args.schema or args.task
            shapes = ["extract", "compact-chunk", "classify", "rewrite", SCHEMA]
            if args.schema not in shapes:
                raise ValueError(f"unsupported schema: {args.schema}; use a shape name ({', '.join(shapes)}) "
                                 "or leave --schema out to use the --task shape")
            _require_model(args.model)
            prompt, _redacted = redact(args.input.read_text())
            result = generate_json(generation_prompt(args.task, args.schema, prompt), args.model,
                                   max_tokens=args.max_tokens,
                                   validate=lambda value: _validate_generated(args.schema, value))
            _validate_generated(args.schema, result)  # also when a caller swaps in its own generator
        else:
            model_id = args.model or recommend(detect_ram_gb(), "compact")["recommended"]
            _require_model(model_id)
            result = compact(args.transcript, args.out, git_dir=args.git_dir, notes_path=args.notes,
                             model_id=model_id, generate_fn=generate_json)
        print(json.dumps(result, sort_keys=True))
        return exit_code
    except (OSError, RuntimeError, ValueError, ImportError, FileExistsError) as exc:
        print(json.dumps({"error": str(exc)}))
        return 1


if __name__ == "__main__":
    sys.exit(main())
