#!/usr/bin/env python3
"""Talk to a local OpenAI-compatible model server safely, and read its replies robustly.

One client for ask-local, the UI agents and anything else that calls a local model:
  - loopback only by default (127.0.0.1, ::1, localhost); a remote URL needs allow_remote=True
    (env LOCAL_LLM_ALLOW_REMOTE=1), because prompts here often carry private files or screens;
  - no proxies and no redirects, so a request can't be forwarded elsewhere;
  - finds running local servers (sidekick/mlx_lm/llama.cpp :8080, LM Studio :1234,
    Ollama :11434, Unsloth Studio :8888) and picks a model by RAM (llm_roster);
  - parses JSON out of chatty replies (<think> blocks, code fences, prose, nested objects)
    without ever executing model output.

CLI: python3 bin/llm_client.py doctor   (servers, models, RAM pick; no prompt is sent)
Standard library only.
"""
import ipaddress
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

KNOWN_PORTS = {8080: 'sidekick / mlx_lm / llama.cpp', 1234: 'LM Studio', 11434: 'Ollama', 8888: 'Unsloth Studio'}

# ---- parsing (pure; never executes text) -------------------------------------------------
_ANSI = re.compile(r'\x1b\[[0-?]*[ -/]*[@-~]')
_THINK = re.compile(r'<think>.*?(?:</think>|$)', re.I | re.S)
_FENCE = re.compile(r'```[a-zA-Z]*\s*\n?|```')


def strip_noise(text):
    """Remove ANSI codes, <think> blocks (closed or cut off) and a BOM."""
    return _THINK.sub('', _ANSI.sub('', text or '')).replace('﻿', '').strip()


def balanced(text, start):
    """The balanced {...} or [...] starting at text[start], honouring JSON strings, or None."""
    opening = text[start]
    closing = '}' if opening == '{' else ']'
    depth, in_string, escape = 0, False, False
    for index in range(start, len(text)):
        char = text[index]
        if in_string:
            if escape:
                escape = False
            elif char == '\\':
                escape = True
            elif char == '"':
                in_string = False
        elif char == '"':
            in_string = True
        elif char == opening:
            depth += 1
        elif char == closing:
            depth -= 1
            if depth == 0:
                return text[start:index + 1]
    return None


def parse_json_reply(text, want=dict):
    """First JSON value of type `want` in a model reply. Raises ValueError if there is none."""
    cleaned = _FENCE.sub('', strip_noise(text))
    try:
        value = json.loads(cleaned)
        if isinstance(value, want):
            return value
    except ValueError:
        pass
    opener = '{' if want is dict else '['
    for match in re.finditer(re.escape(opener), cleaned):
        block = balanced(cleaned, match.start())
        if not block:
            continue
        try:
            value = json.loads(block)
        except ValueError:
            continue
        if isinstance(value, want):
            return value
    raise ValueError(f'no JSON {want.__name__} in reply: {cleaned[:80]!r}')


# ---- transport -------------------------------------------------------------------------
class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        raise urllib.error.HTTPError(args[0].full_url, args[2], 'redirect refused', args[4], None)


_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())


def is_loopback(url):
    host = urllib.parse.urlsplit(url).hostname or ''
    if host == 'localhost':
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def base_url(url=None):
    url = (url or os.environ.get('LOCAL_LLM_URL') or
           f"http://127.0.0.1:{os.environ.get('SIDEKICK_PORT', '8080')}/v1").rstrip('/')
    return url if url.endswith('/v1') else url + '/v1'


def check_endpoint(url, allow_remote=None):
    if allow_remote is None:
        allow_remote = os.environ.get('LOCAL_LLM_ALLOW_REMOTE') == '1'
    parts = urllib.parse.urlsplit(url)
    if parts.scheme not in ('http', 'https') or parts.username or parts.password:
        raise ValueError(f'unsupported model URL: {url}')
    if not is_loopback(url) and not allow_remote:
        raise ValueError(f'refusing non-local model URL {parts.scheme}://{parts.hostname}: prompts may hold '
                         'private files or screens. Set LOCAL_LLM_ALLOW_REMOTE=1 only if you mean to send them.')
    if not is_loopback(url):
        print(f'warning: sending prompts to remote model server {parts.hostname}', file=sys.stderr)


def _request(url, body=None, timeout=300, key=None):
    headers = {'Content-Type': 'application/json'}
    key = key if key is not None else os.environ.get('LOCAL_LLM_KEY')
    if key:
        headers['Authorization'] = 'Bearer ' + key
    data = json.dumps(body).encode() if body is not None else None
    with _OPENER.open(urllib.request.Request(url, data, headers), timeout=timeout) as response:
        return json.load(response)


def with_request(body, extra):
    """BODY with a model's own request settings (sampling, thinking, token budget) in place of the tool's."""
    asked = extra.get('chat_template_kwargs', {})
    kwargs = {**body.get('chat_template_kwargs', {}), **asked}
    for ours, other in (('enable_thinking', 'reasoning_effort'), ('reasoning_effort', 'enable_thinking')):
        if ours in asked and other not in asked:  # one thinking setting, the last one: templates reject both
            kwargs.pop(other, None)
    merged = {**body, **extra, 'chat_template_kwargs': kwargs}
    if not kwargs:
        del merged['chat_template_kwargs']
    if {'enable_thinking', 'reasoning_effort'} & set(asked) and 'enable_thinking' not in extra:
        merged.pop('enable_thinking', None)  # the picture tools set it at the top level
    return merged


def job_request(model, job):
    """The settings MODEL was tested with for JOB ("ask", "ui", "long"), from the roster; {} when it has none."""
    from llm_roster import load_roster
    entry = next((m for m in load_roster()['models'] if model and m.get('served_id') == model), {})
    return entry.get('jobs', {}).get(job, {})


def with_recipe(body):
    """Benchmarks only: a model's own request settings (LOCAL_LLM_REQUEST, set by benchmarks/record.py from
    the model's config file) replace the tool's, so each model runs as its card says. Unset, nothing changes."""
    extra = os.environ.get('LOCAL_LLM_REQUEST')
    if extra:
        body = with_request(body, json.loads(extra))
    log_request(body)
    return body


def log_request(body):
    """Benchmarks only: one line per request in LOCAL_LLM_REQUEST_LOG with its settings, never the prompt."""
    log = os.environ.get('LOCAL_LLM_REQUEST_LOG')
    if log:
        sent = {k: v for k, v in body.items() if k != 'messages'}
        sent['messages'] = len(body.get('messages') or [])
        with open(log, 'a') as f:
            f.write(json.dumps(sent, sort_keys=True) + '\n')


def chat(messages, model, url=None, max_tokens=400, temperature=0, think=False, timeout=300,
         allow_remote=None, job=None):
    """One chat completion. JOB applies the model's own tested settings for that kind of work (job_request),
    which replace max_tokens, temperature and think. Returns {'text', 'finish_reason', 'usage', 'url', 'model'}."""
    url = base_url(url)
    check_endpoint(url, allow_remote)
    # stream=False explicitly: some servers (Apple's `fm serve`) stream when it is omitted.
    body = dict(model=model, messages=messages, max_tokens=max_tokens, temperature=temperature, stream=False,
                chat_template_kwargs={'enable_thinking': bool(think)})
    own = job_request(model, job)
    if own:
        body = with_request(body, own)
    body = with_recipe(body)
    try:
        reply = _request(url + '/chat/completions', body, timeout)
    except (OSError, ValueError) as error:  # URLError and HTTPError are OSErrors; bad JSON is a ValueError
        log = os.environ.get('LOCAL_LLM_REQUEST_LOG')
        if log:  # so a benchmark run whose server rejected its requests is not marked verified
            reason = f'HTTP {error.code}' if hasattr(error, 'code') else type(error).__name__
            with open(log, 'a') as f:
                f.write(json.dumps({'failed': reason}) + '\n')
        raise
    choice = reply['choices'][0]
    return {'text': choice['message'].get('content') or '', 'finish_reason': choice.get('finish_reason'),
            'usage': reply.get('usage', {}), 'url': url, 'model': model}


# ---- discovery and model choice ---------------------------------------------------------
def served_models(url, timeout=1.5, key=''):
    """Model ids a loopback server lists. Probes send no credential unless the caller passes the
    key for its own configured endpoint."""
    try:
        check_endpoint(url, allow_remote=False)
        data = _request(url.rstrip('/') + '/models', timeout=timeout, key=key)
        return [m.get('id') for m in data.get('data', []) if m.get('id')]
    except (OSError, ValueError, urllib.error.URLError, KeyError):
        return None


def context_limit(model, url=None, timeout=1.5):
    """The context, in tokens, the server says MODEL has (Splash and llama.cpp list `context_length`);
    None when it does not say."""
    try:
        url = base_url(url)
        check_endpoint(url, allow_remote=False)
        data = _request(url.rstrip('/') + '/models', timeout=timeout, key=None)
    except (OSError, ValueError, urllib.error.URLError):
        return None
    for m in data.get('data', []):
        if m.get('id') == model or (model or '').startswith(f"{m.get('id')}:"):
            value = m.get('context_length') or (m.get('meta') or {}).get('n_ctx')
            return int(value) if isinstance(value, (int, float)) and value > 0 else None
    return None


def servers():
    found = []
    for port, label in KNOWN_PORTS.items():
        url = f'http://127.0.0.1:{port}/v1'
        models = served_models(url)
        if models is not None:
            found.append({'url': url, 'label': label, 'models': models})
    return found


def pick_model(task='agent', think=False, url=None):
    """ASK_MODEL wins. Otherwise the RAM-recommended model if the server has it, else the
    server's first model. OptiQ servers select thinking with a :think / :no-think suffix; an
    unsuffixed ASK_MODEL gets it too when the server offers it, so forcing a model keeps --think."""
    explicit = os.environ.get('ASK_MODEL')
    if explicit:
        if ':' in explicit:
            return explicit
        suffixed = f"{explicit}:{'think' if think else 'no-think'}"
        return suffixed if suffixed in (served_models(base_url(url), key=None) or []) else explicit
    from llm_roster import detect_ram_gb, recommend
    wanted = recommend(detect_ram_gb(), task)['recommended']
    models = served_models(base_url(url), key=None) or []  # the configured endpoint may need its key
    suffixed = f"{wanted}:{'think' if think else 'no-think'}"
    for name in (suffixed, wanted):
        if name in models:
            return name
    if any(m.startswith(wanted + ':') for m in models):
        return suffixed
    if models:
        return models[0]
    return suffixed if 'OptiQ' in wanted else wanted


def doctor():
    from llm_roster import detect_ram_gb, recommend
    ram = detect_ram_gb()
    return {'ram_gb': ram, 'recommended': {t: recommend(ram, t) for t in ('agent', 'compact')},
            'servers': servers(), 'default_url': base_url(),
            'chosen_model': pick_model('agent'), 'remote_allowed': os.environ.get('LOCAL_LLM_ALLOW_REMOTE') == '1'}


if __name__ == '__main__':
    if sys.argv[1:] != ['doctor']:
        sys.exit('usage: llm_client.py doctor')
    print(json.dumps(doctor(), indent=2))
