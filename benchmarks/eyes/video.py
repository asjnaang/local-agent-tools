#!/usr/bin/env python3
"""Screen recordings with a known answer: ten clips of 10-12 seconds, asked through the real `agentic-media watch`.

    python3 benchmarks/eyes/video.py [--seed N] [--tier control|harder] [--quick] [--save-clips DIR] [--json-out FILE]

Each clip is drawn from a seed. `watch` sends two frames a second, 640 pixels wide, so whatever a question depends on
stays on the screen for at least 0.6 seconds and is large enough to read at that size; the tests check both. Needs ffmpeg.
"""
import argparse
import os
from pathlib import Path
import random
import re
import shutil
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
from run import button, font  # noqa: E402  (also puts bin/ on the path)
from shared import first_number, order_named, run_cases  # noqa: E402
from PIL import Image, ImageDraw  # noqa: E402

W, H, FPS = 1280, 720, 10
PEOPLE = ['Mara', 'Tariq', 'Ilse', 'Bruno', 'Yuki', 'Nadia', 'Oscar', 'Priya']


def page(title):
    im = Image.new('RGB', (W, H), 'white')
    g = ImageDraw.Draw(im)
    g.rectangle([0, 0, W, 56], fill='#1f2937')
    g.text((24, 16), title, fill='white', font=font(24))
    return im, g


def pointer(g, x, y):
    g.polygon([(x, y), (x, y + 34), (x + 10, y + 26), (x + 24, y + 26)], fill='black', outline='white')


def between(t, a, b, p, q):
    k = min(1, max(0, (t - a) / (b - a)))
    return p[0] + (q[0] - p[0]) * k, p[1] + (q[1] - p[1]) * k


# Each clip: rng -> (draw(t), what(t), seconds, question, grade, right answers, likely wrong ones). WHAT(t) names what the
# frame at T shows of the event, so a test can prove that the sampled frames hold the answer.

def order_of_clicks(r, dead=False):
    names = r.sample(['Export', 'Share', 'Archive', 'Print'], 4)
    seq = r.sample(names, 4 if dead else 3)
    at = {n: (110 + i * 280, 300) for i, n in enumerate(names)}
    silent = r.choice(seq[1:3]) if dead else None
    span = 3

    def what(t):
        k = min(len(seq) - 1, int(t // span))
        u = t - span * k
        return (seq[k], 'pressed') if 1.4 <= u < 2.6 else ('', '')

    def draw(t):
        im, g = page('Reports')
        k = min(len(seq) - 1, int(t // span))
        u, (name, on) = t - span * k, what(t)
        for n in names:
            button(g, *at[n], n, w=220, fill='#1e3a8a' if on and n == name else '#2563eb')
            if on and n == name:
                g.rounded_rectangle([at[n][0] - 8, 292, at[n][0] + 228, 356], 12, outline='#f59e0b', width=6)
        if on and name != silent:
            g.text((110, 440), f'{name}: done', fill='black', font=font(36))
        a = (600, 600) if k == 0 else tuple(c + 30 for c in at[seq[k - 1]])
        pointer(g, *between(u, .2, 1.3, a, tuple(c + 30 for c in at[seq[k]])))
        return im
    if dead:
        return (draw, what, 12, 'Four buttons are clicked one after another. After a click a line "NAME: done" appears, except for one button whose click has no effect. '
                'Which button is that? Start your answer with its name.', lambda a: order_named(names, a)[:1] == [silent], [silent, f'{silent}. The others report done.'],
                [n for n in seq if n != silent])
    return (draw, what, 9, 'Which buttons are pressed, and in what order?', lambda a: order_named(names, a) == seq, [', '.join(seq)], [', '.join(reversed(seq))])


def click_without_effect(r):
    return order_of_clicks(r, dead=True)


def drag_a_card(r):
    cols = ['To do', 'Doing', 'Review', 'Done']
    a, b = r.sample(range(4), 2)

    def draw(t):
        im, g = page('Board')
        for i, c in enumerate(cols):
            g.rectangle([40 + i * 305, 90, 325 + i * 305, 690], fill='#f3f4f6')
            g.text((60 + i * 305, 105), c, fill='black', font=font(28))
        x, y = between(t, 3, 6, (60 + a * 305, 200), (60 + b * 305, 200))
        g.rectangle([x, y, x + 240, y + 80], fill='#fde68a', outline='black')
        g.text((x + 15, y + 25), 'Fix login', fill='black', font=font(26))
        pointer(g, x + 120, y + 50)
        return im
    return (draw, lambda t: cols[a] if t < 3 else cols[b] if t > 6 else 'moving', 10, 'A card is dragged. From which column to which column?',
            lambda x: order_named(cols, x) == [cols[a], cols[b]], [f'From {cols[a]} to {cols[b]}'], [f'From {cols[b]} to {cols[a]}'])


def typed_text(r):
    a, b = r.sample(['Oslo', 'Lima', 'Cairo', 'Tokyo', 'Paris'], 2)

    def shown(t):
        return a[:int(t / .4)] if t < 3 else a if t < 5 else a[:max(0, len(a) - int((t - 5) / .2))] if t < 6.4 else b[:int((t - 6.4) / .3)]

    def draw(t):
        im, g = page('Profile')
        g.text((80, 170), 'City', fill='black', font=font(30))
        g.rectangle([80, 215, 600, 280], outline='black', width=3)
        g.text((95, 228), shown(t), fill='black', font=font(34))
        return im
    return (draw, shown, 10, 'What is typed in the City field first, and what does it say at the end?', lambda x: order_named([a, b], x) == [a, b],
            [f'First {a}, then {b}'], [f'First {b}, then {a}'])


def nothing_wrong(r):
    items = r.sample(['Buy milk', 'Call Sam', 'Book train', 'Pay rent', 'Water plants', 'Send card'], 6)

    def draw(t):
        im, g = page('Notes')
        button(g, 80, 620, 'Save')
        for i in range(min(6, int(t / 1.2))):
            g.text((80, 100 + i * 70), items[i], fill='black', font=font(34))
        return im
    return (draw, lambda t: min(6, int(t / 1.2)), 9, 'Does any error message, crash or blank screen appear? Start with yes or no.',
            lambda x: re.match(r'\W*(no|nothing)\b', x, re.I) is not None, ['No.', 'nothing', 'Nothing relevant'], ['Yes, an error appears.'])


def repeated_notice(r):
    n = r.randint(3, 6)
    on, off = r.choice([(1.0, .8), (.8, .9)])

    def what(t):
        k = int((t - .8) // (on + off))
        return 'notice' if 0 <= k < n and (t - .8) - k * (on + off) < on else ''

    def draw(t):
        im, g = page('Sync')
        g.text((80, 130), 'Folder: work', fill='black', font=font(32))
        if what(t):
            g.rounded_rectangle([700, 560, 1220, 660], 12, fill='#111827')
            g.text((740, 590), 'Connection lost', fill='white', font=font(36))
        return im
    return (draw, what, 12, 'A notice appears and disappears several times. How many separate times does it appear? Start your answer with the number.',
            lambda a: first_number(a) == n, [str(n), f'{n} times'], [str(n - 1), str(n + 1)])


def short_error(r):
    code, at = f'E-{r.randint(100, 999)}', r.choice([2.7, 4.2, 6.7])

    def what(t):
        return code if at <= t < at + .6 else ''

    def draw(t):
        im, g = page('Checkout')
        g.text((80, 130), 'Order total $48.20', fill='black', font=font(34))
        button(g, 80, 300, 'Pay now')
        if what(t):
            g.rounded_rectangle([640, 580, 1240, 680], 10, fill='#b91c1c')
            g.text((670, 610), f'Payment failed ({code})', fill='white', font=font(36))
        return im
    return (draw, what, 10, 'Does an error message flash up? Quote it with its code.', lambda a: code.lower() in a.lower(), [f'"Payment failed ({code})"'],
            ['No error message appears.', f'Payment failed (E-{int(code[2:]) + 1})'])


def longest_loading(r):
    names = ['Orders', 'Visits', 'Stock']
    long, mid, short = r.sample(range(3), 3)
    spans = {long: (.6, r.choice([7.0, 7.6])), mid: (4.0, 8.2), short: (5.6, 9.8)}   # the longest is the first to finish, and longest by two seconds

    def what(t):
        return tuple(spans[i][0] <= t < spans[i][1] for i in range(3))

    def draw(t):
        im, g = page('Dashboard')
        for i, n in enumerate(names):
            x = 50 + i * 405
            g.rectangle([x, 100, x + 370, 640], outline='#9ca3af', width=3)
            g.text((x + 24, 120), n, fill='black', font=font(34))
            if what(t)[i]:
                turn = int(t * 10) % 12 * 30
                g.arc([x + 125, 280, x + 245, 400], turn, turn + 270, fill='#2563eb', width=14)
                g.text((x + 120, 430), 'Loading', fill='black', font=font(34))
            elif t >= spans[i][1]:
                g.text((x + 60, 320), f'{(i + 3) * 1234}', fill='black', font=font(60))
        return im
    return (draw, what, 11, 'Each panel shows "Loading" for a while. Which panel shows it for the longest time? Start your answer with its name.',
            lambda a: order_named(names, a)[:1] == [names[long]], [names[long]], [names[mid], names[short]])


def row_that_vanishes(r):
    gone, at = r.randrange(1, 7), r.choice([4.0, 5.5])

    def what(t):
        return tuple(n for i, n in enumerate(PEOPLE) if i != gone or t < at)

    def draw(t):
        im, g = page('Members')
        for i, n in enumerate(what(t)):
            g.text((80, 90 + i * 74), n, fill='black', font=font(34))
        g.text((700, 200), f'Copying file {int(t * 7) + 1} of 90', fill='black', font=font(32))
        g.rectangle([700, 260, 1200, 300], outline='black', width=2)
        g.rectangle([700, 260, 700 + int(t * 48), 300], fill='#16a34a')
        return im
    return (draw, what, 10, 'One name disappears from the list on the left. Which one? Start your answer with that name.',
            lambda a: order_named(PEOPLE, a)[:1] == [PEOPLE[gone]], [PEOPLE[gone]], [PEOPLE[gone - 1], PEOPLE[gone + 1]])


def changes_and_back(r):
    keys = ['Limit', 'Retries', 'Timeout', 'Workers', 'Port']
    values = {k: r.randint(10, 99) for k in keys}
    k, at = r.choice(keys), r.choice([3.2, 5.2])
    other = values[k] + r.choice([7, 11, 20])

    def what(t):
        return other if at <= t < at + 1.2 else values[k]

    def draw(t):
        im, g = page('Server')
        for i, key in enumerate(keys):
            g.text((80, 110 + i * 100), key, fill='black', font=font(36))
            g.text((420, 110 + i * 100), str(what(t) if key == k else values[key]), fill='black', font=font(36))
        g.text((800, 110), f'Uptime {int(t) + 40} s', fill='#374151', font=font(32))
        return im
    return (draw, what, 10, 'One setting on the left changes for a moment and then goes back to its old value. Which setting, and which value does it show in '
            'between? Reply only with: NAME VALUE', lambda a: order_named(keys, a)[:1] == [k] and re.search(rf'\b{other}\b', a) is not None,
            [f'{k} {other}', f'{k}: {other}'], [f'{k} {values[k]}', f'{keys[keys.index(k) - 1]} {other}'])


def counter_at_the_notice(r):
    start, step, at = r.randint(20, 60), r.choice([3, 4, 6]), r.choice([3, 5, 7])

    def what(t):
        return start + step * int(t / 2), at <= t < at + 2

    def draw(t):
        im, g = page('Import')
        n, notice = what(t)
        g.text((80, 140), f'Rows: {n}', fill='black', font=font(48))
        if notice:
            g.rounded_rectangle([700, 560, 1220, 660], 12, fill='#991b1b')
            g.text((730, 590), 'Row skipped', fill='white', font=font(36))
        return im
    first = start + step * (at // 2)
    return (draw, what, 10, 'A red notice appears once. What number stands after "Rows:" at the moment the notice appears? Start your answer with the number.',
            lambda a: first_number(a) == first, [str(first)], [str(start), str(first + step)])


def order_of_finishing(r):
    names = r.sample(['photos.zip', 'notes.txt', 'music.zip', 'plans.pdf', 'map.png'], 4)
    ends = dict(zip(names, r.sample([3, 5, 7, 9], 4)))   # two seconds apart
    begun = {n: r.randint(5, 45) for n in names}
    order = sorted(names, key=ends.get)

    def what(t):
        return tuple(t >= ends[n] for n in names)

    def draw(t):
        im, g = page('Uploads')
        for i, n in enumerate(names):
            part = min(100, int(begun[n] + (100 - begun[n]) * t / ends[n]))
            g.text((80, 120 + i * 140), n, fill='black', font=font(34))
            g.rectangle([360, 120 + i * 140, 960, 160 + i * 140], outline='black', width=2)
            g.rectangle([360, 120 + i * 140, 360 + part * 6, 160 + i * 140], fill='#2563eb')
            g.text((990, 120 + i * 140), 'Done' if part == 100 else f'{part} %', fill='black', font=font(34))
        return im
    return (draw, what, 11, 'Four files are uploaded at the same time. In which order do they finish? Reply only with the four names, the first to finish first.',
            lambda a: order_named(names, a) == order, [', '.join(order)], [', '.join(names) if names != order else ', '.join(order[::-1]), ', '.join([order[1], order[0], *order[2:]])])


CLIPS = [('control', order_of_clicks), ('control', drag_a_card), ('control', typed_text), ('control', nothing_wrong), ('harder', repeated_notice),
         ('harder', short_error), ('harder', longest_loading), ('harder', row_that_vanishes), ('harder', click_without_effect), ('harder', changes_and_back),
         ('harder', counter_at_the_notice), ('harder', order_of_finishing)]
QUICK = ('drag a card', 'repeated notice', 'longest loading', 'click without effect', 'changes and back')


def build(seed):
    for tier, fn in CLIPS:
        name = fn.__name__.replace('_', ' ')
        draw, what, seconds, question, grade, rights, wrongs = fn(random.Random(f'{seed}:{fn.__name__}'))
        yield {'name': name, 'tier': tier, 'draw': draw, 'what': what, 'seconds': seconds, 'question': question, 'grade': grade, 'right': rights[0],
               'rights': rights, 'wrongs': wrongs}


def film(case, path):
    ff = shutil.which('ffmpeg')
    if not ff:
        raise RuntimeError('ffmpeg is not installed')
    raw = b''.join(case['draw'](i / FPS).tobytes() for i in range(int(case['seconds'] * FPS)))
    subprocess.run([ff, '-y', '-v', 'error', '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-s', f'{W}x{H}', '-r', str(FPS), '-i', '-', '-c:v', 'libx264',
                    '-crf', '18', '-pix_fmt', 'yuv420p', str(path)], input=raw, check=True, timeout=120)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--seed', default=os.environ.get('BENCH_SEED', '0'))
    ap.add_argument('--tier', choices=('control', 'harder'))
    ap.add_argument('--quick', action='store_true', help='the 5 clips of the quick set')
    ap.add_argument('--save-clips', metavar='DIR', help='write the clips; asks nothing')
    ap.add_argument('--json-out')
    a = ap.parse_args(argv)
    cases = [c for c in build(a.seed) if a.tier in (None, c['tier']) and (not a.quick or c['name'] in QUICK)]
    if a.save_clips:
        Path(a.save_clips).mkdir(parents=True, exist_ok=True)
        for c in cases:
            film(c, Path(a.save_clips) / f"{c['name'].replace(' ', '-')}.mp4")
        return 0
    import eyes_client
    import media_watch
    media_watch.frame_server = eyes_client.eyes_url  # always the model on the server, never a second one that `watch` would load
    media_watch.clips = lambda events, begin, stop, length: [(begin, stop)]  # the whole clip: this measures the model, not what `watch` skips
    with tempfile.TemporaryDirectory() as tmp:
        def ask(c):
            path = Path(tmp) / f"{c['name'].replace(' ', '-')}.mp4"  # its own file: several clips are asked at a time
            film(c, path)
            got = media_watch.watch(str(path), c['question'])
            return ' '.join(x['answer'] for x in got['answers']) or media_watch.NOTHING
        return run_cases('video', cases, ask, a.json_out, a.seed, at_once=3)


if __name__ == '__main__':
    sys.exit(main())
