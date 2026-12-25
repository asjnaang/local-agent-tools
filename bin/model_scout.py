#!/usr/bin/env python3
"""Look through the Hugging Face top models for ones that could beat the local picks on this machine.

Stdlib only. It reads this machine's memory, chip and GPU, reads a model list (the Hugging Face
API, or a file an agent saved with its web tool), drops what cannot help (wrong job, too big, no
local format, base weights), and keeps a seen-ledger so a later run only shows what is new or
changed since the last look. It never downloads a model and never sends anything about this
machine anywhere: the only request is a public model list.

    agentic-scout hardware
    agentic-scout scan [--sort trending|downloads|likes] [--limit 50] [--library auto|any|mlx|gguf] [--input FILE]
    agentic-scout mark ORG/NAME --verdict benchmark|rejected|watch|tried --note TEXT
    agentic-scout import FILE          # ids already tried elsewhere count as seen
    agentic-scout seen
"""

from __future__ import annotations  # macOS ships Python 3.9

import argparse
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
API = 'https://huggingface.co/api/models'
SORTS = {'trending': 'trendingScore', 'downloads': 'downloads', 'likes': 'likes'}
EXPAND = ('pipeline_tag', 'tags', 'lastModified', 'createdAt', 'safetensors', 'gguf', 'downloads', 'likes',
          'library_name', 'config')
# The Hugging Face library filter that matches what this machine runs best: on a Mac the MLX list,
# on a CPU-only box the GGUF list; a box with its own GPU card runs both and safetensors, so no filter.
LIBRARIES = ('auto', 'any', 'mlx', 'gguf')
# The jobs local agents do, by Hugging Face pipeline tag.
JOBS = {
    'text-generation': ['agent', 'text', 'judge'],
    'image-text-to-text': ['agent', 'vision', 'judge'],
    'any-to-any': ['agent', 'vision'],
    'video-text-to-text': ['video'],
    'text-to-speech': ['narrate'],               # voice-over for demo videos
    'automatic-speech-recognition': ['transcribe'],
    'text-classification': ['decide'],
    'zero-shot-classification': ['decide'],
    'token-classification': ['decide'],
}
ID = re.compile(r'(?<![\w./-])([A-Za-z0-9][\w-]{0,95}/[A-Za-z0-9][\w.-]{0,95}[\w])(?![\w/])')
HUB_URL = re.compile(r'https?://(?:www\.)?huggingface\.co/(?:models/)?')
PARAMS = re.compile(r'(?<![\w.])(\d+(?:\.\d+)?)\s*[bB](?![a-zA-Z])')
ACTIVE = re.compile(r'[-_]A(\d+(?:\.\d+)?)B\b', re.I)
BITS = re.compile(r'(?:(\d)[-_]?bit|\bQ(\d)_|\bIQ(\d)|\b[A-Z]*FP(\d)\b|\bint(\d)\b)', re.I)
BASE = re.compile(r'[-_]base\b', re.I)
# Builds with the refusal training removed: not for an agent that clicks, types and runs commands.
UNSAFE = re.compile(r'abliterat|uncensor|unbound|unfilter|jailbr', re.I)
DISTILL = re.compile(r'distill', re.I)


# ---------------------------------------------------------------- this machine

def _run(cmd):
    try:
        out = subprocess.run(cmd, capture_output=True, text=True, timeout=5)
        return out.stdout.strip() if out.returncode == 0 else ''
    except (OSError, subprocess.TimeoutExpired):
        return ''


def ram_gb():
    raw = _run(['sysctl', '-n', 'hw.memsize'])
    if raw.isdigit():
        return round(int(raw) / 1024 ** 3)
    try:
        return round(os.sysconf('SC_PAGE_SIZE') * os.sysconf('SC_PHYS_PAGES') / 1024 ** 3)
    except (OSError, ValueError, AttributeError):
        return 0


def gpus():
    """[(name, GB)] for NVIDIA cards; Apple GPUs share system memory and are not listed here."""
    raw = _run(['nvidia-smi', '--query-gpu=name,memory.total', '--format=csv,noheader,nounits'])
    out = []
    for line in raw.splitlines():
        name, _, mib = line.rpartition(',')
        if mib.strip().isdigit():
            out.append((name.strip(), round(int(mib) / 1024)))
    return out


def chip():
    if sys.platform == 'darwin':
        return _run(['sysctl', '-n', 'machdep.cpu.brand_string']) or platform.machine()
    try:
        for line in Path('/proc/cpuinfo').read_text().splitlines():
            if line.lower().startswith('model name'):
                return line.split(':', 1)[1].strip()
    except OSError:
        pass
    return platform.machine()


def hardware(disk_path=None):
    """Only what decides fit: no host name, user name or paths."""
    ram, cards = ram_gb(), gpus()
    apple = sys.platform == 'darwin' and platform.machine() == 'arm64'
    path = Path(disk_path or os.environ.get('HF_HOME') or Path.home())
    try:
        free = round(shutil.disk_usage(path if path.exists() else Path.home()).free / 1024 ** 3)
    except OSError:
        free = None
    return {'os': platform.system(), 'arch': platform.machine(), 'chip': chip(), 'ram_gb': ram,
            'unified_memory': apple, 'gpus': [{'name': n, 'gb': gb} for n, gb in cards],
            'free_disk_gb': free, 'formats': formats_for(apple, cards),
            'runtimes': runtimes() if apple else {}}


# MLX servers this machine already has, and the model types each can load. A new model family (a new
# `model_type`) often ships on the hub weeks before stock mlx-lm can load it, and then only oMLX,
# LM Studio or mlx-vlm run it. Looked up on disk only: nothing is imported or run.
MLX_PACKAGES = ('mlx_lm', 'mlx_vlm')


def runtime_roots():
    home = Path.home()
    roots = [Path(p) for p in sys.path if p.endswith('site-packages')]
    for pattern in ('.local/share/agentic-llm/.venv/lib/python*/site-packages',
                    '.local/share/uv/tools/*/lib/python*/site-packages'):
        roots += sorted(home.glob(pattern))
    extra = os.environ.get('MODEL_SCOUT_RUNTIME_DIRS')
    if extra:
        roots += [Path(p) for p in extra.split(os.pathsep) if p]
    return roots


def runtimes(roots=None):
    """{package: {'version', 'model_types'}} for the newest copy of each MLX package found. No paths."""
    found = {}
    for root in roots if roots is not None else runtime_roots():
        for name in MLX_PACKAGES:
            models = Path(root) / name / 'models'
            if not models.is_dir():
                continue
            dist = sorted(Path(root).glob(name.replace('_', '[-_]') + '-*.dist-info'))
            version = dist[-1].name[:-len('.dist-info')].split('-')[1] if dist else '?'
            # mlx-lm keeps one file per model type, mlx-vlm one folder
            types = sorted({f.stem for f in models.glob('*.py')} | {d.name for d in models.iterdir()
                                                                    if (d / '__init__.py').is_file()})
            types = [t for t in types if not t.startswith('_')]
            if name not in found or _ver(version) > _ver(found[name]['version']):
                found[name] = {'version': version, 'model_types': types}
    return found


def _ver(text):
    return tuple(int(x) for x in re.findall(r'\d+', text or '')[:3]) or (0,)


def formats_for(apple, cards):
    """Local weight formats this machine can run, best first."""
    if apple:
        return ['mlx', 'gguf']
    return ['gguf', 'safetensors'] if cards else ['gguf']


def budget_gb(hw, keep_gb=0.0):
    """Memory a model may use. Apple GPUs get about 3/4 of memory by default (2/3 below 36 GB);
    a discrete card gets its own memory; a CPU-only box should leave the rest of RAM to the system."""
    if hw['gpus'] and not hw['unified_memory']:
        room = sum(g['gb'] for g in hw['gpus'])
    elif hw['unified_memory']:
        room = hw['ram_gb'] * (0.75 if hw['ram_gb'] >= 36 else 0.67)
    else:
        room = hw['ram_gb'] * 0.6
    return round(max(room - keep_gb, 0), 1)


# ---------------------------------------------------------------- the model list

def library_for(hw, choice='auto'):
    """The hub library filter to browse: the format this machine runs best, unless asked otherwise."""
    if choice != 'auto':
        return None if choice == 'any' else choice
    if hw.get('unified_memory'):
        return 'mlx'
    return None if hw.get('gpus') else 'gguf'


def fetch(sort='trending', limit=50, timeout=30, library=None):
    query = [('sort', SORTS[sort]), ('direction', '-1'), ('limit', str(limit))] + [('expand[]', e) for e in EXPAND]
    if library:
        query.append(('filter', library))  # the hub ignores library=
    url = API + '?' + urllib.parse.urlencode(query)
    req = urllib.request.Request(url, headers={'User-Agent': 'model-scout'})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode())
    except (urllib.error.URLError, OSError, ValueError) as exc:
        raise SystemExit(f'could not read the model list ({exc}). Save the list with your web tool '
                         f'({url}) or copy the model ids into a text file, then pass --input FILE.')


def read_input(path):
    """The API's JSON, or any text with org/name ids in it (a saved page, a pasted list)."""
    text = Path(path).read_text(errors='replace')
    try:
        data = json.loads(text)
        if isinstance(data, list):
            return [m if isinstance(m, dict) else {'id': str(m)} for m in data]
        if isinstance(data, dict) and isinstance(data.get('models'), list):
            return data['models']
    except ValueError:
        pass
    seen, out = set(), []
    for line in text.splitlines():
        line = re.sub(r'https?://\S+', '', HUB_URL.sub('', line))
        for mid in ID.findall(line):
            if mid.lower() in seen or mid.lower().startswith(('http', 'www.', 'api/')):
                continue
            seen.add(mid.lower())
            model = {'id': mid}
            cells = [c.strip() for c in line.split('|')]
            tag = next((c for c in cells if re.fullmatch(r'[a-z]+(?:-[a-z]+)+', c or '')), None)
            if tag:  # "org/name | pipeline-tag | ..." lines, as an agent's web tool tends to give
                model['pipeline_tag'] = tag
            if re.search(r'\bgguf\b', mid, re.I):
                model['tags'] = ['gguf']
            elif re.search(r'\bmlx\b', mid, re.I):
                model['tags'] = ['mlx']
            out.append(model)
    return out


def tag_library(models, library):
    """Mark every entry of a list read from a library-filtered page as that format: the page names the
    filter once, not on each row, so a plain id list loses it."""
    out = []
    for m in models:
        tags = list(m.get('tags') or [])
        if library not in {t.lower() for t in tags}:
            tags.append(library)
        out.append(dict(m, tags=tags))
    return out


# ---------------------------------------------------------------- one model

def tag_values(model, prefix):
    return [t.split(':', 2)[-1] for t in model.get('tags') or [] if t.startswith(prefix)]


def params_b(model):
    """(total, active) billions: from the repo's own weight count, else from its name."""
    total = None
    for key in ('safetensors', 'gguf'):
        info = model.get(key) or {}
        if isinstance(info.get('total'), (int, float)) and info['total'] > 0:
            total = info['total'] / 1e9
            break
    name = model['id'].split('/')[-1]
    active = ACTIVE.search(name)
    if total is None:
        sizes = [float(x) for x in PARAMS.findall(ACTIVE.sub('', name))]
        total = max(sizes) if sizes else None
    return (round(total, 1) if total else None, float(active.group(1)) if active else None)


def bits(model):
    found = BITS.search(model['id'].split('/')[-1])
    if found:
        return int(next(g for g in found.groups() if g))
    return None


def need_gb(total_b, nbits=4):
    """Weights at nbits plus ~20% for context cache and runtime."""
    if not total_b:
        return None
    return round(total_b * nbits / 8 * 1.2, 1)


def stored_gb(model):
    """Download size of a one-build repo (MLX or safetensors), which is what loads into memory: it counts the
    vision tower, MTP head and lookup tables that a parameter count in the name leaves out. GGUF repos hold
    many quants in one repo, so their total says nothing about one build."""
    size = (model.get('safetensors') or {}).get('totalFileSize') or model.get('usedStorage')  # older saved lists
    if not isinstance(size, (int, float)) or size <= 0 or 'gguf' in formats(model):
        return None
    return round(size / 1e9, 1)


def formats(model):
    tags = {t.lower() for t in model.get('tags') or []}
    lib = (model.get('library_name') or '').lower()
    out = [f for f in ('mlx', 'gguf') if f in tags or lib == f]
    if 'safetensors' in tags and not out:
        out.append('safetensors')
    return out


SIZE_CUT = re.compile(r'^(.*?(?<![\w.])\d+(?:\.\d+)?b(?:[-_]a\d+(?:\.\d+)?b)?)(?![a-z])')


def family_key(mid):
    """Short name with org, quant and format words removed, so a quant matches its base. A name with a size
    (`35B`, `35B-A3B`) ends there: what follows is how it was packed (`-oQ4e-mtp`, `-MLX-4bit`,
    `-LookAtMyQuant-14.7GB`), not another model. A tune that puts its name first (`Swift-Qwen4-35B-A3B`) stays apart."""
    name = mid.split('/')[-1].lower().split(':')[0]
    cut = SIZE_CUT.match(name)
    if cut:
        return re.sub(r'[^a-z0-9]', '', cut.group(1))
    name = re.sub(r'[-_.](gguf|mlx|awq|gptq|gsq|ud|fp8|nvfp4|mxfp\d|int\d|\d-?bit|q\d[\w]*|iq\d[\w]*|bf16|fp16|optiq|dwq|oq\d[\w.]*|mtp|ngram)\b.*$', '', name)
    return re.sub(r'[^a-z0-9]', '', name)


def runtime_note(model, hw, own):
    """Can an MLX server already on this machine load this build? None when it can't be told."""
    kind = ((model.get('config') or {}).get('model_type') or '') if isinstance(model.get('config'), dict) else ''
    have = hw.get('runtimes') or {}
    if 'mlx' not in own or not kind or not have:
        return None
    ready = [f"{name.replace('_', '-')} {info['version']}" for name, info in sorted(have.items())
             if kind in info.get('model_types', [])]
    if ready:
        return None
    names = ', '.join(f"{name.replace('_', '-')} {info['version']}" for name, info in sorted(have.items()))
    return (f'{names} cannot load model type {kind} yet: needs a newer MLX runtime (check the card for which one) '
            'before it can be benchmarked')


def format_rank(row, local_formats):
    """0 for this machine's best format, 1 for the next, 9 when it has none this machine runs."""
    ranks = [local_formats.index(f) for f in row.get('own_formats') or [] if f in local_formats]
    return min(ranks) if ranks else 9


def assess(model, hw, budget, local_formats, quants):
    mid = model['id']
    job = JOBS.get(model.get('pipeline_tag') or '', None)
    total, active = params_b(model)
    own = formats(model)
    quant_of = tag_values(model, 'base_model:quantized:')
    nbits = bits(model) or 4
    stored = stored_gb(model)
    need = round(stored * 1.2, 1) if stored and (quant_of or own) else need_gb(total, nbits if quant_of or own else 4)
    local = [f for f in own + quants.get(family_key(mid), []) if f in local_formats]
    row = {'id': mid, 'job': job, 'params_b': total, 'active_b': active, 'need_gb': need, 'disk_gb': stored,
           'formats': sorted(set(own + quants.get(family_key(mid), []))), 'own_formats': own,
           'quant_of': quant_of[:1], 'last_modified': model.get('lastModified'), 'downloads': model.get('downloads'),
           'likes': model.get('likes')}
    if model.get('pipeline_tag') and job is None:
        return row | {'verdict': 'skip', 'why': f"{model['pipeline_tag']} is not a job local agents run here"}
    if UNSAFE.search(mid):
        return row | {'verdict': 'skip', 'why': 'refusal training removed: not for an agent that acts on a machine'}
    if BASE.search(mid.split('/')[-1]) or 'base' in {t.lower() for t in model.get('tags') or []}:
        return row | {'verdict': 'skip', 'why': 'base weights: not tuned to follow instructions; wait for the instruct model'}
    if need is not None and need > budget:
        return row | {'verdict': 'skip', 'why': f'needs about {need} GB; this machine gives a model about {budget} GB'}
    if not local:
        return row | {'verdict': 'watch', 'why': 'no ' + ' or '.join(local_formats) + " build in this list: check the card's quantizations"}
    if need is None:
        return row | {'verdict': 'watch', 'why': 'size unknown: read the card for its size before anything else'}
    why = 'fits' if need <= budget * 0.8 else 'fits, but leaves little room for a second model'
    if job is None:
        why += '; job unknown: read the card'
    if DISTILL.search(mid):
        why += '; says it is distilled from another model: check who made it and from what'
    if 'custom_code' in {t.lower() for t in model.get('tags') or []}:
        why += '; runs code from the repo when it loads (trust remote code): read that code first'
    blocked = runtime_note(model, hw, own)
    if blocked:
        return row | {'verdict': 'watch', 'why': blocked}
    return row | {'verdict': 'benchmark', 'why': why}


# ---------------------------------------------------------------- what was already looked at

def state_dir():
    try:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        from agentic_usage import state_dir as notes
        return notes() / 'model-scout'
    except Exception:  # noqa: BLE001 - runtime copies may not ship agentic_usage
        return Path(os.environ.get('AGENTIC_STATE_DIR') or Path.home() / 'local-agent-tools-notes').expanduser() / 'model-scout'


def ledger_path():
    return Path(os.environ.get('MODEL_SCOUT_LEDGER') or state_dir() / 'seen.json')


def load_ledger(path=None):
    path = Path(path or ledger_path())
    try:
        data = json.loads(path.read_text())
        return data if isinstance(data.get('models'), dict) else {'models': {}, 'runs': []}
    except (OSError, ValueError, AttributeError):
        return {'models': {}, 'runs': []}


def save_ledger(data, path=None):
    path = Path(path or ledger_path())
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix('.tmp')
    tmp.write_text(json.dumps(data, indent=1, sort_keys=True) + '\n')
    tmp.replace(path)
    return path


def now():
    return datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')


def id_format(mid):
    """The weight format an id names (`...-GGUF:Q4_K_M`, `mlx-community/...`), or None."""
    low = mid.lower()
    if 'gguf' in low:
        return 'gguf'
    if 'mlx' in low or 'optiq' in low:
        return 'mlx'
    return None


def benchmarked_keys(history=None):
    """Models this checkout already benchmarked (temp/benchmarks/*.jsonl) count as seen:
    {family: formats it was run in}."""
    root = Path(history or os.environ.get('AGENTIC_BENCH_DIR') or ROOT / 'temp/benchmarks')
    keys = {}
    for path in root.glob('*.jsonl') if root.is_dir() else []:
        for line in path.read_text(errors='replace').splitlines():
            try:
                model = json.loads(line).get('model')
            except ValueError:
                continue
            if isinstance(model, str) and model:
                keys.setdefault(family_key(model), set()).add(id_format(model))
    return keys


def roster_ids(path=None):
    candidates = [Path(path)] if path else [Path(__file__).with_name('llm-roster.json'),
                                             ROOT / 'skills/local-agent-tools/references/llm-roster.json']
    for p in candidates:
        try:
            return {m['hf_id']: m.get('role') or 'text' for m in json.loads(p.read_text())['models']}
        except (OSError, ValueError, KeyError, TypeError):
            continue
    return {}


PERSON = ('tried', 'rejected', 'benchmarked')


def unchanged(old, last_modified):
    """Seen at this revision. An entry with no revision (imported, marked by hand) covers every
    revision up to the day it was written."""
    if not old:
        return False
    if old.get('last_modified'):
        return old['last_modified'] == last_modified
    return not last_modified or last_modified[:19] <= (old.get('last_seen') or '')[:19]


def scan(models, hw, ledger, keep_gb=0.0, show_all=False, roster=None, history=None, library=None):
    budget = budget_gb(hw, keep_gb)
    local_formats = hw['formats']
    quants = {}
    for m in models:  # a quant in the same list makes its base runnable here
        if not isinstance(m, dict) or not m.get('id'):
            continue
        for base in tag_values(m, 'base_model:quantized:'):
            quants.setdefault(family_key(base), []).extend(formats(m) or ['safetensors'])
        if formats(m) and not UNSAFE.search(m['id']):
            quants.setdefault(family_key(m['id']), []).extend(formats(m))
    roster = roster if roster is not None else roster_ids()
    in_roster = {family_key(r) for r in roster}
    done = benchmarked_keys(history)
    tried = {family_key(mid): e['verdict'] for mid, e in ledger['models'].items()
             if e.get('verdict') in PERSON}
    rows, hidden = [], 0
    for m in models:
        if not isinstance(m, dict) or not m.get('id'):
            continue
        row = assess(m, hw, budget, local_formats, quants)
        base = tag_values(m, 'base_model:quantized:')
        key = family_key(base[0] if base else m['id'])
        old = ledger['models'].get(m['id'])
        if key in in_roster:
            row['note'] = 'already a local pick'
        elif key in done:
            ran = sorted(f.upper() for f in done[key] if f)
            other = [f for f in row['own_formats'] if f in local_formats and f not in done[key]]
            row['note'] = 'already benchmarked here'
            if other and ran:
                # a format the runs never used: say what it can and cannot change
                row['note'] += (f" as {' and '.join(ran)} only; this {other[0].upper()} build changes speed and memory, "
                                'rarely which cases pass: run it only if the other build lost on speed, memory or a '
                                'runtime fault')
        elif key in tried and not old:
            row['note'] = 'another build of this model was already ' + tried[key]
        if unchanged(old, row['last_modified']) and not show_all:
            hidden += 1
            continue
        if old:
            row['note'] = (row.get('note', '') + '; ' if row.get('note') else '') + 'changed since last look'
            row['earlier'] = {k: old[k] for k in ('verdict', 'note') if old.get(k)}
        if (key in in_roster or key in done or key in tried) and row['verdict'] == 'benchmark' and not old:
            row['verdict'] = 'known'
        rows.append(row)
    order = {'benchmark': 0, 'watch': 1, 'known': 2, 'skip': 3}
    rows.sort(key=lambda r: (order[r['verdict']], format_rank(r, local_formats), -(r.get('downloads') or 0)))
    return {'hardware': hw, 'budget_gb': budget, 'checked': len(rows) + hidden, 'hidden_seen': hidden,
            'library': library, 'rows': rows}


def remember(ledger, result, source):
    stamp = now()
    for row in result['rows']:
        old = ledger['models'].get(row['id'], {})
        if old.get('verdict') in PERSON and unchanged(old, row['last_modified']):
            continue  # a person's verdict outranks the scout's
        ledger['models'][row['id']] = {'first_seen': old.get('first_seen', stamp), 'last_seen': stamp,
                                       'last_modified': row['last_modified'], 'verdict': row['verdict'],
                                       'note': row['why']}
    ledger.setdefault('runs', []).append({'at': stamp, 'source': source, 'checked': result['checked'],
                                          'new': len(result['rows'])})
    ledger['runs'] = ledger['runs'][-50:]
    return ledger


def text_report(result):
    hw = result['hardware']
    gpu = ', '.join(f"{g['name']} {g['gb']} GB" for g in hw['gpus']) or ('shared with the CPU' if hw['unified_memory'] else 'none')
    runs = ', '.join(f"{n.replace('_', '-')} {i['version']}" for n, i in sorted((hw.get('runtimes') or {}).items()))
    lines = [f"{hw['chip']} · {hw['ram_gb']} GB memory · GPU: {gpu} · a model gets about {result['budget_gb']} GB",
             f"Builds this machine runs best: {' then '.join(f.upper() for f in hw['formats'])}"
             + (f" · MLX servers here: {runs}" if runs else '')
             + (f" · list read: {result['library'].upper()} only" if result.get('library') else ''),
             f"Looked at {result['checked']}; {result['hidden_seen']} unchanged since the last look are hidden.", '']
    for verdict, title in (('benchmark', 'Worth a benchmark run'), ('watch', 'Watch: size or local build not known yet'),
                           ('known', 'Already a pick or already benchmarked'), ('skip', 'Not for this machine or job')):
        rows = [r for r in result['rows'] if r['verdict'] == verdict]
        if not rows:
            continue
        groups = {}
        for r in rows:  # one line per model: its other builds ride along
            groups.setdefault((family_key(r['id']), r['why']), []).append(r)
        lines.append(f'{title} ({len(rows)})')
        for (_, _), members in groups.items():
            # the build to try first: this machine's best format, then the most used
            r = min(members, key=lambda x: (format_rank(x, hw['formats']), -(x.get('downloads') or 0), len(x['id'])))
            size = f"{r['params_b']}B" + (f"-A{r['active_b']}B" if r['active_b'] else '') if r['params_b'] else '?B'
            if r.get('disk_gb'):
                size += f", {r['disk_gb']} GB download"
            fmt = '/'.join(f.upper() for f in r.get('own_formats') or []) or 'weights'
            extra = f" [{r['note']}]" if r.get('note') else ''
            more = f" (+{len(members) - 1} other builds)" if len(members) > 1 else ''
            lines.append(f"- {r['id']} ({fmt}){more} · {size} · {'/'.join(r['job'] or ['?'])} · {r['why']}{extra}")
        lines.append('')
    if any(r['verdict'] == 'benchmark' for r in result['rows']):
        lines.append('Next: run the same suites as the current pick on each candidate '
                     '(benchmarks/record.py), then agentic-scout mark ID --verdict benchmarked|rejected.')
    return '\n'.join(lines).rstrip() + '\n'


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    ap.add_argument('--ledger', help='seen-ledger path (default: the local notes folder)')
    sub = ap.add_subparsers(dest='cmd', required=True)
    sub.add_parser('hardware')
    s = sub.add_parser('scan')
    s.add_argument('--sort', choices=sorted(SORTS), default='trending')
    s.add_argument('--limit', type=int, default=50)
    s.add_argument('--library', choices=LIBRARIES, default='auto',
                   help='which hub list to read: auto = the format this machine runs best (MLX on Apple silicon, '
                        'GGUF on a CPU-only box, all on a machine with its own GPU card)')
    s.add_argument('--input', help='a saved model list (API JSON, a page or plain ids) instead of the network; '
                   'with --library mlx or gguf, every row counts as that format (a page saved from that filter)')
    s.add_argument('--keep-gb', type=float, default=0.0, help='memory to keep for another model, e.g. the eyes model')
    s.add_argument('--all', action='store_true', help='also show models unchanged since the last look')
    s.add_argument('--no-save', action='store_true')
    s.add_argument('--roster', help='roster JSON with the current picks')
    s.add_argument('--machine', help='hardware JSON from `agentic-scout hardware` run on the machine to plan for')
    s.add_argument('--json', action='store_true')
    m = sub.add_parser('mark')
    m.add_argument('id')
    m.add_argument('--verdict', required=True, choices=['benchmark', 'benchmarked', 'rejected', 'watch', 'tried'])
    m.add_argument('--note', default='')
    i = sub.add_parser('import')
    i.add_argument('file')
    i.add_argument('--verdict', default='tried')
    sub.add_parser('seen')
    a = ap.parse_args(argv)

    if a.cmd == 'hardware':
        print(json.dumps(hardware(), indent=1))
        return 0
    ledger = load_ledger(a.ledger)
    if a.cmd == 'seen':
        print(json.dumps(ledger, indent=1, sort_keys=True))
        return 0
    if a.cmd == 'mark':
        entry = ledger['models'].setdefault(a.id, {'first_seen': now(), 'last_modified': None})
        entry.update(verdict=a.verdict, note=a.note, last_seen=now())
        print(save_ledger(ledger, a.ledger))
        return 0
    if a.cmd == 'import':
        ids = [m['id'] for m in read_input(a.file)]
        for mid in ids:
            entry = ledger['models'].setdefault(mid, {'first_seen': now(), 'last_modified': None})
            entry.update(verdict=entry.get('verdict') if entry.get('verdict') in ('benchmarked', 'rejected') else a.verdict,
                         note=entry.get('note') or 'imported', last_seen=now())
        save_ledger(ledger, a.ledger)
        print(f'{len(ids)} ids marked {a.verdict}')
        return 0
    hw = json.loads(Path(a.machine).read_text()) if a.machine else hardware()
    library = None if a.input else library_for(hw, a.library)
    models = read_input(a.input) if a.input else fetch(a.sort, a.limit, library=library)
    if a.input and a.library in ('mlx', 'gguf'):  # a list saved from the hub's library filter
        models = tag_library(models, a.library)
        library = a.library
    result = scan(models[:a.limit], hw, ledger, a.keep_gb, a.all,
                  roster_ids(a.roster) if a.roster else None, library=library)
    if not a.no_save:
        source = 'file' if a.input else f'hub:{a.sort}' + (f':{library}' if library else '')
        save_ledger(remember(ledger, result, source), a.ledger)
    print(json.dumps(result, indent=1) if a.json else text_report(result), end='' if not a.json else '\n')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
