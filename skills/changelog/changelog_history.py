"""Preserve and consolidate repository history without executing archive contents."""

from __future__ import annotations

import base64
import gzip
import hashlib
import json
import os
import re
import subprocess
import tempfile
import zlib
from dataclasses import dataclass
from html import escape
from pathlib import Path

from changelog_render import version_tuple

REPORT_MARKER = "<!-- changelog.py:history -->"
SPAN_GENERATOR = "changelog.py between"
SPAN_MD_MARKER = "<!-- changelog.py:between -->"
_ACTIONS = ("added", "modified", "deleted")


def confined(root: Path, path: Path) -> Path:
    candidate = path if path.is_absolute() else root / path
    if candidate.is_symlink():
        raise ValueError(f"refusing symlink: {candidate}")
    resolved = candidate.resolve()
    if not resolved.is_relative_to(root.resolve()):
        raise ValueError(f"path escapes the repository: {path}")
    return resolved


def atomic_write(path: Path, data: bytes, *, exclusive: bool = False) -> None:
    if path.is_symlink():
        raise ValueError(f"refusing symlink: {path}")
    if not exclusive and path.exists() and path.read_bytes() == data:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, prefix=f".{path.name}.", delete=False) as handle:
            temporary = Path(handle.name)
            handle.write(data)
        if exclusive:
            try:
                os.link(temporary, path)
            except FileExistsError:
                raise ValueError(f"refusing to overwrite: {path}") from None
        else:
            os.replace(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def sha256(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def unpack_gzip(raw: bytes, label: str) -> bytes:
    try:
        payload = gzip.decompress(raw)
    except (OSError, EOFError, zlib.error) as exc:
        raise ValueError(f"gzip archive is not readable: {label}: {exc}") from None
    if not payload.strip():
        raise ValueError(f"gzip archive is empty: {label}")
    return payload


def verify_gzip(path: Path) -> bytes:
    return unpack_gzip(path.read_bytes(), str(path))


def archive_paths(root: Path) -> list[Path]:
    history = confined(root, Path("history"))
    return [confined(root, path) for path in sorted(history.rglob("*.gz")) if path.is_file() or path.is_symlink()]


@dataclass(frozen=True)
class Snapshot:
    path: str
    payload: bytes
    origin: str


def _tracked_snapshots(root: Path):
    paths = ("CHANGELOG.md", "changelog.json", "history")

    def git(*args: str) -> bytes:
        try:
            result = subprocess.run(["git", "-C", str(root), *args], capture_output=True, check=False)
        except FileNotFoundError:
            raise ValueError("history --git requires Git on PATH") from None
        if result.returncode:
            raise ValueError(f"could not read Git history: {result.stderr.decode(errors='replace').strip()}")
        return result.stdout

    if Path(os.fsdecode(git("rev-parse", "--show-toplevel").rstrip(b"\r\n"))).resolve() != root:
        raise ValueError("history --git requires the root of a Git repository")
    commits = git("log", "--all", "--full-history", "--format=%H", "--", *paths).decode().splitlines()
    seen = set()
    for commit in commits:
        for row in git("ls-tree", "-r", "-z", commit, "--", *paths).split(b"\0"):
            if not row:
                continue
            info, name = row.split(b"\t", 1)
            mode, kind, blob = info.decode().split()
            path = name.decode("utf-8", errors="backslashreplace")
            if kind != "blob" or mode == "120000" or (path not in paths and not path.endswith(".gz")):
                continue
            if (path, blob) in seen:
                continue
            seen.add((path, blob))
            raw = git("cat-file", "blob", blob)
            payload = unpack_gzip(raw, f"{path} at {commit}") if path.endswith(".gz") else raw
            yield Snapshot(path, payload, f"Git commit {commit}, blob {blob}")


def _release_index(snapshots: list[Snapshot]) -> list[str]:
    releases = {}
    for index, snapshot in enumerate(snapshots, 1):
        if not snapshot.path.endswith((".json", ".json.gz")):
            continue
        try:
            data = json.loads(snapshot.payload)
        except (UnicodeError, json.JSONDecodeError):
            continue  # Legacy snapshots remain searchable verbatim.
        entries = data.get("entries") if isinstance(data, dict) else None
        if not isinstance(entries, list):
            continue
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            try:
                key = version_tuple(entry.get("version"))
            except ValueError:
                continue
            message = " ".join(str(entry.get("commit_message") or "").split())
            releases.setdefault(key, f"- **{entry['version']}** {escape(message)} ([snapshot {index}](#snapshot-{index}))")
    return [releases[key] for key in sorted(releases, reverse=True)]


def _snapshot_block(index: int, snapshot: Snapshot) -> str:
    try:
        content = snapshot.payload.decode("utf-8")
        encoding = "UTF-8"
        if "\0" in content:
            raise ValueError("binary")
    except (UnicodeError, ValueError):
        content = base64.encodebytes(snapshot.payload).decode("ascii")
        encoding = "Base64"
    fence = "`" * max(3, 1 + max((len(run) for run in re.findall(r"`+", content)), default=0))
    content += "" if content.endswith("\n") else "\n"
    return (f'<a id="snapshot-{index}"></a>\n\n## {escape(snapshot.path)}\n\n'
            f"{snapshot.origin}. {encoding}, {len(snapshot.payload)} bytes, "
            f"SHA-256 `{sha256(snapshot.payload)}`.\n\n"
            f"{fence}\n{content}{fence}")


def consolidate(root: Path, output: Path, *, include_git: bool = False, dry_run: bool = False) -> str:
    target = confined(root, output)
    if target.suffix.lower() != ".md" or target in {root / "CHANGELOG.md", root / "changelog.json"} or target.is_relative_to(root / "history"):
        raise ValueError("history output must be a separate Markdown file outside history/")
    if target.exists() and not target.read_bytes().startswith(REPORT_MARKER.encode()):
        raise ValueError(f"refusing to overwrite a file not generated by history: {target}")
    snapshots = []
    for name in ("changelog.json", "CHANGELOG.md"):
        path = confined(root, Path(name))
        if path.is_file():
            snapshots.append(Snapshot(name, path.read_bytes(), "Working tree"))
    snapshots.extend(Snapshot(path.relative_to(root).as_posix(), verify_gzip(path), "Working tree archive")
                     for path in archive_paths(root))
    if include_git:
        seen = {(item.path, sha256(item.payload)) for item in snapshots}
        for item in _tracked_snapshots(root):
            key = item.path, sha256(item.payload)
            if key not in seen:
                seen.add(key)
                snapshots.append(item)
    if not snapshots:
        raise ValueError("no active changelogs or gzip snapshots found")
    if not dry_run:
        blocks = [REPORT_MARKER, "# Consolidated project history",
                  "Working-tree files and all gzip archives."
                  + (" Includes distinct revisions reachable from local Git refs." if include_git else ""),
                  "## Release index", "\n".join(_release_index(snapshots)) or "No structured release entries found.",
                  "## Files and snapshots",
                  *(_snapshot_block(index, item) for index, item in enumerate(snapshots, 1))]
        atomic_write(target, ("\n\n".join(blocks) + "\n").encode("utf-8"))
    return f"{'dry-run ' if dry_run else ''}{target.relative_to(root).as_posix()}\nsnapshots {len(snapshots)}"


def _canon(entry: dict) -> str:
    return json.dumps(entry, sort_keys=True, ensure_ascii=True, separators=(",", ":"))


def _relative(root: Path, path: Path) -> str:
    return path.resolve().relative_to(root.resolve()).as_posix()


def _release_entries(root: Path) -> tuple[list[tuple[str, dict]], list[dict]]:
    """Load ledger entries from changelog.json and history JSON archives."""
    found: list[tuple[str, dict]] = []
    skipped: list[dict] = []
    ledger = confined(root, Path("changelog.json"))
    if ledger.is_file():
        data = json.loads(ledger.read_text(encoding="utf-8"))
        entries = data.get("entries") if isinstance(data, dict) else None
        if not isinstance(entries, list):
            raise ValueError("changelog.json has no entries list")
        found.extend(("changelog.json", entry) for entry in entries)
    for path in archive_paths(root):
        relative = _relative(root, path)
        try:
            data = json.loads(verify_gzip(path))
        except json.JSONDecodeError:
            skipped.append({"path": relative, "reason": "not a JSON changelog archive"})
            continue
        entries = data.get("entries") if isinstance(data, dict) else None
        if not isinstance(entries, list):
            skipped.append({"path": relative, "reason": "not a changelog entries archive"})
            continue
        found.extend((relative, entry) for entry in entries)
    if not found:
        raise ValueError("no changelog entries in changelog.json or history archives")
    return found, skipped


def _one_entry_per_version(found: list[tuple[str, dict]]) -> list[tuple[dict, list[str]]]:
    grouped: dict[str, list[tuple[str, dict]]] = {}
    for source, entry in found:
        if not isinstance(entry, dict):
            raise ValueError(f"{source} has an entry that is not an object")
        version = entry.get("version")
        version_tuple(version)
        grouped.setdefault(version, []).append((source, entry))
    chosen: list[tuple[dict, list[str]]] = []
    for version, bucket in grouped.items():
        first = _canon(bucket[0][1])
        if any(_canon(entry) != first for _source, entry in bucket[1:]):
            origins = ", ".join(source for source, _entry in bucket)
            raise ValueError(f"version {version} differs across {origins}")
        entry = next((item for source, item in bucket if source == "changelog.json"), bucket[0][1])
        chosen.append((entry, [source for source, _item in bucket]))
    return chosen


def _file_index(entries: list[dict]) -> list[dict]:
    index: dict[str, dict] = {}
    for entry in entries:
        version = entry["version"]
        files = entry.get("files_changed")
        if not isinstance(files, dict):
            raise ValueError(f"{version} has no files_changed object")
        explained: dict[str, str | None] = {}
        for item in entry.get("changes_explained") or []:
            if isinstance(item, dict) and isinstance(item.get("path"), str):
                explained[item["path"]] = item.get("description") if isinstance(item.get("description"), str) else None
        for action in _ACTIONS:
            values = files.get(action, [])
            if not isinstance(values, list):
                raise ValueError(f"{version} files_changed.{action} must be a list")
            for path in values:
                slot = index.setdefault(path, {"path": path, "actions": [], "versions": [], "changes": []})
                if action not in slot["actions"]:
                    slot["actions"].append(action)
                if version not in slot["versions"]:
                    slot["versions"].append(version)
                slot["changes"].append({
                    "version": version,
                    "action": action,
                    "description": explained.get(path),
                })
    return [index[path] for path in sorted(index)]


def _span_choice(fmt: str | None, output: Path | None) -> str:
    if fmt not in {None, "json", "md"}:
        raise ValueError("format must be json or md")
    suffix = output.suffix.lower() if output is not None else ""
    if suffix not in {"", ".json", ".md"}:
        raise ValueError("between output must end in .json or .md")
    chosen = {".json": "json", ".md": "md"}.get(suffix, fmt or "json")
    if fmt is not None and chosen != fmt:
        raise ValueError("output suffix disagrees with --format")
    return chosen


def _span_markdown(report: dict) -> str:
    """Human view of the same span. The JSON file remains the agent view."""
    lines = [
        SPAN_MD_MARKER,
        f"# {report['from']} to {report['to']}",
        "",
        f"Inclusive. {report['entry_count']} releases, {report['file_count']} files.",
        "",
        "## Files",
        "",
        "| Path | Actions | Versions |",
        "| --- | --- | --- |",
    ]
    for item in report["files"]:
        path = str(item["path"]).replace("|", "\\|")
        actions = ", ".join(item["actions"])
        versions = ", ".join(item["versions"])
        lines.append(f"| `{path}` | {actions} | {versions} |")
    lines.extend(["", "## Releases", ""])
    for entry in report["entries"]:
        change = entry.get("version_change") if isinstance(entry.get("version_change"), dict) else {}
        lines.append(f"### {entry['version']}")
        lines.append("")
        lines.append(f"**{entry.get('commit_message', '')}**")
        lines.append("")
        lines.append(f"- Status: {entry.get('status', '')}")
        lines.append(f"- Version change: {change.get('kind', '')} - {change.get('reason', '')}")
        for item in entry.get("changes_explained") or []:
            if isinstance(item, dict):
                lines.append(f"- `{item.get('path', '')}`: {item.get('description', '')}")
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def between_versions(
    root: Path,
    start: str,
    end: str,
    output: Path | None,
    *,
    fmt: str | None = None,
    dry_run: bool = False,
) -> str:
    """Write the inclusive release span. JSON unless Markdown was requested."""
    version_tuple(start)
    version_tuple(end)
    chosen_format = _span_choice(fmt, output)
    found, skipped = _release_entries(root)
    chosen = _one_entry_per_version(found)
    known = {version_tuple(entry["version"]): entry["version"] for entry, _sources in chosen}
    missing = [label for label in (start, end) if version_tuple(label) not in known]
    if missing:
        newest = known[max(known)]
        oldest = known[min(known)]
        raise ValueError(
            f"version {', '.join(missing)} is not in changelog.json or history archives. "
            f"Known versions run {newest} .. {oldest}."
        )
    low, high = sorted((version_tuple(start), version_tuple(end)))
    selected = [item for item in chosen if low <= version_tuple(item[0]["version"]) <= high]
    selected.sort(key=lambda item: version_tuple(item[0]["version"]), reverse=True)
    entries = [entry for entry, _sources in selected]
    by_source: dict[str, list[str]] = {}
    for entry, sources in selected:
        for source in sources:
            versions = by_source.setdefault(source, [])
            if entry["version"] not in versions:
                versions.append(entry["version"])
    files = _file_index(entries)
    older, newer = known[low], known[high]
    suffix = "md" if chosen_format == "md" else "json"
    target = confined(root, output or Path(f"outputs/changelog-{older}-to-{newer}.{suffix}"))
    history = (root / "history").resolve()
    ledger_paths = {root.resolve() / "CHANGELOG.md", root.resolve() / "changelog.json"}
    if target in ledger_paths or target.is_relative_to(history) or target.suffix.lower() != f".{suffix}":
        raise ValueError("between output must be a separate .json or .md file outside history/")
    report = {
        "generated_by": SPAN_GENERATOR,
        "from": older,
        "to": newer,
        "inclusive": True,
        "order": "newest_first",
        "entry_count": len(entries),
        "file_count": len(files),
        "sources": [
            {"path": path, "versions": by_source[path]}
            for path in sorted(by_source, key=lambda name: (name != "changelog.json", name))
        ],
        "skipped_archives": skipped,
        "files": files,
        "entries": entries,
    }
    if target.exists():
        current = target.read_bytes()
        generated = (
            current.startswith(SPAN_MD_MARKER.encode())
            if chosen_format == "md"
            else _generated_json(current)
        )
        if not generated:
            raise ValueError(f"refusing to overwrite a file not generated by between: {target}")
    if not dry_run:
        body = _span_markdown(report).encode("utf-8") if chosen_format == "md" else (
            json.dumps(report, indent=2, ensure_ascii=True) + "\n"
        ).encode("utf-8")
        atomic_write(target, body)
    return (
        f"{'dry-run ' if dry_run else ''}{target.relative_to(root.resolve()).as_posix()}\n"
        f"format {chosen_format}\nentries {len(entries)}\nfiles {len(files)}"
    )


def _generated_json(payload: bytes) -> bool:
    try:
        current = json.loads(payload)
    except json.JSONDecodeError:
        return False
    return isinstance(current, dict) and current.get("generated_by") == SPAN_GENERATOR


def _archive_kind(payload: bytes) -> str:
    try:
        data = json.loads(payload)
    except json.JSONDecodeError:
        return "file"
    if isinstance(data, dict) and isinstance(data.get("entries"), list):
        return "entries"
    return "file"


def list_archives(root: Path) -> str:
    """One line per history gzip. No file contents."""
    lines = []
    for path in archive_paths(root):
        raw = path.read_bytes()
        payload = verify_gzip(path)
        lines.append(
            f"{_relative(root, path)}\t{len(raw)}\t{len(payload)}\t{sha256(payload)}\t{_archive_kind(payload)}"
        )
    return "\n".join(lines) if lines else "archives 0"


def extract_archive(root: Path, source: Path, output: Path, *, dry_run: bool = False) -> str:
    """Restore one history gzip of any file type. Print the size, not the bytes."""
    src = confined(root, source)
    history = (root / "history").resolve()
    if src.suffix.lower() != ".gz" or not src.is_relative_to(history):
        raise ValueError("extract source must be a history/*.gz archive")
    payload = verify_gzip(src)
    target = confined(root, output)
    if target.is_relative_to(history) or target in {root.resolve() / "CHANGELOG.md", root.resolve() / "changelog.json"}:
        raise ValueError("extract output must stay outside history/ and the active ledger")
    if target.exists() and target.read_bytes() != payload:
        raise ValueError(f"refusing to overwrite: {target}")
    if not dry_run:
        atomic_write(target, payload)
    return f"{'dry-run ' if dry_run else ''}{target.relative_to(root.resolve()).as_posix()}\nbytes {len(payload)}"
