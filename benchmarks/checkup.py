#!/usr/bin/env python3
"""Where does this machine's setup stand? Runs the benchmarks that need nothing extra, reads the
hardware and install, and writes the one benchmark page, temp/benchmarks/report.html (benchmarks/report.py).

    python3 benchmarks/checkup.py [--quick] [--no-open] [--json]
    agentic-checkup [same options]          (installed by install.sh)

It saves a savings row (savings.jsonl), runs record.py efficiency and traps (--quick skips traps, about a
minute), which save their own rows, and writes what it found about the install (missing tools and helpers,
the models this memory suits) to checkup-latest.json, which report.py shows beside its own suggestions.
Nothing leaves the machine: everything stays in temp/benchmarks/ (gitignored; override with AGENTIC_BENCH_DIR).

Agents: after a run, open the report for the user (the path is printed last), name the top
suggestions in a sentence each, and run a suggested command only after the user says yes:
several download models or install packages.
Exit 0 when the tools work (suggestions may remain), 1 when a check found something broken or a benchmark
regressed against this machine's last kept run. Its rows become that reference for later runs.
"""
from __future__ import annotations  # macOS ships Python 3.9; keep this file importable there

import argparse
import datetime
import importlib.util
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
OUT = Path(os.environ.get('AGENTIC_BENCH_DIR') or ROOT / 'temp/benchmarks')
REPORT = 'report.html'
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


# ---- benchmarks: each run is saved where report.py reads it --------------------------------

def use_installed_ocr():
    """The benchmarks run this checkout's code, but its OCR helper is a build product: only the installed runtime has
    one on a fresh clone. Without this the first checkup fails every OCR case on a machine where OCR works."""
    if os.environ.get('AGENTIC_MEDIA_NATIVE') or any((ROOT / d / 'native-vision').is_file() for d in ('bin', 'artifacts')):
        return
    runtime = Path(os.environ.get('AGENTIC_MEDIA_HOME') or Path.home() / '.local/share/agentic-media').expanduser()
    if (runtime / 'bin/native-vision').is_file():
        os.environ['AGENTIC_MEDIA_NATIVE'] = str(runtime / 'bin/native-vision')


def regressed(code, row):
    """record.py exits 1 both for a real regression and for a case that has never passed on this machine. The second
    is an open case (the page lists it), not a regression."""
    listed = row.get('regressions')
    return bool(code == 1 and listed and any(not r.endswith('fails with no reference pass') for r in listed))


def save_savings():
    """benchmarks/savings.py as a saved row in savings.jsonl: one case per task, ok when every fact survived.
    None when the measurement fails, so the rest of the checkup still runs."""
    start = time.time()
    try:
        savings = _module('savings', ROOT / 'benchmarks/savings.py')
        rows, _ = savings.measure()
    except Exception as error:  # a broken savings task must not stop the checkup or its report
        print(f'savings: not measured ({type(error).__name__}: {error})', file=sys.stderr)
        return None
    cases = {task: {'ok': not missing, 'tokens': after, 'before': before, 'missing': missing}
             for task, before, after, missing in rows}
    before, after = sum(r[1] for r in rows), sum(r[2] for r in rows)
    row = {'suite': 'savings', 'date': datetime.date.today().isoformat(),
           'commit': sh(['git', '-C', str(ROOT), 'rev-parse', '--short', 'HEAD']),
           'passed': sum(c['ok'] for c in cases.values()), 'total': len(cases), 'score_tokens': after,
           'before_tokens': before, 'saved_pct': savings.saved(before, after) if before else None,
           'seconds': round(time.time() - start, 1), 'regressions': [], 'cases': cases}
    OUT.mkdir(parents=True, exist_ok=True)
    with (OUT / 'savings.jsonl').open('a') as fh:
        fh.write(json.dumps(row) + '\n')
    return row


def run_record(suite):
    """record.py SUITE: it compares with this machine's last kept run and saves the result. Returns record.py's
    exit code (0 kept, 1 a regression, 2 could not run), or None when it hung or could not start. The checkup
    writes the report once at the end, so record.py is told not to."""
    try:
        r = subprocess.run([sys.executable, str(ROOT / 'benchmarks/record.py'), suite], capture_output=True,
                           text=True, timeout=1800, cwd=str(ROOT), env={**os.environ, 'BENCH_NO_REPORT': '1'})
    except (OSError, subprocess.SubprocessError) as error:
        print(f'{suite}: did not run ({type(error).__name__})', file=sys.stderr)
        return None
    return r.returncode


def rows_of(suite):
    """Saved rows of SUITE, oldest first; [] when none or unreadable."""
    try:
        return [json.loads(x) for x in (OUT / f'{suite}.jsonl').read_text().splitlines() if x.strip()]
    except (OSError, ValueError):
        return []


# ---- suggestions: pure, so tests can feed any machine -------------------------------------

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
    lost = [r for r in (results.get('savings') or {}).get('rows', []) if r.get('missing')]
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
            'brew install ripgrep' if f['tools'].get('brew') else
            'install it from https://github.com/BurntSushi/ripgrep#installation', 'Faster symbol and text search on large repos.')

    # Local models, by hardware
    want = m.get('want') or []
    present = set(m.get("present") or [])
    roster = {r['hf_id']: r for r in m.get('roster') or []}
    if not f['apple_silicon']:
        if ram < 16:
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
        vision = m['recommended'].get('vision', {}).get('recommended')
        if vision and vision not in present and vision not in missing:
            add('gain', 'Add the eyes model for screenshots and UI checks',
                f'{ram} GB fits {vision}.', f'agentic-llm models --id {vision} --apply', 'UI agents can read the screen locally.')
    for row in f['ready']:
        if row.get('item') == 'native vision' and row.get('status') == 'unavailable' and mac:
            add('info', 'On-device OCR needs macOS 26', row.get('detail', ''), '',
                'Screenshots and scanned PDFs use embedded text only until then.')

    # Agents and space
    if not f['agents']:
        add('info', 'No coding agent found', 'None of the agent home folders (Claude Code, Codex, Gemini, Grok) exists.',
            '', 'Install your agent, then rerun ./install.sh so it gets the rules and skills.')
    if f['disk_free_gb'] < 20 and not f['apple_silicon']:  # report.py warns on Apple silicon
        add('info', 'Disk space is low', f"{f['disk_free_gb']} GB free in your home folder.", '',
            'Builds, logs and model downloads may fail when the disk fills.')
    order = {'fix': 0, 'gain': 1, 'info': 2}
    return sorted(out, key=lambda s: order[s['level']])


def open_report(path):
    opener = 'open' if platform.system() == 'Darwin' else 'xdg-open'
    if shutil.which(opener) and (opener == 'open' or os.environ.get('DISPLAY') or os.environ.get('WAYLAND_DISPLAY')):
        return subprocess.run([opener, str(path)], capture_output=True).returncode == 0
    return False


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    p.add_argument('--quick', action='store_true', help='skip the trap suite')
    p.add_argument('--no-open', action='store_true', help='write the report without opening it')
    p.add_argument('--json', action='store_true', help='print the summary and suggestions as JSON')
    a = p.parse_args(argv)
    print('Checking this machine and running the benchmarks (about a minute)...', file=sys.stderr)
    f = gather()
    use_installed_ocr()
    saved = save_savings()
    suites = ['efficiency'] + ([] if a.quick else ['traps'])
    before = {s: len(rows_of(s)) for s in suites}
    codes = {s: run_record(s) for s in suites}
    savings_rows = [{'task': t, 'missing': c['missing']} for t, c in (saved or {}).get('cases', {}).items()]
    suggestions = suggest(f, {'savings': {'rows': savings_rows}})
    runs = {s: (rows_of(s)[-1] if len(rows_of(s)) > before[s] else {}) for s in suites}  # this run's rows only
    broken = ([] if saved else ['savings']) + [s for s in suites if codes[s] not in (0, 1) or not runs[s]
                                              or any(r.startswith('suite exited') for r in runs[s].get('regressions') or [])]
    if broken:
        suggestions.insert(0, {'level': 'fix', 'title': f'{", ".join(broken)}: the benchmark did not finish',
                               'why': 'No new result was saved, so the page shows the last saved run, if any.',
                               'do': ' && '.join('python3 benchmarks/savings.py' if s == 'savings' else
                                                 f'python3 benchmarks/record.py {s}' for s in broken),
                               'effect': 'Run it by hand to see the error.'})
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / 'checkup-latest.json').write_text(json.dumps({'facts': f, 'suggestions': suggestions}, indent=1))
    report = _module('report', ROOT / 'benchmarks/report.py')
    try:
        out, data = report.write()
    except Exception:
        (OUT / 'checkup-latest.json').unlink()  # it also marks a finished checkup, and there is no page to show
        raise
    summary = {'date': f['date'][:16].replace('T', ' '), 'commit': f['commit'],
               'saved_pct': (saved or {}).get('saved_pct'),
               'passed': f"{sum(r.get('passed') or 0 for r in runs.values())}/{sum(r.get('total') or 0 for r in runs.values())}",
               'record_exit': codes, 'suggestions': len(data['suggestions']),
               'fixes': sum(s['level'] == 'fix' for s in suggestions),
               'regressions': [s for s in suites if s not in broken and regressed(codes[s], runs[s])]}
    opened = not a.no_open and open_report(out)
    if a.json:
        print(json.dumps({**summary, 'report': str(out), 'top': data['suggestions'][:5]}, indent=1))
    else:
        saved_line = (f"Saved {summary['saved_pct']} of tokens on the savings tasks; " if summary['saved_pct'] else '')
        print(f"{saved_line}{summary['passed']} benchmark cases passed this run" +
              (f"; regression in {', '.join(summary['regressions'])}." if summary['regressions'] else '.'))
        print(report.guidance(out, data))
        print(('Opened ' if opened else 'Report: ') + str(out))
    return 1 if summary['fixes'] or summary['regressions'] else 0


if __name__ == '__main__':
    sys.exit(main())
