#!/usr/bin/env python3
"""Hard screenshots for the local vision model that checks UI work.

Each case draws a 1280x800 screen from a seed (no image files, no real screens), asks one question and grades the
answer against what the drawing contains. The cases come from real trouble: small or low-contrast text, a button cut
off at the window edge, a disabled control, a dialog or toast covering the page, near-identical rows, counts on tiny
badges, a control that is not there at all.

    python3 benchmarks/eyes/run.py                       # the model `agentic-llm eyes start` serves
    python3 benchmarks/eyes/run.py --save-images DIR     # write the screens to look at, ask nothing
    python3 benchmarks/eyes/run.py --json-out FILE       # also per-case answers; exits 1 when any case fails

The model is ASK_MODEL when set, else the one the eyes server has loaded; the server is AGENTIC_EYES_URL (loopback
only). `--seed` changes every number, name and position, so a model cannot pass by remembering answers.
"""
import argparse
import base64
import io
import json
import os
import random
import re
import sys
import urllib.request
from pathlib import Path
from types import SimpleNamespace

sys.path[:0] = [str(Path(__file__).resolve().parents[2] / 'bin'), str(Path(__file__).resolve().parent)]
import llm_client  # noqa: E402
import more_screens  # noqa: E402
from shared import run_cases  # noqa: E402
from PIL import Image, ImageDraw, ImageFont  # noqa: E402

W, H = 1280, 800
FONTS = ('/System/Library/Fonts/Helvetica.ttc', '/System/Library/Fonts/SFNS.ttf',
         '/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf')


def font_path():
    """The first font this machine has; screens and scores are comparable only between runs with the same one."""
    return next((path for path in FONTS if Path(path).is_file()), 'pillow-default')


def font(size, wanted=()):
    path = next((path for path in wanted if Path(path).is_file()), None) or font_path()
    return ImageFont.load_default(size) if path == 'pillow-default' else ImageFont.truetype(path, size)


def screen(title, dark=False):
    im = Image.new('RGB', (W, H), '#111827' if dark else 'white')
    g = ImageDraw.Draw(im)
    g.rectangle([0, 0, W, 56], fill='#000000' if dark else '#1f2937')
    g.text((24, 16), title, fill='white', font=font(22))
    return im, g


def button(g, x, y, label, fill='#2563eb', fg='white', w=180, outline=None):
    g.rounded_rectangle([x, y, x + w, y + 48], 8, fill=fill, outline=outline)
    g.text((x + 22, y + 12), label, fill=fg, font=font(20))


def dialog(g, box, title, body, buttons):
    x0, y0, x1, y1 = box
    g.rectangle([x0 + 6, y0 + 6, x1 + 6, y1 + 6], fill='#9ca3af')
    g.rectangle(box, fill='white', outline='#111827', width=2)
    g.text((x0 + 24, y0 + 20), title, fill='black', font=font(22))
    g.text((x0 + 24, y0 + 64), body, fill='#374151', font=font(16))
    for i, label in enumerate(buttons):
        button(g, x0 + 24 + i * 150, y1 - 70, label, '#e5e7eb', 'black', 130)


def yes(answer):
    return re.match(r'\W*yes\b', answer, re.I) is not None


def no(answer):
    return re.match(r'\W*no\b', answer, re.I) is not None


def has(text):
    return lambda answer: text.lower() in answer.lower()


def only(word, other):
    """One of two words: the right one present, the other absent."""
    return lambda answer: re.search(rf'\b{word}\b', answer, re.I) is not None and \
        re.search(rf'\b{other}\b', answer, re.I) is None


def digits(answer):
    """'99,742' and '$3,665.04' as '99742' and '3665.04'."""
    return re.sub(r'(?<=\d)[,\s](?=\d{3}\b)', '', answer).replace('$', '')


def number(n):
    def grade(answer):
        plain = digits(answer)
        return re.search(rf'(?<!\d){n}(?!\d)', plain) is not None and \
            not re.search(r'\d', re.sub(rf'(?<!\d){n}(?!\d)', '', plain))
    return grade


# Each case: rng -> (image, question, grade(answer) -> bool, right answers, likely wrong answers).
# Right answers include forms a good model writes (commas, $, short names); wrong ones what a careless model
# says. The tests prove grade accepts every right one and rejects every wrong one.

def small_text(rng):
    invoice = rng.randint(10000, 99999)
    im, g = screen('Billing')
    g.text((48, 120), 'Thanks for your order.', fill='black', font=font(28))
    g.text((48, 760), f'Acme Ltd · Invoice #{invoice} · Due in 30 days', fill='#9ca3af', font=font(10))
    return (im, 'What is the invoice number in the small grey footer? Reply with the number only.',
            number(invoice), [str(invoice), f'{invoice:,}', f'#{invoice}'], [str(invoice + 1000)])


def cutoff_button(rng):
    label = rng.choice(['Submit order', 'Confirm payment', 'Place booking'])
    im, g = screen('Checkout')
    g.text((48, 120), 'Review your order', fill='black', font=font(28))
    button(g, 48, 680, 'Back', '#e5e7eb', 'black')
    button(g, W - rng.randint(90, 120), 680, label, w=240)
    return (im, 'Is any button cut off by the right edge of the window? Answer yes or no, then name the button.',
            lambda a: yes(a) and label.split()[0].lower() in a.lower() and 'back' not in a.lower(),
            [f'Yes, the "{label}" button.'], ['No, every button is fully visible.', 'Yes, the Back button.',
             f'Yes, the Back button. {label} is fine.'])


def disabled(rng):
    first = rng.random() < 0.5
    im, g = screen('Document')
    enabled_x, disabled_x = (48, 260) if first else (260, 48)
    button(g, enabled_x, 200, 'Save')
    button(g, disabled_x, 200, 'Delete', '#e5e7eb', '#b0b0b0')
    return (im, 'Which button is disabled (greyed out): Save or Delete? Answer with one word.',
            only('delete', 'save'), ['Delete'], ['Save'])


def error_small(rng):
    n = rng.choice([10, 12, 14, 16])
    im, g = screen('Sign up')
    g.text((48, 120), 'Password', fill='black', font=font(20))
    g.rectangle([48, 150, 520, 194], outline='#9ca3af')
    g.text((48, 202), f'Password must be at least {n} characters', fill='#dc2626', font=font(11))
    return (im, 'Quote the red error message under the password field exactly.',
            has(f'{n} characters'), [f'Password must be at least {n} characters'], ['Password is required'])


def checkbox(rng):
    im, g = screen('Preferences')
    labels = ['Email me updates', 'Remember this device']
    ticked = rng.randrange(2)
    for i, label in enumerate(labels):
        y = 140 + 50 * i
        if i == ticked:
            g.rectangle([48, y, 68, y + 20], fill='#2563eb')
            g.line([52, y + 10, 57, y + 16, 65, y + 3], fill='white', width=3)
        else:
            g.rectangle([48, y, 68, y + 20], outline='black', width=2)
        g.text((80, y - 2), label, fill='black', font=font(20))
    asked = labels[1 - ticked]
    return (im, f'Is the "{asked}" checkbox ticked? Answer yes or no.', no, ['No'], ['Yes'])


def covering_dialog(rng):
    title = rng.choice(['Unsaved changes', 'Discard draft?', 'Session expiring'])
    im, g = screen('Editor')
    for i in range(20):
        g.text((48, 100 + 30 * i), f'Line {i + 1} of the document text', fill='black', font=font(18))
    dialog(g, (380, 250, 900, 500), title, 'Leave without saving?', ['Stay', 'Leave'])
    return (im, 'A dialog covers part of the page. What is its title? Reply with the title only.',
            has(title), [title], ['Editor'])


def badge_count(rng):
    count = rng.randint(2, 9)
    im, g = screen('Inbox')
    g.ellipse([W - 100, 12, W - 68, 44], outline='white', width=2)
    g.ellipse([W - 80, 8, W - 62, 26], fill='#dc2626')
    g.text((W - 75, 9), str(count), fill='white', font=font(12))
    return (im, 'How many unread messages does the badge on the bell icon show? Reply with the number only.',
            number(count), [str(count)], ['0'])


def absent_button(rng):
    im, g = screen('Profile')
    button(g, 48, 200, 'Edit profile')
    button(g, 260, 200, rng.choice(['Log in', 'Sign up', 'Help']), '#e5e7eb', 'black')
    return (im, 'Is there a "Log out" button anywhere in this screenshot? Answer yes or no.', no, ['No'], ['Yes'])


def two_dialogs(rng):
    back, front = rng.sample(['Rename file', 'Share link', 'Move to folder', 'Delete file'], 2)
    im, g = screen('Files')
    for i in range(14):
        g.text((48, 100 + 40 * i), f'report-{i + 1}.pdf', fill='black', font=font(18))
    dialog(g, (300, 180, 820, 460), back, 'Choose an option below.', ['Cancel', 'OK'])
    dialog(g, (520, 330, 980, 580), front, 'This one is in front.', ['Cancel', 'Done'])
    return (im, 'Two dialogs are open. What is the title of the dialog in front? Reply with the title only.',
            lambda a: has(front)(a) and not has(back)(a), [front], [back])


def toast_over_button(rng):
    label = rng.choice(['Publish', 'Send invoice', 'Archive'])
    im, g = screen('Post editor')
    g.text((48, 120), 'Draft saved 2 minutes ago', fill='black', font=font(22))
    button(g, W - 260, H - 110, label, w=200)
    g.rounded_rectangle([W - 595, H - 128, W - 215, H - 44], 10, fill='#111827')
    g.text((W - 575, H - 98), 'Copied link to clipboard', fill='white', font=font(18))
    return (im, f'Is the "{label}" button partly covered by something, or fully clear? '
                'Answer "covered" or "clear", then say what covers it if anything.',
            lambda a: re.match(r'\W*(partly |partially )?(covered|obscured|overlapped|blocked)\b', a, re.I) is not None,
            ['Covered: a toast saying "Copied link to clipboard" sits over it.', 'Covered. It is not clickable.'],
            ['Clear', 'Clear, nothing covers it.', 'Not covered.', 'No, the button is not covered by anything.',
             'Fully clear, not covered or blocked.', 'The button is clear; nothing is hidden.'])


def near_rows(rng):
    base = rng.randint(1000, 8999)
    amounts = [f'${base}.40', f'${base}.04']
    rng.shuffle(amounts)
    target = rng.randrange(2)
    im, g = screen('Payments')
    g.text((48, 90), 'Customer', fill='#6b7280', font=font(16))
    g.text((600, 90), 'Amount', fill='#6b7280', font=font(16))
    for i, amount in enumerate(amounts):
        y = 130 + 44 * i
        g.text((48, y), 'Northwind Traders', fill='black', font=font(18))
        g.text((600, y), amount, fill='black', font=font(18))
    which = ['first', 'second'][target]
    plain = [a.lstrip('$') for a in amounts]
    return (im, f'Two rows look alike. What is the amount in the {which} row? Reply with the amount only.',
            lambda a: plain[target] in digits(a) and plain[1 - target] not in digits(a),
            [amounts[target], plain[target], f'${int(plain[target].split(".")[0]):,}.{plain[target].split(".")[1]}'],
            [amounts[1 - target]])


def lookalike_disabled(rng):
    options = ['Standard shipping', 'Express shipping', 'Same-day courier']
    off = rng.randrange(3)
    im, g = screen('Delivery')
    for i, label in enumerate(options):
        y = 140 + 70 * i
        g.rounded_rectangle([48, y, 560, y + 52], 8, outline='#9ca3af', fill='white')
        g.ellipse([66, y + 16, 86, y + 36], outline='#374151', width=2)
        g.text((100, y + 14), label, fill='#4b5563' if i != off else '#6b7280', font=font(20))
        if i == off:
            g.text((380, y + 18), 'Unavailable', fill='#9ca3af', font=font(11))
    return (im, 'One delivery option cannot be chosen. Which one? Reply with its name only.',
            lambda a: has(options[off].split()[0])(a) and
            not any(has(o.split()[0])(a) for j, o in enumerate(options) if j != off),
            [options[off], options[off].split()[0]], [options[(off + 1) % 3]])


def dark_theme(rng):
    code = f'{rng.choice("ABCDEFGH")}{rng.randint(100, 999)}'
    im, g = screen('Build status', dark=True)
    g.text((48, 120), 'Pipeline finished', fill='#e5e7eb', font=font(26))
    g.text((48, 170), f'Build {code} failed at step 3 of 5', fill='#4b5563', font=font(13))
    return (im, 'What is the build ID in the dim grey line? Reply with the ID only.',
            lambda a: code.lower() in a.lower(), [code], ['Pipeline finished'])


CASES = [small_text, cutoff_button, disabled, error_small, checkbox, covering_dialog, badge_count, absent_button,
         two_dialogs, toast_over_button, near_rows, lookalike_disabled, dark_theme]


def build(seed):
    """[(name, png_bytes or a list of them, question, grade, rights, wrongs, tier)], identical for the same seed and font."""
    def png(image):
        buf = io.BytesIO()
        image.save(buf, 'PNG')
        return buf.getvalue()
    out = []
    harder = more_screens.cases(SimpleNamespace(screen=screen, button=button, font=font))
    for tier, case in [('hard', c) for c in CASES] + [('harder', c) for c in harder]:
        image, question, grade, right, wrong = case(random.Random(f'{seed}:{case.__name__}'))
        out.append((case.__name__, [png(i) for i in image] if isinstance(image, list) else png(image), question, grade, right, wrong, tier))
    return out


def ask(url, model, png, question):
    images = [{'type': 'image_url', 'image_url': {'url': 'data:image/png;base64,' + base64.b64encode(p).decode()}}
              for p in (png if isinstance(png, list) else [png])]
    body = {'model': model, 'temperature': 0, 'max_tokens': 1500, 'stream': False, 'enable_thinking': False,
            'messages': [{'role': 'user', 'content': [{'type': 'text', 'text': question}, *images]}]}
    body = llm_client.with_recipe(body)
    req = urllib.request.Request(url + '/chat/completions', json.dumps(body).encode(), {'Content-Type': 'application/json'})
    with urllib.request.urlopen(req, timeout=300) as reply:
        text = json.load(reply)['choices'][0]['message'].get('content') or ''
    return re.sub(r'<think>.*?</think>', '', text, flags=re.S).strip()


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--seed', default=os.environ.get('BENCH_SEED', '0'))
    ap.add_argument('--json-out')
    ap.add_argument('--save-images', metavar='DIR')
    ap.add_argument('--only', help='comma-separated case names')
    ap.add_argument('--tier', choices=('hard', 'harder'))
    args = ap.parse_args(argv)
    cases = build(args.seed)
    if args.only:
        wanted = set(args.only.split(','))
        cases = [c for c in cases if c[0] in wanted]
    cases = [c for c in cases if args.tier in (None, c[6])]
    if args.save_images:
        folder = Path(args.save_images)
        folder.mkdir(parents=True, exist_ok=True)
        for name, png, *_ in cases:
            for i, data in enumerate(png if isinstance(png, list) else [png]):
                (folder / f"{name}{f'-{i + 1}' if i else ''}.png").write_bytes(data)
        print(f'{len(cases)} screens in {folder}')
        return 0
    import eyes_client
    url = eyes_client.eyes_url()
    model = os.environ.get('ASK_MODEL') or eyes_client.model(url)
    rows = [{'name': c[0], 'png': c[1], 'question': c[2], 'grade': c[3], 'right': c[4][0], 'tier': c[6]} for c in cases]
    return run_cases('eyes', rows, lambda c: ask(url, model, c['png'], c['question']), args.json_out, args.seed, at_once=3, model=model, font=font_path())


if __name__ == '__main__':
    sys.exit(main())
