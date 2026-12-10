#!/usr/bin/env python3
"""Read code by definition instead of by file: outlines and single symbols.

`outline FILE` lists definitions with line ranges. `symbol NAME [PATH ...]`
prints only the matching definitions with line numbers. Python uses the
standard-library parser; other languages use installed ast-grep syntax trees;
anything else falls back to a labelled heuristic. Output is bounded.
`diff [FILE]` lists every changed file with its counts, then shows one file
(or one hunk of it) on request; truncation is always announced.
Exit status: 0 found, 1 no match, 2 error (like rg).
"""
from __future__ import annotations

import argparse
import ast
import json
import os
from pathlib import Path
import posixpath
import re
import shutil
import subprocess
import sys

# Tree-sitter node kinds per ast-grep language. Verified by tests/test_agentic_code.py.
LANGUAGES = {
    "javascript": ((".js", ".mjs", ".cjs", ".jsx"), ("function_declaration", "class_declaration",
                   "method_definition", "generator_function_declaration", "ARROW")),
    "typescript": ((".ts", ".mts", ".cts"), ("function_declaration", "class_declaration",
                   "method_definition", "interface_declaration", "type_alias_declaration",
                   "enum_declaration", "abstract_class_declaration", "ARROW")),
    "tsx": ((".tsx",), ("function_declaration", "class_declaration", "method_definition",
            "interface_declaration", "type_alias_declaration", "ARROW")),
    "kotlin": ((".kt", ".kts"), ("class_declaration", "object_declaration", "function_declaration")),
    "swift": ((".swift",), ("class_declaration", "protocol_declaration", "function_declaration")),
    "go": ((".go",), ("function_declaration", "method_declaration", "type_spec")),
    "rust": ((".rs",), ("function_item", "struct_item", "enum_item", "trait_item", "impl_item",
             "mod_item")),
    "java": ((".java",), ("class_declaration", "interface_declaration", "enum_declaration",
             "record_declaration", "method_declaration", "constructor_declaration")),
    "bash": ((".sh", ".bash", ".zsh"), ("function_definition",)),
    "ruby": ((".rb",), ("class", "module", "method", "singleton_method")),
    "c": ((".c", ".h"), ("function_definition", "struct_specifier")),
    "cpp": ((".cc", ".cpp", ".cxx", ".hpp", ".hh"), ("function_definition", "class_specifier",
            "struct_specifier")),
}
SUFFIX = {ext: lang for lang, (exts, _) in LANGUAGES.items() for ext in exts}
SKIP_DIRS = {".git", "node_modules", ".venv", "venv", "__pycache__", "build", "dist", ".gradle",
             "target", ".next", "Pods", "DerivedData"}
NAME_AFTER_KEYWORD = re.compile(
    r"\b(?:function\*?|class|interface|enum|type|struct|trait|impl(?:<[^>]*>)?|mod|module|"
    r"object|protocol|fun|func|fn|def|record)\s+(?:\([^)]*\)\s*)?(?:[\w.]+\.)?([A-Za-z_$][\w$]*)")
# Typed signatures (`void m(`, `int f(`) name the identifier just before the parenthesis.
NAME_BEFORE_PAREN = re.compile(r"([A-Za-z_$~][\w$]*)\s*(?:<[^>]*>)?\s*\(")
LEADING_NAME = re.compile(
    r"^\s*(?:(?:export|default|public|private|protected|internal|static|async|override|open|"
    r"final|abstract|const|let|var|readonly|suspend|inline|get|set)\s+)*\*?\s*([A-Za-z_$][\w$]*)")
HEURISTIC = re.compile(
    r"^(\s*)(?:(?:export|public|private|protected|internal|static|async|override|open|final|"
    r"abstract|suspend|inline|data|sealed)\s+)*(?:function|class|interface|enum|struct|trait|impl|"
    r"object|protocol|fun|func|fn|def|module)\b")


def definition_name(text):
    first = text.splitlines()[0] if text else ""
    match = (NAME_AFTER_KEYWORD.search(first) or NAME_BEFORE_PAREN.search(first)
             or LEADING_NAME.match(first))
    return match.group(1) if match else first.strip()[:40]


def python_outline(source):
    tree = ast.parse(source)
    found = []

    def visit(node, prefix, depth):
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                start = min([child.lineno] + [d.lineno for d in child.decorator_list])
                kind = "class" if isinstance(child, ast.ClassDef) else "def"
                qualified = prefix + child.name
                found.append({"name": child.name, "qualified": qualified, "kind": kind,
                              "start": start, "end": child.end_lineno, "depth": depth})
                visit(child, qualified + ".", depth + 1)

    visit(tree, "", 0)
    return found


def ast_grep_outline(path, language):
    executable = shutil.which("ast-grep") or shutil.which("sg")
    if not executable:
        return None
    rules = []
    for kind in LANGUAGES[language][1]:
        if kind == "ARROW":  # const name = (...) => {...}; only function-valued declarators
            rules.append("{kind: variable_declarator, has: {field: value, any: "
                         "[{kind: arrow_function}, {kind: function_expression}]}}")
        else:
            rules.append("{kind: %s}" % kind)
    rule = "id: defs\nlanguage: %s\nrule:\n  any: [%s]\n" % (language, ", ".join(rules))
    result = subprocess.run([executable, "scan", "--inline-rules", rule, "--json=compact", str(path)],
                            capture_output=True, text=True, timeout=60)
    if result.returncode not in (0, 1):
        raise RuntimeError(f"ast-grep failed for {path}: {result.stderr.strip()[:300]}")
    matches = sorted(json.loads(result.stdout or "[]"),
                     key=lambda m: (m["range"]["start"]["line"], -m["range"]["end"]["line"]))
    found, stack = [], []
    for match in matches:
        start = match["range"]["start"]["line"] + 1
        end = match["range"]["end"]["line"] + 1
        name = definition_name(match["text"])
        while stack and stack[-1]["end"] < start:
            stack.pop()
        qualified = ".".join([s["name"] for s in stack] + [name])
        entry = {"name": name, "qualified": qualified, "kind": kind_of(match["text"]), "start": start, "end": end, "depth": len(stack)}
        found.append(entry)
        stack.append(entry)
    return found


def kind_of(text):
    first = text.splitlines()[0] if text else ""
    for word in ("class", "interface", "enum", "struct", "trait", "impl", "object", "protocol",
                 "module", "type", "record"):
        if re.search(r"\b%s\b" % word, first):
            return word
    return "function"


def heuristic_outline(lines):
    """Approximate: definition lines, ending before the next one at the same or lower indent."""
    starts = []
    for number, line in enumerate(lines, 1):
        match = HEURISTIC.match(line)
        if match:
            starts.append((number, len(match.group(1).expandtabs()), line))
    found = []
    for index, (start, indent, line) in enumerate(starts):
        end = len(lines)
        for later, later_indent, _ in starts[index + 1:]:
            if later_indent <= indent:
                end = later - 1
                break
        while end > start and not lines[end - 1].strip():
            end -= 1
        name = definition_name(line)
        found.append({"name": name, "qualified": name, "kind": kind_of(line), "start": start,
                      "end": end, "depth": 0 if indent == 0 else 1})
    return found


def outline(path):
    text = path.read_text(encoding="utf-8", errors="replace")
    lines = text.splitlines()
    if path.suffix in (".py", ".pyi"):
        try:
            return python_outline(text), "python-ast", lines
        except SyntaxError:
            pass
    language = SUFFIX.get(path.suffix.lower())
    if language:
        found = ast_grep_outline(path, language)
        if found is not None:
            return found, "ast-grep", lines
    return heuristic_outline(lines), "heuristic (approximate)", lines


def candidate_files(name, paths):
    files, directories = [], []
    for item in paths:
        (directories if item.is_dir() else files).append(item)
    if directories:
        rg = shutil.which("rg")
        if rg:
            result = subprocess.run([rg, "-l", "-w", "-F", "--", name, *map(str, directories)],
                                    capture_output=True, text=True, timeout=120)
            files += [Path(line) for line in result.stdout.splitlines() if line]
        else:
            pattern = re.compile(r"\b%s\b" % re.escape(name))
            for directory in directories:
                for root, dirs, names in os.walk(directory):
                    dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
                    for file_name in names:
                        candidate = Path(root, file_name)
                        try:
                            if pattern.search(candidate.read_text(encoding="utf-8", errors="ignore")):
                                files.append(candidate)
                        except OSError:
                            continue
    supported = set(SUFFIX) | {".py", ".pyi"}
    return [f for f in dict.fromkeys(files) if f.suffix.lower() in supported]


def matches_name(entry, name):
    return name in (entry["name"], entry["qualified"]) or entry["qualified"].endswith("." + name)


def command_outline(args):
    path = Path(args.file)
    entries, engine, lines = outline(path)
    shown = entries[:args.limit]
    if args.json:
        print(json.dumps({"file": str(path), "lines": len(lines), "engine": engine,
                          "definitions": shown, "total": len(entries),
                          "truncated": len(entries) > len(shown)}))
        return 0 if entries else 1
    print(f"{path} ({len(lines)} lines, {engine}, {len(entries)} definitions)")
    for entry in shown:
        print(f"{entry['start']:>6}-{entry['end']:<6} {'  ' * entry['depth']}{entry['kind']} {entry['name']}")
    if len(entries) > len(shown):
        print(f"... {len(entries) - len(shown)} more; raise --limit")
    return 0 if entries else 1


def command_symbol(args):
    paths = [Path(p) for p in (args.paths or ["."])]
    missing = [str(p) for p in paths if not p.exists()]
    if missing:
        print(f"agentic-code: no such path: {', '.join(missing)}", file=sys.stderr)
        return 2
    results = []
    # Source files contain `m`, not the qualified `Class.m`; search by the last part.
    for path in candidate_files(args.name.split(".")[-1], paths):
        try:
            entries, engine, lines = outline(path)
        except (OSError, RuntimeError, ValueError) as error:
            print(f"agentic-code: skipped {path}: {error}", file=sys.stderr)
            continue
        for entry in entries:
            if matches_name(entry, args.name):
                results.append((path, entry, engine, lines))
    if args.json:
        payload = []
        for path, entry, engine, lines in results[:args.limit]:
            body = lines[entry["start"] - 1:entry["end"]]
            payload.append({"file": str(path), "engine": engine, **entry,
                            "text": "\n".join(body[:args.max_lines]),
                            "truncated": len(body) > args.max_lines})
        print(json.dumps({"name": args.name, "matches": payload, "total": len(results)}))
        return 0 if results else 1
    if not results:
        print(f"No definition named {args.name!r}. Try `rg -n -w {args.name}` for usages.")
        return 1
    for path, entry, engine, lines in results[:args.limit]:
        span = entry["end"] - entry["start"] + 1
        print(f"== {path}:{entry['start']}-{entry['end']} {entry['kind']} {entry['qualified']} "
              f"({span} lines, {engine})")
        stop = min(entry["end"], entry["start"] + args.max_lines - 1)
        for number in range(entry["start"], stop + 1):
            print(f"{number:>6}  {lines[number - 1]}")
        if stop < entry["end"]:
            print(f"... {entry['end'] - stop} more lines: sed -n '{stop + 1},{entry['end']}p' {path}")
    if len(results) > args.limit:
        print(f"... {len(results) - args.limit} more matches; narrow PATH or raise --limit")
    return 0


def plural(count, noun):
    return f"{count} {noun}{'' if count == 1 else 's'}"


def clip(line, width=240):
    return line if len(line) <= width else line[:width] + f" …[+{len(line) - width} chars]"


def git_output(args):
    """git's stdout decoded as is: no newline translation, so a CR or a form feed reaches the reader."""
    result = subprocess.run(["git", *args], capture_output=True, timeout=60)
    if result.returncode:
        message = result.stderr.decode("utf-8", "replace").strip() or f"git {args[0]} failed"
        raise RuntimeError(message.removeprefix("fatal: "))
    return result.stdout.decode("utf-8", "replace")


def positive(text):
    value = int(text)
    if value < 1:
        raise argparse.ArgumentTypeError(f"must be at least 1, got {value}")
    return value


def changed_files(base):
    """Every file in the diff, in git's order: status, old path (renames, copies), path, added, deleted (None: binary).

    The union of --name-status and --numstat: a merge's combined diff lists no names but still counts lines,
    and an unmerged path is listed twice (U, then M; counted 0 0, then its real counts): the first status and
    the last counts win.
    """
    names = git_output(base + ["--name-status", "-z"]).split("\0")
    entries, index = {}, 0
    while index + 1 < len(names):
        status = names[index]
        old = names[index + 1] if status[0] in "RC" else None
        path = names[index + 2] if old else names[index + 1]
        entries.setdefault(path, {"status": status, "old": old, "path": path, "added": 0, "deleted": 0})
        index += 3 if old else 2
    counts = git_output(base + ["--numstat", "-z"]).split("\0")
    index = 0
    while index < len(counts) and counts[index]:
        added, deleted, path = counts[index].split("\t", 2)
        index += 1
        if not path:  # a rename or copy: the old and new paths follow as separate fields
            path = counts[index + 1]
            index += 2
        entry = entries.setdefault(path, {"status": "M", "old": None, "path": path, "added": 0, "deleted": 0})
        entry["added"], entry["deleted"] = (None, None) if added == "-" else (int(added), int(deleted))
    return list(entries.values())


def untracked_count():
    return len([p for p in git_output(["ls-files", "--others", "--exclude-standard", "-z"]).split("\0") if p])


def entry_row(entry):
    counts = "binary" if entry["added"] is None else f"+{entry['added']} -{entry['deleted']}"
    name = f"{entry['old']} -> {entry['path']}" if entry["old"] else entry["path"]
    return f"{entry['status']}  {counts}  {name}"


def diff_base(args):
    return ["diff", "--no-color", "--no-ext-diff", "-M", "-C"] + (["--cached"] if args.staged else []) \
        + ([args.rev] if args.rev else [])


def find_entry(entries, file):
    prefix = git_output(["rev-parse", "--show-prefix"]).strip()
    wanted = {posixpath.normpath(file), posixpath.normpath(posixpath.join(prefix, file))}
    return next((e for e in entries if e["path"] in wanted), None) \
        or next((e for e in entries if e["old"] in wanted), None)


HUNK_HEADER = re.compile(r"@@+ -")  # "@@ -a,b +c,d @@" and a merge's combined "@@@ -a,b -c,d +e,f @@@"
REDUNDANT_HEADER = ("diff --git ", "index ", "--- ", "+++ ")  # the "==" row already names the file and paths


def split_hunks(text):
    """(header lines, [hunk line lists]) of one file's diff, split on newlines only.

    str.splitlines() would also break at form feeds and Unicode line separators inside a line.
    """
    header, hunks = [], []
    lines = text.split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    for line in lines:
        if HUNK_HEADER.match(line):
            hunks.append([line])
        elif hunks:
            hunks[-1].append(line)
        elif not line.startswith(REDUNDANT_HEADER):
            header.append(line)
    return header, hunks


def shown(line):
    """A trailing CR marked as ^M: readers that translate CRLF would show the -x/+x pair as identical."""
    return clip(line[:-1] + "^M" if line.endswith("\r") else line)


def command_diff(args):
    if git_output(["rev-parse", "--is-inside-work-tree"]).strip() != "true":
        raise RuntimeError("not a git work tree")
    base = diff_base(args)
    entries = changed_files(base)
    if not entries:
        print("No changes" + (f" against {args.rev}" if args.rev else " staged" if args.staged else " (unstaged)") + ".")
        if not args.staged and not args.rev and subprocess.run(["git", "diff", "--cached", "--quiet"]).returncode:
            print("Staged changes exist: use `agentic-code diff --staged`.")
        print_untracked(args)
        return 1
    if args.file is None:
        return print_file_list(entries, args)
    entry = find_entry(entries, args.file)
    if entry is None:
        print(f"{args.file} is not in this diff ({plural(len(entries), 'changed file')}); "
              "run `agentic-code diff` to list them.")
        return 1
    paths = [f":(top,literal){p}" for p in (entry["old"], entry["path"]) if p]
    header, hunks = split_hunks(git_output(base + ["--"] + paths))
    return print_file_diff(entry, header, hunks, args)


def print_file_list(entries, args):
    added = sum(e["added"] or 0 for e in entries)
    deleted = sum(e["deleted"] or 0 for e in entries)
    binary = sum(e["added"] is None for e in entries)
    print(f"{plural(len(entries), 'file')} changed, +{added} -{deleted}" + (f", {binary} binary" if binary else ""))
    for entry in entries[:args.limit]:
        print(clip(entry_row(entry)))
    if len(entries) > args.limit:
        print(f"... {len(entries) - args.limit} more files; raise --limit")
    print_untracked(args)
    print("One file: agentic-code diff FILE [--hunk N]" + (" --staged" if args.staged else "")
          + (f" --rev {args.rev}" if args.rev else ""))
    return 0


def print_untracked(args):
    """A work-tree diff never shows untracked files; say how many there are."""
    count = 0 if args.staged else untracked_count()
    if count:
        print(f"Not in this diff: {plural(count, 'untracked file')} (`git status --short` lists them).")


FUNCTION_LINE = re.compile(r"[A-Za-z_$]")  # git's default funcname rule: a line that starts a definition


def hunk_label(hunk):
    """Where a hunk starts in the new file and the definitions it changes: "+120  def a(x): | def b(y):".

    git's header names only the definition above the hunk's first line, which is the previous one when the hunk
    opens just before a new definition; definition lines inside the hunk are named as well.
    """
    head = hunk[0]
    marks = len(head) - len(head.lstrip("@"))
    ranges, _, context = head[marks:].partition("@" * marks)
    start = next((r[1:].split(",")[0] for r in ranges.split() if r.startswith("+")), "?")
    width = marks - 1  # one prefix column per parent
    names, changed = [context.strip()], False
    for line in hunk[1:]:
        changed = changed or bool(line[:width].strip())
        if FUNCTION_LINE.match(line[width:]):
            if changed:
                names.append(line[width:].strip())
            else:
                names = [line[width:].strip()]
    return clip(f"+{start}  " + " | ".join(n for n in names if n), 160)


def print_file_diff(entry, header, hunks, args):
    print(f"== {entry_row(entry)} ({plural(len(hunks), 'hunk')})")
    if args.hunk is not None:
        if not 1 <= args.hunk <= len(hunks):
            print(f"{entry['path']} has {plural(len(hunks), 'hunk')}; no hunk {args.hunk}.")
            return 1
        body = [(args.hunk, line) for line in hunks[args.hunk - 1]]
    else:
        body = [(number, line) for number, hunk in enumerate(hunks, 1) for line in hunk]
    numbered = [(0, line) for line in header] + body  # the header counts against --max-lines too
    for _, line in numbered[:args.max_lines]:
        print(shown(line))
    rest = numbered[args.max_lines:]
    if rest:
        print(f"... {plural(len(rest), 'more line')} not shown; raise --max-lines"
              + ("" if args.hunk is not None else ", or pick one with --hunk N"))
        hidden = sorted({n for n, _ in rest if n})
        if args.hunk is None and hidden:
            print(f"Hunks not shown in full ({len(hidden)}):")
            for number in hidden[:args.limit]:
                print(f"  hunk {number}  {hunk_label(hunks[number - 1])}")
            if len(hidden) > args.limit:
                print(f"  ... {len(hidden) - args.limit} more hunks; raise --limit")
    if any(line.endswith("\r") for _, line in numbered[:args.max_lines]):
        print("^M marks a carriage return at the end of a line (CRLF line ending).")
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(prog="agentic-code", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    out = commands.add_parser("outline", help="list definitions in one file with line ranges")
    out.add_argument("file")
    out.add_argument("--limit", type=int, default=200)
    out.add_argument("--json", action="store_true")
    sym = commands.add_parser("symbol", help="print matching definitions (NAME or Class.method)")
    sym.add_argument("name")
    sym.add_argument("paths", nargs="*", help="files or directories (default: .)")
    sym.add_argument("--max-lines", type=int, default=150, help="per match (default 150)")
    sym.add_argument("--limit", type=int, default=5, help="matches shown (default 5)")
    sym.add_argument("--json", action="store_true")
    dif = commands.add_parser("diff", help="list changed files with counts; show one file or hunk on request")
    dif.add_argument("file", nargs="?",
                     help="show this file's diff (a renamed file by either name; put -- before a name starting with -)")
    dif.add_argument("--staged", action="store_true", help="the staged diff instead of the unstaged one")
    dif.add_argument("--rev", help="compare the work tree (or the index with --staged) against REV")
    dif.add_argument("--hunk", type=int, help="with FILE: only this hunk, numbered from 1")
    dif.add_argument("--max-lines", type=positive, default=200, help="diff lines shown for FILE (default 200)")
    dif.add_argument("--limit", type=positive, default=100, help="files or hidden hunks listed (default 100)")
    args = parser.parse_args(argv)
    handlers = {"outline": command_outline, "symbol": command_symbol, "diff": command_diff}
    try:
        return handlers[args.command](args)
    except (OSError, RuntimeError, ValueError, subprocess.TimeoutExpired) as error:
        print(f"agentic-code: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
