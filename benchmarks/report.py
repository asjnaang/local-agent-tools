#!/usr/bin/env python3
"""Where this machine's local setup stands, and what to change next: temp/benchmarks/report.html.

    python3 benchmarks/report.py            # write the report and print the top suggestions
    python3 benchmarks/report.py --json     # the same facts and suggestions as JSON

record.py writes it after every run. It reads this machine's hardware (chip, memory, cores, free disk, OS),
which local runtimes, model servers and UI drivers it has, and the latest saved run of each suite under
temp/benchmarks/ (gitignored), then ranks suggestions; each names the measurement or fact behind it and the
command to act on it. The page (benchmarks/report_page/report.html, copied beside report-data.js) also shows
which model does which job, every model's results side by side, whether a measured model can replace the
default, each case's history, and a run in progress live (live/live.js). It names no user, host or home folder,
so it can be shared. Nothing is installed, started or downloaded.
"""
import argparse
import datetime
import json
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys
import time

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT / 'benchmarks'))
from results_dir import results_dir  # noqa: E402
HISTORY = results_dir()
sys.path.insert(0, str(ROOT / 'bin'))
SUITE_ORDER = ('savings', 'efficiency', 'traps', 'search', 'ask', 'traps-model', 'hard', 'ui', 'ui-hard', 'eyes', 'clicks', 'video', 'ui-eyes', 'ui-vscode', 'long')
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


def in_use(servers, measured):
    """The model this machine really runs: the first served one with saved runs. While its server is off, the one the last
    report found; None without either, and the roster's pick for this memory stands in."""
    try:
        last = json.loads((HISTORY / 'report.json').read_text()).get('running')
    except (OSError, ValueError, AttributeError):
        last = None
    return next((m for s in servers for m in s['models'] if m in measured), last if last in measured else None)


def plural(n, word):
    return f'{n} {word}' + ('' if n == 1 else 's')


def failing(row):
    cases = row.get('cases') or {}
    return sorted(n for n, c in cases.items() if not c.get('ok') and not c.get('skipped'))


def skipped(row):
    return sorted(n for n, c in (row.get('cases') or {}).items() if c.get('skipped'))


def rerun(suite):
    """The command that saves a fresh run of SUITE: savings rows come from agentic-checkup, the rest from record.py."""
    return 'agentic-checkup' if suite == 'savings' else f'python3 benchmarks/record.py {suite}'


def checkup_suggestions():
    """What agentic-checkup found about this machine's install (tools, helpers, models for its memory), from
    checkup-latest.json, as (priority, title, because, command): broken installs first, the rest after the runs.
    Findings older than STALE_DAYS are dropped: the install has likely changed since."""
    path = HISTORY / 'checkup-latest.json'
    try:
        if time.time() - path.stat().st_mtime > STALE_DAYS * 86400:
            return []
        found = json.loads(path.read_text()).get('suggestions') or []
    except (OSError, ValueError, AttributeError):
        return []
    rank = {'fix': -1, 'gain': 4, 'info': 6}  # a broken install or run explains everything after it
    return [(rank.get(x.get('level'), 6), x['title'], ' '.join(t for t in (x.get('why'), x.get('effect')) if t),
             x.get('do') or '') for x in found if x.get('title')]


def suggest(hw, sw, latest, picks, commit, views=None, running=None):
    """Ranked suggestions: (priority, title, because, command). Lower priority comes first."""
    out = []
    served = [m for s in sw['servers'] for m in s['models']]
    if not latest:
        out.append((0, 'Run the tool checks to see where this setup stands',
                    'No benchmark has been saved on this machine yet.',
                    'agentic-checkup   (or: python3 benchmarks/checkup.py)'))
    for suite, row in latest.items():
        regs = row.get('regressions') or []
        cases = (views or {}).get(suite, {}).get('cases')
        if cases is not None:  # same three kinds the page shows: got worse, unsteady, not passed yet
            kinds = {k: [c for c in cases if c['state'] == k] for k in ('worse', 'flaky', 'never')}
        else:  # no case view: fall back to what record.py wrote on the row
            names = [r.split(': fails')[0] for r in regs]
            kinds = {'worse': [] if all('no earlier pass' in r for r in regs) else [{'name': n} for n in names],
                     'flaky': [], 'never': [{'name': n} for n in names] if all('no earlier pass' in r for r in regs) else []}
        if not any(kinds.values()):
            continue
        name = SUITE_INFO.get(suite, (suite,))[0]
        kind = next(k for k in ('worse', 'flaky', 'never') if kinds[k])
        group = kinds[kind]
        names = ['\u201c' + c['name'] + '\u201d' for c in group]
        listed = ', '.join(names[:3]) + (f' and {len(names) - 3} more' if len(names) > 3 else '')
        n, them = len(group), ('it' if len(group) == 1 else 'them')
        rest = sum(len(v) for k, v in kinds.items() if k != kind)
        if kind == 'worse':
            title = f'{name}: {plural(n, "case")} got worse in the last run'
            because = f'Passed before, {"miss" if n > 1 else "misses"} every try now: {listed}.'
        elif kind == 'flaky':
            title = f'{name}: {plural(n, "unsteady case")}'
            because = f'{listed}: some tries pass and some miss, so one run cannot tell a loss from chance. Rerun {them} to see.'
        else:
            title = f'{name}: {plural(n, "case")} not passed yet'
            because = (f'This model has not passed {listed} in any saved run.'
                       if SUITE_INFO.get(suite, ('', '', ''))[2] == 'model' else
                       f'No saved run has passed {listed}.' + (' A missing or wrong helper is the usual cause: '
                                                                 'see the Add suggestions.' if suite == 'savings' else ''))
        if rest:
            because += f' {plural(rest, "other case")} also {"fails" if rest == 1 else "fail"}.'
        out.append((1, title, because +
                    (' The Cases tab shows what the model did on each.' if SUITE_INFO.get(suite, ('', '', ''))[2] == 'model' else ''),
                    'python3 benchmarks/ui/run.py ' + ' '.join('--only "' + c['name'] + '"' for c in group[:3]) if suite == 'ui' else
                    rerun(suite) if suite == 'savings' else f'python3 benchmarks/record.py show --suite {suite}'))
    for suite in ('savings', 'efficiency', 'traps'):
        if suite not in latest and latest:
            out.append((2, f'Run the {suite} suite', 'It has no saved run here, so its tools are unmeasured.',
                        rerun(suite)))
    traps = latest.get('traps')
    if traps:
        miss = skipped(traps)
        if miss:
            web = any(n.startswith('web') for n in miss)
            out.append((3, f'{plural(len(miss), "trap case")} skipped: a tool is missing on this machine',
                        'Skipped: ' + ', '.join(miss[:6]) + ('…' if len(miss) > 6 else '') + '. A skipped case is not measured.',
                        'agentic-tools install --profile browser' if web else 'agentic-ready'))
        bad = failing(traps)
        if bad:
            out.append((4, f'{plural(len(bad), "trap case")} still fail',
                        ', '.join(bad[:6]) + '. These are the next tool fixes to look at.',
                        'python3 benchmarks/traps/run.py --verbose'))
    agent = running or picks.get('agent', {}).get('recommended')
    if not sw['servers'] and agent:  # no agent pick: this memory runs no local model
        out.append((5, 'Start a local model server before the next model suite',
                    'Nothing answered on the usual ports (8080, 1234, 11434, 8888) when this page was written. '
                    'The model suites (cited answers, model traps, UI) need one running. LM Studio, Ollama or mlx_lm.server on loopback work too.',
                    'scripts/local-sidekick.sh setup'))
    elif agent and not any(agent.split('/')[-1].lower() in m.lower() for m in served):
        out.append((5, f'Serve the model this memory size suits for UI agents: {agent}',
                    f'{hw["ram_gb"]} GB of memory fits it; the server now lists: ' + ', '.join(served[:3]),
                    f'python3 benchmarks/record.py ui --model <served id> --repeat 2 --runtime "<flags>"'))
    note = picks.get('agent', {}).get('note')
    if note and not running:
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
                        record_cmd('ui', ui.get('model', '<id>'), {'runtime': cfg.get('runtime'), 'stack': stack_of(ui),
                                                                   'setup': ui.get('setup')})))
        bad = failing(ui)
        if bad and not ui.get('regressions'):  # a regression line already names them
            out.append((4, f'{plural(len(bad), "UI task")} fail', ', '.join(bad[:5]) + '. The Cases tab shows the '
                        'steps and what the agent said on each.', 'python3 benchmarks/ui/run.py ' + ' '.join(f'--only "{b}"' for b in bad[:3])))
    for name, what in DRIVERS.items():
        if not sw['drivers'][name] and (name == 'ffmpeg' or (name == 'agent-browser' and hw['apple_silicon'])):
            out.append((6, f'Install {name} for {what}', f'{name} is not found on this machine.',
                        'agentic-tools install --profile browser' if name == 'agent-browser' else
                        'brew install ffmpeg' if hw['apple_silicon'] else 'install ffmpeg with your package manager'))
    today = datetime.date.today()
    for suite, row in latest.items():
        try:
            age = (today - datetime.date.fromisoformat(row['date'])).days
        except (KeyError, ValueError):
            continue
        if age > STALE_DAYS or (commit and row.get('commit') and row['commit'] != commit and age > 1):
            out.append((7, f'Rerun {suite}: the saved result may be out of date',
                        f'Last run {row["date"]} on commit {row.get("commit")}; this checkout is {commit}.',
                        rerun(suite)))
    if hw['free_disk_gb'] < 40 and hw['apple_silicon']:
        out.append((6, 'Free some disk before downloading more models',
                    f'{hw["free_disk_gb"]} GB free; an agent model takes about 20 GB.', ''))
    seen = {t for _, t, _, _ in out}
    out += [x for x in checkup_suggestions() if x[1] not in seen]
    out.sort(key=lambda s: s[0])
    return [{'title': t, 'because': b, 'command': c} for _, t, b, c in out]


SUITE_INFO = {  # name: (title, what it measures, kind)
    'savings': ('Tokens saved', 'What an agent reads without the tools beside what the tools return, on realistic '
                'tasks (agentic-checkup runs it). A task whose tool output drops a required fact saves nothing.', 'tool'),
    'efficiency': ('Tool output size', 'Tokens our tools hand an agent on fixed fixtures, with every required fact '
                   'kept. Lower is better; a fact lost is a fail.', 'tool'),
    'traps': ('Tool traps', 'Files built to fool a tool: Word, PDF, images, video, logs, code, web pages. The '
              'tool must return the real fact, not the decoy.', 'tool'),
    'search': ('Code search', 'Plain descriptions (this repo\'s own commit subjects and hand-written traps): a '
               'target definition must be in the top results. Without agentic-code search it scores rg.', 'tool'),
    'ask': ('Local model: cited answers', 'The local model answers real repo questions through ask-local; '
            'scored on required facts and citations.', 'model'),
    'traps-model': ('Local model: traps', 'The local model on direct and trap tasks in text, images and video.',
                    'model'),
    'hard': ('Local model: hard questions', 'Seeded questions with one exact answer: joined facts, overriding rules, honest '
             '"unknown", tool choice. The best model still misses some.', 'model'),
    'ui': ('UI agent', 'The local UI agents on web and Mac app tasks, scored on the state the app saved, '
           'never on the model\'s claim.', 'model'),
    'ui-hard': ('UI agent: hard tasks', 'Opening dialogs, short notices, look-alike rows and folders, results from the '
                'command line, and faults the agent must report. The best model still misses some.', 'model'),
    'long': ('Long jobs', 'Unattended code work through agentic-long, scored by tests the model never sees.', 'model'),
    'ui-vscode': ('UI agent: VS Code', 'VS Code tasks in VS Code\'s own web server and a headless browser.',
                  'model'),
    'eyes': ('Eyes: screenshots', 'Drawn screens with one right answer: small text, faint selection, one changed value, counts, look-alike '
             'letters. The best model still misses some.', 'model'),
    'clicks': ('Eyes: where to click', '40 targets asked the way agentic-media look --point asks, half of one group not on the screen. '
               'Strong models pass all; it rejects weak ones.', 'model'),
    'video': ('Eyes: screen recordings', 'Ten short clips through agentic-media watch: order, repeats, short errors, clicks without '
              'effect. The best model still misses some.', 'model'),
    'ui-eyes': ('UI agent with eyes', 'The UI suite with the vision model checking each step.', 'model'),
}
ROLES = (  # job, roster task, commands, suites that measure it
    ('UI agents and cited answers', 'agent', 'agentic-web-agent, agentic-ui-agent, agentic-ask',
     ('ui', 'ui-vscode', 'ask', 'traps-model', 'hard', 'ui-hard', 'long')),
    ('Eyes: screenshot checks and click targets', 'vision', 'agentic-llm eyes, agentic-media look', ('eyes', 'clicks', 'ui-eyes')),
    ('Watching a video clip', 'video', 'agentic-media watch', ('video',)),
    ('Compact, extract, classify, rewrite', 'compact', 'agentic-llm generate, local-llm MCP', ()),
)
SLOWDOWN = 1.25  # record.py --max-slowdown default: a candidate may be at most this much slower
FASTER = 0.85    # and must be at least 15 % faster to count as faster when its facts only match


def rows_of(suite):
    try:
        return [json.loads(line) for line in (HISTORY / f'{suite}.jsonl').read_text().splitlines() if line.strip()]
    except (OSError, ValueError):
        return []


def short(model):
    return (model or '').split('/')[-1]


def case_state(c, repeat):
    if c.get('skipped'):
        return 'skip'
    if c.get('ok'):
        return 'pass'
    return 'flaky' if c.get('passes') else 'fail'


def model_name(value):
    """A model id or local path as a name the page can show: a Hugging Face cache path
    (.../models--org--name/snapshots/<rev>) becomes org/name, another path its last part. No folder survives."""
    if not value:
        return None
    m = re.search(r'models--([^/]+?)--([^/]+)', value)
    if m:
        return f'{m.group(1)}/{m.group(2)}'
    if value.startswith(('/', '~', '.')) or '\\' in value:
        return value.replace('\\', '/').rstrip('/').rsplit('/', 1)[-1] or None
    return value


def short_paths(cmdline):
    """A server command with each file or folder path cut to its last part, so the page names no folder.
    A flag=value word keeps its flag (--model=/a/b.gguf reads --model=b.gguf)."""
    if not cmdline:
        return None
    out = []
    for word in cmdline.split():
        flag, eq, value = word.partition('=') if word.startswith('-') else ('', '', word)
        if '/' in value and '://' not in value:
            value = value.rstrip('/').rsplit('/', 1)[-1] or value
        out.append(flag + eq + value)
    return ' '.join(out)


def stack_of(r):
    """The whole stack a model run tested, from what record.py saved: engine, server command, config file, the
    request bodies sent and the server's own settings. None for a run saved before configs were checked."""
    cfg = r.get('config') or {}
    if not (cfg.get('engine') or cfg.get('recipe') or r.get('sent')):
        return None
    sent, seen = [], set()
    for body in r.get('sent') or []:
        body = {k: v for k, v in body.items() if k != 'model'}
        key = json.dumps(body, sort_keys=True)
        if key not in seen:
            seen.add(key)
            sent.append(body)
    settings = cfg.get('server_settings') or {}
    return {'engine': cfg.get('engine'), 'engine_version': cfg.get('engine_version'), 'build': cfg.get('build'),
            'server': short_paths(cfg.get('server_cmd')), 'recipe': cfg.get('recipe'),
            'recipe_hash': cfg.get('recipe_hash'), 'request': cfg.get('request') or {}, 'sent': sent,
            'context': cfg.get('n_ctx') or settings.get('n_ctx'), 'chat_template': cfg.get('chat_template'),
            'server_settings': settings, 'eyes_model': model_name(cfg.get('eyes_model')),
            'eyes_max_side': cfg.get('eyes_max_side')}


def config_files(model):
    """Names of the config files under benchmarks/models whose model is MODEL (a :quant suffix ignored)."""
    try:
        if str(HERE) not in sys.path:
            sys.path.insert(0, str(HERE))
        import recipe as recipes
        return [p.name for p in sorted(recipes.MODELS.glob('*.json'))
                if recipes._model_matches(recipes.load(p).get('model', ''), model or '')]
    except Exception:  # noqa: BLE001  a report must still come out
        return []


def record_cmd(suite, model, row=None, against=None):
    """The record.py line that repeats ROW's setup: its runtime label, config file and named setup. With no
    config in ROW, the model's only config file is named, since record.py finds it by exact id alone."""
    row = row or {}
    recipe = (row.get('stack') or {}).get('recipe')
    if not recipe:
        files = config_files(model)
        recipe = files[0] if len(files) == 1 else None
    setup = (row.get('setup') or {}).get('name')
    return ' '.join(x for x in (
        f'python3 benchmarks/record.py {suite} --model {model} --repeat 2',
        f'--runtime "{row.get("runtime") or "<flags>"}"',
        f'--recipe benchmarks/models/{recipe}' if recipe else '',
        f'--setup "{setup}"' if setup else '',
        f'--against {against}' if against else '') if x)


def norm_row(i, r):
    cfg = r.get('config') or {}
    repeat = r.get('repeat') or 1
    cases = {}
    for name, c in (r.get('cases') or {}).items():
        cases[name] = {'s': case_state(c, repeat), 'p': c.get('passes'), 't': c.get('tokens'),
                       'sec': c.get('seconds'), 'tier': c.get('tier'), 'kind': c.get('kind')}
    return {'i': i, 'date': r.get('date'), 'commit': r.get('commit'), 'model': r.get('model'),
            'runtime': cfg.get('runtime'), 'prompt': cfg.get('prompt_hash'), 'suite_hash': r.get('suite_hash'),
            'weights': cfg.get('weights'), 'repeat': repeat, 'passed': r.get('passed'), 'total': r.get('total'),
            'seconds': r.get('seconds'), 'model_seconds': r.get('model_seconds'),
            'tokens': r.get('score_tokens'), 'notes': r.get('notes') or '', 'base': r.get('base'),
            'against': r.get('against'), 'regressions': r.get('regressions') or [], 'cases': cases,
            'verified': bool(r.get('verified')), 'unverified': r.get('unverified') or
            ([] if r.get('verified') else ["run before configs were checked: the model's own settings and the "
                                            'server that ran it were not recorded']),
            'answers': os.path.basename(r.get('answers') or ''), 'stack': stack_of(r),
            'setup': {k: (r.get('setup') or {}).get(k) for k in ('id', 'name')} if r.get('setup') else None}


def answer_details(row):
    """Per failing or flaky case of a model row: what the model said or did (first run that missed)."""
    name = row.get('answers')
    if not name:
        return {}
    try:
        runs = json.loads((HISTORY / 'answers' / name).read_text())
    except (OSError, ValueError):
        return {}
    out = {}
    for run in runs if isinstance(runs, list) else []:
        for c in run.get('cases') or []:
            if c.get('ok') or c.get('name') in out:
                continue
            text = c.get('evidence') or c.get('answer') or c.get('skipped') or ''
            detail = {'said': str(text)[:400]}
            for key in ('missing', 'guessed'):
                if c.get(key):
                    detail[key] = [str(x)[:80] for x in c[key]][:5]
            if c.get('steps') is not None:
                detail['steps'] = c['steps']
            out[c['name']] = detail
    for case, v in judged(name).items():
        if case in out:
            out[case]['verdict'] = {k: v.get(k) for k in ('label', 'reason', 'by')}
    return out


def judged(answers_name):
    """Labels from benchmarks/judge.py for one answers file (newest judge file wins); {} when none."""
    stem = answers_name[:-5] if answers_name.endswith('.json') else answers_name
    files = sorted((HISTORY / 'answers').glob(stem + '.judge*.json'), key=lambda p: p.stat().st_mtime)
    try:
        return json.loads(files[-1].read_text()).get('cases') or {} if files else {}
    except (OSError, ValueError):
        return {}


UI_MAX_STEPS = 12


def case_hint(suite, case, detail):
    """A plain reading of a miss, from the facts saved with it; None when they say nothing more."""
    if case['s'] not in ('fail', 'flaky') or not detail:
        return None
    said = detail.get('said') or ''
    if suite.startswith('ui') and (detail.get('steps') or 0) >= UI_MAX_STEPS:
        if 'done claimed' in said:
            return 'The agent said it was done, but the app did not show the expected result.'
        if 'checks not met' in said:
            return 'The agent used all its steps and the app saved nothing; check the task setup before blaming the model.'
        return 'The agent used all its steps without reaching the goal.'
    if detail.get('missing'):
        return 'The answer left out a required fact.'
    return None


def setups(suites):
    """Benchmark versions: runs grouped by the model setup stamped on them (record.py --setup)."""
    out = {}
    for suite, v in suites.items():
        for r in v['rows']:
            sid = (r.get('setup') or {}).get('id') or 'before-versions'
            g = out.setdefault(sid, {'id': sid, 'name': (r.get('setup') or {}).get('name'), 'first': r['date'],
                                     'last': r['date'], 'runs': 0, 'suites': {}, 'models': set()})
            g['runs'] += 1
            g['first'], g['last'] = min(g['first'] or '', r['date'] or ''), max(g['last'] or '', r['date'] or '')
            if r['model']:
                g['models'].add(r['model'])
            g['suites'][suite] = {'passed': r['passed'], 'total': r['total'], 'date': r['date'], 'model': r['model']}
    picks = {}
    for suite in SUITE_ORDER:
        for r in rows_of(suite):
            st = r.get('setup')
            if st and st.get('id') in out:
                picks[st['id']] = {'picks': st.get('picks'), 'roster': st.get('roster')}
    result = []
    for g in out.values():
        g['models'] = sorted(g['models'])
        g.update(picks.get(g['id'], {'picks': None, 'roster': None}))
        result.append(g)
    return sorted(result, key=lambda g: g['last'] or '', reverse=True)


def case_seconds(rows):
    out = {}
    for r in rows[-3:]:
        for name, c in r['cases'].items():
            if c.get('sec'):
                out.setdefault(name, []).append(c['sec'])
    return {n: sorted(v)[len(v) // 2] for n, v in out.items()}


def groups(rows):
    """Model rows grouped by what makes them comparable: model, prompt, suite and runtime."""
    out = {}
    for r in rows:
        if not r['model']:
            continue
        # Old rows carry no prompt hash; their notes are then the only thing that tells two configs apart.
        key = (r['model'], r['prompt'] or ('notes:' + r['notes']), r['suite_hash'] or '-', r['runtime'] or '-')
        g = out.setdefault(key, {'model': r['model'], 'prompt': r['prompt'], 'suite_hash': r['suite_hash'],
                                 'runtime': r['runtime'], 'rows': []})
        g['rows'].append(r['i'])
    res = []
    for g in out.values():
        mine = [rows[i] for i in g['rows']]
        secs = sorted(x['seconds'] for x in mine if x['seconds'] is not None)
        last = mine[-1]
        res.append({**g, 'runs': sum(x['repeat'] for x in mine), 'passed': last['passed'], 'total': last['total'],
                    'best': max((x['passed'] or 0) for x in mine), 'worst': min((x['passed'] or 0) for x in mine),
                    'median_seconds': secs[len(secs) // 2] if secs else None,
                    'spread_seconds': (secs[-1] - secs[0]) if len(secs) > 1 else None,
                    'first': mine[0]['date'], 'last': last['date'], 'notes': last['notes'], 'stack': last['stack']})
    res.sort(key=lambda g: (g['last'] or '', g['rows'][-1]), reverse=True)
    return res


def latest_config(rows):
    """Only the rows of the model's most recent exact configuration (runtime, weights, named setup)."""
    cfg = lambda r: (r['runtime'], r['weights'], (r.get('setup') or {}).get('name'))
    last = cfg(max(rows, key=lambda r: r['i']))
    return sorted((r for r in rows if cfg(r) == last), key=lambda r: r['i'])


def same_tests():
    """{(suite, suite_hash, prompt): (suite_hash, prompt, why)} from same-tests.json beside the saved runs: test versions a person
    compared and found equal for the scores, such as a scorer edit no case reaches. Without an entry other versions never compare."""
    try:
        return {(e['suite'], *e['from']): (*e['to'], e['why']) for e in json.loads((HISTORY / 'same-tests.json').read_text())}
    except (OSError, ValueError, KeyError, TypeError):
        return {}


def verdict(suite, rows, default, candidate, same=None):
    """Can candidate replace default on this suite? Only runs on the same suite and prompt compare."""
    keys = {}
    for r in rows:
        if r['model'] in (default, candidate):
            keys.setdefault((same or {}).get((suite, r['suite_hash'], r['prompt']), (r['suite_hash'], r['prompt']))[:2],
                            {}).setdefault(r['model'], []).append(r)
    matched = [(k, v) for k, v in keys.items() if default in v and candidate in v]
    if not matched:
        return {'suite': suite, 'verdict': 'not comparable', 'tone': 'muted',
                'why': 'No run of both models on the same suite and prompt version.',
                'checks': [], 'next': record_cmd(suite, candidate, against=default)}
    (sh, ph), side = max(matched, key=lambda kv: max(r['i'] for r in kv[1][default] + kv[1][candidate]))
    d, c = latest_config(side[default]), latest_config(side[candidate])
    dl, cl = d[-1], c[-1]
    druns, cruns = sum(r['repeat'] for r in d), sum(r['repeat'] for r in c)
    dsec = sorted(r['seconds'] for r in d if r['seconds'] is not None)
    csec = sorted(r['seconds'] for r in c if r['seconds'] is not None)
    dmed = dsec[len(dsec) // 2] if dsec else None
    cmed = csec[len(csec) // 2] if csec else None
    lost = [n for n, x in dl['cases'].items() if x['s'] == 'pass' and cl['cases'].get(n, {}).get('s') != 'pass']
    gained = [n for n, x in cl['cases'].items() if x['s'] == 'pass' and dl['cases'].get(n, {}).get('s') != 'pass']
    ratio = (cmed / dmed) if (cmed and dmed) else None
    checks = [
        {'ok': druns >= 2 and cruns >= 2, 'label': 'Two or more runs of each side',
         'detail': f'{short(default)}: {druns}, {short(candidate)}: {cruns}'},
        {'ok': not lost, 'label': 'Keeps every case the default passes',
         'detail': ('loses: ' + ', '.join(lost[:4])) if lost else 'none lost'},
        {'ok': (cl['passed'] or 0) >= (dl['passed'] or 0), 'label': 'Passes at least as many cases',
         'detail': f"{cl['passed']}/{cl['total']} beside {dl['passed']}/{dl['total']}"},
        {'ok': ratio is None or ratio <= SLOWDOWN, 'label': f'At most {SLOWDOWN:g}× slower',
         'detail': f'{cmed} s beside {dmed} s' + (f' ({ratio:.2f}×)' if ratio else '')},
    ]
    # A speed win must beat the noise: the gain has to exceed the larger best-to-worst spread of either side,
    # which needs two saved rows per side. One row (its repeats collapsed to a median) shows no spread: no win.
    spread = max(dsec[-1] - dsec[0], csec[-1] - csec[0]) if len(dsec) > 1 and len(csec) > 1 else None
    faster = ratio is not None and ratio <= FASTER and spread is not None and dmed - cmed > spread
    better = bool(gained) or faster
    checks.append({'ok': better, 'label': 'Better on something that counts',
                   'detail': ('passes ' + ', '.join(gained[:3])) if gained else
                   (f'{(1 - ratio) * 100:.0f} % faster' if ratio and ratio < 1 else 'same facts, not faster')
                   + ('' if better or ratio is None or ratio >= 1 else
                      f' (needs {int((1 - FASTER) * 100)} % and more than the {spread:g} s spread)' if spread is not None
                      else ' (needs two saved runs per side to measure the spread)')})
    joined = {same[k][2] for r in d + c if (k := (suite, r['suite_hash'], r['prompt'])) in (same or {})}
    if joined:
        checks.append({'ok': True, 'label': 'Test versions checked as equal', 'detail': '; '.join(sorted(joined))})
    base = {'suite': suite, 'checks': checks, 'suite_hash': sh, 'prompt': ph,
            'default_stack': dl['stack'], 'candidate_stack': cl['stack'],
            'candidate_run': {k: cl[k] for k in ('runtime', 'stack', 'setup', 'verified')},
            'default': {'passed': dl['passed'], 'total': dl['total'], 'seconds': dmed, 'runs': druns},
            'candidate': {'passed': cl['passed'], 'total': cl['total'], 'seconds': cmed, 'runs': cruns}}
    unchecked = [f'{short(m)}: {r["unverified"][0]}' for m, r in ((default, dl), (candidate, cl)) if not r['verified']]
    checks.insert(0, {'ok': not unchecked, 'label': "Both run with their own checked config",
                      'detail': '; '.join(unchecked) if unchecked else 'config files matched the servers and requests'})
    if unchecked:
        return {**base, 'verdict': 'unverified', 'tone': 'warn',
                'why': 'No verdict: a run whose settings were not checked against its model card and its server '
                       'tests the setup, not the model.',
                'next': record_cmd(suite, candidate, cl, default)}
    if not checks[1]['ok']:
        return {**base, 'verdict': 'needs runs', 'tone': 'warn', 'why': 'A verdict needs two runs of each side.',
                'next': record_cmd(suite, candidate, cl)}
    if not (checks[2]['ok'] and checks[3]['ok']):
        n = (cl['passed'] or 0) - (dl['passed'] or 0)
        slow = '' if checks[4]['ok'] else f' It also takes {ratio:.1f}× as long.'
        why = f'Passes {n} more in total, but loses {plural(len(lost), "case")} the default passes.' if n > 0 and lost else \
            'The candidate misses cases the default passes.'
        return {**base, 'verdict': 'keep default', 'tone': 'bad', 'why': why + slow, 'next': ''}
    if not checks[4]['ok']:
        return {**base, 'verdict': 'keep default', 'tone': 'bad', 'why': (f'Passes {len(gained)} more and loses none, but' if gained else 'Same facts, but') + f' takes {ratio:.1f}× as long.', 'next': ''}
    if not better:
        return {**base, 'verdict': 'hold', 'tone': 'warn', 'why': 'Matches the default; nothing it does better '
                'is outside run-to-run noise.', 'next': ''}
    return {**base, 'verdict': 'promote', 'tone': 'good', 'why': 'Keeps every pass, is not slower, and does '
            'better on something.', 'next': ''}


def promotions(suites, default, same=None):
    """Every measured model against the roster default, per model suite, and an overall call."""
    if not default:
        return []
    names = []
    for suite, v in suites.items():
        if v['kind'] == 'model':
            for r in v['rows']:
                if r['model'] and r['model'] != default and r['model'] not in names:
                    names.append(r['model'])
    out = []
    for cand in names:
        per = [verdict(s, v['rows'], default, cand, same) for s, v in suites.items()
               if v['kind'] == 'model' and any(r['model'] == cand for r in v['rows'])]
        # A suite with no checked run of the candidate gets the next command from one that has one, so it repeats
        # the checked config file and setup instead of an old unchecked runtime label.
        checked = next((p['candidate_run'] for p in per if (p.get('candidate_run') or {}).get('verified')
                        and ((p['candidate_run'].get('stack') or {}).get('recipe'))), None)
        for p in per:
            if checked and p.get('next') and '--recipe' not in p['next']:
                p['next'] = record_cmd(p['suite'], cand, checked, default)
        calls = [p['verdict'] for p in per]
        if 'unverified' in calls:
            overall, tone = 'Not decided: settings not checked', 'warn'
        elif 'keep default' in calls:
            overall, tone = 'Keep the default', 'bad'
        elif calls and all(c == 'promote' for c in calls):
            overall, tone = 'Promote', 'good'
        elif 'needs runs' in calls or 'not comparable' in calls:
            overall, tone = 'Not decided: more runs needed', 'warn'
        else:
            overall, tone = 'Hold: no clear win', 'warn'
        out.append({'candidate': cand, 'default': default, 'overall': overall, 'tone': tone, 'suites': per})
    return out


def roles(hw, sw, suites, running=None):
    served = [m for s in sw['servers'] for m in s['models']]
    try:
        import llm_roster
        roster = llm_roster.load_roster()
    except Exception:  # noqa: BLE001
        return []
    info = {m['hf_id']: m for m in roster['models']}
    out = []
    for job, task, commands, measured_by in ROLES:
        try:
            pick = llm_roster.recommend(hw['ram_gb'] or 0, task, roster)
        except Exception:  # noqa: BLE001
            pick = {}
        if running and (not measured_by or any(row['model'] == running for suite in measured_by for row in (suites.get(suite) or {'rows': []})['rows'])):
            pick = {'recommended': running, 'note': 'The model this machine runs now' + (', with its own saved runs.' if measured_by else '. No suite measures this job.')}
        model = pick.get('recommended')
        evidence = []
        for suite in measured_by:
            v = suites.get(suite)
            mine = [r for r in (v['rows'] if v else []) if r['model'] == model]
            others = sorted({r['model'] for r in (v['rows'] if v else []) if r['model'] and r['model'] != model})
            if mine:
                r = mine[-1]
                evidence.append({'suite': suite, 'passed': r['passed'], 'total': r['total'], 'date': r['date'],
                                 'repeat': r['repeat'], 'seconds': r['seconds'], 'others': others})
            else:
                evidence.append({'suite': suite, 'passed': None, 'others': others})
        m = info.get(model) or {}
        out.append({'job': job, 'task': task, 'commands': commands, 'model': model,
                    'served': bool(model) and any(short(model).lower() in x.lower() for x in served),
                    'licence': m.get('license'), 'note': pick.get('note') or m.get('note'),
                    'min_ram_gb': m.get('min_ram_gb'), 'disk_gb': m.get('disk_gb'),
                    'runtime': m.get('mtp_runtime'), 'optional': pick.get('optional_quality'),
                    'evidence': evidence})
    return out


def shown_row(rows, kind, default):
    """The run a suite's status rests on. For a model suite that is the default model's latest run, on an older test version
    too, because a candidate's run says how that candidate did, not where this setup stands."""
    mine = [r for r in rows if r['model'] == default] if kind == 'model' and default else []
    return (mine or rows)[-1]


def why_not_passing(name, runs, kind):
    """Why a case is not fully passing in the last of these runs of one model; None when it passes. One missed try is as likely
    chance as a loss, so a model's case 'got worse' only when it passed before and at least its last two tries all missed."""
    seen = [(r['cases'][name]['s'], r['repeat'] or 1) for r in runs if name in r['cases']]
    if seen[-1][0] not in ('fail', 'flaky'):
        return None
    if seen[-1][0] == 'flaky':
        return 'flaky'
    if not any(s in ('pass', 'flaky') for s, _ in seen):
        return 'never'
    missed = 0
    for s, tries in reversed(seen):
        if s != 'fail':
            break
        missed += tries
    return 'worse' if kind != 'model' or missed > 1 else 'flaky'


def decisions():
    """The owner's own choice of model per job, from decisions.json beside the saved runs; None without a usable one."""
    try:
        d = json.loads((HISTORY / 'decisions.json').read_text())
        jobs = [{k: str(j[k] if k in ('job', 'use') else j.get(k, '')) for k in ('job', 'use', 'why', 'sure')} for j in d['jobs']]
        return {'date': str(d.get('date', '')), 'summary': str(d.get('summary', '')), 'jobs': jobs} if jobs else None
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None


def version(suite, r, same):
    """The suite version of a run; versions checked as equal (same_tests) count as one."""
    return (same or {}).get((suite, r['suite_hash'], r['prompt']), (r['suite_hash'],))[0]


def suite_views(default=None, same=None):
    out = {}
    for suite in SUITE_ORDER:
        raw = rows_of(suite)
        if not raw:
            continue
        title, what, kind = SUITE_INFO.get(suite, (suite, '', 'tool'))
        rows = [norm_row(i, r) for i, r in enumerate(raw)]
        last = shown_row(rows, kind, default)
        order = list(last['cases'])
        details = answer_details(last) if kind == 'model' else {}
        cases = []
        for name in order:
            mine = [r for r in rows if kind != 'model' or r['model'] == last['model']]  # a model suite: this model's runs
            hist = [{'s': r['cases'][name]['s'], 'i': r['i']} for r in mine[-16:] if name in r['cases']]
            c = last['cases'][name]
            ever = any(r['cases'].get(name, {}).get('s') == 'pass' for r in rows
                       if kind != 'model' or r['model'] == last['model'])
            first = min((r['date'] for r in rows if name in r['cases'] and r['date']), default=None)
            cases.append({'name': name, **c, 'hist': hist, 'detail': details.get(name),
                          'never': c['s'] in ('fail', 'flaky') and not ever,
                          'state': why_not_passing(name, [r for r in mine if r['i'] <= last['i']], kind), 'since': first,
                          'hint': case_hint(suite, c, details.get(name))})
        prev = next((r for r in reversed(rows[:last['i']]) if r['model'] == last['model']
                     and version(suite, r, same) == version(suite, last, same)), None)
        out[suite] = {'title': title, 'what': what, 'kind': kind, 'rows': rows, 'cases': cases, 'shown': last['i'],
                      'prev': prev['i'] if prev else None, 'case_seconds': case_seconds(rows),
                      'groups': groups(rows) if kind == 'model' else []}
    return out


def collect():
    hw, sw, latest = hardware(), software(), history()
    picks, commit = roster_picks(hw['ram_gb']), head()
    measured = {r.get('model') for path in HISTORY.glob('*.jsonl') for r in rows_of(path.stem)}
    running = in_use(sw['servers'], measured)
    default = running or (picks.get('agent') or {}).get('recommended')
    same = same_tests()
    suites = suite_views(default, same)
    for suite, v in suites.items():  # advice on a model suite rests on the default's run; candidates go to promotions
        if v['kind'] == 'model' and suite in latest:
            latest[suite] = rows_of(suite)[v['shown']]
    return {'written': datetime.datetime.now().astimezone().isoformat(timespec='seconds'), 'commit': commit,
            'machine': hw, 'software': {**sw, 'about': DRIVERS},
            'models_for_this_memory': {k: v.get('recommended') for k, v in picks.items()},
            'default_agent': default, 'running': running, 'roles': roles(hw, sw, suites, running), 'suites': suites,
            'promotions': promotions(suites, default, same), 'decisions': decisions(), 'setups': setups(suites),
            'failing': {s: failing(r) for s, r in latest.items()},  # model suites: the default's latest run
            'suggestions': suggest(hw, sw, latest, picks, commit, suites, running) + saturated(suites, default, same)}


def saturated(suites, default, same=None):
    """A model suite the default passes in full cannot rank a better model on accuracy, only on speed."""
    out = []
    for suite, v in suites.items():
        if v['kind'] != 'model':
            continue
        now = v['rows'][-1]
        mine = [r for r in v['rows'] if r['model'] == default and version(suite, r, same) == version(suite, now, same)]
        if not mine:
            continue
        last = mine[-1]
        run = [c for c in last['cases'].values() if c['s'] != 'skip']
        if run and all(c['s'] == 'pass' for c in run) and len(run) == len(now['cases']) == last['total']:
            out.append({'title': f"{v['title']}: too easy to tell models apart",
                        'because': f"The default passes all {len(run)} cases, so a better model can only show up as "
                                   'faster here. Add harder cases before trusting this suite to pick a model.',
                        'command': f'python3 benchmarks/record.py show --suite {suite}'})
    return out


PAGE = HERE / 'report_page'


def write(data=None):
    """report.html (the page, copied each time so code updates reach it) beside report-data.js (the facts)."""
    data = data or collect()
    HISTORY.mkdir(parents=True, exist_ok=True)
    text = json.dumps(data, indent=1)
    (HISTORY / 'report.json').write_text(text)
    tmp = HISTORY / f'report-data.js.{os.getpid()}.tmp'
    tmp.write_text('window.BENCH_REPORT = ' + json.dumps(data) + ';\n')
    os.replace(tmp, HISTORY / 'report-data.js')
    out = HISTORY / 'report.html'
    out.write_text((PAGE / 'report.html').read_text())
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
