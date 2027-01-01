#!/usr/bin/env python3
"""What the tools save in dollars: cost per task, pass rate and turns.

    python3 benchmarks/cost.py estimate [--model opus-5.5] [--turns-after 10] [--json]
    python3 benchmarks/cost.py sessions [--days 7] [--cwd DIR] [--json]
    python3 benchmarks/cost.py live --budget USD [--model sonnet] [--repeat 1] [--tasks FILE] [--dry-run]

estimate (free, ~1 s): prices the savings tasks (benchmarks/savings.py). What a tool returns enters the
context once and is then re-read on every later request of the session. With prompt caching it is
written to the cache once (5-minute write price) and read back at the cache-read price on each of
--turns-after later requests. A task whose required facts did not survive counts as no saving and as a
failed task. Both routes are taken to cost one call, so turns are equal here; the live runner measures them.

sessions (free): prices the Claude Code sessions recorded in ~/.claude/projects, message by message at
each message's own model (5-minute and 1-hour cache writes apart when the log splits them). It reports
what the tokens would cost at API prices; a subscription bills differently.

live (spends money, API key only): runs each task with and without the tools in `claude -p --bare`,
alternating arms, and reports pass rate, median turns and dollars per task and per passed task. Both
arms are bare (no hooks, plugins or CLAUDE.md), so they differ only in the tools: the "with" arm gets
the tools' rules block appended to its system prompt and ~/.local/bin on PATH, the "without" arm
neither. It needs --budget, splits it into a per-run cap passed to --max-budget-usd, and stops before
a run that could take the total past it. --dry-run prints the commands and spends nothing.

Prices are Anthropic's published API prices in USD per million tokens, as read on PRICES_READ from
PRICES_SOURCE. Edit PRICES when they change. Results stay in temp/benchmarks/ (gitignored).
"""
import argparse
import datetime
import json
import os
from pathlib import Path
import re
import shutil
import statistics
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'benchmarks'))
from results_dir import results_dir  # noqa: E402
HISTORY = results_dir()
PRICES_SOURCE = 'https://platform.claude.com/docs/en/about-claude/pricing'
PRICES_READ = '2026-12-18'
# model: (input, 5m cache write, 1h cache write, cache read, output) in USD per million tokens
PRICES = {
    'fable-5-2': (8, 10, 16, 0.20, 40),
    'fable-5-1': (10, 12.5, 20, 0.25, 50),
    'opus-5-5': (4, 5, 8, 0.20, 20),
    'opus-5': (5, 6.25, 10, 0.50, 25),
    'opus-4-8': (5, 6.25, 10, 0.50, 25),
    'opus-4-7': (5, 6.25, 10, 0.50, 25),
    'opus-4-6': (5, 6.25, 10, 0.50, 25),
    'opus-4-5': (5, 6.25, 10, 0.50, 25),
    'sonnet-5-5': (2, 2.5, 4, 0.10, 10),
    'sonnet-5': (2, 2.5, 4, 0.20, 10),
    'sonnet-4-6': (3, 3.75, 6, 0.30, 15),
    'sonnet-4-5': (3, 3.75, 6, 0.30, 15),
    'haiku-5-5': (0.10, 0.125, 0.20, 0.01, 0.50),
    'haiku-4-5': (1, 1.25, 2, 0.10, 5),
}
HAIKU_55_LONG = (0.50, 0.625, 1, 0.05, 2.50)  # a Haiku 5.5 request whose prompt is over 100,000 tokens
HAIKU_55_LIMIT = 100_000
DEFAULT_TURNS_AFTER = 10


def price_key(model):
    """'claude-opus-5-5[1m]', 'opus-5.5', 'claude-sonnet-4-5-20250929' -> a PRICES key, or None."""
    name = re.sub(r'\[.*?\]$', '', (model or '').lower()).replace('.', '-')
    name = re.sub(r'^claude-', '', name)
    name = re.sub(r'-\d{8}$', '', name)
    # Longest key first, so 'opus-5-5' wins over 'opus-5'; a key must end at a word edge.
    for key in sorted(PRICES, key=len, reverse=True):
        if name == key or name.startswith(key + '-'):
            return key
    return None


def prices(model, prompt_tokens=0):
    key = price_key(model)
    if key == 'haiku-5-5' and prompt_tokens > HAIKU_55_LIMIT:
        return HAIKU_55_LONG
    return PRICES.get(key)


def dollars(tokens, per_million):
    return tokens * per_million / 1_000_000


def context_cost(tokens, model, turns_after):
    """Tool output written to the cache once, then read on each later request."""
    p = prices(model)
    return dollars(tokens, p[1]) + turns_after * dollars(tokens, p[3])


def money(value):
    return f'${value:,.4f}' if value < 1 else f'${value:,.2f}'


# --- estimate -------------------------------------------------------------------------------------

def estimate(model, turns_after):
    sys.path.insert(0, str(ROOT / 'benchmarks'))
    import savings
    rows, _ = savings.measure()
    tasks = []
    for task, before, after, missing in rows:
        passed = not missing
        tasks.append({'task': task, 'tokens_without': before, 'tokens_with': after, 'passed': passed,
                      'usd_without': context_cost(before, model, turns_after),
                      'usd_with': context_cost(after, model, turns_after)})
    total_without = sum(t['usd_without'] for t in tasks)
    total_with = sum(t['usd_with'] for t in tasks)
    return {'model': price_key(model), 'turns_after': turns_after, 'prices_read': PRICES_READ,
            'prices_source': PRICES_SOURCE, 'tasks': tasks,
            'pass_rate': sum(t['passed'] for t in tasks) / len(tasks) if tasks else 0,
            'usd_without': total_without, 'usd_with': total_with}


def print_estimate(report):
    n = len(report['tasks'])
    print(f"Cost of the tool output per task on {report['model']}: written to the cache once, then re-read on "
          f"{report['turns_after']} later requests. API prices read {report['prices_read']}.\n")
    print('| Task | Without the tools | With the tools | Saved | Facts kept |')
    print('| --- | ---: | ---: | ---: | :---: |')
    for t in report['tasks']:
        print(f"| {t['task']} | {money(t['usd_without'])} | {money(t['usd_with'])} | "
              f"{money(t['usd_without'] - t['usd_with'])} | {'yes' if t['passed'] else 'no'} |")
    saved = report['usd_without'] - report['usd_with']
    print(f"| **All {n} tasks** | **{money(report['usd_without'])}** | **{money(report['usd_with'])}** | "
          f"**{money(saved)}** | **{sum(t['passed'] for t in report['tasks'])}/{n}** |")
    if n:
        print(f"\nPass rate {report['pass_rate']:.0%}. At this mix, 1,000 such tasks cost "
              f"{money(report['usd_without'] / n * 1000)} without the tools and {money(report['usd_with'] / n * 1000)} with them. "
              'A failed task counts as no saving. Turns are taken as equal; `live` measures them.')


# --- sessions -------------------------------------------------------------------------------------

def message_cost(model, usage):
    fresh = usage.get('input_tokens') or 0
    read = usage.get('cache_read_input_tokens') or 0
    write = usage.get('cache_creation_input_tokens') or 0
    split = usage.get('cache_creation') if isinstance(usage.get('cache_creation'), dict) else {}
    hour = split.get('ephemeral_1h_input_tokens') or 0
    five = write - hour if split else write
    p = prices(model, fresh + read + write)
    if not p:
        return None
    return (dollars(fresh, p[0]) + dollars(five, p[1]) + dollars(hour, p[2]) + dollars(read, p[3])
            + dollars(usage.get('output_tokens') or 0, p[4]))


def sessions(directory, days=None, cwd=None):
    sys.path.insert(0, str(ROOT / 'bin'))
    import agentic_usage
    since = None
    if days:
        since = (datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=days)).isoformat()
    found, unpriced = {}, set()
    for path in sorted(Path(directory).rglob('*.jsonl')):
        for item in agentic_usage.records(path):
            message = item.get('message')
            if item.get('type') != 'assistant' or not isinstance(message, dict) or not isinstance(message.get('usage'), dict):
                continue
            if cwd and item.get('cwd') != cwd:
                continue
            key = item.get('sessionId') or path.stem
            s = found.setdefault(key, {'id': key, 'start': item.get('timestamp') or '', 'messages': {}})
            stamp = item.get('timestamp') or ''
            if stamp and (not s['start'] or stamp < s['start']):
                s['start'] = stamp
            # Streaming writes several lines per message; keep the last usage per id.
            s['messages'][message.get('id') or len(s['messages'])] = (message.get('model') or '', message['usage'])
    out = []
    for s in found.values():
        if since and s['start'] and s['start'] < since:
            continue
        usd, models = 0.0, set()
        for model, usage in s['messages'].values():
            cost = message_cost(model, usage)
            if cost is None:
                if model and model != '<synthetic>':
                    unpriced.add(model)
                continue
            usd += cost
            models.add(price_key(model))
        if models:
            out.append({'id': s['id'], 'start': s['start'], 'turns': len(s['messages']), 'models': sorted(models), 'usd': usd})
    out.sort(key=lambda s: s['start'])
    return {'sessions': out, 'unpriced_models': sorted(unpriced), 'prices_read': PRICES_READ,
            'usd': sum(s['usd'] for s in out), 'turns': sum(s['turns'] for s in out)}


def print_sessions(report):
    rows = report['sessions']
    if not rows:
        print('No priced Claude Code sessions found.')
        return
    print(f'API-price cost of recorded sessions (prices read {report["prices_read"]}; a subscription bills differently).\n')
    print('| Started | Models | Turns | Cost | Per turn |')
    print('| --- | --- | ---: | ---: | ---: |')
    for s in rows[-20:]:
        print(f"| {s['start'][:16].replace('T', ' ')} | {', '.join(s['models'])} | {s['turns']:,} | {money(s['usd'])} | "
              f"{money(s['usd'] / s['turns'])} |")
    print(f"\n{len(rows)} sessions, {report['turns']:,} turns, {money(report['usd'])} in all, "
          f"median {money(statistics.median(s['usd'] for s in rows))} a session.")
    if report['unpriced_models']:
        print(f"Not priced (add them to PRICES): {', '.join(report['unpriced_models'])}")


# --- live -----------------------------------------------------------------------------------------

SUITE = ("import sys\n"
         "for i in range(1500): print(f'tests/test_mod{i // 50}.py::test_case_{i} PASSED')\n"
         "print('E   assert 118 == 120')\n"
         "print('FAILED tests/test_cart.py::test_checkout_total - assert 118 == 120')\n"
         "print('1 failed, 1500 passed in 12.31s')\n"
         "sys.exit(1)\n")
BUILTIN_TASKS = [
    {'id': 'failing-test', 'prompt': 'Run `python3 suite.py` and tell me which test failed and the values in its '
                                     'assertion, in one line.', 'expect': [r'test_checkout_total', r'118']},
    {'id': 'one-function', 'prompt': 'In big.py, what parameters does the function `claude_sessions` take? '
                                     'Answer with the names only.', 'expect': [r'\bdirectory\b']},
    {'id': 'pdf-answer', 'prompt': 'In report.pdf, what does the enterprise tier cost per seat per month, and on '
                                   'which page is it? One line.', 'expect': [r'\b42\b', r'\b87\b']},
]


def prepare(workdir):
    """The built-in tasks' files, made fresh for every run so no arm sees the other's leftovers."""
    workdir.mkdir(parents=True, exist_ok=True)
    (workdir / 'suite.py').write_text(SUITE)
    shutil.copy(ROOT / 'bin/agentic_usage.py', workdir / 'big.py')
    sys.path.insert(0, str(ROOT / 'tests'))
    from pdf_fixture import write_pdf
    filler = 'The committee reviewed procedures and contracts for the period and recorded no exceptions. ' * 18
    pages = [f'Section {i}. {filler}' for i in range(1, 121)]
    pages[86] = 'Section 87. Pricing: the enterprise tier costs 42 dollars per seat per month. ' + filler
    write_pdf(workdir / 'report.pdf', pages)


def arm_command(claude, arm, prompt, model, cap):
    argv = [claude, '-p', prompt, '--bare', '--output-format', 'json', '--no-session-persistence',
            '--max-budget-usd', f'{cap:.2f}', '--allowedTools', 'Bash,Read,Grep,Glob']
    if model:
        argv += ['--model', model]
    if arm == 'with':
        argv += ['--append-system-prompt', (ROOT / 'rules/local-agent-tools.md').read_text()]
    return argv


def arm_env(arm):
    env = dict(os.environ)
    local_bin = str(Path.home() / '.local/bin')
    parts = [p for p in env.get('PATH', '').split(os.pathsep) if p and p != local_bin]
    env['PATH'] = os.pathsep.join(([local_bin] if arm == 'with' else []) + parts)
    return env


def passed(result, expect):
    return all(re.search(pattern, result or '', re.I) for pattern in expect)


def live(budget, model=None, repeat=1, tasks=None, dry_run=False, claude=None):
    claude = claude or os.environ.get('AGENTIC_CLAUDE') or shutil.which('claude')  # AGENTIC_CLAUDE: a stand-in for tests
    if not claude and not dry_run:
        raise SystemExit('claude not found on PATH')
    if not dry_run and not os.environ.get('ANTHROPIC_API_KEY') and not os.environ.get('AGENTIC_CLAUDE'):
        raise SystemExit('live needs ANTHROPIC_API_KEY: --bare runs never read a subscription sign-in')
    tasks = tasks or BUILTIN_TASKS
    runs = len(tasks) * 2 * repeat
    cap = budget / runs
    spent, results = 0.0, []
    for round_ in range(repeat):
        for task in tasks:
            for arm in (('without', 'with') if round_ % 2 == 0 else ('with', 'without')):
                if spent + cap > budget + 1e-9:
                    print(f'Stopped: the next run could take the total past {money(budget)}.', file=sys.stderr)
                    return summarize(results, budget, spent, stopped=True)
                argv = arm_command(claude or 'claude', arm, task['prompt'], model, cap)
                if dry_run:
                    shown = ['<rules block>' if a.startswith('#') or '\n' in a else a for a in argv[3:]]
                    print(f"[{arm}] {task['id']}: claude -p <prompt> " + ' '.join(shown))
                    continue
                with tempfile.TemporaryDirectory() as work:
                    work = Path(work)
                    if not task.get('cwd'):
                        prepare(work)
                    r = subprocess.run(argv, cwd=task.get('cwd') or work, env=arm_env(arm), capture_output=True,
                                       text=True, timeout=900)
                try:
                    out = json.loads(r.stdout)
                except ValueError:
                    out = {}
                usd = float(out.get('total_cost_usd') or 0)
                spent += usd
                results.append({'task': task['id'], 'arm': arm, 'usd': usd, 'turns': out.get('num_turns') or 0,
                                'passed': passed(out.get('result'), task['expect']), 'error': bool(out.get('is_error')) or r.returncode != 0})
    return summarize(results, budget, spent)


def summarize(results, budget, spent, stopped=False):
    arms = {}
    for arm in ('without', 'with'):
        rows = [r for r in results if r['arm'] == arm]
        if not rows:
            continue
        wins = sum(r['passed'] for r in rows)
        usd = sum(r['usd'] for r in rows)
        arms[arm] = {'runs': len(rows), 'pass_rate': wins / len(rows), 'median_turns': statistics.median(r['turns'] for r in rows),
                     'usd_per_task': usd / len(rows), 'usd_per_pass': usd / wins if wins else None}
    report = {'when': datetime.datetime.now(datetime.timezone.utc).isoformat(timespec='seconds'), 'budget': budget,
              'spent': spent, 'stopped': stopped, 'prices_read': PRICES_READ, 'arms': arms, 'runs': results}
    if results:
        HISTORY.mkdir(parents=True, exist_ok=True)
        with (HISTORY / 'cost-live.jsonl').open('a') as f:
            f.write(json.dumps(report) + '\n')
    return report


def print_live(report):
    if not report['arms']:
        return
    print(f"Spent {money(report['spent'])} of {money(report['budget'])}{' (stopped at the budget)' if report['stopped'] else ''}.\n")
    print('| Tools | Runs | Pass rate | Median turns | Per task | Per passed task |')
    print('| --- | ---: | ---: | ---: | ---: | ---: |')
    for arm, a in report['arms'].items():
        per_pass = money(a['usd_per_pass']) if a['usd_per_pass'] is not None else '-'
        print(f"| {arm} | {a['runs']} | {a['pass_rate']:.0%} | {a['median_turns']:g} | {money(a['usd_per_task'])} | {per_pass} |")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    sub = parser.add_subparsers(dest='command', required=True)
    e = sub.add_parser('estimate', help='price the savings tasks (free)')
    e.add_argument('--model', default='opus-5.5')
    e.add_argument('--turns-after', type=int, default=DEFAULT_TURNS_AFTER)
    e.add_argument('--json', action='store_true')
    s = sub.add_parser('sessions', help='price recorded Claude Code sessions (free)')
    s.add_argument('--days', type=int)
    s.add_argument('--cwd')
    s.add_argument('--dir', default=str(Path(os.environ.get('CLAUDE_CONFIG_DIR') or Path.home() / '.claude') / 'projects'))
    s.add_argument('--json', action='store_true')
    lv = sub.add_parser('live', help='paired runs with and without the tools (spends money)')
    lv.add_argument('--budget', type=float, required=True, help='most to spend in USD, all runs together')
    lv.add_argument('--model')
    lv.add_argument('--repeat', type=int, default=1)
    lv.add_argument('--tasks', help='JSON list of {"id", "prompt", "expect": [regex], "cwd"?}')
    lv.add_argument('--dry-run', action='store_true')
    lv.add_argument('--json', action='store_true')
    args = parser.parse_args(argv)

    if args.command == 'estimate':
        if not prices(args.model):
            parser.error(f'unknown model {args.model}; known: {", ".join(PRICES)}')
        report = estimate(args.model, args.turns_after)
        print(json.dumps(report, indent=1)) if args.json else print_estimate(report)
        return 0 if report['tasks'] else 2
    if args.command == 'sessions':
        report = sessions(args.dir, args.days, args.cwd)
        print(json.dumps(report, indent=1)) if args.json else print_sessions(report)
        return 0
    if args.budget <= 0:
        parser.error('--budget must be above 0')
    tasks = json.loads(Path(args.tasks).read_text()) if args.tasks else None
    report = live(args.budget, args.model, max(1, args.repeat), tasks, args.dry_run)
    if not args.dry_run:
        print(json.dumps(report, indent=1)) if args.json else print_live(report)
    return 0


if __name__ == '__main__':
    sys.exit(main())
