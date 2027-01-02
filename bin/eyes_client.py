"""Stdlib client for the loopback vision server started by `agentic-llm eyes start`.

Shared by agentic-media look and the UI agents. Screenshots go only to a loopback address.
"""
import base64
import json
import os
import re
import urllib.request
from urllib.parse import urlparse

import llm_client


TEXT_URL = 'http://127.0.0.1:8080/v1'  # the text server local-sidekick.sh runs; it reads images too when it lists them


def _models(base, timeout=5):
    with urllib.request.urlopen(base + '/models', timeout=timeout) as reply:
        return json.load(reply).get('data', [])


def reads_images(base):
    """True when the server at BASE says its model takes images; False when it does not or nothing answers."""
    try:
        return any(m.get('vision') is True for m in _models(base))
    except (OSError, ValueError):
        return False


def eyes_url():
    """AGENTIC_EYES_URL or AGENTIC_EYES_PORT when set; else the vision server on 8091 when it runs; else the text
    server on 8080 when its model reads images."""
    found = os.environ.get('AGENTIC_EYES_URL')
    if not found:
        found = f"http://127.0.0.1:{os.environ.get('AGENTIC_EYES_PORT', '8091')}/v1"
        if 'AGENTIC_EYES_PORT' not in os.environ:
            try:
                _models(found, 2)
            except (OSError, ValueError):
                found = TEXT_URL if reads_images(TEXT_URL) else found
    if urlparse(found).hostname not in ('127.0.0.1', 'localhost', '::1'):
        raise ValueError('AGENTIC_EYES_URL must be a loopback address: screenshots stay on this Mac')
    return found.rstrip('/')


def model(base=None):
    base = base or eyes_url()
    try:
        listing = _models(base)
    except OSError:
        raise RuntimeError('No vision model reachable on 127.0.0.1: start one with `agentic-llm eyes start` '
                           '(stop it with `agentic-llm eyes stop`). If it is running, this shell is sandboxed and '
                           'blocks loopback: re-run outside the sandbox.') from None
    loaded = [m['id'] for m in listing if m.get('loaded')]
    if not loaded and len(listing) == 1 and 'loaded' not in listing[0]:
        loaded = [listing[0]['id']]  # llama.cpp serves one model and reports no loaded state
    if not loaded:
        raise RuntimeError('The vision server has no model loaded yet; wait for `agentic-llm eyes status` to say running.')
    return loaded[0]


def max_side(longest=0):
    """Longest side to send for a screenshot whose longest side is LONGEST, 0 for the native size. AGENTIC_EYES_MAX_SIDE
    sets it for every screenshot. Without it a screenshot up to 1920 px is scaled to 1280, and a larger one keeps its
    size: scaled down, its small targets were missed."""
    default = 0 if longest > 1920 else 1280
    try:
        side = int(os.environ.get('AGENTIC_EYES_MAX_SIDE', default))
    except ValueError:
        return default
    return side if side == 0 or 256 <= side <= 8192 else default


def fit(im):
    """Scale a PIL image in place to max_side() (aspect kept); returns it."""
    side = max_side(max(im.size))
    if side:
        im.thumbnail((side, side))
    return im


def image_part(data, mime='image/png'):
    return {'type': 'image_url', 'image_url': {'url': f'data:{mime};base64,' + base64.b64encode(data).decode()}}


def chat(base, content, max_tokens=150, timeout=600):
    """One user message to the vision server at BASE, greedy and without thinking. Returns (model, answer)."""
    name = model(base)
    body = {'model': name, 'messages': [{'role': 'user', 'content': content}], 'max_tokens': max_tokens,
            'temperature': 0, 'enable_thinking': False}
    body = llm_client.with_recipe(body)
    request = urllib.request.Request(base + '/chat/completions', json.dumps(body).encode(), {'Content-Type': 'application/json'})
    with urllib.request.urlopen(request, timeout=timeout) as reply:
        answer = json.load(reply)['choices'][0]['message']['content'] or ''
    return name, re.sub(r'(?s)<think>.*?</think>', '', answer).strip()


def ask(images, prompt, max_tokens=150, timeout=600):
    """images: list of (bytes, mime). Returns (model, answer)."""
    return chat(eyes_url(), [image_part(data, mime) for data, mime in images] + [{'type': 'text', 'text': prompt}],
                max_tokens, timeout)
