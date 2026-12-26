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

def _image(path):
    with Image.open(path) as im:
        im = im.convert('RGB')
        eyes_client.fit(im)  # AGENTIC_EYES_MAX_SIDE, default 1280
        buffer = BytesIO()
        im.save(buffer, format='JPEG', quality=85)
    return buffer.getvalue(), 'image/jpeg'


def ask(paths, prompt, max_tokens=150):
    return eyes_client.ask([_image(p) for p in paths], prompt, max_tokens)


def point_prompt(target, model):
    """Each model gets the coordinate format it was trained on: Qwen's own examples use point_2d. Without the visible
    field Qwen4 invented a point for 16 of 20 controls that were not on the screen; with it, none."""
    if 'qwen4' in model.lower():
        return (f'Find {target} on this screen. Reply only with JSON {{"visible": true or false, "point_2d": [x, y] or null}}: '
                'visible is false when no such control is on the screen; the point is its centre, normalized to 0-1000.')
    return (f'Find this on the screen: {target}. Reply only with JSON {{"x": X, "y": Y}} for its centre, '
            'coordinates normalized to 0-1000 (0,0 is the top-left corner). If it is not visible reply {"x": null, "y": null}.')


def read_point(answer):
    """(x, y) from a point answer, None when the model says it is not visible; raises on anything else."""
    number = r'(\d+(?:\.\d+)?)'
    if re.search(r'"visible"\s*:\s*false|"point_2d"\s*:\s*(null|\[\s*null)|"x"\s*:\s*null|^\W*(json)?\W*(null)?\W*$', answer):
        return None
    match = (re.search(rf'"point_2d"\s*:\s*\[\s*{number}\s*,\s*{number}\s*\]', answer)
             or re.search(rf'"x"\s*:\s*{number}\s*,\s*"y"\s*:\s*{number}', answer))
    if not match:
        raise RuntimeError(f'The vision model did not return a point: {answer[:120]!r}')
    return float(match.group(1)), float(match.group(2))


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
        model, answer = ask(paths[:1], point_prompt(point, eyes_client.model()), 40)
        spot = read_point(answer)
        with Image.open(paths[0]) as im:
            width, height = im.size
        result = {'file': str(paths[0]), 'target': point, 'model': model, 'found': spot is not None}
        if result['found']:
            nx, ny = spot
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
