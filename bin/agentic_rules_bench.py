#!/usr/bin/env python3
"""Benchmark a change to agent rules (AGENTS.md, CLAUDE.md, skills) against a base commit.

    agentic-rules-bench [--cases rules-bench.json] [--base HEAD] [--model ID [--repeat 2]]
                        [--no-save] [--accept REASON] [--json]

Run inside the git repo that holds the rules. Its case file (default: rules-bench.json at the repo
root) names the rule files and the cases; every owner keeps their own. The current cases are scored
on the working tree and on the files at --base, so the comparison is paired:

    {"files": {"global": "AGENTS.md"},
     "cases": [{"name": "...", "kind": "require", "file": "global", "pattern": "regex"},
               {"name": "...", "kind": "forbid", "file": "global", "pattern": "regex"},
               {"name": "...", "kind": "budget", "files": ["global"], "max_tokens": 4000},
               {"name": "...", "kind": "unique", "files": ["global"], "min_chars": 40},
               {"name": "...", "kind": "scenario", "files": ["global"], "prompt": "...",
                "expect": "regex", "reject": "regex"}]}

Patterns are case-insensitive multiline regexes. Tokens are estimated as bytes / 4. Scenario cases
give the rule files as the system prompt to a loopback model (--model; the same server and checks
as agentic-llm) and pass only when every one of --repeat answers matches `expect` and none
matches `reject`; without --model they are skipped on both sides.

Exit 1 on a regression: a case that passed at the base fails, a case disappears, a new case fails,
or the rule files grow in tokens while no case was gained (a case passing now that failed or was
absent at the base). Every change must show a gain: a gained case or fewer tokens. --accept REASON
records an intended trade-off and exits 0. Exit 2 when the cases or base cannot be read. Runs are
appended to temp/rules-bench/history.jsonl in the rules repo (keep temp/ gitignored).
"""
import argparse
import datetime
import json
import math
import os
from pathlib import Path
import re
import subprocess
import sys

KINDS = ('require', 'forbid', 'budget', 'unique', 'scenario')


def git(root, *args):
    return subprocess.run(['git', *args], cwd=root, capture_output=True, text=True)


def tokens(text):
    return math.ceil(len(text.encode()) / 4)


def read_files(root, files, ref=None):
    """{key: text} for the rule files in the working tree or at REF (missing files read as empty)."""
    out = {}
    for key, rel in files.items():
        if ref:
            proc = git(root, 'show', f'{ref}:{rel}')
            out[key] = proc.stdout if proc.returncode == 0 else ''
        else:
            path = root / rel
            out[key] = path.read_text() if path.is_file() else ''
    return out


def case_files(case, texts):
    keys = case.get('files') or [case['file']]
    return [(k, texts[k]) for k in keys]


def duplicates(parts, min_chars):
    seen, dupes = {}, []
    for key, text in parts:
        for line in text.splitlines():
            norm = re.sub(r'\s+', ' ', re.sub(r'^[\s>*#|-]*(\d+\.)?\s*', '', line)).strip().lower()
            if len(norm) < min_chars:
                continue
            if norm in seen:
                dupes.append(f'{seen[norm]} and {key}: {norm[:60]}')
            else:
                seen[norm] = key
    return dupes


def static(case, texts):
    parts = case_files(case, texts)
    joined = '\n'.join(t for _, t in parts)
    kind = case['kind']
    if kind in ('require', 'forbid'):
        found = re.search(case['pattern'], joined, re.I | re.M)
        ok = bool(found) == (kind == 'require')
        return {'ok': ok, 'detail': '' if ok else ('missing' if kind == 'require' else found.group(0)[:80])}
    if kind == 'budget':
        n = sum(tokens(t) for _, t in parts)
        return {'ok': n <= case['max_tokens'], 'tokens': n, 'detail': f"{n}/{case['max_tokens']} tokens"}
    dupes = duplicates(parts, case.get('min_chars', 40))
    return {'ok': not dupes, 'detail': '; '.join(dupes[:3])}


def scenario(case, texts, model, repeat, chat):
    system = '\n\n'.join(f'# {key}\n{text}' for key, text in case_files(case, texts))
    fails = []
    for _ in range(repeat):
        answer = chat([{'role': 'system', 'content': system}, {'role': 'user', 'content': case['prompt']}],
                      model=model, max_tokens=case.get('max_tokens', 300))['text']
        if not re.search(case['expect'], answer, re.I | re.M) or (
                case.get('reject') and re.search(case['reject'], answer, re.I | re.M)):
            fails.append(answer.strip().replace('\n', ' ')[:100])
    return {'ok': not fails, 'detail': fails[0] if fails else ''}


def score(spec, texts, model=None, repeat=2, chat=None):
    cases = {}
    for case in spec['cases']:
        if case['kind'] == 'scenario':
            cases[case['name']] = scenario(case, texts, model, repeat, chat) if model else {'ok': False, 'skipped': True}
        else:
            cases[case['name']] = static(case, texts)
    ran = [c for c in cases.values() if not c.get('skipped')]
    return {'passed': sum(c['ok'] for c in ran), 'total': len(ran),
            'rules_tokens': sum(tokens(t) for t in texts.values()), 'cases': cases}


def compare(now, base):
    bad, known, gained = [], [], []
    for name, c in now['cases'].items():
        old = base['cases'].get(name)
        if c.get('skipped'):
            continue
        if c['ok']:
            if not old or not old['ok']:
                gained.append(name)
        elif old and old['ok']:
            bad.append(f'{name}: passed at the base, fails now ({c["detail"]})')
        elif old:
            known.append(name)
        else:
            bad.append(f'{name}: new case fails ({c["detail"]})')
    bad += [f'case removed: {n}' for n in base['cases'] if n not in now['cases']]
    before, after = base['rules_tokens'], now['rules_tokens']
    if after > before and not gained:
        bad.append(f'rules grew {before} -> {after} tokens with no case gained')
    return bad, known, gained


def main(argv=None, chat=None):
    parser = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    parser.add_argument('--cases', default='rules-bench.json')
    parser.add_argument('--base', default='HEAD')
    parser.add_argument('--model')
    parser.add_argument('--repeat', type=int, default=2)
    parser.add_argument('--no-save', action='store_true')
    parser.add_argument('--accept', metavar='REASON')
    parser.add_argument('--json', action='store_true')
    args = parser.parse_args(argv)
    top = git(Path.cwd(), 'rev-parse', '--show-toplevel')
    if top.returncode:
        print('agentic-rules-bench: run inside the git repo that holds the rules', file=sys.stderr)
        return 2
    root = Path(top.stdout.strip())
    try:
        spec = json.loads((root / args.cases).read_text())
        bad_kinds = [c.get('name') for c in spec['cases'] if c.get('kind') not in KINDS]
        if bad_kinds:
            raise ValueError(f'unknown kind in {bad_kinds}')
    except (OSError, ValueError, KeyError) as exc:
        print(f'agentic-rules-bench: cannot read {args.cases}: {exc}', file=sys.stderr)
        return 2
    sha = git(root, 'rev-parse', '--verify', '--quiet', args.base + '^{commit}').stdout.strip()
    if not sha:
        print(f'agentic-rules-bench: unknown base {args.base}', file=sys.stderr)
        return 2
    if args.model and chat is None:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        from llm_client import chat  # loopback only unless LOCAL_LLM_ALLOW_REMOTE=1
    now = score(spec, read_files(root, spec['files']), args.model, args.repeat, chat)
    # Score the base with its own case file: a case deleted along with its rule must show as removed.
    shown = git(root, 'show', f'{sha}:{args.cases}')
    try:
        base_spec = json.loads(shown.stdout) if shown.returncode == 0 else spec  # no case file yet at the base
    except ValueError:
        base_spec = spec
    base = score(base_spec, read_files(root, base_spec['files'], sha), args.model, args.repeat, chat)
    bad, known, gained = compare(now, base)
    dirty = bool(git(root, 'status', '--porcelain', '--', *spec['files'].values()).stdout.strip())
    row = {'date': datetime.date.today().isoformat(), 'base': sha[:7], 'tree': 'dirty' if dirty else 'clean',
           'model': args.model, 'repeat': args.repeat if args.model else None,
           **{k: now[k] for k in ('passed', 'total', 'rules_tokens')},
           'base_result': {k: base[k] for k in ('passed', 'total', 'rules_tokens')},
           'gained': gained, 'known_failures': known, 'regressions': bad, 'cases': now['cases']}
    if args.accept:
        row['accepted'] = args.accept
    if not args.no_save:
        out = root / 'temp/rules-bench/history.jsonl'
        out.parent.mkdir(parents=True, exist_ok=True)
        with out.open('a') as fh:
            fh.write(json.dumps(row) + '\n')
    if args.json:
        print(json.dumps(row, indent=1))
    else:
        print(f"now:  {now['passed']}/{now['total']} cases, {now['rules_tokens']} rule tokens")
        print(f"base: {base['passed']}/{base['total']} cases, {base['rules_tokens']} rule tokens ({sha[:7]})")
        for name in gained:
            print(f'gained: {name}')
        for name in known:
            print(f"known failure (fails at the base too): {name}: {now['cases'][name]['detail']}")
        for line in bad:
            print(f'REGRESSION: {line}')
        skipped = sum(1 for c in now['cases'].values() if c.get('skipped'))
        if skipped:
            print(f'{skipped} scenario case(s) skipped: pass --model ID to run them on a local model')
        if not bad and not gained and now['rules_tokens'] == base['rules_tokens']:
            print('no measured change: add a case that shows the gain, or leave the rules as they are')
    if bad and not args.accept:
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
