"""Validate changelog.json and render its newest-first Markdown view.

changelog.py is the command. This module has no filesystem side effects.
"""

from __future__ import annotations

import json
import re
from pathlib import Path, PurePosixPath

GENERATED_START = "<!-- changelog.py:generated:start -->"
GENERATED_END = "<!-- changelog.py:generated:end -->"
GROUPS = (("modified", "Modified"), ("added", "Newly added"), ("deleted", "Deleted"))
STATUSES = {"retrospective", "recorded", "proposed"}
KINDS = {"Initial", "Major", "Minor", "Patch"}
VERSION = re.compile(r"(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\Z")


def version_tuple(value: str) -> tuple[int, int, int]:
    if not isinstance(value, str) or VERSION.fullmatch(value) is None:
        raise ValueError(f"version must be Major.Minor.Patch without leading zeroes: {value!r}")
    return tuple(int(part) for part in value.split("."))


def bump(previous: tuple[int, int, int], kind: str) -> tuple[int, int, int]:
    major, minor, patch = previous
    if kind == "Major":
        return (major + 1, 0, 0)
    if kind == "Minor":
        return (major, minor + 1, 0)
    if kind == "Patch":
        return (major, minor, patch + 1)
    raise ValueError(f"unknown version change kind: {kind}")


def summary(text: str) -> str:
    return " ".join(text.split())


def load_changelog(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise ValueError(f"changelog JSON not found: {path}") from None
    except json.JSONDecodeError as exc:
        raise ValueError(f"invalid JSON in {path} at line {exc.lineno}: {exc.msg}") from None
    validate_changelog(data)
    return data


def validate_changelog(data: dict) -> None:
    if not isinstance(data, dict) or not isinstance(data.get("entries"), list) or not data["entries"]:
        raise ValueError("changelog requires a non-empty entries list")
    meta = data.get("_meta")
    if not isinstance(meta, dict):
        raise TypeError("changelog requires an object _meta")
    rendering = meta.get("rendering")
    if not isinstance(rendering, dict) or not str(rendering.get("title") or "").strip():
        raise ValueError("_meta.rendering.title is required")
    if rendering.get("entry_order") != "newest_first":
        raise ValueError("_meta.rendering.entry_order must be newest_first")
    generator = meta.get("generator")
    if generator is not None:
        if not isinstance(generator, dict):
            raise ValueError("_meta.generator must be an object")
        check_repo_path(generator.get("script"), "_meta.generator.script")
    validate_project_settings(meta)
    newer: tuple[tuple[int, int, int], str] | None = None
    for index, entry in enumerate(data["entries"]):
        current = validate_entry(entry, index)
        if newer is not None:
            if current >= newer[0]:
                raise ValueError("entries must be strictly newest-first")
            if newer[0] != bump(current, newer[1]):
                older = ".".join(map(str, current))
                raise ValueError(
                    f"version {'.'.join(map(str, newer[0]))} is not a {newer[1]} bump from {older}"
                )
        newer = (current, entry["version_change"]["kind"])
    ranges = meta.get("archive_ranges", [])
    if not isinstance(ranges, list):
        raise TypeError("_meta.archive_ranges must be a list")
    paths = set()
    for index, item in enumerate(ranges):
        path = item.get("path") if isinstance(item, dict) else None
        versions = item.get("versions") if isinstance(item, dict) else None
        if not isinstance(path, str) or not isinstance(versions, str):
            raise TypeError(f"_meta.archive_ranges[{index}] requires path and versions strings")
        check_repo_path(path, f"_meta.archive_ranges[{index}].path")
        if not path.startswith("history/") or not path.endswith(".gz"):
            raise ValueError(f"_meta.archive_ranges[{index}].path must be history/*.gz")
        if path in paths:
            raise ValueError(f"archive path appears more than once: {path}")
        paths.add(path)
        digest = item.get("sha256")
        if digest is not None and (not isinstance(digest, str) or not re.fullmatch(r"[a-f0-9]{64}", digest)):
            raise ValueError(f"invalid archive SHA-256: {path}")


def validate_project_settings(meta: dict) -> None:
    files = meta.get("version_files", {})
    if not isinstance(files, dict) or not files.keys() <= {"project", "runtime"}:
        raise ValueError("_meta.version_files supports project and runtime paths")
    for name, path in files.items():
        check_repo_path(path, f"_meta.version_files.{name}")
    if len(set(files.values())) != len(files):
        raise ValueError("_meta.version_files paths must be distinct")
    bounds = meta.get("line_bounds", {})
    if not isinstance(bounds, dict) or not bounds.keys() <= {"files", "python_dirs"}:
        raise ValueError("_meta.line_bounds supports files and python_dirs")
    limits, folders = bounds.get("files", {}), bounds.get("python_dirs", [])
    if not isinstance(limits, dict) or not isinstance(folders, list):
        raise ValueError("_meta.line_bounds requires a files object and python_dirs list")
    for path, limit in limits.items():
        check_repo_path(path, "_meta.line_bounds.files")
        if type(limit) is not int or limit < 1:
            raise ValueError(f"invalid line limit for {path}")
    for folder in folders:
        check_repo_path(folder, "_meta.line_bounds.python_dirs")


def validate_entry(entry: dict, index: int) -> tuple[int, int, int]:
    where = f"entries[{index}]"
    if not isinstance(entry, dict):
        raise TypeError(f"{where} must be an object")
    current = version_tuple(entry.get("version"))
    message = entry.get("commit_message")
    if not isinstance(message, str) or not message.strip() or "\n" in message:
        raise ValueError(f"{where}.commit_message requires one non-empty line")
    if entry.get("status") not in STATUSES:
        raise ValueError(f"{where}.status must be one of {sorted(STATUSES)}")
    commit = entry.get("commit")
    if commit is not None and (not isinstance(commit, str) or re.fullmatch(r"[a-f0-9]{40}|[a-f0-9]{64}", commit) is None):
        raise ValueError(f"{where}.commit requires a full Git hash or null")
    if entry["status"] == "proposed" and commit is not None:
        raise ValueError(f"{where}: proposed work cannot have a commit hash")
    change = entry.get("version_change")
    if not isinstance(change, dict) or change.get("kind") not in KINDS:
        raise ValueError(f"{where}.version_change.kind must be one of {sorted(KINDS)}")
    if not isinstance(change.get("reason"), str) or not change["reason"].strip():
        raise ValueError(f"{where}.version_change.reason requires text")
    files = entry.get("files_changed")
    if not isinstance(files, dict) or set(files) != {key for key, _label in GROUPS}:
        raise ValueError(f"{where}.files_changed requires modified, added, and deleted lists")
    paths: set[str] = set()
    for key, _label in GROUPS:
        values = files[key]
        if not isinstance(values, list):
            raise TypeError(f"{where}.files_changed.{key} must be a list")
        for path in values:
            check_repo_path(path, f"{where}.files_changed")
            if path in paths:
                raise ValueError(f"{where}: changed path appears more than once: {path}")
            paths.add(path)
    explained = _explained_paths(entry.get("changes_explained"), paths, where)
    missing = sorted(path for path in paths if not path.startswith("tests/") and path not in explained)
    if missing:
        raise ValueError(f"{where}: explain every non-test path, missing {', '.join(missing)}")
    check_notes(entry.get("notes"), where)
    check_examples(entry.get("command_examples"), where)
    return current


def _explained_paths(changes: object, paths: set[str], where: str) -> set[str]:
    if not isinstance(changes, list):
        raise TypeError(f"{where}.changes_explained must be a list")
    explained: set[str] = set()
    for item in changes:
        if not isinstance(item, dict) or not isinstance(item.get("path"), str) or not isinstance(item.get("description"), str):
            raise TypeError(f"{where}.changes_explained items require path and description")
        check_repo_path(item["path"], f"{where}.changes_explained")
        if item["path"] not in paths or item["path"] in explained:
            raise ValueError(f"{where}: explanation must name a unique changed path: {item['path']}")
        explained.add(item["path"])
    return explained


def check_repo_path(value: str, where: str) -> None:
    path = PurePosixPath(value) if isinstance(value, str) else None
    invalid = (
        not isinstance(value, str)
        or path is None
        or not value.strip()
        or path.is_absolute()
        or path.as_posix() != value
        or "\\" in value
        or any(part in {".", ".."} for part in value.split("/"))
        or "`" in value
        or "\n" in value
    )
    if invalid:
        raise ValueError(f"{where} requires a repository-relative POSIX path: {value!r}")


def check_notes(notes: object, where: str) -> None:
    if not isinstance(notes, list):
        raise TypeError(f"{where}.notes must be a list")
    for note in notes:
        if isinstance(note, str) and note.strip():
            continue
        label = note.get("label") if isinstance(note, dict) else None
        text = note.get("text") if isinstance(note, dict) else None
        if isinstance(label, str) and isinstance(text, str) and label.strip() and text.strip() and "\n" not in label:
            continue
        raise ValueError(f"{where}.notes items must be text or {{label, text}}")


def check_examples(examples: object, where: str) -> None:
    if not isinstance(examples, list):
        raise TypeError(f"{where}.command_examples must be a list")
    for example in examples:
        if isinstance(example, str) and example.strip() and "```" not in example and "\n" not in example:
            continue
        command = example.get("command") if isinstance(example, dict) else None
        description = example.get("description") if isinstance(example, dict) else None
        if _command_ok(command, description):
            continue
        raise ValueError(f"{where}.command_examples items must be a one-line command or {{command, description}}")


def _command_ok(command: object, description: object) -> bool:
    return (
        isinstance(command, str)
        and isinstance(description, str)
        and bool(command.strip())
        and bool(description.strip())
        and "```" not in command
        and "\n" not in command
    )


def note_line(note: str | dict) -> str:
    if isinstance(note, str):
        return f"- **Note:** {summary(note)}"
    return f"- **{note['label']}:** {summary(note['text'])}"


def example_parts(example: str | dict) -> tuple[str, str]:
    if isinstance(example, str):
        return example, "Recorded command."
    return example["command"], summary(example["description"])


def render_changelog(data: dict) -> str:
    """Return deterministic newest-first Markdown without changing data."""
    validate_changelog(data)
    blocks = [
        "# " + data["_meta"]["rendering"]["title"],
        GENERATED_START,
        "<!-- Generated from changelog.json. Edit the JSON, not this section. -->",
    ]
    for entry in data["entries"]:
        blocks.extend(_entry_blocks(entry))
    blocks.append(GENERATED_END)
    return "\n\n".join(blocks) + "\n"


def _entry_blocks(entry: dict) -> list[str]:
    change = entry["version_change"]
    blocks = [
        f"## {entry['version']}",
        f"**{entry['commit_message']}**",
        f"- **Status:** {entry['status'].title()}",
        f"- **Version change:** {change['kind']} - {summary(change['reason'])}",
    ]
    if entry["commit"] is not None:
        blocks.append(f"- **Commit:** `{entry['commit']}`")
    if entry["changes_explained"]:
        blocks.append("### Highlights")
        blocks.extend(
            f"- **`{item['path']}`:** {summary(item['description'])}"
            for item in entry["changes_explained"]
        )
    blocks.append(_files_block(entry))
    if entry["notes"]:
        blocks.append("### Notes")
        blocks.extend(note_line(note) for note in entry["notes"])
    if entry["command_examples"]:
        blocks.append(_examples_block(entry["command_examples"]))
    return blocks


def _files_block(entry: dict) -> str:
    changed_count = sum(len(entry["files_changed"][key]) for key, _label in GROUPS)
    file_lines = [f"<details>\n<summary>Files changed ({changed_count})</summary>"]
    for key, label in GROUPS:
        values = entry["files_changed"][key]
        if not values:
            continue
        file_lines.extend([f"\n**{label}**", *[f"- `{path}`" for path in values]])
    file_lines.append("\n</details>")
    return "\n".join(file_lines)


def _examples_block(examples: list) -> str:
    command_lines = ["<details>\n<summary>Command examples</summary>"]
    for example in examples:
        command, description = example_parts(example)
        command_lines.extend(["\n```bash", command, "```", description])
    command_lines.append("\n</details>")
    return "\n".join(command_lines)


def merge_rendered(existing: str, rendered: str) -> str:
    if GENERATED_START not in existing and GENERATED_END not in existing:
        return rendered
    if existing.count(GENERATED_START) != 1 or existing.count(GENERATED_END) != 1:
        raise ValueError("CHANGELOG.md must contain the generated region exactly once")
    start = existing.index(GENERATED_START)
    end = existing.index(GENERATED_END, start) + len(GENERATED_END)
    generated_start = rendered.index(GENERATED_START)
    generated_end = rendered.index(GENERATED_END, generated_start) + len(GENERATED_END)
    return existing[:start] + rendered[generated_start:generated_end] + existing[end:]
