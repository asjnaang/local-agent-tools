"""Python definitions with line ranges, shared by the search benchmark's case maker and runner."""
from __future__ import annotations

import ast


def python_defs(source):
    """[(qualified name, first line, last line)] of every function and method; classes only name their methods."""
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError):
        return []
    found = []

    def walk(node, prefix):
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                name = prefix + child.name
                if not isinstance(child, ast.ClassDef):
                    found.append((name, child.lineno, child.end_lineno))
                walk(child, name + '.')
    walk(tree, '')
    return found


def enclosing(defs, line):
    """The innermost definition holding `line`, or None."""
    best = None
    for name, start, end in defs:
        if start <= line <= end and (best is None or start >= best[1]):
            best = (name, start, end)
    return best[0] if best else None
