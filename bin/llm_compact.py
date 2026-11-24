"""Deterministic ledger and schema checked local session compact."""

import hashlib
import json
import os
import re
import subprocess
from pathlib import Path

from llm_common import redact

SCHEMA = "agentic-compact/v1"
REQUIRED = {"schema", "goal", "next_action", "decisions", "constraints", "files_touched",
            "artifacts", "test_status", "open_questions", "suggested_skills", "gaps",
            "sources", "model", "redacted"}
PATH_RE = re.compile(r"(?<![\w./-])(?:\.?\.?/)?[\w.-]+(?:/[\w.-]+)+|(?<![\w/])\b[\w.-]+\.[A-Za-z0-9]{1,8}\b")


def chunk_text(text: str, max_chars: int = 12000, overlap: int = 400) -> list[str]:
    if max_chars <= 0 or overlap < 0 or overlap >= max_chars:
        raise ValueError("require max_chars > overlap >= 0")
    if not text:
        return []
    blocks = text.split("\n\n")
    chunks = []
    current = ""
    for block in blocks:
        pending = block if not current else "\n\n" + block
        while pending:
            room = max_chars - len(current)
            if len(pending) <= room:
                current += pending
                break
            if room:
                current += pending[:room]
                pending = pending[room:]
            chunks.append(current)
            current = current[-overlap:] if overlap else ""
    if current:
        chunks.append(current)
    return chunks


def prepare_transcript(raw: str) -> tuple[str, dict]:
    """Keep conversation evidence from Codex JSONL, excluding tool traffic and repeated reference docs."""
    first = next((line for line in raw.splitlines() if line.strip()), "")
    try:
        codex = isinstance(json.loads(first), dict) and json.loads(first).get("type") in {
            "session_meta", "response_item", "event_msg", "turn_context"
        }
    except (ValueError, TypeError):
        codex = False
    if not codex:
        return raw, {"format": "text", "raw_chars": len(raw), "prepared_chars": len(raw)}

    messages = []
    references = []
    skipped_tools = 0
    malformed = 0
    for line in raw.splitlines():
        try:
            record = json.loads(line)
        except ValueError:
            malformed += 1
            continue
        if record.get("type") != "response_item":
            continue
        payload = record.get("payload") or {}
        if payload.get("type") != "message" or payload.get("role") not in {"user", "assistant"}:
            skipped_tools += 1
            continue
        role = payload["role"]
        if role == "assistant" and payload.get("phase") not in {"commentary", "final_answer"}:
            continue
        parts = []
        for item in payload.get("content", []):
            if item.get("type") not in {"input_text", "output_text"}:
                continue
            value = item.get("text", "").strip()
            if not value:
                continue
            if role == "user" and (value.startswith("<skill>") or value.startswith("# AGENTS.md instructions")):
                names = re.findall(r"<name>([^<]+)</name>", value)
                paths = re.findall(r"<path>([^<]+)</path>", value)
                reference = "reference instructions: " + ", ".join(names or ["AGENTS.md"])
                if paths:
                    reference += " (" + ", ".join(paths) + ")"
                parts.append(reference + "; reread the source when needed")
                references.append(reference)
            else:
                parts.append(value)
        if parts:
            messages.append(f"{role.upper()}: " + "\n".join(parts))
    if not messages:
        return raw, {"format": "text", "raw_chars": len(raw), "prepared_chars": len(raw),
                     "parse_warning": "Codex JSONL contained no conversation messages"}
    prepared = "\n\n".join(messages)
    return prepared, {"format": "codex-jsonl", "raw_chars": len(raw),
                      "prepared_chars": len(prepared), "messages": len(messages),
                      "reference_documents": len(references), "tool_items_excluded": skipped_tools,
                      "malformed_lines": malformed}


def _git(git_dir: Path, args: list[str]) -> str:
    result = subprocess.run(["git", "-C", str(git_dir), *args], capture_output=True,
                            text=True, timeout=15, env={**os.environ, "GIT_PAGER": "cat"})
    return result.stdout if result.returncode == 0 else ""


def _paths(text: str) -> list[str]:
    return list(dict.fromkeys(p.rstrip(".,;:)]}") for p in PATH_RE.findall(text)
                              if "..." not in p))


def _labeled(text: str, label: str) -> list[str]:
    return [match.strip() for match in re.findall(
        rf"(?im)^[ \t]*{label}(?:[ \t]*:[ \t]*|[ \t]+)([^\n]+)$", text) if match.strip()]


def _status(text: str) -> str:
    labeled = re.findall(r"(?im)^\s*Tests?\s*:\s*(pass|fail|unknown)\b", text)
    if labeled:
        return labeled[-1].lower()
    signals = [(match.start(), status) for pattern, status in (
        (r"\b(?:BUILD SUCCESSFUL|passed|passing|OK \(\d+ tests?\))\b", "pass"),
        (r"\b(?:BUILD FAILED|failed|failing)\b", "fail"),
    ) for match in re.finditer(pattern, text, re.IGNORECASE)]
    if signals:
        return max(signals)[1]
    return "unknown"


def _valid_extract(value: dict) -> bool:
    if not isinstance(value, dict) or set(value) != {"facts", "decisions", "constraints", "files", "questions"}:
        return False
    if any(not isinstance(value[key], list) or any(not isinstance(item, str) for item in value[key])
           for key in ("facts", "constraints", "files", "questions")):
        return False
    return isinstance(value["decisions"], list) and all(
        isinstance(item, dict) and set(item) == {"text", "why"} and
        all(isinstance(item[key], str) for key in ("text", "why"))
        for item in value["decisions"])


def build_ledger(transcript_path: Path, git_dir: Path | None = None,
                 notes_path: Path | None = None, extra_files: list[Path] | None = None,
                 transcript_text: str | None = None) -> dict:
    transcript_path = Path(transcript_path)
    transcript = transcript_text if transcript_text is not None else transcript_path.read_text()
    notes = Path(notes_path).read_text() if notes_path else ""
    git = {"status": "", "diff_stat": "", "name_only": "", "log": ""}
    if git_dir:
        folder = Path(git_dir)
        git = {"status": _git(folder, ["status", "--short"]),
               "diff_stat": _git(folder, ["diff", "--stat"]),
               "name_only": _git(folder, ["diff", "--name-only"]),
               "log": _git(folder, ["log", "-5", "--oneline"])}
    files = list(dict.fromkeys([str(p) for p in (extra_files or [])] + _paths(git["status"] + "\n" + git["name_only"])))
    test_status = _status(notes)
    sources = [{"path": str(transcript_path), "sha256": hashlib.sha256(transcript_path.read_bytes()).hexdigest()}]
    if notes_path:
        sources.append({"path": str(notes_path), "sha256": hashlib.sha256(Path(notes_path).read_bytes()).hexdigest()})
    return {"files_touched": files, "transcript_paths": _paths(transcript + "\n" + notes), "test_status": test_status,
            "git": git, "sources": sources, "notes": notes,
            "repo_name": Path(git_dir).name if git_dir else ""}


def _unique(items):
    out = []
    for item in items:
        if item not in out:
            out.append(item)
    return out


def _fact_key(value: str) -> str:
    return " ".join(value.casefold().rstrip(" .,;:").split())


def merge_extracts(ledger: dict, extracts: list[dict]) -> dict:
    allowed = set(ledger.get("files_touched", [])) | set(ledger.get("transcript_paths", []))
    files = list(ledger.get("files_touched", []))
    gaps = []
    for proposed in (p for ex in extracts for p in ex.get("files", [])):
        if proposed in allowed:
            local_equivalent = proposed.removeprefix(ledger.get("repo_name", "") + "/")
            if proposed not in files and local_equivalent not in files:
                files.append(proposed)
        else:
            gaps.append(f"unverified_path: {proposed}")
    facts = _unique([v for ex in extracts for v in ex.get("facts", []) if isinstance(v, str)])
    evidence = ledger.get("evidence_text", "").casefold()
    goals = [v.split(":", 1)[1].strip() for v in facts if v.lower().startswith("goal:")]
    goal = next((candidate for candidate in reversed(goals) if candidate and candidate.casefold() in evidence), "")
    if not goal:
        gaps.append("missing_goal")
    if goals and not goal:
        gaps.append("unverified_goal")
    decisions = []
    for item in (v for ex in extracts for v in ex.get("decisions", [])):
        if (isinstance(item, dict) and isinstance(item.get("text"), str)
                and isinstance(item.get("why"), str) and item["text"].strip()
                and item["text"].casefold() in evidence
                and (not item["why"] or item["why"].casefold() in evidence)):
            decisions.append(item)
        else:
            gaps.append("unverified_decision")
    constraints = []
    for item in (v for ex in extracts for v in ex.get("constraints", [])):
        if isinstance(item, str) and item.strip() and item.casefold() in evidence:
            constraints.append(item)
        else:
            gaps.append("unverified_constraint")
    return {"schema": SCHEMA, "goal": goal, "next_action": "",
            "decisions": _unique(decisions),
            "constraints": _unique(constraints),
            "files_touched": files, "artifacts": [], "test_status": ledger.get("test_status", "unknown"),
            "open_questions": _unique([v for ex in extracts for v in ex.get("questions", [])]),
            "suggested_skills": [], "gaps": _unique(gaps), "sources": ledger.get("sources", []),
            "model": {"id": "", "engine": "mlx-lm"}, "redacted": False}


def validate_compact(doc: dict) -> list[str]:
    if not isinstance(doc, dict):
        return ["invalid_type: document"]
    gaps = [f"missing_key: {key}" for key in sorted(REQUIRED - doc.keys())]
    if doc.get("schema") != SCHEMA:
        gaps.append("invalid_schema")
    for key in ("goal", "next_action"):
        if key in doc and not isinstance(doc[key], str):
            gaps.append(f"invalid_type: {key}")
    declared_gaps = doc.get("gaps")
    if not doc.get("goal") and not (isinstance(declared_gaps, list) and "missing_goal" in declared_gaps):
        gaps.append("missing_goal")
    if not isinstance(doc.get("test_status"), str) or doc["test_status"] not in {"pass", "fail", "unknown"}:
        gaps.append("invalid_test_status")
    for key in ("decisions", "constraints", "files_touched", "artifacts", "open_questions", "suggested_skills", "gaps", "sources"):
        if key in doc and not isinstance(doc[key], list):
            gaps.append(f"invalid_type: {key}")
    for key in ("constraints", "files_touched", "open_questions", "suggested_skills", "gaps"):
        if isinstance(doc.get(key), list) and any(not isinstance(item, str) for item in doc[key]):
            gaps.append(f"invalid_items: {key}")
    records = {"decisions": ("text", "why"), "artifacts": ("path", "role"),
               "sources": ("path", "sha256")}
    for key, fields in records.items():
        if isinstance(doc.get(key), list):
            for item in doc[key]:
                if not isinstance(item, dict) or any(not isinstance(item.get(field), str) for field in fields):
                    gaps.append(f"invalid_items: {key}")
                    break
                if key == "sources" and not re.fullmatch(r"[0-9a-fA-F]{64}", item["sha256"]):
                    gaps.append("invalid_items: sources")
                    break
    model = doc.get("model")
    if "model" in doc and (not isinstance(model, dict) or
                           not isinstance(model.get("id"), str) or
                           not isinstance(model.get("engine"), str)):
        gaps.append("invalid_type: model")
    if "redacted" in doc and not isinstance(doc["redacted"], bool):
        gaps.append("invalid_type: redacted")
    return gaps


def render_markdown(doc: dict) -> str:
    sections = [("Goal", "goal"), ("Next action", "next_action"), ("Input scope", "input_scope"),
                ("Decisions", "decisions"),
                ("Constraints", "constraints"), ("Files", "files_touched"), ("Artifacts", "artifacts"),
                ("Tests", "test_status"), ("Open questions", "open_questions"),
                ("Suggested skills", "suggested_skills"), ("Gaps", "gaps"), ("Sources", "sources")]
    lines = [f"# Session compact ({SCHEMA})", ""]
    for title, key in sections:
        value = doc.get(key, "")
        lines.extend([f"## {title}", ""])
        if isinstance(value, list):
            lines.extend("- " + (json.dumps(v, sort_keys=True) if isinstance(v, dict) else str(v)) for v in value)
        elif isinstance(value, dict):
            lines.append(json.dumps(value, sort_keys=True))
        else:
            lines.append(str(value))
        lines.append("")
    return "\n".join(lines)


def compact(transcript_path: Path, out_dir: Path, git_dir: Path | None = None,
            notes_path: Path | None = None, model_id: str = "", generate_fn=None) -> dict:
    out_dir = Path(out_dir)
    json_path, md_path = out_dir / "compact.json", out_dir / "compact.md"
    if json_path.exists() or md_path.exists():
        raise FileExistsError("compact artifact already exists")
    if generate_fn is None:
        from llm_generate import generate_json
        generate_fn = generate_json
    raw = Path(transcript_path).read_text()
    prepared, input_scope = prepare_transcript(raw)
    safe, redacted = redact(prepared)
    ledger = build_ledger(Path(transcript_path), git_dir, notes_path, transcript_text=prepared)
    safe_notes, notes_redacted = redact(ledger["notes"])
    ledger["transcript_paths"] = _paths(safe + "\n" + safe_notes)
    for line in _labeled(safe + "\n" + safe_notes, "Touched"):
        for path in _paths(line):
            local_equivalent = path.removeprefix(ledger["repo_name"] + "/")
            if path not in ledger["files_touched"] and local_equivalent not in ledger["files_touched"]:
                ledger["files_touched"].append(path)
    explicit_status = _status(safe_notes)
    transcript_status = _status("\n".join(_labeled(safe, "Tests?")))
    ledger["test_status"] = explicit_status if explicit_status != "unknown" or _labeled(safe_notes, "Tests?") else transcript_status
    git_text = "\n".join(ledger["git"].values())
    safe_git, git_redacted = redact(git_text)
    ledger["evidence_text"] = safe + "\n" + safe_notes + "\n" + safe_git
    digest = {"test_status": ledger["test_status"], "files_touched": ledger["files_touched"][:100],
              "git_excerpt": safe_git[:1000], "notes_excerpt": safe_notes[:2000]}
    safe_ledger_full, ledger_redacted = redact(json.dumps(digest))
    safe_ledger = safe_ledger_full[:4000]
    redacted |= notes_redacted or git_redacted or ledger_redacted
    extracts = []
    chunks = chunk_text(safe)
    input_scope["model_chunks"] = len(chunks)
    for chunk in chunks:
        prompt = ('Return only a JSON object with exactly these fields and types: '
                  '{"facts":["goal: exact goal text"],"decisions":[{"text":"exact decision text","why":"exact reason or empty string"}],'
                  '"constraints":["exact constraint text"],"files":["exact/path.ext"],"questions":["exact question"]}. '
                  'Use empty arrays when absent. Copy source spans including punctuation. '
                  'Set decision why to an empty string unless a separate reason is stated verbatim. '
                  'List only changed or touched files, not evidence attachments. Do not invent facts. Ledger: '
                  + safe_ledger + "\nChunk:\n" + chunk)
        extract = generate_fn(prompt, model_id)
        if not _valid_extract(extract):
            extract = generate_fn(prompt + "\nThe previous response had wrong field types. Use arrays for all plural fields and objects with text and why for decisions.", model_id)
        if not _valid_extract(extract):
            raise ValueError("invalid compact chunk after one schema retry")
        extracts.append(extract)
    doc = merge_extracts(ledger, extracts)
    labeled = safe + "\n" + safe_notes
    goals = _labeled(labeled, "Goal")
    if goals:
        doc["goal"] = goals[-1]
        doc["gaps"] = [gap for gap in doc["gaps"] if gap not in {"missing_goal", "unverified_goal"}]
    note_decisions = _labeled(safe_notes, "Decision")
    if note_decisions:
        doc["decisions"] = [{"text": item, "why": ""} for item in _unique(note_decisions)]
        doc["gaps"] = [gap for gap in doc["gaps"] if gap != "unverified_decision"]
    else:
        doc["decisions"] = _unique(doc["decisions"] +
                                    [{"text": item, "why": ""} for item in _labeled(safe, "Decision")
                                     if not any(_fact_key(d["text"]) == _fact_key(item) for d in doc["decisions"])])
    if notes_path:
        doc["open_questions"] = _unique(_labeled(safe_notes, "Open question"))
    labeled_constraints = _labeled(labeled, "Constraint")
    labeled_keys = {_fact_key(item) for item in labeled_constraints}
    doc["constraints"] = _unique(labeled_constraints +
                                  [item for item in doc["constraints"] if _fact_key(item) not in labeled_keys])
    next_matches = re.findall(r"(?im)^[ \t]*next(?: action)?[ \t]*:[ \t]*(.+)$", labeled)
    if next_matches:
        doc["next_action"] = next_matches[-1].strip()
    if not doc["goal"] or not doc["next_action"]:
        final_prompt = ('Return only JSON {"goal":"exact text or empty string","next_action":"exact text or empty string"} '
                        'using only this evidence: ' + json.dumps(doc) + "\nTranscript edges:\n" + safe[:2000] + "\n...\n" + safe[-2000:])
        final_prompt, final_redacted = redact(final_prompt)
        redacted |= final_redacted
        final = generate_fn(final_prompt, model_id)
        if not isinstance(final, dict):
            doc["gaps"].append("invalid_final_response")
        else:
            for key in ("goal", "next_action"):
                if not doc[key] and isinstance(final.get(key), str) and final[key]:
                    if final[key].casefold() in ledger["evidence_text"].casefold():
                        doc[key] = final[key]
                        doc["gaps"] = [gap for gap in doc["gaps"] if gap != f"missing_{key}"]
                    else:
                        doc["gaps"].append(f"unverified_{key}")
    if not doc["next_action"]:
        doc["gaps"].append("missing_next_action")
    doc["model"] = {"id": model_id, "engine": "mlx-lm"}
    doc["redacted"] = redacted
    doc["input_scope"] = input_scope
    doc["artifacts"] = [{"path": str(json_path), "role": "machine-readable compact"},
                        {"path": str(md_path), "role": "agent-readable compact"}]
    for line in _labeled(labeled, "Artifact"):
        for path in _paths(line):
            if Path(path).exists() and not any(item["path"] == path for item in doc["artifacts"]):
                doc["artifacts"].append({"path": path, "role": "source evidence"})
    doc["gaps"] = _unique(doc["gaps"] + validate_compact(doc))
    out_dir.mkdir(parents=True, exist_ok=True)
    with json_path.open("x") as stream:
        json.dump(doc, stream, indent=2)
        stream.write("\n")
    with md_path.open("x") as stream:
        stream.write(render_markdown(doc))
    return {"artifact_json": str(json_path), "artifact_md": str(md_path), "gaps": doc["gaps"],
            "model": doc["model"], "redacted": redacted}
