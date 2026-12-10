#!/usr/bin/env python3
"""Compare agentic-usage retro findings between a base revision and the working tree on real sessions.

A retro detector change must not invent or lose findings unnoticed. This replays the same local
session logs through both versions and prints, per session, every finding whose count changed and
every tool call whose classification changed, so each change can be checked by hand.
Output stays on this machine; it quotes commands from your own sessions.

    python3 scripts/retro-diff.py --base origin/main --sessions 40
"""
import argparse
import importlib.util
import os
import re
import subprocess
import sys
import tempfile
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def load(path, name):
    sys.path.insert(0, str(ROOT / "bin"))
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def classify(module, item):
    test = module.runs_test_or_build(item["command"]) if hasattr(module, "runs_test_or_build") else \
        bool(item["command"] and module.TEST_OR_BUILD.search(item["command"]))
    return (item["kind"], item["denied"], item["error"], test and item["tokens"] >= 800, item.get("own_failure", ""))


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--base", default="origin/main")
    parser.add_argument("--sessions", type=int, default=40, help="most recent Claude session logs to replay")
    parser.add_argument("--claude-dir", default=os.path.expanduser("~/.claude/projects"))
    parser.add_argument("--events", action="store_true", help="also list each tool call whose classification changed")
    args = parser.parse_args()

    source = subprocess.run(["git", "show", f"{args.base}:bin/agentic_usage.py"], cwd=ROOT,
                            capture_output=True, text=True, check=True).stdout
    with tempfile.TemporaryDirectory() as tmp:
        old_path = Path(tmp) / "agentic_usage_base.py"
        old_path.write_text(source)
        old = load(old_path, "agentic_usage_base")
    new = load(ROOT / "bin/agentic_usage.py", "agentic_usage_tree")

    logs = sorted(Path(args.claude_dir).glob("*/*.jsonl"), key=lambda p: p.stat().st_mtime)[-args.sessions:]
    totals, compared = Counter(), 0
    for log in logs:
        pick = lambda module: next((s for s in module.claude_tool_sessions(log.parent) if s["id"] == log.stem), None)
        before, after = pick(old), pick(new)
        if not before or not after:
            continue
        compared += 1
        ra, rb = old.retro(before), new.retro(after)
        # Findings and costs both: a cost is a claim about the session too.
        a = {**{r["finding"]: r["count"] for r in ra["findings"]}, **{"cost " + r["cost"]: r["count"] for r in ra.get("costs", [])}}
        b = {**{r["finding"]: r["count"] for r in rb["findings"]}, **{"cost " + r["cost"]: r["count"] for r in rb.get("costs", [])}}
        for name in sorted(set(a) | set(b)):
            if a.get(name, 0) != b.get(name, 0):
                totals[(name, "more" if b.get(name, 0) > a.get(name, 0) else "fewer")] += abs(b.get(name, 0) - a.get(name, 0))
                print(f"{log.stem[:8]} {name}: {a.get(name, 0)} -> {b.get(name, 0)}")
        if args.events:
            for x, y in zip(before["events"], after["events"]):
                cx, cy = classify(old, x), classify(new, y)
                if cx != cy:
                    print(f"  {log.stem[:6]} {cx} -> {cy} | {re.sub(r'\s+', ' ', x['command'])[:110]}")
    print(f"sessions compared: {compared}; changes: {dict(totals) or 'none'}")
    if any(direction == "more" for _, direction in totals):
        print("a finding rose: check each listed session before accepting the change")


if __name__ == "__main__":
    main()
