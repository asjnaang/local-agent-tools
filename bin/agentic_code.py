#!/usr/bin/env python3
"""Read code by definition instead of by file: outlines, single symbols and references.

`outline FILE` lists definitions with line ranges. `symbol NAME [PATH ...]`
prints only the matching definitions with line numbers. `refs NAME [PATH ...]`
lists where NAME is defined and called (Python, JS/TS, Kotlin, Swift; needs
ast-grep), one line each with its enclosing definition, skipping strings,
comments, imports and attribute look-alikes. `diagrams FILE ...` renders the Mermaid
blocks of Markdown files with mermaid-cli and reports each broken one with its line. Python uses the
standard-library parser; other languages use installed ast-grep syntax trees;
anything else falls back to a labelled heuristic. Output is bounded.
`diff [FILE]` lists every changed file with its counts, then shows one file
(or one hunk of it) on request; truncation is always announced.
`search QUERY [PATH ...]` ranks definitions by a plain description (BM25 over
each definition's name and lines, identifiers split and words stemmed; no model),
printing each with its line range and best matching line. A query that is exactly
a definition's name shows only those definitions. The index is cached per root
and follows file changes.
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
import signal
import subprocess
import sys
import tempfile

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


_AST_GREP = []


def ast_grep_executable():
    """ast-grep on PATH, or `sg` only when it is ast-grep: on Linux `sg` is usually newgrp."""
    if not _AST_GREP:
        found = shutil.which("ast-grep")
        sg = None if found else shutil.which("sg")
        if sg:
            try:
                probe = subprocess.run([sg, "--version"], capture_output=True, text=True, timeout=10,
                                       stdin=subprocess.DEVNULL)
                found = sg if "ast-grep" in probe.stdout else None
            except (OSError, subprocess.TimeoutExpired):
                found = None
        _AST_GREP.append(found)
    return _AST_GREP[0]


def ast_grep_matches(result, what):
    """The JSON match list of an ast-grep run; anything else (no JSON, a failing exit) is an error."""
    try:
        matches = json.loads(result.stdout)
    except ValueError:
        matches = None
    if result.returncode not in (0, 1) or not isinstance(matches, list):
        detail = result.stderr.strip()[:300] or "no JSON output"
        raise RuntimeError(f"ast-grep failed for {what} (exit {result.returncode}): {detail}")
    return matches


def ast_grep_outline(path, language):
    executable = ast_grep_executable()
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
    matches = sorted(ast_grep_matches(result, path),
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
    supported = set(SUFFIX) | {".py", ".pyi"}
    return [f for f in mentioning_files(name, paths) if f.suffix.lower() in supported]


def mentioning_files(name, paths):
    """Files under `paths` containing `name` as a whole word, any language."""
    files, directories = [], []
    for item in paths:
        (directories if item.is_dir() else files).append(item)
    if directories:
        rg = shutil.which("rg")
        if rg:
            skips = [arg for d in sorted(SKIP_DIRS) for arg in ("-g", f"!{d}/")]
            result = subprocess.run([rg, "-l", "-w", "-F", *skips, "--", name, *map(str, directories)],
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
    return list(dict.fromkeys(files))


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


# Reference rules per ast-grep language: where a name node is a definition, a call (JSX elements
# included) or a reference that calls in effect (decorators, callable references). Matching is by
# name, not resolved: same-name methods on other types and shadowing locals match too. NAME is the
# anchored regex. Every other node with the name (imports, values, attributes, parameters) is only
# counted; strings and comments are not name nodes, so they never match.
_JS_DEFS = """
    - {kind: identifier, inside: {any: [{kind: function_declaration}, {kind: generator_function_declaration}], field: name}}
    - {kind: property_identifier, inside: {kind: method_definition, field: name}}
    - {any: [{kind: identifier}, {kind: type_identifier}], inside: {any: [{kind: class_declaration}, {kind: abstract_class_declaration}], field: name}}
    - {kind: identifier, inside: {kind: variable_declarator, field: name, has: {field: value, any: [{kind: arrow_function}, {kind: function_expression}]}}}
    - {kind: property_identifier, inside: {kind: pair, field: key, has: {field: value, any: [{kind: arrow_function}, {kind: function_expression}]}}}
    - {kind: property_identifier, inside: {kind: FIELD, has: {field: value, any: [{kind: arrow_function}, {kind: function_expression}]}}}"""
_JS_CALLS = """
    - {kind: identifier, inside: {kind: call_expression, field: function}}
    - {kind: property_identifier, inside: {kind: member_expression, field: property, inside: {kind: call_expression, field: function}}}
    - {kind: identifier, inside: {kind: new_expression, field: constructor}}"""
_JSX_CALLS = """
    - {kind: identifier, inside: {any: [{kind: jsx_opening_element}, {kind: jsx_self_closing_element}], field: name}}
    - {kind: property_identifier, inside: {kind: member_expression, field: property, inside: {any: [{kind: jsx_opening_element}, {kind: jsx_self_closing_element}], field: name}}}"""
_DECORATOR_REFS = """
    - {kind: identifier, inside: {kind: decorator}}"""
_JS_NAMES = "[{kind: identifier}, {kind: property_identifier}, {kind: type_identifier}, {kind: shorthand_property_identifier}]"
_KOTLIN_SWIFT_CALLS = """
    - {kind: simple_identifier, inside: {kind: call_expression}}
    - {kind: simple_identifier, inside: {kind: navigation_suffix, inside: {kind: navigation_expression, inside: {kind: call_expression}}}}"""
_JS_DEFS_PLAIN = (_JS_DEFS.replace(", {kind: type_identifier}", "").replace(", {kind: abstract_class_declaration}", "")
                  .replace("FIELD", "field_definition"))
REF_RULES = {  # language: (definition rules, call rules, call-like reference rules, every name node)
    "python": ("""
    - {kind: identifier, inside: {any: [{kind: function_definition}, {kind: class_definition}], field: name}}""", """
    - {kind: identifier, inside: {kind: call, field: function}}
    - {kind: identifier, inside: {kind: attribute, field: attribute, inside: {kind: call, field: function}}}""",
               _DECORATOR_REFS + """
    - {kind: identifier, inside: {kind: attribute, field: attribute, inside: {kind: decorator}}}""",
               "[{kind: identifier}]"),
    "javascript": (_JS_DEFS_PLAIN, _JS_CALLS + _JSX_CALLS, _DECORATOR_REFS, _JS_NAMES.replace(", {kind: type_identifier}", "")),
    "typescript": (_JS_DEFS.replace("FIELD", "public_field_definition"), _JS_CALLS, _DECORATOR_REFS, _JS_NAMES),
    "tsx": (_JS_DEFS.replace("FIELD", "public_field_definition"), _JS_CALLS + _JSX_CALLS, _DECORATOR_REFS, _JS_NAMES),
    "kotlin": ("""
    - {kind: simple_identifier, inside: {kind: function_declaration}}
    - {kind: type_identifier, inside: {any: [{kind: class_declaration}, {kind: object_declaration}]}}""",
               _KOTLIN_SWIFT_CALLS, """
    - {kind: simple_identifier, inside: {kind: callable_reference}}
    - {kind: simple_identifier, inside: {kind: navigation_suffix, regex: '^::'}}""",
               "[{kind: simple_identifier}, {kind: type_identifier}]"),
    "swift": ("""
    - {kind: simple_identifier, inside: {kind: function_declaration, field: name}}
    - {kind: type_identifier, inside: {any: [{kind: class_declaration}, {kind: protocol_declaration}], field: name}}""",
              _KOTLIN_SWIFT_CALLS + """
    # tree-sitter-swift parses `a + f(x)` as `(a + f)(x)`: the callee is the right operand.
    - {kind: simple_identifier, inside: {field: rhs, inside: {kind: call_expression}}}
    - {kind: simple_identifier, inside: {kind: navigation_suffix, inside: {kind: navigation_expression, inside: {field: rhs, inside: {kind: call_expression}}}}}""",
              "", "[{kind: simple_identifier}, {kind: type_identifier}]"),
}
REF_SUFFIX = {".py": "python", ".pyi": "python",
              **{ext: lang for ext, lang in SUFFIX.items() if lang in REF_RULES}}
PLAIN_NAME = re.compile(r"^[A-Za-z_$][\w$]*$")
REF_KINDS = ("def", "call", "ref")
TEXT_WIDTH = 160


def ref_rules(name, language):
    defs, calls, refs, names = REF_RULES[language]
    regex = "'^%s$'" % re.escape(name)
    rules = []
    for rule_id, body in (("def", "  any:" + defs), ("call", "  any:" + calls), ("ref", "  any:" + refs),
                          ("name", "  any: " + names)):
        if body.endswith("any:"):
            continue
        rules.append("id: %s\nlanguage: %s\nrule:\n  regex: %s\n%s\n" % (rule_id, language, regex, body))
    return "---\n".join(rules)


def scan_refs(name, language, files):
    """{(file, line, column): rule id}; a definition or call wins over the plain name rule."""
    executable = ast_grep_executable()
    found = {}
    for start in range(0, len(files), 200):  # keep argv bounded on large repos
        batch = files[start:start + 200]
        result = subprocess.run([executable, "scan", "--inline-rules", ref_rules(name, language),
                                 "--json=compact", *map(str, batch)], capture_output=True, text=True, timeout=300)
        for match in ast_grep_matches(result, f"{language} files"):
            key = (match["file"], match["range"]["start"]["line"] + 1, match["range"]["start"]["column"])
            if match["ruleId"] == "name" and key in found:
                continue
            found[key] = {"kind": match["ruleId"], "text": around(match["lines"].splitlines()[0], key[2])}
    return found


def around(line, column):
    """The line, or on a long (minified) line the TEXT_WIDTH characters around the match."""
    if len(line) <= TEXT_WIDTH:
        return line.strip()
    start = max(0, column - TEXT_WIDTH // 3)
    stop = start + TEXT_WIDTH
    return ("..." if start else "") + line[start:stop].strip() + ("..." if stop < len(line) else "")


def enclosing(path, line, cache):
    """Qualified name of the innermost definition around `line`, or '' at module level."""
    if path not in cache:
        try:
            cache[path] = outline(Path(path))[0]
        except (OSError, RuntimeError, ValueError, SyntaxError):
            cache[path] = []
    inside = [e for e in cache[path] if e["start"] <= line <= e["end"]]
    return max(inside, key=lambda e: e["start"])["qualified"] if inside else ""


def command_refs(args):
    if not PLAIN_NAME.match(args.name):
        raise ValueError(f"refs takes a plain name, not {args.name!r}; for Class.method use `refs method`")
    if not ast_grep_executable():
        raise RuntimeError(f"refs needs ast-grep (the `code` tools profile; see `agentic-tools show ast-grep`). "
                           f"Until then `rg -n -w {args.name}` lists mentions, strings and comments included.")
    paths = [Path(p) for p in (args.paths or ["."])]
    missing = [str(p) for p in paths if not p.exists()]
    if missing:
        raise OSError(f"no such path: {', '.join(missing)}")
    by_language, unsupported = {}, []
    for path in mentioning_files(args.name, paths):
        language = REF_SUFFIX.get(path.suffix.lower())
        if language:
            by_language.setdefault(language, []).append(path)
        elif path.suffix.lower() in SUFFIX:  # code we can outline but not yet search by reference
            unsupported.append(str(path))
    found = {}
    for language, files in by_language.items():
        found.update(scan_refs(args.name, language, files))
    hits = sorted((key + (hit["kind"], hit["text"]) for key, hit in found.items() if hit["kind"] in REF_KINDS),
                  key=lambda h: (REF_KINDS.index(h[3]), h[0], h[1], h[2]))
    other = len(found) - len(hits)
    shown, cache = hits[:args.limit], {}
    rows = [{"kind": kind, "file": file, "line": line, "in": enclosing(file, line, cache), "text": text}
            for file, line, _, kind, text in shown]
    if args.json:
        print(json.dumps({"name": args.name, "engine": "ast-grep",
                          "definitions": [r for r in rows if r["kind"] == "def"],
                          "calls": [r for r in rows if r["kind"] != "def"], "total": len(hits),
                          "truncated": len(hits) > len(shown), "other_mentions": other,
                          "unsupported": unsupported}))
        return 0 if hits else 1
    if not hits:
        print(f"No definition or call of {args.name!r} ({other} other mentions in code). "
              f"Try `rg -n -w {args.name}` for every mention.")
    else:
        defs = sum(h[3] == "def" for h in hits)
        print(f"{args.name}: {defs} definitions, {len(hits) - defs} calls and references (ast-grep, matched by "
              f"name, not resolved: same-name methods and shadowing locals are listed too; strings and comments "
              f"skipped)")
        folded = {}  # one line per source line: two calls on it print once, with a count
        for row in rows:
            folded.setdefault((row["kind"], row["file"], row["line"]), [row, 0])[1] += 1
        for row, count in folded.values():
            where = f" {row['in']}" if row["kind"] == "def" else f" in {row['in']}" if row["in"] else ""
            many = f" ({count} {row['kind']}s)" if count > 1 else ""
            print(f"{row['kind']:<4} {row['file']}:{row['line']}{where}{many}: {row['text']}")
        if len(hits) > len(shown):
            print(f"... {len(hits) - len(shown)} more; narrow PATH or raise --limit")
        if other:
            print(f"{other} other mentions (imports, values, attributes, parameters) not listed")
    if unsupported:
        names = ", ".join(unsupported[:10]) + (" ..." if len(unsupported) > 10 else "")
        noun = "file" if len(unsupported) == 1 else "files"
        print(f"{len(unsupported)} {noun} in unsupported languages not searched: {names}")
    return 0 if hits else 1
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


FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")
CHROME_CANDIDATES = ("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome", "/usr/bin/google-chrome",
                     "/usr/bin/google-chrome-stable", "/usr/bin/chromium", "/usr/bin/chromium-browser")
BROWSER_FAILURES = ("Browser was not found", "Failed to launch the browser", "Could not find Chrome")
MMDC_INSTALLED = Path.home() / ".local/share/agentic-tools/diagrams/node_modules/.bin/mmdc"
INSTALL_HINT = "install the opt-in profile (needs Node and Chrome): agentic-tools install --profile diagrams --apply"


CONTAINER = re.compile(r"^\ufeff?((?:[ \t]*>[ ]?)*)([ \t]*)")  # blockquote markers, then indentation


def mermaid_blocks(lines):
    """(fence line, body lines, closed) per Mermaid fence; any other fenced block is skipped whole. A fence
    inside a blockquote, in a list item at any depth, or after a byte-order mark counts; body lines lose
    the same quote markers and up to the fence's indentation."""
    blocks, current, indent = [], None, 0
    for number, raw in enumerate(lines, 1):
        container = CONTAINER.match(raw)
        quoted = raw[container.end(1):] if container.group(1) else raw.lstrip("\ufeff")
        fence = FENCE.match(quoted.lstrip(" \t"))
        line = quoted[min(indent, len(quoted) - len(quoted.lstrip(" "))):]
        if current is None:
            if fence and not (fence.group(1)[0] == "`" and "`" in fence.group(2)):
                info = fence.group(2).split()
                current = (fence.group(1), bool(info) and info[0] == "mermaid", number, [])
                indent = len(quoted) - len(quoted.lstrip(" "))
            continue
        marker, is_mermaid, start, body = current
        if (fence and fence.group(1)[0] == marker[0] and len(fence.group(1)) >= len(marker)
                and not fence.group(2).strip()):
            if is_mermaid:
                blocks.append((start, body, True))
            current, indent = None, 0
        else:
            body.append(line)
    if current and current[1]:
        blocks.append((current[2], current[3], False))
    return blocks


def find_mermaid_cli():
    found = shutil.which("mmdc") or (str(MMDC_INSTALLED) if MMDC_INSTALLED.is_file() else None)
    if not found:
        raise RuntimeError(f"mmdc not found; {INSTALL_HINT}")
    return found


def find_browser():
    chosen = os.environ.get("PUPPETEER_EXECUTABLE_PATH") or next((c for c in CHROME_CANDIDATES if Path(c).is_file()), None)
    if not chosen:
        raise RuntimeError("no Chrome or Chromium found; install one or set PUPPETEER_EXECUTABLE_PATH")
    return chosen


def error_lines(output):
    """The renderer's message without its JavaScript stack: it ends at the first stack frame."""
    kept = []
    for line in output.splitlines():
        if re.match(r"\s+at |\S+\.\S+ \(https?://", line):
            break
        if line.strip():
            kept.append(line.rstrip()[:160])
    if kept and kept[0].startswith("Error: "):
        kept[0] = kept[0][len("Error: "):]
    return kept[:8]


def render_mermaid(mmdc, config, source, workdir, timeout):
    """None when the diagram renders, else the error lines; RuntimeError when the renderer cannot run."""
    source_file, image = workdir / "block.mmd", workdir / "block.svg"
    source_file.write_text(source)
    # Its own process group, so a timeout also stops the headless Chrome mmdc started.
    process = subprocess.Popen([mmdc, "-q", "-i", str(source_file), "-o", str(image), "-p", str(config)],
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, start_new_session=True)
    try:
        stdout, stderr = process.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            process.kill()
        process.communicate()
        raise RuntimeError(f"mermaid-cli timed out after {timeout}s")
    done = subprocess.CompletedProcess(process.args, process.returncode, stdout, stderr)
    if done.returncode == 0:
        # mmdc exits 0 for a bad pie, packet, radar, treemap, architecture or info block and draws an error
        # diagram instead: read what it drew, not only how it exited.
        drawn = image.read_text(errors="replace") if image.is_file() else ""
        if 'aria-roledescription="error"' in drawn:
            found = re.search(r"Syntax error in text|Parse error[^<]*", drawn)
            return [f"mermaid-cli drew an error diagram: {found.group(0) if found else 'syntax error'}"]
        return None
    lines = error_lines(done.stderr + done.stdout) or [f"mmdc exited {done.returncode} without a message"]
    if any(marker in lines[0] for marker in BROWSER_FAILURES):
        raise RuntimeError(f"{lines[0]}; set PUPPETEER_EXECUTABLE_PATH to a working Chrome or Chromium")
    return lines


def command_diagrams(args):
    paths = [Path(p) for p in args.files]
    missing = [str(p) for p in paths if not p.is_file()]
    if missing:
        print(f"agentic-code: no such file: {', '.join(missing)}", file=sys.stderr)
        return 2
    failed_any = False
    with tempfile.TemporaryDirectory() as temp:
        workdir, config, mmdc = Path(temp), Path(temp) / "puppeteer.json", None
        for path in paths:
            blocks = mermaid_blocks(path.read_text(errors="replace").splitlines())
            if not blocks:
                print(f"{path}: no mermaid blocks")
                continue
            failed = 0
            for index, (start, body, closed) in enumerate(blocks, 1):
                label = f"{path}:{start} block {index}"
                if not closed:
                    print(f"{label} FAILED: fence never closed")
                    failed += 1
                    continue
                if mmdc is None:
                    mmdc = find_mermaid_cli()
                    config.write_text(json.dumps({"executablePath": find_browser()}))
                lines = render_mermaid(mmdc, config, "\n".join(body) + "\n", workdir, args.timeout)
                if lines is None:
                    print(f"{label} ok")
                    continue
                failed += 1
                first = re.sub(r":$", "", lines[0])
                at = re.search(r"on line (\d+)", first)
                if at:
                    first += f" ({path}:{start + int(at.group(1))})"
                print(f"{label} FAILED: {first}")
                for line in lines[1:]:
                    print(f"    {line}")
            noun = "block" if len(blocks) == 1 else "blocks"
            print(f"{path}: {len(blocks)} mermaid {noun}, " + (f"{failed} of {len(blocks)} failed" if failed
                                                              else "all render"))
            failed_any = failed_any or bool(failed)
    return 1 if failed_any else 0



# ---- search: rank definitions by a plain description (keyword BM25, no model, no index service) ----

SEARCH_CACHE_VERSION = 1
SEARCH_MAX_FILES = 20000
SEARCH_STOP = set("a an and are as at be by for from how in into is it its no not of on once only or than that "
                  "the their this to was what when where which while who why with".split())
SEARCH_K1, SEARCH_B, SEARCH_NAME_WEIGHT = 1.2, 0.75, 3.0
_SUFFIXES = (("ational", "ate"), ("ization", "ize"), ("fulness", "ful"), ("iveness", "ive"), ("ousness", "ous"),
             ("ies", "y"), ("sses", "ss"), ("ingly", ""), ("edly", ""), ("ing", ""), ("ed", ""), ("ly", ""),
             ("s", ""))


def stem(word):
    """A small suffix stripper (no dependency): 'joining', 'joined', 'joins' and 'join' share a stem."""
    if len(word) <= 3 or word.isdigit():
        return word
    for suffix, replacement in _SUFFIXES:
        if word.endswith(suffix) and len(word) - len(suffix) >= 3 and not (suffix == "s" and word.endswith("ss")):
            word = word[:-len(suffix)] + replacement
            if suffix in ("ing", "ed", "ingly", "edly") and len(word) > 3 and word[-1] == word[-2] \
                    and word[-1] not in "lsz":
                word = word[:-1]  # running -> run
            break
    return word[:-1] if len(word) > 4 and word.endswith("e") else word


def search_terms(text):
    """Words of code or prose: identifiers split on case and punctuation, lower-cased, stemmed."""
    text = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", text)
    text = re.sub(r"([A-Z]+)([A-Z][a-z])", r"\1 \2", text)
    return [stem(word) for word in re.findall(r"[a-z0-9]+", text.lower()) if len(word) > 1]


def search_files(paths):
    """Code files under `paths` (gitignore respected when rg is installed), in a stable order."""
    supported = set(SUFFIX) | {".py", ".pyi"}
    files, directories = [], []
    for item in paths:
        (directories if item.is_dir() else files).append(item)
    rg = shutil.which("rg")
    for directory in directories:
        if rg:
            skips = [arg for d in sorted(SKIP_DIRS) for arg in ("-g", f"!{d}/")]
            listed = subprocess.run([rg, "--files", *skips, "--", str(directory)], capture_output=True,
                                    text=True, timeout=120).stdout.splitlines()
            files += sorted(Path(line) for line in listed if line)
        else:
            for root, dirs, names in os.walk(directory):
                dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS and not d.startswith("."))
                files += [Path(root, name) for name in sorted(names)]
    return [f for f in dict.fromkeys(files) if f.suffix.lower() in supported]


def search_chunks(path):
    """One chunk per definition: (entry, name terms, body terms, numbered lines). A class keeps only its own
    lines; its methods are chunks of their own."""
    entries, _, lines = outline(path)
    chunks = []
    for entry in entries:
        inner = [e for e in entries if e is not entry and e["depth"] > entry["depth"]
                 and entry["start"] <= e["start"] and e["end"] <= entry["end"]]
        numbers = [n for n in range(entry["start"], entry["end"] + 1)
                   if not any(e["start"] <= n <= e["end"] for e in inner)]
        body = [lines[n - 1] for n in numbers if n - 1 < len(lines)]
        name = search_terms(f"{path.stem} {entry['qualified']}")
        chunks.append({"name": entry["qualified"], "kind": entry["kind"], "start": entry["start"],
                       "end": entry["end"], "name_terms": name, "body_terms": search_terms("\n".join(body))})
    return chunks


def search_cache_file(paths):
    base = os.environ.get("XDG_CACHE_HOME") or os.path.join(Path.home(), ".cache")
    key = "\0".join(sorted(str(p.resolve()) for p in paths))
    import hashlib
    return Path(base, "agentic-code", f"search-v{SEARCH_CACHE_VERSION}",
                hashlib.sha256(key.encode()).hexdigest()[:20] + ".json")


def search_index(paths):
    """{path: chunks} for the files under `paths`, reusing cached chunks for files whose size and mtime match.
    A missing, corrupt or unwritable cache only costs a rebuild."""
    cache_file = search_cache_file(paths)
    try:
        cached = json.loads(cache_file.read_text())
        if cached.get("version") != SEARCH_CACHE_VERSION:
            cached = {}
    except (OSError, ValueError):
        cached = {}
    old = cached.get("files", {})
    files = search_files(paths)
    truncated = len(files) > SEARCH_MAX_FILES
    index, fresh, changed = {}, {}, False
    for file in files[:SEARCH_MAX_FILES]:
        try:
            stat = file.stat()
        except OSError:
            continue
        key = str(file.resolve())
        stamp = [stat.st_size, stat.st_mtime_ns]
        entry = old.get(key)
        if not entry or entry.get("stamp") != stamp:
            try:
                entry = {"stamp": stamp, "chunks": search_chunks(file)}
            except (OSError, ValueError, RuntimeError, subprocess.SubprocessError):
                continue
            changed = True
        fresh[key] = entry
        index[str(file)] = entry["chunks"]
    if changed or set(fresh) != set(old):
        try:
            cache_file.parent.mkdir(parents=True, exist_ok=True)
            temporary = cache_file.with_suffix(f".{os.getpid()}.tmp")
            temporary.write_text(json.dumps({"version": SEARCH_CACHE_VERSION, "files": fresh}))
            os.replace(temporary, cache_file)
        except OSError:
            pass
    return index, truncated


def search_rank(query, index):
    """BM25 over definitions, the name field counted SEARCH_NAME_WEIGHT times. A definition whose name is the
    whole query comes first."""
    import math
    terms = list(dict.fromkeys(t for t in search_terms(query) if t not in SEARCH_STOP))
    if not terms:
        raise ValueError(f"no searchable words in {query!r}")
    docs = [(path, chunk) for path, chunks in index.items() for chunk in chunks]
    if not docs:
        return [], terms
    lengths = [len(c["body_terms"]) + SEARCH_NAME_WEIGHT * len(c["name_terms"]) for _, c in docs]
    average = sum(lengths) / len(lengths) or 1.0
    wanted = set(terms)
    frequency = dict.fromkeys(terms, 0)
    counts = []
    for _, chunk in docs:
        name, body = {}, {}
        for term in chunk["name_terms"]:
            if term in wanted:
                name[term] = name.get(term, 0) + 1
        for term in chunk["body_terms"]:
            if term in wanted:
                body[term] = body.get(term, 0) + 1
        for term in set(name) | set(body):
            frequency[term] += 1
        counts.append((name, body))
    total = len(docs)
    exact = query.strip()
    scored = []
    for (path, chunk), (name, body), length in zip(docs, counts, lengths):
        score = 0.0
        for term in terms:
            tf = SEARCH_NAME_WEIGHT * name.get(term, 0) + body.get(term, 0)
            if tf:
                idf = math.log(1 + (total - frequency[term] + 0.5) / (frequency[term] + 0.5))
                score += idf * tf * (SEARCH_K1 + 1) / (tf + SEARCH_K1 * (1 - SEARCH_B + SEARCH_B * length / average))
        if score > 0:
            if exact in (chunk["name"], chunk["name"].rsplit(".", 1)[-1]):
                score += 1000.0
            scored.append((score, path, chunk))
    scored.sort(key=lambda item: (-item[0], item[1], item[2]["start"]))
    return scored, terms


def best_line(path, chunk, terms):
    """The line of the definition holding most query terms, or its first line."""
    try:
        lines = Path(path).read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return chunk["start"], ""
    wanted = set(terms)
    best = (0, chunk["start"])
    for number in range(chunk["start"], min(chunk["end"], len(lines)) + 1):
        hits = len(wanted & set(search_terms(lines[number - 1])))
        if hits > best[0]:
            best = (hits, number)
    number = best[1]
    return number, lines[number - 1].strip() if number - 1 < len(lines) else ""


def command_search(args):
    paths = [Path(p) for p in (args.paths or ["."])]
    missing = [str(p) for p in paths if not p.exists()]
    if missing:
        print(f"agentic-code: no such path: {', '.join(missing)}", file=sys.stderr)
        return 2
    index, truncated = search_index(paths)
    ranked, terms = search_rank(args.query, index)
    query = args.query.strip()
    exact = [item for item in ranked if query in (item[2]["name"], item[2]["name"].rsplit(".", 1)[-1])]
    if exact:  # an identifier: its definitions are the answer; callers are what `refs` is for
        ranked = exact
    shown = []
    for score, path, chunk in ranked[:args.limit]:
        number, text = best_line(path, chunk, terms)
        shown.append({"path": path, "name": chunk["name"], "kind": chunk["kind"], "start": chunk["start"],
                      "end": chunk["end"], "score": round(score, 2), "line": number, "text": clip(text, 160)})
    definitions = sum(len(chunks) for chunks in index.values())
    if args.json:
        print(json.dumps({"query": args.query, "engine": "keyword (BM25)", "exact_name": bool(exact),
                          "files": len(index),
                          "definitions": definitions, "matches": len(ranked), "results": shown,
                          "truncated": truncated}))
        return 0 if shown else 1
    limited = f"; only the first {SEARCH_MAX_FILES} files were searched" if truncated else ""
    if exact:
        print(f"{len(shown)} of {len(ranked)} definitions named {query}; callers: agentic-code refs {query}{limited}")
    else:
        print(f"{len(shown)} of {len(ranked)} matching definitions ({definitions} in {len(index)} files; keyword "
              f"ranking, best first){limited}")
    for row in shown:
        print(f"{row['path']}:{row['start']}-{row['end']} {row['kind']} {row['name']}")
        if row["text"]:
            print(f"  {row['line']}: {row['text']}")
    return 0 if shown else 1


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
    ref = commands.add_parser("refs", help="where NAME is defined and called, with the enclosing definition")
    ref.add_argument("name")
    ref.add_argument("paths", nargs="*", help="files or directories (default: .)")
    ref.add_argument("--limit", type=int, default=60, help="lines shown (default 60)")
    ref.add_argument("--json", action="store_true")
    sea = commands.add_parser("search", help="rank definitions by a plain description (keyword, no model)")
    sea.add_argument("query")
    sea.add_argument("paths", nargs="*", help="files or directories (default: .)")
    sea.add_argument("--limit", type=positive, default=5, help="results shown (default 5)")
    sea.add_argument("--json", action="store_true")
    dif = commands.add_parser("diff", help="list changed files with counts; show one file or hunk on request")
    dif.add_argument("file", nargs="?",
                     help="show this file's diff (a renamed file by either name; put -- before a name starting with -)")
    dif.add_argument("--staged", action="store_true", help="the staged diff instead of the unstaged one")
    dif.add_argument("--rev", help="compare the work tree (or the index with --staged) against REV")
    dif.add_argument("--hunk", type=int, help="with FILE: only this hunk, numbered from 1")
    dif.add_argument("--max-lines", type=positive, default=200, help="diff lines shown for FILE (default 200)")
    dif.add_argument("--limit", type=positive, default=100, help="files or hidden hunks listed (default 100)")
    dia = commands.add_parser("diagrams", help="render the Mermaid blocks of Markdown files; report broken ones")
    dia.add_argument("files", nargs="+")
    dia.add_argument("--timeout", type=int, default=60, help="seconds per diagram (default 60)")
    args = parser.parse_args(argv)
    handlers = {"outline": command_outline, "symbol": command_symbol, "refs": command_refs, "diff": command_diff,
                "diagrams": command_diagrams, "search": command_search}
    try:
        return handlers[args.command](args)
    except (OSError, RuntimeError, ValueError, subprocess.TimeoutExpired) as error:
        print(f"agentic-code: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
