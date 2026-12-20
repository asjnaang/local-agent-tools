"""Stdlib client for the loopback vision server started by `agentic-llm eyes start`.

Shared by agentic-media look and the UI agents. Screenshots go only to a loopback address.
"""
import base64
import json
import os
import re
import urllib.request
from urllib.parse import urlparse


def eyes_url():
    found = os.environ.get('AGENTIC_EYES_URL') or f"http://127.0.0.1:{os.environ.get('AGENTIC_EYES_PORT', '8091')}/v1"
    if urlparse(found).hostname not in ('127.0.0.1', 'localhost', '::1'):
        raise ValueError('AGENTIC_EYES_URL must be a loopback address: screenshots stay on this Mac')
    return found.rstrip('/')


def model(base=None):
    base = base or eyes_url()
    try:
        with urllib.request.urlopen(base + '/models', timeout=5) as reply:
            listing = json.load(reply).get('data', [])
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


def max_side():
    """Longest screenshot side sent to the vision model: AGENTIC_EYES_MAX_SIDE, default 1280, 0 for the native
    size. A 2026-12 audit of local Mac UI agents reported large grounding losses from downscaling to 1280 px;
    `record.py ui-eyes` measures it here before the default changes."""
    try:
        side = int(os.environ.get('AGENTIC_EYES_MAX_SIDE', '1280'))
    except ValueError:
        return 1280
    return side if side == 0 or 256 <= side <= 8192 else 1280


def fit(im):
    """Scale a PIL image in place to max_side() (aspect kept); returns it."""
    side = max_side()
    if side:
        im.thumbnail((side, side))
    return im


def image_part(data, mime='image/png'):
    return {'type': 'image_url', 'image_url': {'url': f'data:{mime};base64,' + base64.b64encode(data).decode()}}


def ask(images, prompt, max_tokens=150, timeout=600):
    """images: list of (bytes, mime). Returns (model, answer)."""
    base = eyes_url()
    name = model(base)
    content = [image_part(data, mime) for data, mime in images] + [{'type': 'text', 'text': prompt}]
    body = json.dumps({'model': name, 'messages': [{'role': 'user', 'content': content}], 'max_tokens': max_tokens,
                       'temperature': 0, 'enable_thinking': False}).encode()
    request = urllib.request.Request(base + '/chat/completions', body, {'Content-Type': 'application/json'})
    with urllib.request.urlopen(request, timeout=timeout) as reply:
        answer = json.load(reply)['choices'][0]['message']['content']
    return name, re.sub(r'(?s)<think>.*?</think>', '', answer).strip()
