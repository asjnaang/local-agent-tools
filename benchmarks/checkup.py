#!/usr/bin/env python3
"""Where does this machine's setup stand? Runs the benchmarks that need nothing extra, reads the
hardware and configuration, and writes temp/benchmarks/report.html with suggestions for this setup.

    python3 benchmarks/checkup.py [--quick] [--no-open] [--json]
    agentic-checkup [same options]          (installed by install.sh)

--quick skips the trap suite (about a minute). Nothing leaves the machine: the report, the raw
results (checkup-latest.json) and the history (checkups.jsonl) stay in temp/benchmarks/, which is
gitignored (override with AGENTIC_BENCH_DIR). The report holds your chip and memory size so it can
advise on them; it is never committed or uploaded.

Agents: after a run, open the report for the user (the path is printed last), name the top
suggestions in a sentence each, and run a suggested command only after the user says yes:
several download models or install packages.
Exit 0 when the tools work (suggestions may remain), 1 when a check found something broken.
"""
from __future__ import annotations  # macOS ships Python 3.9; keep this file importable there

import argparse
import datetime
import html
import importlib.util
import json
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
OUT = Path(os.environ.get('AGENTIC_BENCH_DIR') or ROOT / 'temp/benchmarks')
REPORT = 'report.html'
ISSUES = 'https://github.com/asjnaang/local-agent-tools/issues/new?template=tool-broken.md'
sys.path.insert(0, str(ROOT / 'bin'))


def sh(argv, timeout=20):
    try:
        r = subprocess.run(argv, capture_output=True, text=True, timeout=timeout)
        return r.stdout.strip() if r.returncode == 0 else ''
    except (OSError, subprocess.TimeoutExpired):
        return ''


def _module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# ---- facts: read-only, local, no network beyond loopback model servers -----------------------

def chip_name(system):
    if system == 'Darwin':
        return sh(['sysctl', '-n', 'machdep.cpu.brand_string']) or platform.machine()
    try:
        for line in Path('/proc/cpuinfo').read_text().splitlines():
            if line.lower().startswith(('model name', 'hardware')):
                return line.split(':', 1)[1].strip()
    except OSError:
        pass
    return platform.processor() or platform.machine()


def os_name(system):
    if system == 'Darwin':
        return 'macOS ' + platform.mac_ver()[0]
    try:
        for line in Path('/etc/os-release').read_text().splitlines():
            if line.startswith('PRETTY_NAME='):
                return line.split('=', 1)[1].strip('"')
    except OSError:
        pass
    return f'{system} {platform.release()}'


def gpus():
    out = sh(['nvidia-smi', '--query-gpu=name,memory.total', '--format=csv,noheader'])
    return [line.strip() for line in out.splitlines() if line.strip()]


def readiness():
    """agentic-ready --core rows from this checkout (no cache written)."""
    out = sh([sys.executable, str(ROOT / 'bin/agentic_ready.py'), '--core', '--json'], timeout=60)
    if not out:  # exit 1 means problems but still prints JSON
        try:
            r = subprocess.run([sys.executable, str(ROOT / 'bin/agentic_ready.py'), '--core', '--json'],
                               capture_output=True, text=True, timeout=60)
            out = r.stdout.strip()
        except (OSError, subprocess.TimeoutExpired):
            out = ''
    try:
        return json.loads(out)['rows']
    except (ValueError, KeyError):
        return []


def model_facts(ram):
    """Roster picks for this RAM, which are in the local cache, and which loopback servers answer."""
    facts = {'recommended': {}, 'present': [], 'servers': [], 'roster': []}
    try:
        import llm_roster
        from llm_common import hub_cache
        roster = llm_roster.load_roster()
        facts['roster'] = [{k: m.get(k) for k in ('hf_id', 'role', 'min_ram_gb', 'disk_gb')} for m in roster['models']]
        for task in ('compact', 'agent', 'vision'):
            facts['recommended'][task] = llm_roster.recommend(ram, task, roster)
        facts['want'] = llm_roster.recommended_set(ram, roster)
        cache = hub_cache()
        facts['present'] = [m['hf_id'] for m in roster['models'] if llm_roster.model_present(m['hf_id'], cache)]
    except Exception as exc:  # a broken roster must not stop the checkup
        facts['error'] = f'{type(exc).__name__}: {exc}'
    try:
        import llm_client
        facts['servers'] = llm_client.servers()
    except Exception as exc:
        facts['servers_error'] = f'{type(exc).__name__}: {exc}'
    return facts


def catalog():
    """agentic-tools doctor: {tool id: found} for the catalog tools (identity-checked, e.g. which yq)."""
    out = sh([sys.executable, str(ROOT / 'bin/toolbox.py'), '--data-dir',
              str(ROOT / 'skills/local-agent-tools/references'), 'doctor'], timeout=60)
    try:
        return {t['id']: bool(t.get('path')) for t in json.loads(out)['tools']}
    except (ValueError, KeyError, TypeError):
        return {}


# Catalog tools the benchmarks show a saving for
# (install profile, what the agent loses without it, words of the savings task it shows in)
KEY_TOOLS = {'ast-grep': ('code', 'who-calls search (agentic-code refs) falls back to rg, strings and comments included',
                         'caller', 'https://ast-grep.github.io/guide/quick-start'),
             'yq': ('data', 'one YAML path from a CI workflow or config means reading the whole file',
                    'workflow', 'https://github.com/mikefarah/yq')}


def gather():
    system = platform.system()
    try:
        from llm_roster import detect_ram_gb
        ram = detect_ram_gb()
    except Exception:
        ram = 0
    try:
        import harnesses
        agents = [e['name'] for e in harnesses.present(Path.home())]
        skill_lines, skill_failures = harnesses.report(Path.home())
    except Exception:
        agents, skill_lines, skill_failures = [], [], []
    tools = {name: bool(shutil.which(name)) for name in
             ('rg', 'ffmpeg', 'tesseract', 'yq', 'node', 'uv', 'git', 'brew', 'agent-browser')}
    commands = {name: bool(shutil.which(name)) for name in
                ('agentic-run', 'agentic-code', 'agentic-media', 'agentic-ready', 'agentic-usage')}
    return {
        'date': datetime.datetime.now().isoformat(timespec='seconds'),
        'os': os_name(system), 'system': system, 'arch': platform.machine(),
        'apple_silicon': system == 'Darwin' and platform.machine() == 'arm64',
        'chip': chip_name(system), 'cores': os.cpu_count() or 0, 'ram_gb': ram,
        'disk_free_gb': shutil.disk_usage(str(Path.home())).free // 2**30,
        'python': platform.python_version(), 'gpus': gpus(),
        'tools': tools, 'commands': commands, 'catalog': catalog(), 'ready': readiness(),
        'agents': agents, 'agent_skills': skill_lines, 'agent_skill_failures': skill_failures,
        'models': model_facts(ram),
        'commit': sh(['git', '-C', str(ROOT), 'rev-parse', '--short', 'HEAD']),
    }


# ---- benchmarks ---------------------------------------------------------------------------

def run_tool_suite(suite):
    """efficiency or traps through record.py's runner, without touching its reference history."""
    record = _module('record', ROOT / 'benchmarks/record.py')
    start = time.time()
    try:
        data, proc = record.run_suite(suite)
    except SystemExit:
        return {'suite': suite, 'error': 'the suite produced no result', 'seconds': round(time.time() - start, 1)}
    result = record.tool_result(data)
    result.update(suite=suite, seconds=round(time.time() - start, 1))
    if proc.returncode not in (0, 1):
        result['error'] = f'exit {proc.returncode}: ' + proc.stderr.strip()[-300:]
    return result


ROW = re.compile(r'^\| (?P<task>.+?) \| \**(?P<before>[\d,]+)\** \| \**(?P<after>[\d,]+)\** \| \**(?P<saved>[\d.]+)%\**(?P<note>.*)\|$')


def parse_savings(text):
    rows, total = [], None
    for line in text.splitlines():
        m = ROW.match(line.strip())
        if not m:
            continue
        row = {'task': m['task'].strip('* '), 'before': int(m['before'].replace(',', '')),
               'after': int(m['after'].replace(',', '')), 'saved_pct': float(m['saved']),
               'note': m['note'].strip()}
        if row['task'] == 'All tasks':
            total = row
        else:
            rows.append(row)
    return {'rows': rows, 'total': total}


def run_savings():
    start = time.time()
    try:
        r = subprocess.run([sys.executable, str(ROOT / 'benchmarks/savings.py')], capture_output=True,
                           text=True, timeout=900, cwd=str(ROOT))
    except (OSError, subprocess.TimeoutExpired) as exc:
        return {'error': str(exc), 'rows': [], 'total': None}
    out = parse_savings(r.stdout)
    out['seconds'] = round(time.time() - start, 1)
    if r.returncode not in (0, 1) or not out['rows']:
        out['error'] = (r.stderr.strip() or r.stdout.strip())[-300:] or f'exit {r.returncode}'
    return out


# ---- suggestions: pure, so tests can feed any machine -------------------------------------

def _install(tool, mac):
    names = {'rg': 'ripgrep', 'ffmpeg': 'ffmpeg', 'tesseract': 'tesseract'}
    pkg = names.get(tool, tool)
    return f'brew install {pkg}' if mac else f'sudo apt install {pkg}   (or your package manager)'


def suggest(f, results):
    """[{level, title, why, do, effect}] ranked: fix (broken) first, then gain, then info."""
    out = []
    add = lambda level, title, why, do='', effect='': out.append(
        {'level': level, 'title': title, 'why': why, 'do': do, 'effect': effect})
    mac, ram = f['system'] == 'Darwin', f['ram_gb'] or 0
    m = f['models']

    # Broken or missing installs
    if not any(f['commands'].values()):
        add('fix', 'Install the tools on this machine',
            'None of the agentic-* commands is on PATH, so your agents cannot use them yet.',
            './install.sh', 'Every number in this report applies to your agents only once they are installed.')
    else:
        bad = [r for r in f['ready'] if not r.get('ok')]
        if bad:
            add('fix', 'Repair the installed tools',
                'agentic-ready found: ' + '; '.join(f"{r['item']} ({r.get('detail') or r.get('status')})" for r in bad),
                'agentic-ready --repair', 'Agents fall back to reading whole files while a tool is broken.')
    if f.get('agent_skill_failures'):
        add('fix', 'Let every agent see the skills', '; '.join(f['agent_skill_failures']), './install.sh',
            'An agent that cannot load the skills reads files the expensive way.')
    for res in results.get('suites', []):
        failed = [n for n, c in res.get('cases', {}).items() if not c['ok'] and not c.get('skipped')]
        if res.get('error'):
            add('fix', f"The {res['suite']} benchmark did not run", res['error'], f'python3 benchmarks/record.py {res["suite"]}')
        elif failed:
            level = 'fix' if res['suite'] == 'efficiency' else 'info'
            add(level, f"{len(failed)} {res['suite']} case(s) failed on this machine",
                ', '.join(failed[:8]) + (' ...' if len(failed) > 8 else '')
                + ('. Efficiency cases must all pass: a fact was lost.' if level == 'fix'
                   else '. Trap cases include known gaps listed in docs/BACKLOG.md.'),
                f'python3 benchmarks/record.py {res["suite"]}', f'If a case is not in docs/BACKLOG.md, report it: {ISSUES}')
    skipped = sorted({n for res in results.get('suites', []) for n, c in res.get('cases', {}).items() if c.get('skipped')})
    if skipped and not f['tools'].get('ffmpeg'):
        add('gain', 'Install ffmpeg for video and audio files',
            f'{len(skipped)} trap case(s) were skipped because a helper is missing: ' + ', '.join(skipped[:5]),
            _install('ffmpeg', mac) + ('   (or ./install.sh --helpers --copyleft)' if mac else ''),
            'agentic-media can then sample frames and transcripts instead of the agent reading whole media.')
    lost = [r for r in (results.get('savings') or {}).get('rows', []) if 'missing' in r.get('note', '')]
    for tool, (profile, loss, marker, source) in KEY_TOOLS.items():
        if f.get('catalog') and not f['catalog'].get(tool):
            odd = ' (the yq on PATH is a different program)' if tool == 'yq' and f['tools'].get('yq') else ''
            hit = [r['task'] for r in lost if marker in r['task']]
            add('gain', f'Add {tool}{odd}', f'Without it {loss}.'
                + (f" Savings task that lost a fact here: {'; '.join(hit)}." if hit else ''),
                f'agentic-tools install --profile {profile} --apply   (preview without --apply)'
                if f['tools'].get('brew') else f'install it from {source}',
                'Those tasks then return a few hundred tokens instead of whole files.')
    if not f['tools'].get('rg'):
        add('gain', 'Install ripgrep', 'agentic-code and text search fall back to a slower Python scan without rg.',
            _install('rg', mac), 'Faster symbol and text search on large repos.')

    # Local models, by hardware
    want = m.get('want') or []
    present, servers = set(m.get('present') or []), m.get('servers') or []
    served = {x for s in servers for x in (s.get('models') or [])}
    roster = {r['hf_id']: r for r in m.get('roster') or []}
    if not f['apple_silicon']:
        if ram >= 16 and not servers:
            add('info', 'Use a local model server for summaries (optional)',
                f'MLX models need Apple Silicon. With {ram} GB you can still run a model in Ollama, LM Studio or '
                'llama.cpp on loopback; ask-local finds ports 11434, 1234 and 8080 by itself.'
                + (f" GPU: {', '.join(f['gpus'])}." if f['gpus'] else ''),
                'start your model server, then rerun this checkup',
                'Summaries and log triage run on this machine instead of in the cloud.')
        elif ram < 16:
            add('info', 'Keep local models off on this machine',
                f'{ram} GB of memory is below the 16 GB the smallest roster model needs.', '',
                'The deterministic tools above give the savings without any model.')
    elif ram < 16:
        add('info', 'Keep local models off on this Mac',
            f'{ram} GB of memory is below the 16 GB the smallest roster model needs.', '',
            'The deterministic tools give the savings shown above without any model.')
    else:
        missing = [x for x in want if x not in present]
        need_gb = sum(roster.get(x, {}).get('disk_gb') or 0 for x in missing)
        if missing and f['disk_free_gb'] < need_gb + 10:
            add('info', 'Free disk space before adding models',
                f"The models this Mac's {ram} GB suits need about {need_gb:.0f} GB; {f['disk_free_gb']} GB is free.",
                '', 'Keep at least 10 GB free after a download.')
        elif missing:
            text = m['recommended'].get('compact', {}).get('recommended')
            add('gain', f'Add the on-device models your {ram} GB suits',
                f"Not in the local model cache: {', '.join(missing)} (about {need_gb:.0f} GB in total).",
                './install.sh --llm --models   (or agentic-llm models --recommended --apply)',
                f'Summaries, compaction and log triage run on this Mac; {text} is the text pick.')
        agent = m['recommended'].get('agent', {}).get('recommended')
        if present and not servers:
            add('gain', 'Start the local model server',
                'Models are downloaded but no server answers on 8080, 1234, 11434 or 8888, so ask-local and the UI agents cannot use them.',
                'scripts/local-sidekick.sh start   (or setup, the first time)',
                'Bulk reading moves to the local model instead of cloud tokens.')
        elif servers and agent and agent not in served and not any(agent in x for x in served):
            add('gain', f'Serve the model picked for {ram} GB',
                f"Your server offers {', '.join(sorted(served)[:3]) or 'no models'}; the roster pick for this Mac is {agent}.",
                f'SIDEKICK_MODEL={agent} scripts/local-sidekick.sh start',
                'The roster pick is the one the ask and trap suites were tuned on.')
        vision = m['recommended'].get('vision', {}).get('recommended')
        if vision and vision not in present and vision not in missing:
            add('gain', 'Add the eyes model for screenshots and UI checks',
                f'{ram} GB fits {vision}.', f'agentic-llm models --id {vision} --apply', 'UI agents can read the screen locally.')
        if servers:
            add('info', 'Measure your local model too',
                'The model suites take a few minutes, so the checkup does not run them.',
                f"python3 benchmarks/record.py traps-model --model {sorted(served)[0] if served else 'ID'} --repeat 2 --runtime \"ENGINE FLAGS\"",
                'Shows how often the model you serve gets direct and trap tasks right on this machine.')
    for row in f['ready']:
        if row.get('item') == 'native vision' and row.get('status') == 'unavailable' and mac:
            add('info', 'On-device OCR needs macOS 26', row.get('detail', ''), '',
                'Screenshots and scanned PDFs use embedded text only until then.')

    # Agents and space
    if not f['agents']:
        add('info', 'No coding agent found', 'None of the agent home folders (Claude Code, Codex, Gemini, Grok) exists.',
            '', 'Install your agent, then rerun ./install.sh so it gets the rules and skills.')
    if f['disk_free_gb'] < 20:
        add('info', 'Disk space is low', f"{f['disk_free_gb']} GB free in your home folder.", '',
            'Builds, logs and model downloads may fail when the disk fills.')
    order = {'fix': 0, 'gain': 1, 'info': 2}
    return sorted(out, key=lambda s: order[s['level']])


# ---- report ---------------------------------------------------------------------------------

CSS = """
:root{color-scheme:light dark;--fg:#1d1d1f;--muted:#6e6e73;--bg:#fff;--card:#f5f5f7;--line:#d2d2d7;
--fix:#c62828;--gain:#1565c0;--info:#6e6e73;--ok:#2e7d32}
@media (prefers-color-scheme:dark){:root{--fg:#f5f5f7;--muted:#a1a1a6;--bg:#1c1c1e;--card:#2c2c2e;--line:#3a3a3c;
--fix:#ef5350;--gain:#64b5f6;--info:#a1a1a6;--ok:#81c784}}
body{font:15px/1.5 -apple-system,system-ui,sans-serif;color:var(--fg);background:var(--bg);max-width:960px;margin:2rem auto;padding:0 1rem}
h1{font-size:1.6rem;margin:0}h2{font-size:1.15rem;margin:2rem 0 .6rem}.muted{color:var(--muted)}
.stats{display:flex;gap:1rem;flex-wrap:wrap;margin:1.2rem 0}.stat{background:var(--card);border-radius:10px;padding:.8rem 1rem;min-width:150px}
.stat b{display:block;font-size:1.5rem}.card{background:var(--card);border-left:4px solid var(--info);border-radius:8px;padding:.7rem 1rem;margin:.6rem 0}
.card.fix{border-color:var(--fix)}.card.gain{border-color:var(--gain)}.tag{font-size:.75rem;text-transform:uppercase;letter-spacing:.04em;font-weight:600}
.fix .tag{color:var(--fix)}.gain .tag{color:var(--gain)}.info .tag{color:var(--info)}
code{background:var(--bg);border:1px solid var(--line);border-radius:5px;padding:.1rem .35rem;font-size:.85rem;word-break:break-all}
table{border-collapse:collapse;width:100%;font-size:.9rem}td,th{border-bottom:1px solid var(--line);padding:.35rem .5rem;text-align:left;vertical-align:top}
td.n{text-align:right;font-variant-numeric:tabular-nums}.ok{color:var(--ok)}.bad{color:var(--fix)}
"""


def esc(x):
    return html.escape(str(x))


def render(f, results, suggestions, history):
    total = (results.get('savings') or {}).get('total')
    suites = results.get('suites', [])
    passed = sum(s.get('passed', 0) for s in suites)
    ran = sum(s.get('total', 0) for s in suites)
    fixes = sum(s['level'] == 'fix' for s in suggestions)
    stats = [('Fewer tokens read', f"{total['saved_pct']}%" if total else 'n/a',
              f"{total['before']:,} to {total['after']:,} tokens" if total else 'savings did not run'),
             ('Benchmark cases passed', f'{passed}/{ran}', ', '.join(s['suite'] for s in suites)),
             ('To fix', str(fixes), f'{len(suggestions) - fixes} more suggestion(s)')]
    p = ['<!doctype html><html lang="en"><head><meta charset="utf-8">',
         '<meta name="viewport" content="width=device-width,initial-scale=1">',
         '<title>local-agent-tools checkup</title><style>', CSS, '</style></head><body>',
         '<h1>Where your setup stands</h1>',
         f"<p class=muted>local-agent-tools checkup, {esc(f['date'].replace('T', ' '))}, commit {esc(f['commit'])}. "
         'This page stays on this machine (temp/benchmarks/, gitignored); nothing was uploaded.</p>',
         '<div class=stats>']
    for label, value, sub in stats:
        p.append(f'<div class=stat><span class=muted>{esc(label)}</span><b>{esc(value)}</b><span class=muted>{esc(sub)}</span></div>')
    p.append('</div><h2>Suggestions for this machine</h2>')
    if not suggestions:
        p.append('<p>Nothing to change: the tools work and your hardware is used as the roster suggests.</p>')
    for s in suggestions:
        p.append(f"<div class='card {s['level']}'><span class=tag>{esc(s['level'])}</span> <b>{esc(s['title'])}</b>"
                 f"<div>{esc(s['why'])}</div>"
                 + (f"<div>Run: <code>{esc(s['do'])}</code></div>" if s['do'] else '')
                 + (f"<div class=muted>{esc(s['effect'])}</div>" if s['effect'] else '') + '</div>')
    p.append('<p class=muted>Commands that download models or install packages change your machine: run them '
             'yourself, or tell your agent which ones to run.</p>')
    ready = ', '.join(f"{r['item']}: {r.get('status', 'ok' if r.get('ok') else 'problem')}" for r in f['ready']) or 'not checked'
    m = f['models']
    served = sorted({x for s in m.get('servers') or [] for x in (s.get('models') or [])})
    rows = [('System', f"{f['os']} ({f['arch']})"), ('Chip', f"{f['chip']}, {f['cores']} cores"),
            ('Memory', f"{f['ram_gb']} GB"), ('Free disk', f"{f['disk_free_gb']} GB"),
            ('GPU', ', '.join(f['gpus']) or ('Apple unified memory' if f['apple_silicon'] else 'none found')),
            ('Python', f['python']), ('Coding agents found', ', '.join(f['agents']) or 'none'),
            ('Installed tools', ready),
            ('Helpers', ', '.join(f"{k} {'yes' if v else 'no'}" for k, v in f['tools'].items())),
            ('Local models in cache', ', '.join(m.get('present') or []) or 'none'),
            ('Model servers', ', '.join(f"{s['label']} ({len(s.get('models') or [])} models)" for s in m.get('servers') or []) or 'none answering'),
            ('Served models', ', '.join(served) or 'none')]
    p.append('<h2>Your setup</h2><table>')
    p += [f'<tr><th>{esc(k)}</th><td>{esc(v)}</td></tr>' for k, v in rows]
    p.append('</table>')
    sav = results.get('savings') or {}
    if sav.get('rows'):
        p.append('<h2>Tokens your agent reads, without and with the tools</h2><table>'
                 '<tr><th>Task</th><th>Without</th><th>With</th><th>Saved</th></tr>')
        for r in sav['rows'] + ([total] if total else []):
            p.append(f"<tr><td>{esc(r['task'])}{(' ' + esc(r['note'])) if r['note'] else ''}</td>"
                     f"<td class=n>{r['before']:,}</td><td class=n>{r['after']:,}</td><td class=n>{r['saved_pct']}%</td></tr>")
        p.append('</table><p class=muted>Text tokens are characters/4; a row that loses a required fact counts as no saving.</p>')
    for res in suites:
        p.append(f"<h2>{esc(res['suite'])} suite: {res.get('passed', 0)}/{res.get('total', 0)} passed"
                 f" <span class=muted>({res.get('seconds', 0)} s)</span></h2>")
        if res.get('error'):
            p.append(f"<p class=bad>{esc(res['error'])}</p>")
            continue
        p.append('<table><tr><th>Case</th><th>Result</th><th>Tokens</th></tr>')
        for name, c in res.get('cases', {}).items():
            state = 'skipped' if c.get('skipped') else 'pass' if c['ok'] else 'fail'
            cls = 'ok' if state == 'pass' else 'muted' if state == 'skipped' else 'bad'
            p.append(f"<tr><td>{esc(name)}</td><td class={cls}>{state}</td><td class=n>{c.get('tokens') or ''}</td></tr>")
        p.append('</table>')
    if len(history) > 1:
        p.append('<h2>Earlier checkups on this machine</h2><table><tr><th>Date</th><th>Commit</th><th>Saved</th><th>Passed</th><th>Suggestions</th></tr>')
        for h in history[-10:][::-1]:
            p.append(f"<tr><td>{esc(h['date'])}</td><td>{esc(h.get('commit', ''))}</td><td class=n>{esc(h.get('saved_pct', ''))}%</td>"
                     f"<td class=n>{esc(h.get('passed', ''))}</td><td class=n>{esc(h.get('suggestions', ''))}</td></tr>")
        p.append('</table>')
    p.append('<h2>Next</h2><ul><li>Rerun after changing hardware, models or tools: <code>agentic-checkup</code></li>'
             '<li>Compare against the tools at another commit: <code>python3 benchmarks/record.py efficiency --base origin/main</code></li>'
             f'<li>Something wrong in this report? <a href="{ISSUES}">Open an issue</a> (leave out paths and machine names).</li></ul>')
    p.append('</body></html>')
    return '\n'.join(p)


def open_report(path):
    opener = 'open' if platform.system() == 'Darwin' else 'xdg-open'
    if shutil.which(opener) and (opener == 'open' or os.environ.get('DISPLAY') or os.environ.get('WAYLAND_DISPLAY')):
        subprocess.run([opener, str(path)], capture_output=True)
        return True
    return False


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    p.add_argument('--quick', action='store_true', help='skip the trap suite')
    p.add_argument('--no-open', action='store_true', help='write the report without opening it')
    p.add_argument('--json', action='store_true', help='print the summary and suggestions as JSON')
    a = p.parse_args(argv)
    print('Checking this machine and running the benchmarks (about a minute)...', file=sys.stderr)
    f = gather()
    results = {'savings': run_savings(), 'suites': [run_tool_suite('efficiency')]}
    if not a.quick:
        results['suites'].append(run_tool_suite('traps'))
    suggestions = suggest(f, results)
    OUT.mkdir(parents=True, exist_ok=True)
    total = results['savings'].get('total') or {}
    summary = {'date': f['date'][:16].replace('T', ' '), 'commit': f['commit'], 'saved_pct': total.get('saved_pct'),
               'passed': f"{sum(s.get('passed', 0) for s in results['suites'])}/{sum(s.get('total', 0) for s in results['suites'])}",
               'suggestions': len(suggestions), 'fixes': sum(s['level'] == 'fix' for s in suggestions)}
    history_path = OUT / 'checkups.jsonl'
    with history_path.open('a') as fh:
        fh.write(json.dumps(summary) + '\n')
    history = [json.loads(x) for x in history_path.read_text().splitlines() if x.strip()]
    (OUT / 'checkup-latest.json').write_text(json.dumps({'facts': f, 'results': results, 'suggestions': suggestions}, indent=1))
    report = OUT / REPORT
    report.write_text(render(f, results, suggestions, history))
    opened = not a.no_open and open_report(report)
    if a.json:
        print(json.dumps({**summary, 'report': str(report), 'top': suggestions[:5]}, indent=1))
    else:
        print(f"Saved {summary['saved_pct']}% of tokens on the savings tasks; {summary['passed']} benchmark cases passed.")
        for s in suggestions[:5]:
            print(f"- [{s['level']}] {s['title']}" + (f": {s['do']}" if s['do'] else ''))
        if len(suggestions) > 5:
            print(f'- ... {len(suggestions) - 5} more in the report')
        print(('Opened ' if opened else 'Report: ') + str(report))
        print('Agents: show the user this report, explain the top suggestions, and run a command only after they say yes.')
    return 1 if summary['fixes'] else 0


if __name__ == '__main__':
    sys.exit(main())
