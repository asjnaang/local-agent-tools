#!/usr/bin/env python3
"""Render changelog.json and write deterministic history gzip archives.

Edit changelog.json, then run this script. Do not hand-edit the generated region
of CHANGELOG.md and do not build history gzip files with an ad hoc one-liner.
The commands are also stored in changelog.json under _meta.generator.
Validation and Markdown rendering live in the sibling changelog_render module.
Invoke this file from the project root, or pass --root. When this file lives in
a directory named scripts, the default root is that project.

    changelog.py
    changelog.py --check
    changelog.py status
    changelog.py --sync-version
    changelog.py archive --dest history/NAME.gz PATH [--move]
    changelog.py rotate --through VERSION
    changelog.py history [--git]
    changelog.py between VERSION VERSION [--format json|md] [--output PATH]
    changelog.py archives
    changelog.py extract history/NAME.gz --output PATH
    changelog.py init
    changelog.py bounds

archive writes one deterministic gzip member (mtime 0, no filename header) and
verifies a decompress round-trip. rotate moves complete changelog entries into
history/changelog-<range>.json.gz, updates _meta.archive_ranges, and re-renders
CHANGELOG.md. Both refuse to overwrite an existing archive. --move deletes the
source only after that round-trip matches. between writes
outputs/changelog-OLDER-to-NEWER.json unless --format md is set. archives and
extract list or restore any history gzip and do not print file contents.
--dry-run prints the plan and writes nothing.
"""

from __future__ import annotations

import argparse
import gzip
import io
import json
import re
import sys
from pathlib import Path

_SCRIPTS = Path(__file__).resolve().parent
if str(_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS))

from changelog_history import (
    archive_paths,
    atomic_write,
    between_versions,
    confined,
    consolidate,
    extract_archive,
    list_archives,
    sha256,
    verify_gzip,
)
from changelog_render import (
    load_changelog,
    merge_rendered,
    render_changelog,
    version_tuple,
)

DOC_LIMITS = {"CHANGELOG.md": 600, "changelog.json": 600}
PYTHON_LIMIT = 550
NEAR_LINES = 20


def repo_root() -> Path:
    """Use the project that copied this file into scripts/.

    The installed skill and a checkout run against the working directory.
    """
    if _SCRIPTS.name == "scripts":
        return _SCRIPTS.parent
    return Path.cwd()


def dump_json(data: dict) -> bytes:
    return (json.dumps(data, indent=2, ensure_ascii=True) + "\n").encode("utf-8")


def gzip_bytes(payload: bytes) -> bytes:
    """Compress with mtime 0 and no filename so the same bytes always match."""
    buffer = io.BytesIO()
    with gzip.GzipFile(filename="", fileobj=buffer, mode="wb", mtime=0) as handle:
        handle.write(payload)
    return buffer.getvalue()


def newest_version(data: dict) -> str:
    return data["entries"][0]["version"]


def version_slots(root: Path, data: dict):
    """Locate configured static versions. Other package metadata is left untouched."""
    configured = data["_meta"].get("version_files", {})
    candidates = {"project": "pyproject.toml", **configured}
    patterns = {
        "project": r"""(?m)^([ \t]*version[ \t]*=[ \t]*)(["'])([^"']+)\2""",
        "runtime": r"""(?m)^(__version__[ \t]*=[ \t]*)(["'])([^"']+)\2""",
    }
    for kind, name in candidates.items():
        path = confined(root, Path(name))
        if not path.is_file() and kind not in configured:
            continue
        if not path.is_file():
            raise ValueError(f"configured version file is missing: {name}")
        text = path.read_bytes().decode("utf-8")
        start, end = 0, len(text)
        if kind == "project":
            section = re.search(r"(?ms)^\[project\][ \t]*\r?\n(.*?)(?=^\[|\Z)", text)
            if section:
                start, end = section.span(1)
            else:
                end = 0
        matches = list(re.finditer(patterns[kind], text[start:end]))
        if not matches and kind not in configured:
            continue
        if len(matches) != 1:
            raise ValueError(f"{name} needs exactly one static {kind} version")
        value_start, value_end = matches[0].span(3)
        yield name, path, text, start + value_start, start + value_end


def line_count(path: Path) -> int:
    return len(path.read_text(encoding="utf-8").splitlines())


def bound_rows(root: Path, data: dict | None = None) -> list[tuple[str, int, int]]:
    settings = data["_meta"].get("line_bounds", {}) if data else {}
    limits = {**DOC_LIMITS, **settings.get("files", {})}
    for directory in settings.get("python_dirs", ["scripts"]):
        folder = confined(root, Path(directory))
        for file in sorted(folder.rglob("*.py")):
            if "__pycache__" not in file.parts:
                path = confined(root, file)
                limits.setdefault(path.relative_to(root).as_posix(), PYTHON_LIMIT)
    rows = []
    for name, limit in limits.items():
        path = confined(root, Path(name))
        if path.is_file():
            rows.append((name, line_count(path), limit))
    return rows


def format_bounds(rows: list[tuple[str, int, int]]) -> str:
    lines = []
    for name, count, limit in rows:
        if count < limit - NEAR_LINES:
            continue
        state = "over" if count > limit else "near"
        lines.append(f"{state} {count}/{limit} {name}")
    return "\n".join(lines)


def archive_file(root: Path, source: Path, dest: Path, move: bool, dry_run: bool) -> str:
    source_path = confined(root, source)
    dest_path = confined(root, dest)
    if not source_path.is_file():
        raise ValueError(f"archive source is not a file: {source_path}")
    if dest_path.exists():
        raise ValueError(f"refusing to overwrite archive: {dest_path}")
    try:
        dest_path.relative_to((root / "history").resolve())
    except ValueError:
        raise ValueError("archive destination must stay under history/") from None
    if dest_path.suffix != ".gz":
        raise ValueError("archive destination must end in .gz")
    payload = source_path.read_bytes()
    compressed = gzip_bytes(payload)
    if not payload.strip():
        raise ValueError(f"archive source is empty: {source_path}")
    if gzip.decompress(compressed) != payload:
        raise ValueError("gzip round-trip failed before writing")
    relative_dest = dest_path.relative_to(root).as_posix()
    report = f"{relative_dest}\nuncompressed sha256 {sha256(payload)}\nbytes {len(payload)} -> {len(compressed)}"
    if dry_run:
        return "dry-run " + report
    atomic_write(dest_path, compressed, exclusive=True)
    if verify_gzip(dest_path) != payload:
        raise ValueError(f"written archive did not round-trip: {dest_path}")
    if move:
        if source_path.read_bytes() != payload:
            raise ValueError(f"archived original bytes but source changed; kept {source_path}")
        source_path.unlink()
        report += f"\nmoved {source_path.relative_to(root).as_posix()}"
    return report


def range_destination(entries: list[dict]) -> tuple[str, str]:
    newest = entries[0]["version"]
    oldest = entries[-1]["version"]
    if newest == oldest:
        return newest, f"history/changelog-{newest}.json.gz"
    return f"{oldest} through {newest}", f"history/changelog-{oldest}-through-{newest}.json.gz"


def rotate_entries(root: Path, through: str, dry_run: bool) -> str:
    version_tuple(through)
    source = confined(root, Path("changelog.json"))
    data = load_changelog(source)
    limit = version_tuple(through)
    archived = [entry for entry in data["entries"] if version_tuple(entry["version"]) <= limit]
    kept = [entry for entry in data["entries"] if version_tuple(entry["version"]) > limit]
    if not archived:
        raise ValueError(f"no entries at or below {through}")
    if not kept:
        raise ValueError("rotate must leave at least one active entry")
    label, relative_dest = range_destination(archived)
    dest = confined(root, Path(relative_dest))
    payload = dump_json({"entries": archived})
    digest = sha256(payload)
    indexed = data["_meta"].get("archive_ranges", [])
    reuse = dest.exists() and all(item["path"] != relative_dest for item in indexed)
    if dest.exists() and (not reuse or verify_gzip(dest) != payload):
        raise ValueError(f"refusing to overwrite archive: {dest}")
    next_data = {**data, "_meta": {**data["_meta"], "archive_ranges": [
        *indexed, {"path": relative_dest, "versions": label, "sha256": digest},
    ]}, "entries": kept}
    rendered = render_changelog(next_data)
    markdown_path = confined(root, Path("CHANGELOG.md"))
    existing = markdown_path.read_text(encoding="utf-8") if markdown_path.is_file() else ""
    merged = merge_rendered(existing, rendered)
    # Preserve the active line budget while keeping each release field editable.
    prefix = dump_json({key: value for key, value in next_data.items() if key != "entries"}).decode()[:-3]
    entries = [
        "    {\n" + ",\n".join(f"      {json.dumps(key)}: {json.dumps(value)}" for key, value in item.items()) + "\n    }"
        for item in kept
    ]
    ledger = prefix + ',\n  "entries": [\n' + ",\n".join(entries) + "\n  ]\n}\n"
    versions = ", ".join(entry["version"] for entry in archived)
    report = f"{relative_dest}\nversions {label}\nentries {versions}\nuncompressed sha256 {digest}"
    if dry_run:
        return "dry-run " + report
    if not reuse:
        atomic_write(dest, gzip_bytes(payload), exclusive=True)
        if verify_gzip(dest) != payload:
            dest.unlink(missing_ok=True)
            raise ValueError("rotated archive did not round-trip; active changelog was left unchanged")
    atomic_write(source, ledger.encode("utf-8"))
    atomic_write(markdown_path, merged.encode("utf-8"))
    return report


def markdown_update(root: Path, data: dict) -> tuple[Path, bytes, bytes]:
    target = confined(root, Path("CHANGELOG.md"))
    before = target.read_bytes() if target.is_file() else b""
    output = merge_rendered(before.decode("utf-8"), render_changelog(data)).encode("utf-8")
    return target, before, output


def check_report(root: Path) -> list[str]:
    problems = []
    data = load_changelog(root / "changelog.json")
    target = root / "CHANGELOG.md"
    existing = target.read_text(encoding="utf-8") if target.is_file() else ""
    if merge_rendered(existing, render_changelog(data)) != existing:
        problems.append("CHANGELOG.md differs from changelog.json; run changelog.py")
    expected = newest_version(data)
    for label, _path, text, start, end in version_slots(root, data):
        found = text[start:end]
        if found != expected:
            problems.append(f"{label} version {found} != changelog {expected}")
    archived = {item["path"]: item.get("sha256") for item in data["_meta"].get("archive_ranges", [])}
    for path in archive_paths(root):
        name = path.relative_to(root).as_posix()
        digest = archived.pop(name, None)
        payload = verify_gzip(path)
        if digest and sha256(payload) != digest:
            problems.append(f"archive payload hash differs: {name}")
    problems.extend(f"missing archive {name}" for name in sorted(archived))
    over = [f"{count}/{limit} {name}" for name, count, limit in bound_rows(root, data) if count > limit]
    if over:
        problems.append("line bounds exceeded: " + ", ".join(over))
    return problems


def status_report(root: Path) -> str:
    data = load_changelog(root / "changelog.json")
    version = newest_version(data)
    versions = [entry["version"] for entry in data["entries"]]
    markdown = root / "CHANGELOG.md"
    existing = markdown.read_text(encoding="utf-8") if markdown.is_file() else ""
    current = merge_rendered(existing, render_changelog(data)) == existing
    lines = [
        f"version {version}",
        *(f"{label} {text[start:end]}" for label, _path, text, start, end in version_slots(root, data)),
        f"entries {len(versions)} ({versions[0]} .. {versions[-1]})",
        f"markdown {'current' if current else 'stale'}",
        f"archives {len(data['_meta'].get('archive_ranges', []))}",
    ]
    bounds = format_bounds(bound_rows(root, data))
    if bounds:
        lines.append(bounds)
    else:
        lines.append("bounds ok")
    return "\n".join(lines)


def initialize(root: Path, title: str, version: str, dry_run: bool) -> str:
    source = confined(root, Path("changelog.json"))
    target = confined(root, Path("CHANGELOG.md"))
    if source.exists() or target.exists():
        raise ValueError("init requires a project without changelog.json or CHANGELOG.md")
    data = {
        "_meta": {"rendering": {"title": title, "entry_order": "newest_first"}, "archive_ranges": []},
        "entries": [{
            "version": version, "commit_message": "Establish the project changelog", "commit": None,
            "status": "proposed", "version_change": {"kind": "Initial", "reason": "Start tracking releases."},
            "files_changed": {"modified": [], "added": [], "deleted": []},
            "changes_explained": [], "notes": [], "command_examples": [],
        }],
    }
    rendered = render_changelog(data)
    if not dry_run:
        atomic_write(source, dump_json(data), exclusive=True)
        atomic_write(target, rendered.encode("utf-8"), exclusive=True)
    return f"{'dry-run ' if dry_run else ''}initialized {version}"


def build_parser() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument(
        "--root",
        type=Path,
        default=argparse.SUPPRESS,
        help="Project root. Defaults to the working directory, or to the parent of scripts/ when this file lives there.",
    )
    common.add_argument(
        "--dry-run",
        action="store_true",
        default=argparse.SUPPRESS,
        help="Preview init, archive, rotation, history, a version span, or extract without writing.",
    )
    parser = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
        parents=[common],
    )
    parser.add_argument("--check", action="store_true", help="Validate JSON, Markdown, versions, archives, and line bounds.")
    parser.add_argument(
        "--sync-version",
        action="store_true",
        help="Write the newest changelog version to the available static version files.",
    )
    subparsers = parser.add_subparsers(dest="command")
    archive = subparsers.add_parser("archive", help="Gzip a repository file into history/.", parents=[common])
    archive.add_argument("paths", nargs="+", type=Path)
    archive.add_argument("--dest", type=Path, help="history/*.gz destination for one source file.")
    archive.add_argument("--move", action="store_true", help="Delete the source after the archive round-trip matches.")
    rotate = subparsers.add_parser("rotate", help="Move changelog entries at or below VERSION into history/.", parents=[common])
    rotate.add_argument("--through", required=True, help="Archive this version and every older active entry.")
    history = subparsers.add_parser("history", help="Build a searchable Markdown file of changelogs and archives.", parents=[common])
    history.add_argument("--output", type=Path, default=Path("outputs/changelog-history.md"))
    history.add_argument("--git", action="store_true", help="Include distinct tracked snapshots reachable from local Git refs.")
    between = subparsers.add_parser(
        "between",
        help="Write JSON for the inclusive work between two release versions.",
        parents=[common],
    )
    between.add_argument("start", help="One end of the inclusive Major.Minor.Patch range.")
    between.add_argument("end", help="The other end. Either order is accepted.")
    between.add_argument("--format", choices=("json", "md"), help="json unless the user asked for Markdown.")
    between.add_argument("--output", type=Path, help=".json or .md path inside the project and outside history/.")
    subparsers.add_parser("archives", help="List history gzip files without printing their contents.", parents=[common])
    extract = subparsers.add_parser("extract", help="Restore one history gzip of any file type.", parents=[common])
    extract.add_argument("archive", type=Path, help="history/*.gz archive.")
    extract.add_argument("--output", type=Path, required=True, help="Destination inside the project and outside history/.")
    init = subparsers.add_parser("init", help="Create an initial ledger and generated changelog.", parents=[common])
    init.add_argument("--title", default="CHANGELOG")
    init.add_argument("--version", default="0.1.0")
    subparsers.add_parser("status", help="Print version, markdown drift, archive count, and near line bounds.", parents=[common])
    subparsers.add_parser("bounds", help="Exit 1 when an active doc or Python module exceeds its line cap.", parents=[common])
    return parser


def command_root(args: argparse.Namespace) -> Path:
    selected = getattr(args, "root", None)
    root = selected.resolve() if selected else repo_root()
    if not root.is_dir():
        raise ValueError(f"repository root is not a directory: {root}")
    return root


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    root = command_root(args)
    dry_run = getattr(args, "dry_run", False)
    if dry_run and args.command not in {"init", "history", "archive", "rotate", "between", "extract", "archives"}:
        raise ValueError("--dry-run applies to init, history, archive, rotate, between, and extract")
    if args.command == "init":
        print(initialize(root, args.title, args.version, dry_run))
        return 0
    if args.command == "history":
        print(consolidate(root, args.output, include_git=args.git, dry_run=dry_run))
        return 0
    if args.command == "between":
        print(between_versions(root, args.start, args.end, args.output, fmt=args.format, dry_run=dry_run))
        return 0
    if args.command == "archives":
        print(list_archives(root))
        return 0
    if args.command == "extract":
        print(extract_archive(root, args.archive, args.output, dry_run=dry_run))
        return 0
    if args.command == "archive":
        if args.dest and len(args.paths) != 1:
            raise ValueError("--dest accepts exactly one source file")
        reports = []
        for source in args.paths:
            dest = args.dest if args.dest else Path("history") / f"{Path(source).name}.gz"
            reports.append(archive_file(root, source, dest, args.move, getattr(args, "dry_run", False)))
        print("\n".join(reports))
        return 0
    if args.command == "rotate":
        print(rotate_entries(root, args.through, getattr(args, "dry_run", False)))
        return 0
    if args.command == "bounds":
        source = root / "changelog.json"
        rows = bound_rows(root, load_changelog(source) if source.is_file() else None)
        text = format_bounds(rows)
        over = [row for row in rows if row[1] > row[2]]
        print(text or "bounds ok")
        return 1 if over else 0
    if args.command == "status":
        print(status_report(root))
        return 0
    if args.check and args.sync_version:
        raise ValueError("use either --check or --sync-version")
    if args.check:
        problems = check_report(root)
        if problems:
            print("\n".join(problems), file=sys.stderr)
            return 1
        print(f"ok {newest_version(load_changelog(root / 'changelog.json'))}")
        return 0
    data = load_changelog(root / "changelog.json")
    target, before, output = markdown_update(root, data)
    if args.sync_version:
        version = newest_version(data)
        changed = []
        slots = list(version_slots(root, data))
        for label, path, text, start, end in slots:
            if text[start:end] != version:
                atomic_write(path, (text[:start] + version + text[end:]).encode("utf-8"))
                changed.append(label)
        print("version " + version + (" updated " + ", ".join(changed) if changed else " already synchronized"))
    atomic_write(target, output)
    print("CHANGELOG.md " + ("updated" if before != output else "already current"))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, TypeError, ValueError) as exc:
        print(f"changelog.py: {exc}", file=sys.stderr)
        raise SystemExit(2) from None
