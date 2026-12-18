#!/usr/bin/env python3
"""Write docs/learn/REFERENCE.md from the guide's data files, for agents and terminal readers.

The data lives in docs/learn/data/*.js as JSON assigned to window.LEARN_*, so the HTML page opens with a
double-click (no fetch on file://). This script is the one place that turns it into Markdown.

  python3 scripts/learn-reference.py          # rewrite REFERENCE.md
  python3 scripts/learn-reference.py --check  # exit 1 if REFERENCE.md is out of date
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LEARN = ROOT / "docs" / "learn"
OUT = LEARN / "REFERENCE.md"


def load(name):
    """Return the JSON object assigned in docs/learn/data/<name>.js."""
    text = (LEARN / "data" / f"{name}.js").read_text(encoding="utf-8")
    start, end = text.index("=", text.index("window.LEARN_")) + 1, text.rindex(";")
    return json.loads(text[start:end])


def render(stack, setups, quiz):
    layers = {layer["id"]: layer for layer in stack["layers"]}
    names = {term["id"]: term["name"] for term in stack["terms"]}
    out = ["# Local LLM stack reference",
           "",
           "Generated from `docs/learn/data/` by `scripts/learn-reference.py`; edit the data, not this file.",
           f"People read [index.html](index.html) and test themselves with [quiz.html](quiz.html). Facts checked {stack['checked']}.",
           "",
           "## Layers, top to bottom",
           ""]
    for layer in stack["layers"]:
        out.append(f"{layer['n']}. **{layer['name']}**: {layer['summary']} Ask: {layer['asks']}")
    for layer in stack["layers"]:
        out += ["", f"## {layer['n']}. {layer['name']}", ""]
        for term in stack["terms"]:
            if term["layer"] != layer["id"]:
                continue
            also = term.get("also") or []
            spans = f" Also in: {', '.join(layers[a]['name'] for a in also)}." if also else ""
            out.append(f"- **{term['name']}**: {term['one']} {term['detail']}{spans} "
                       f"Not to confuse: {term['confuse']} Sources: {' '.join(term['sources'])}")
    out += ["", "## One request, end to end", ""]
    for i, step in enumerate(stack["journey"], 1):
        out.append(f"{i}. **{step['title']}** ({layers[step['layer']]['name']}): {step['text']}")
    out += ["", "## Setups", ""]
    for setup in setups["setups"]:
        picks = "; ".join(f"{layers[k]['name']}: {', '.join(names[t] for t in v)}"
                          for k, v in setup["picks"].items())
        out += [f"### {setup['name']}", "", setup["fit"], "", f"Typical stack: {picks}.", ""]
        out += [f"- Start: {s}" for s in setup["start"]]
        out += [f"- Watch out: {p}" for p in setup["pitfalls"]]
        out.append("")
    out += ["## Questions to ask before switching tools", ""]
    out += [f"- **{a['q']}** {a['why']}" for a in stack["ask"]]
    counts = {level["id"]: sum(q["level"] == level["id"] for q in quiz["questions"]) for level in quiz["levels"]}
    out += ["", "## Quiz", "",
            "Questions per level: " + ", ".join(f"{k} {v}" for k, v in counts.items())
            + ". Answers are in `data/quiz.js`; take the quiz in quiz.html before reading them.", ""]
    return "\n".join(out)


def main(argv):
    text = render(load("stack"), load("setups"), load("quiz"))
    if "--check" in argv:
        if not OUT.exists() or OUT.read_text(encoding="utf-8") != text:
            print("docs/learn/REFERENCE.md is out of date: run python3 scripts/learn-reference.py")
            return 1
        return 0
    OUT.write_text(text, encoding="utf-8")
    print(f"wrote {OUT.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
