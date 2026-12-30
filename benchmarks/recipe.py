"""How a model is meant to run, checked against how the server is actually running it.

Every model ships with its own settings: sampling, thinking mode, chat template, context,
speculative decoding, and an engine build new enough to carry the fixes for it. A run on a plain
default config tests the config, not the model. So a model benchmark takes a recipe:

    {"model": "org/name or the served id",
     "engine": "llama.cpp | mlx-lm | mlx-vlm | optiq | omlx | splash | ollama | lmstudio",
     "checked": "YYYY-MM-DD",                  # when the sources below were read
     "sources": ["https://... model card", "https://... engine release or PR"],
     "engine_min": "b8123 or 0.33.0",          # oldest build with the fixes this model needs ("" if none)
     "fixes": ["what each engine fix or open PR changes for this model"],
     "served_ids": ["the id the server lists, e.g. org/name:no-think"],
     "server_flags": ["--jinja", "-c", "65536"],  # flags the launch must carry (checked on the real command line)
     "request": {"temperature": 0.7, "top_p": 0.8, "top_k": 20, "presence_penalty": 1.5,
                 "chat_template_kwargs": {"enable_thinking": false}},  # sent with every request
     "notes": "why these values"}

`probe(url)` reads what is really serving: the listening process's command line, the engine and
its version, and what the server reports about itself (llama.cpp /props). `verify(recipe, launch,
model)` returns the reasons a run cannot count; an empty list means the config is verified.
"""
import datetime
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import urllib.parse
import urllib.request

ENGINES = ('llama.cpp', 'mlx-lm', 'mlx-vlm', 'optiq', 'omlx', 'splash', 'ollama', 'lmstudio')
PACKAGES = {'mlx-lm': 'mlx-lm', 'mlx-vlm': 'mlx-vlm', 'optiq': 'mlx-optiq', 'omlx': 'omlx'}
STALE_DAYS = 30  # engines ship fixes for new models weekly; an older check must be redone
SAMPLING = ('temperature', 'top_p', 'top_k', 'min_p', 'presence_penalty', 'repeat_penalty', 'n_ctx',
            'n_predict', 'reasoning_format', 'reasoning_budget', 'speculative.n_max', 'speculative.n_min')


def engine_of(cmdline):
    """The engine a server command line runs, or None."""
    c = cmdline.lower()
    for engine, pat in (('optiq', r'\boptiq\b'), ('omlx', r'\bomlx\b'), ('mlx-vlm', r'mlx[_-]vlm'),
                        ('mlx-lm', r'mlx[_-]lm'), ('llama.cpp', r'llama-server|llama\.cpp|llama_cpp'),
                        ('ollama', r'\bollama\b'), ('splash', r'\bsplash\b'), ('lmstudio', r'lm ?studio|\blms\b')):
        if re.search(pat, c):
            return engine
    return None


def _run(argv, timeout=5):
    try:
        return subprocess.run(argv, capture_output=True, text=True, timeout=timeout).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ''


def listener(port):
    """(pid, command line) of the process listening on PORT on this machine, or (None, None)."""
    if not shutil.which('lsof'):
        return None, None
    pids = _run(['lsof', '-nP', f'-iTCP:{port}', '-sTCP:LISTEN', '-t']).split()
    if not pids:
        return None, None
    return pids[0], _run(['ps', '-o', 'command=', '-p', pids[0]]) or None


def python_of(cmdline):
    """The Python that runs a server: the first word when it is one, else a console script's shebang."""
    first = cmdline.split()[0] if cmdline else ''
    if re.search(r'python[\d.]*$', first):
        return first
    path = first if os.path.isabs(first) else shutil.which(first or '-')
    try:
        head = Path(path).read_bytes()[:200].decode(errors='replace') if path else ''
    except OSError:
        return None
    m = re.match(r'#!\s*(\S*python[\d.]*)', head)
    return m.group(1) if m else None


def package_version(python, package):
    if not python:
        return None
    out = _run([python, '-c', 'import importlib.metadata as m, sys; print(m.version(sys.argv[1]))', package])
    return out or None


def splash_version(cmdline):
    """The version in the release.json of the Splash folder whose own Python or engine runs the server, else what the
    command that started it answers to --version."""
    for word in re.findall(r'(/.*?/)(?:python/bin/python|engine/splash)', cmdline or ''):
        try:
            return json.loads((Path(word) / 'release.json').read_text()).get('version')
        except (OSError, ValueError):
            continue
    command = re.match(r'(/\S*/splash[\w.-]*) serve\b', cmdline or '')
    try:
        out = subprocess.run([command[1], '--version'], capture_output=True, text=True, timeout=10).stdout if command else ''
    except (OSError, subprocess.SubprocessError):
        out = ''
    return (re.search(r'\d+\.\d+[\w.-]*', out) or [None])[0]


def get_json(url, timeout=3):
    try:
        with urllib.request.urlopen(url, timeout=timeout) as r:
            return json.load(r)
    except (OSError, ValueError):
        return None


def _flat(d, prefix=''):
    out = {}
    for k, v in (d or {}).items():
        if isinstance(v, dict):
            out.update(_flat(v, f'{prefix}{k}.'))
        else:
            out[prefix + k] = v
    return out


def redact(cmdline):
    """Home folder as ~ so a saved command line names no user."""
    home = os.path.expanduser('~')
    return cmdline.replace(home, '~') if cmdline and home not in ('', '/') else cmdline


def probe(url):
    """What is really serving at URL: engine, version, command line and the server's own settings."""
    parts = urllib.parse.urlsplit(url)
    root = f'{parts.scheme}://{parts.netloc}'
    port = parts.port or (443 if parts.scheme == 'https' else 80)
    pid, cmdline = listener(port) if parts.hostname in ('127.0.0.1', 'localhost', '::1') else (None, None)
    if cmdline and 'llm_on_demand.py' in cmdline:  # the front holds the port; the server's command follows --
        cmdline = cmdline.partition(' -- ')[2]
    engine = engine_of(cmdline or '')
    props = get_json(root + '/props') or {}
    if props and not engine:
        engine = 'llama.cpp'  # only llama-server answers /props
    version = props.get('build_info') if engine == 'llama.cpp' else None
    if not version and engine in PACKAGES:
        version = package_version(python_of(cmdline), PACKAGES[engine])
    if engine == 'splash':
        version = splash_version(cmdline)
    settings = _flat(props.get('default_generation_settings') or {})
    server = {k: settings.get(k, settings.get('params.' + k)) for k in SAMPLING}
    template = props.get('chat_template')
    return {'engine': engine, 'version': version, 'cmdline': redact(cmdline),
            'server_settings': {k: v for k, v in server.items() if v is not None},
            'chat_template': hashlib.sha256(template.encode()).hexdigest()[:10] if template else None,
            'model_path': redact(props.get('model_path'))}


def load(path):
    """The recipe at PATH, or raise ValueError naming what is missing."""
    try:
        recipe = json.loads(Path(path).read_text())
    except (OSError, ValueError) as error:
        raise ValueError(f'recipe {path}: {error}') from None
    missing = [k for k in ('model', 'engine', 'checked', 'sources', 'request') if not recipe.get(k)
               and recipe.get(k) != {}]
    if missing:
        raise ValueError(f"recipe {path}: missing {', '.join(missing)}")
    if not isinstance(recipe['request'], dict):
        raise ValueError(f'recipe {path}: request must be an object of request fields')
    return recipe


def _ver(text):
    return tuple(int(n) for n in re.findall(r'\d+', str(text or ''))[:3])


def _model_matches(recipe_model, served):
    a, b = (x.split(':')[0].lower().rstrip('/') for x in (recipe_model, served))
    return a == b or a.endswith('/' + b.split('/')[-1]) or b.endswith('/' + a.split('/')[-1])


def verify(recipe, launch, model, today=None):
    """Reasons this run's config cannot count. [] means verified."""
    if not recipe:
        return ['no recipe: find the model card, the vendor sampling and thinking settings and the engine '
                'fixes for this model, write them to a recipe file and pass --recipe']
    why = []
    today = today or datetime.date.today()
    if not _model_matches(recipe['model'], model):
        why.append(f"recipe is for {recipe['model']}, the run serves {model}")
    if not any(str(s).startswith(('http://', 'https://')) for s in recipe.get('sources') or []):
        why.append('recipe names no source (model card, engine release or PR)')
    try:
        age = (today - datetime.date.fromisoformat(recipe['checked'])).days
        if age > STALE_DAYS:
            why.append(f"recipe was checked {recipe['checked']}, over {STALE_DAYS} days ago: engines and "
                       'templates change, read the card and the engine releases again')
    except ValueError:
        why.append(f"recipe checked date {recipe['checked']!r} is not YYYY-MM-DD")
    if not launch.get('engine'):
        why.append('could not read which engine is serving (no listening process or /props): '
                   'start the server on this machine so its command line can be read')
    elif recipe['engine'] != launch['engine']:
        why.append(f"recipe is for {recipe['engine']}, the server is {launch['engine']}")
    if recipe.get('engine_min'):
        if not launch.get('version'):
            why.append(f"recipe needs {recipe['engine']} {recipe['engine_min']} or newer and the version "
                       'could not be read')
        elif _ver(launch['version']) < _ver(recipe['engine_min']):
            why.append(f"{launch['engine']} {launch['version']} is older than {recipe['engine_min']}, "
                       'the first build with the fixes this model needs')
    flags = recipe.get('server_flags') or []
    if flags:
        words = (launch.get('cmdline') or '').split()
        absent = [f for f in flags if f not in words]
        if not launch.get('cmdline'):
            why.append('could not read the server command line to check its flags')
        elif absent:
            why.append('server was started without ' + ' '.join(absent))
    return why


MODELS = Path(__file__).resolve().parent / 'models'


def find(model, folder=MODELS):
    """(path, recipe) of the one config file whose served ids include MODEL; (None, None) when none does.
    Two matches (say thinking on and off) need --recipe to pick one."""
    hits = []
    for path in sorted(Path(folder).glob('*.json')):
        recipe = load(path)
        ids = [recipe['model'], *recipe.get('served_ids', [])]
        if any(i.lower() == model.lower() for i in ids):
            hits.append((path, recipe))
    if len(hits) > 1:
        raise ValueError(f"{model} has {len(hits)} config files ({', '.join(p.name for p, _ in hits)}): "
                         'pass --recipe to pick one')
    return hits[0] if hits else (None, None)


def fingerprint(recipe):
    return hashlib.sha256(json.dumps(recipe, sort_keys=True).encode()).hexdigest()[:10] if recipe else None


def request_env(recipe, log):
    """Environment that makes bin/llm_client send the recipe's request fields and log every request to LOG."""
    env = {'LOCAL_LLM_REQUEST_LOG': str(log)}
    if recipe and recipe['request']:
        env['LOCAL_LLM_REQUEST'] = json.dumps(recipe['request'], sort_keys=True)
    return env


def sent(log):
    """The distinct request settings a run sent, from the request log (prompts are not logged)."""
    try:
        lines = Path(log).read_text().splitlines()
    except OSError:
        return []
    seen = []
    for line in lines:
        body = json.loads(line)
        if 'failed' in body:  # the outcome of the request above it, not a setting
            continue
        body.pop('messages', None)
        if body not in seen:
            seen.append(body)
    return seen


def failure_faults(log):
    """A reason when most requests the run sent failed (the server rejected them or never answered):
    the run measured the errors, not the model at its config. [] otherwise."""
    try:
        lines = [json.loads(line) for line in Path(log).read_text().splitlines()]
    except OSError:
        return []
    failed = [line['failed'] for line in lines if 'failed' in line]
    total = len(lines) - len(failed)
    if not total or len(failed) * 2 <= total:
        return []
    kinds = sorted(set(failed), key=failed.count, reverse=True)
    return [f'{len(failed)} of {total} requests failed ({", ".join(kinds[:3])}), so the run did not measure '
            'the model at this config']


def request_faults(recipe, requests):
    """Reasons the requests a run sent did not carry the recipe's settings. [] when every one did."""
    if not requests:
        return ['no request reached the model through the shared client, so what was sent is unknown']
    want = _flat((recipe or {}).get('request') or {})
    why = []
    for key, value in want.items():
        got = {repr(_flat(r).get(key)) for r in requests}
        if got != {repr(value)}:
            why.append(f'requests sent {key} = {" or ".join(sorted(got))}, the config says {value!r}')
    return why
