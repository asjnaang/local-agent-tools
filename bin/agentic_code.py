#!/usr/bin/env python3
"""Read code by definition instead of by file: outlines and single symbols.

`outline FILE` lists definitions with line ranges. `symbol NAME [PATH ...]`
prints only the matching definitions with line numbers. `diagrams FILE ...` renders the Mermaid
blocks of Markdown files with mermaid-cli and reports each broken one with its line. Python uses the
standard-library parser; other languages use installed ast-grep syntax trees;
anything else falls back to a labelled heuristic. Output is bounded.
Exit status: 0 found, 1 no match, 2 error (like rg).
"""
import argparse
import ast
import json
import os
from pathlib import Path
import re
import shutil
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


FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")
CHROME_CANDIDATES = ("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome", "/usr/bin/google-chrome",
                     "/usr/bin/google-chrome-stable", "/usr/bin/chromium", "/usr/bin/chromium-browser")
BROWSER_FAILURES = ("Browser was not found", "Failed to launch the browser", "Could not find Chrome")
MMDC_INSTALLED = Path.home() / ".local/share/agentic-tools/diagrams/node_modules/.bin/mmdc"
INSTALL_HINT = "install the opt-in profile (needs Node and Chrome): agentic-tools install --profile diagrams --apply"


def mermaid_blocks(lines):
    """(fence line, body lines, closed) per Mermaid fence; any other fenced block is skipped whole."""
    blocks, current = [], None
    for number, line in enumerate(lines, 1):
        fence = FENCE.match(line)
        if current is None:
            if fence and not (fence.group(1)[0] == "`" and "`" in fence.group(2)):
                info = fence.group(2).split()
                current = (fence.group(1), bool(info) and info[0] == "mermaid", number, [])
            continue
        marker, is_mermaid, start, body = current
        if (fence and fence.group(1)[0] == marker[0] and len(fence.group(1)) >= len(marker)
                and not fence.group(2).strip()):
            if is_mermaid:
                blocks.append((start, body, True))
            current = None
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
    try:
        done = subprocess.run([mmdc, "-q", "-i", str(source_file), "-o", str(image), "-p", str(config)],
                              capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        raise RuntimeError(f"mermaid-cli timed out after {timeout}s")
    if done.returncode == 0:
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
    dia = commands.add_parser("diagrams", help="render the Mermaid blocks of Markdown files; report broken ones")
    dia.add_argument("files", nargs="+")
    dia.add_argument("--timeout", type=int, default=60, help="seconds per diagram (default 60)")
    args = parser.parse_args(argv)
    handler = {"outline": command_outline, "symbol": command_symbol, "diagrams": command_diagrams}[args.command]
    try:
        return handler(args)
    except (OSError, RuntimeError, ValueError, subprocess.TimeoutExpired) as error:
        print(f"agentic-code: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
