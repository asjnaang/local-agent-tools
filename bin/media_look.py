"""Ask the on-device vision model about screenshots: what changed, did a step work, where to click.

Uses the loopback server from `agentic-llm eyes start` (AGENTIC_EYES_URL, default
http://127.0.0.1:8091/v1). Images are scaled down in memory and never leave this Mac; only the
short answer is returned.
"""
from io import BytesIO
import re
import time

from PIL import Image
import eyes_client
from media_common import bounded, source

MAX_SIDE = 1280  # enough for UI text; larger images cost prefill time, not accuracy


def _image(path):
    with Image.open(path) as im:
        im = im.convert('RGB')
        im.thumbnail((MAX_SIDE, MAX_SIDE))
        buffer = BytesIO()
        im.save(buffer, format='JPEG', quality=85)
    return buffer.getvalue(), 'image/jpeg'


def ask(paths, prompt, max_tokens=150):
    return eyes_client.ask([_image(p) for p in paths], prompt, max_tokens)


def look(files, question=None, point=None, max_tokens=150):
    """Answer a question about 1-4 screenshots (e.g. before/after), or locate `point` on the first one."""
    bounded(max_tokens, minimum=16, maximum=600)
    if not 1 <= len(files) <= 4:
        raise ValueError('Give 1 to 4 images (for example a before and an after screenshot)')
    if bool(question) == bool(point):
        raise ValueError('Ask a question, or give --point "what to find", not both')
    paths = [source(f) for f in files]
    started = time.monotonic()
    if point:
        prompt = (f'Find this on the screen: {point}. Reply only with JSON {{"x": X, "y": Y}} for its centre, '
                  'coordinates normalized to 0-1000 (0,0 is the top-left corner). If it is not visible reply {"x": null, "y": null}.')
        model, answer = ask(paths[:1], prompt, 40)
        match = re.search(r'"x"\s*:\s*(null|\d+(?:\.\d+)?)\s*,\s*"y"\s*:\s*(null|\d+(?:\.\d+)?)', answer)
        if not match:
            raise RuntimeError(f'The vision model did not return a point: {answer[:120]!r}')
        with Image.open(paths[0]) as im:
            width, height = im.size
        result = {'file': str(paths[0]), 'target': point, 'model': model, 'found': match.group(1) != 'null'}
        if result['found']:
            nx, ny = float(match.group(1)), float(match.group(2))
            if not (0 <= nx <= 1000 and 0 <= ny <= 1000):
                raise RuntimeError(f'The vision model returned a point outside the screen: {answer[:80]!r}')
            result.update({'x': round(nx * width / 1000), 'y': round(ny * height / 1000), 'normalized': [nx, ny],
                           'size': [width, height], 'coordinates': 'pixels-top-left'})
    else:
        model, answer = ask(paths, question.strip() + ' Answer in one or two sentences and name exactly what changed or what you see.', max_tokens)
        result = {'files': [str(p) for p in paths], 'model': model, 'answer': answer[:1500]}
    result['elapsed_s'] = round(time.monotonic() - started, 1)
    result['note'] = 'Local vision models can misread small text or miss changes: confirm critical findings with crop/text.'
    return result
