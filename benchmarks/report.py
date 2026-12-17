#!/usr/bin/env python3
"""Where this machine's local setup stands, and what to change next: temp/benchmarks/report.html.

    python3 benchmarks/report.py            # write the report and print the top suggestions
    python3 benchmarks/report.py --json     # the same facts and suggestions as JSON

record.py writes it after every run. It reads this machine's hardware (chip, memory, cores, free disk, OS),
which local runtimes, model servers and UI drivers it has, and the latest saved run of each suite under
temp/benchmarks/ (gitignored), then ranks suggestions; each names the measurement or fact behind it and the
command to act on it. The page also shows the live panel of a run in progress. It names no user, host or home
folder, so it can be shared. Nothing is installed, started or downloaded. Python 3.9 compatible.
"""
import argparse
import datetime
import html
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
HISTORY = Path(os.environ.get('AGENTIC_BENCH_DIR') or ROOT / 'temp/benchmarks')
sys.path.insert(0, str(ROOT / 'bin'))
SUITE_ORDER = ('efficiency', 'traps', 'ask', 'traps-model', 'ui', 'ui-eyes', 'ui-vscode')
STALE_DAYS = 14
DRIVERS = {  # command: what it enables
    'agent-browser': 'web UI tasks (headless browser)', 'cua-driver': 'Mac app UI tasks',
    'ffmpeg': 'video traps and proof videos', 'rg': 'fast code search traps', 'yq': 'YAML traps',
    'adb': 'Android app tasks', 'xcodebuild': 'iOS simulator tests', 'code': 'VS Code tasks',
}
AGENT_BROWSER = os.environ.get('AGENT_BROWSER') or os.path.expanduser(
    '~/.local/share/agentic-tools/browser/node_modules/.bin/agent-browser')


def sh(argv, timeout=5):
    try:
        return subprocess.run(argv, capture_output=True, text=True, timeout=timeout).stdout.strip()
    except (OSError, subprocess.TimeoutExpired):
        return ''


def hardware():
    mac = platform.mac_ver()[0]
    chip = sh(['sysctl', '-n', 'machdep.cpu.brand_string']) or platform.machine()
    try:
        import llm_roster
        ram = llm_roster.detect_ram_gb()
    except Exception:  # noqa: BLE001  a report must still come out
        ram = 0
    free = shutil.disk_usage(str(ROOT)).free // 2 ** 30
    return {'os': f'macOS {mac}' if mac else f'{platform.system()} {platform.release()}', 'chip': chip,
            'arch': platform.machine(), 'cores': os.cpu_count(), 'ram_gb': ram, 'free_disk_gb': free,
            'python': platform.python_version(),
            'apple_silicon': sys.platform == 'darwin' and platform.machine() == 'arm64'}


def software():
    drivers = {name: bool(shutil.which(name)) for name in DRIVERS}
    drivers['agent-browser'] = drivers['agent-browser'] or os.access(AGENT_BROWSER, os.X_OK)
    try:
        import llm_client
        servers = [{'label': s['label'], 'port': s['url'].split(':')[2].split('/')[0], 'models': s['models']}
                   for s in llm_client.servers()]
    except Exception:  # noqa: BLE001
        servers = []
    return {'drivers': drivers, 'servers': servers}


def history():
    latest = {}
    for suite in SUITE_ORDER:
        path = HISTORY / f'{suite}.jsonl'
        try:
            rows = [json.loads(line) for line in path.read_text().splitlines() if line.strip()]
        except (OSError, ValueError):
            continue
        if rows:
            latest[suite] = rows[-1]
    return latest


def head():
    return sh(['git', '-C', str(ROOT), 'rev-parse', '--short', 'HEAD'])


def roster_picks(ram):
    try:
        import llm_roster
        return {task: llm_roster.recommend(ram, task) for task in ('compact', 'agent', 'vision')}
    except Exception:  # noqa: BLE001
        return {}


def failing(row):
    cases = row.get('cases') or {}
    return sorted(n for n, c in cases.items() if not c.get('ok') and not c.get('skipped'))


def skipped(row):
    return sorted(n for n, c in (row.get('cases') or {}).items() if c.get('skipped'))


def suggest(hw, sw, latest, picks, commit):
    """Ranked suggestions: (priority, title, because, command). Lower priority comes first."""
    out = []
    served = [m for s in sw['servers'] for m in s['models']]
    if not latest:
        out.append((0, 'Run the tool checks to see where this setup stands',
                    'No benchmark has been saved on this machine yet.',
                    'python3 benchmarks/record.py efficiency && python3 benchmarks/record.py traps'))
    for suite, row in latest.items():
        if row.get('regressions'):
            out.append((1, f'{suite}: {len(row["regressions"])} regression(s) in the last run',
                        '; '.join(row['regressions'][:3]), f'python3 benchmarks/record.py show --suite {suite}'))
    for suite in ('efficiency', 'traps'):
        if suite not in latest and latest:
            out.append((2, f'Run the {suite} suite', 'It has no saved run here, so its tools are unmeasured.',
                        f'python3 benchmarks/record.py {suite}'))
    traps = latest.get('traps')
    if traps:
        miss = skipped(traps)
        if miss:
            web = any(n.startswith('web') for n in miss)
            out.append((3, f'{len(miss)} trap case(s) skipped: a tool is missing on this machine',
                        'Skipped: ' + ', '.join(miss[:6]) + ('…' if len(miss) > 6 else '') + '. A skipped case is not measured.',
                        'agentic-tools install --profile browser' if web else 'agentic-ready'))
        bad = failing(traps)
        if bad:
            out.append((4, f'{len(bad)} trap case(s) still fail',
                        ', '.join(bad[:6]) + '. These are the next tool fixes to look at.',
                        'python3 benchmarks/traps/run.py --verbose'))
    agent = picks.get('agent', {}).get('recommended')
    if not sw['servers']:
        out.append((2, 'Start a local model server to measure the model suites',
                    'No model server answers on the usual ports (8080, 1234, 11434, 8888), so ask, '
                    'traps-model and ui cannot run.', 'scripts/local-sidekick.sh setup  (or start LM Studio, Ollama or mlx_lm.server on loopback)'))
    elif agent and not any(agent.split('/')[-1].lower() in m.lower() for m in served):
        out.append((5, f'Serve the model this memory size suits for UI agents: {agent}',
                    f'{hw["ram_gb"]} GB of memory fits it; the server now lists: ' + ', '.join(served[:3]),
                    f'python3 benchmarks/record.py ui --model <served id> --repeat 2 --runtime "<flags>"'))
    note = picks.get('agent', {}).get('note')
    if note:
        out.append((6, 'UI agents will use the smaller text model', note, ''))
    ui = latest.get('ui')
    if not ui and sw['drivers'].get('agent-browser'):
        out.append((3, 'Run the UI suite: real web and app tasks scored on saved state',
                    'agent-browser is installed but no UI run is saved.', 'python3 benchmarks/ui/run.py --driver web'))
    if ui:
        cfg = ui.get('config') or {}
        secs, model = ui.get('seconds') or 0, ui.get('model_seconds')
        if model and secs and model / secs > 0.7:
            out.append((4, 'UI runs are mostly waiting on the model',
                        f'{model:.0f} of {secs:.0f} s went to model replies in the last UI run.',
                        'Try a smaller or faster-quantized agent model, then compare with record.py compare --suite ui'))
        if ui.get('repeat', 1) < 2:
            out.append((5, 'Run the UI suite twice before trusting a verdict',
                        'The last UI run used one repeat; one run cannot tell a flaky task from a broken one.',
                        f"python3 benchmarks/record.py ui --model {ui.get('model', '<id>')} --repeat 2 --runtime \"{cfg.get('runtime', '<flags>')}\""))
        bad = failing(ui)
        if bad:
            out.append((4, f'{len(bad)} UI task(s) fail', ', '.join(bad[:5]), 'python3 benchmarks/ui/run.py --only "<task name>"'))
    for name, what in DRIVERS.items():
        if not sw['drivers'][name] and name in ('agent-browser', 'ffmpeg') and hw['apple_silicon']:
            out.append((6, f'Install {name} for {what}', f'{name} is not found on this machine.',
                        'agentic-tools install --profile browser' if name == 'agent-browser' else 'brew install ffmpeg'))
    today = datetime.date.today()
    for suite, row in latest.items():
        try:
            age = (today - datetime.date.fromisoformat(row['date'])).days
        except (KeyError, ValueError):
            continue
        if age > STALE_DAYS or (commit and row.get('commit') and row['commit'] != commit and age > 1):
            out.append((7, f'Rerun {suite}: the saved result may be out of date',
                        f'Last run {row["date"]} on commit {row.get("commit")}; this checkout is {commit}.',
                        f'python3 benchmarks/record.py {suite}'))
    if hw['free_disk_gb'] < 40 and hw['apple_silicon']:
        out.append((6, 'Free some disk before downloading more models',
                    f'{hw["free_disk_gb"]} GB free; an agent model takes about 20 GB.', ''))
    out.sort(key=lambda s: s[0])
    return [{'title': t, 'because': b, 'command': c} for _, t, b, c in out]


def collect():
    hw, sw, latest = hardware(), software(), history()
    picks, commit = roster_picks(hw['ram_gb']), head()
    return {'written': datetime.datetime.now().astimezone().isoformat(timespec='seconds'), 'commit': commit,
            'machine': hw, 'software': sw, 'models_for_this_memory': {k: v.get('recommended') for k, v in picks.items()},
            'results': {s: {k: r.get(k) for k in ('date', 'commit', 'passed', 'total', 'score_tokens', 'seconds',
                                                   'model_seconds', 'model', 'repeat', 'regressions')}
                        for s, r in latest.items()},
            'failing': {s: failing(r) for s, r in latest.items()},
            'suggestions': suggest(hw, sw, latest, picks, commit)}


def page(data):
    e = html.escape
    hw, sw = data['machine'], data['software']
    rows = ''.join(
        f"<tr><td>{e(s)}</td><td>{e(str(r.get('passed')))} / {e(str(r.get('total')))}</td>"
        f"<td>{e(str(r.get('score_tokens') or ''))}</td><td>{e(str(r.get('seconds') or ''))}</td>"
        f"<td>{e(str(r.get('model') or ''))}</td><td>{e(str(r.get('date')))} · {e(str(r.get('commit')))}</td>"
        f"<td>{e(', '.join(data['failing'].get(s, [])[:4]))}</td></tr>" for s, r in data['results'].items())
    tips = ''.join(f"<li><b>{e(t['title'])}</b><br><span class='why'>{e(t['because'])}</span>"
                   + (f"<pre>{e(t['command'])}</pre>" if t['command'] else '') + '</li>' for t in data['suggestions'])
    drivers = ''.join(f"<li>{'✓' if ok else '–'} {e(n)}: {e(DRIVERS[n])}</li>" for n, ok in sw['drivers'].items())
    servers = ''.join(f"<li>{e(s['label'])} on port {e(s['port'])}: {e(', '.join(s['models'][:4]))}</li>"
                      for s in sw['servers']) or '<li>none answering</li>'
    picks = ''.join(f"<li>{e(k)}: {e(str(v))}</li>" for k, v in data['models_for_this_memory'].items())
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Local setup report</title>
<style>
:root{{color-scheme:light dark}}body{{margin:0;font:15px/1.5 ui-sans-serif,system-ui,-apple-system,sans-serif;background:Canvas;color:CanvasText}}
main{{max-width:64rem;margin:0 auto;padding:1.25rem}}h1{{font-size:1.5rem;margin:.5rem 0}}h2{{font-size:1.15rem;margin:1.6rem 0 .4rem}}
table{{border-collapse:collapse;width:100%}}th,td{{text-align:left;padding:.3rem .5rem;border-bottom:1px solid rgba(127,127,127,.3);vertical-align:top}}
th{{font-size:12px;opacity:.7}}.why{{opacity:.8}}pre{{background:rgba(127,127,127,.12);padding:.4rem .6rem;border-radius:6px;white-space:pre-wrap;margin:.3rem 0 0}}
ol li{{margin:.6rem 0}}.grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(15rem,1fr));gap:1rem}}.muted{{opacity:.7}}
</style></head><body><main>
<h1>Local setup report</h1>
<p class="muted">Written {e(data['written'])} on commit {e(data['commit'])}. Rerun any suite and this page updates; a run in progress shows below.</p>
<div id="bench-live"></div>
<h2>What to change next</h2><ol>{tips or '<li>Nothing to suggest: every suite ran recently and passed.</li>'}</ol>
<h2>Where the setup stands</h2>
<table><tr><th>Suite</th><th>Passed</th><th>Tokens</th><th>Seconds</th><th>Model</th><th>Run</th><th>Failing</th></tr>{rows or '<tr><td colspan=7>No saved runs yet.</td></tr>'}</table>
<h2>This machine</h2><div class="grid">
<div><b>Hardware</b><ul><li>{e(hw['chip'])} ({e(hw['arch'])}, {e(str(hw['cores']))} cores)</li><li>{e(str(hw['ram_gb']))} GB memory</li>
<li>{e(str(hw['free_disk_gb']))} GB free disk</li><li>{e(hw['os'])}, Python {e(hw['python'])}</li></ul></div>
<div><b>Models this memory suits</b><ul>{picks}</ul><b>Model servers</b><ul>{servers}</ul></div>
<div><b>UI drivers and tools</b><ul>{drivers}</ul></div></div>
</main><script src="live/panel.js" data-bench-live></script></body></html>
"""


def write(data=None):
    data = data or collect()
    HISTORY.mkdir(parents=True, exist_ok=True)
    (HISTORY / 'report.json').write_text(json.dumps(data, indent=1))
    out = HISTORY / 'report.html'
    out.write_text(page(data))
    return out, data


def guidance(out, data, top=3):
    """What the calling agent should tell the user after a run."""
    try:
        shown = out.relative_to(ROOT)
    except ValueError:
        shown = out
    lines = [f'report: {shown}',
             f'agent: point the user to {shown} (macOS: open {shown}) and summarise these suggestions:']
    for i, t in enumerate(data['suggestions'][:top], 1):
        lines.append(f'  {i}. {t["title"]}: {t["because"]}' + (f' [{t["command"]}]' if t['command'] else ''))
    if not data['suggestions']:
        lines.append('  nothing to suggest: every suite ran recently and passed.')
    return '\n'.join(lines)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--json', action='store_true')
    a = ap.parse_args()
    out, data = write()
    print(json.dumps(data, indent=1) if a.json else guidance(out, data))
    return 0


if __name__ == '__main__':
    sys.exit(main())
