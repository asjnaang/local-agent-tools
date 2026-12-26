#!/usr/bin/env python3
"""Where to click: 40 targets on drawn screens, asked the way `agentic-media look --point` asks.

    python3 benchmarks/eyes/clicks.py [--seed N] [--tier control|harder] [--save-images DIR] [--json-out FILE]

A point counts when it lands inside the control, on the original screen. Five groups of eight: large buttons (a control
group), the close sign of one tab among 16, a row given by a rule, cells of a dense 4K table, and buttons with nearly
the same name, of which half are not on the screen, so neither "always there" nor "never there" pays.
"""
import argparse
import os
from pathlib import Path
import random
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
from run import button, font, screen  # noqa: E402  (also puts bin/ on the path)
from shared import run_cases  # noqa: E402
from PIL import Image, ImageDraw  # noqa: E402

WORDS = ['Save', 'Export', 'Share', 'Archive', 'Print', 'Rename', 'Refresh', 'Preview', 'Publish', 'Invite']
PEOPLE = ['Mara', 'Tariq', 'Ilse', 'Bruno', 'Yuki', 'Nadia', 'Oscar', 'Priya', 'Lena', 'Felix']


def spots(r, n, w, h):
    """N places for a W by H control that cannot overlap."""
    cells = r.sample([(x, y) for x in range(4) for y in range(6)], n)
    return [(40 + x * 305 + r.randint(0, 300 - w), 80 + y * 115 + r.randint(0, 100 - h)) for x, y in cells]


def big_buttons(r):
    im, g = screen('Workspace')
    names, boxes = r.sample(WORDS, 8), {}
    for name, (x, y) in zip(names, spots(r, 8, 180, 44)):
        button(g, x, y, name, w=180)
        boxes[f'the "{name}" button'] = (x, y, x + 180, y + 48)
    return im, boxes, []


def tab_strip(r):
    """A 2560-pixel window with two rows of tabs, each with its own close sign."""
    im = Image.new('RGB', (2560, 1600), 'white')
    g, boxes = ImageDraw.Draw(im), {}
    files = [f'{a}_{b}.py' for a in ('user', 'order', 'mail', 'cache') for b in ('model', 'view', 'test', 'store')]
    r.shuffle(files)
    for i, name in enumerate(files):
        x, y = 20 + (i % 8) * 315, 24 + (i // 8) * 72
        g.rectangle([x, y, x + 305, y + 60], fill='#f3f4f6', outline='#d1d5db', width=2)
        g.text((x + 18, y + 14), name, fill='#111827', font=font(26))
        cx, cy = x + 262, y + 20
        g.line([cx, cy, cx + 20, cy + 20], fill='#4b5563', width=3), g.line([cx + 20, cy, cx, cy + 20], fill='#4b5563', width=3)
        boxes[f'the close sign (x) of the tab {name}'] = (cx - 12, cy - 12, cx + 32, cy + 32)
    for i in range(20):
        g.text((60, 220 + i * 44), f'{i + 1}    value_{i} = load("{r.choice(files)}")', fill='#374151', font=font(26))
    return im, boxes, []


def row_by_rule(r):
    """The row is given by what is in it, not by its name."""
    im, g = screen('Members')
    people, roles = r.sample(PEOPLE, 10), [r.choice(['Owner', 'Editor', 'Viewer']) for _ in range(10)]
    days, boxes = r.sample(range(2, 90), 10), {}
    for i, name in enumerate(people):
        y = 80 + i * 66
        g.text((60, y + 10), name, fill='black', font=font(20))
        g.text((260, y + 12), roles[i], fill='#374151', font=font(17))
        g.text((460, y + 12), f'last seen {days[i]} days ago', fill='#374151', font=font(17))
        for j, act in enumerate(('Edit', 'Remove')):
            button(g, 860 + j * 150, y, act, fill='#2563eb' if act == 'Edit' else '#dc2626', w=130)
        g.line([48, y + 56, 1200, y + 56], fill='#e5e7eb')
    box = lambda i, j: (860 + j * 150, 80 + i * 66, 990 + j * 150, 128 + i * 66)  # noqa: E731
    role = r.choice([x for x in set(roles) if roles.count(x) > 1])
    of_role = [i for i in range(10) if roles[i] == role]
    boxes[f'the "Remove" button of the {role} who was last seen the longest ago'] = box(max(of_role, key=lambda i: days[i]), 1)
    boxes[f'the "Edit" button of the last {role} in the list'] = box(of_role[-1], 0)
    boxes['the "Edit" button of the member seen most recently'] = box(days.index(min(days)), 0)
    k = r.randrange(1, 9)
    boxes[f'the "Remove" button in the row directly below {people[k]}'] = box(k + 1, 1)
    return im, boxes, []


def dense_table(r):
    """A 4K screen, 13 columns by 38 rows."""
    im = Image.new('RGB', (3840, 2160), 'white')
    g, boxes = ImageDraw.Draw(im), {}
    columns = ['Order', 'Net', 'Tax', 'Fee', 'Refund', 'Total', 'Paid', 'Open', 'Margin', 'Cost', 'Bonus', 'Credit', 'Due']
    ids = r.sample(range(4100, 4999), 38)
    for c, name in enumerate(columns):
        g.text((60 + c * 285, 40), name, fill='#111827', font=font(34))
    for i, order in enumerate(ids):
        y = 100 + i * 53
        g.line([40, y - 8, 3800, y - 8], fill='#d1d5db', width=2)
        g.text((60, y), str(order), fill='black', font=font(34))
        for c, name in enumerate(columns[1:], 1):
            g.text((60 + c * 285, y), f'{r.randint(10, 999)}.{r.randint(10, 99)}', fill='black', font=font(34))
            boxes[f'the {name} value of order {order}'] = (40 + c * 285, y - 8, 40 + (c + 1) * 285, y + 45)
    return im, boxes, []


TWINS = [('Export', 'Export all'), ('Save', 'Save as'), ('Rename', 'Rename all'), ('Share', 'Share link'), ('Print', 'Print page'), ('Archive', 'Archive all')]


def twin_names(r):
    """Buttons with nearly the same name. Of some pairs only one is on the screen, and the other one is asked for."""
    im, g = screen('Workspace')
    pairs = r.sample(TWINS, 6)
    both, one = pairs[:2], pairs[2:]
    alone = [r.choice(p) for p in one]
    names, boxes = [n for p in both for n in p] + alone, {}
    for name, (x, y) in zip(names, spots(r, 8, 180, 44)):
        button(g, x, y, name, w=180)
        boxes[f'the button that says exactly "{name}"'] = (x, y, x + 180, y + 48)
    missing = [n for p, a in zip(one, alone) for n in p if n != a]
    asked = {k: v for k, v in boxes.items() if any(f'"{n}"' in k for p in both for n in p)}
    return im, asked, [f'the button that says exactly "{n}"' for n in missing]


GROUPS = [('large buttons', 'control', big_buttons), ('tab strip', 'harder', tab_strip), ('row by rule', 'harder', row_by_rule),
          ('dense table', 'harder', dense_table), ('twin names', 'harder', twin_names)]


def build(seed):
    """Every target: its screen, what to find, and the box a click must land in (None: it is not on the screen)."""
    for group, tier, draw in GROUPS:
        for screen_no in (1, 2):
            r = random.Random(f'{seed}:{group}:{screen_no}')
            image, boxes, absent = draw(r)
            picked = [(t, None) for t in absent[:2]]
            picked += [(t, boxes[t]) for t in r.sample(sorted(boxes), 4 - len(picked))]
            for i, (target, box) in enumerate(picked):
                yield {'name': f'{group} {screen_no}.{i + 1}', 'group': group, 'screen': screen_no, 'tier': tier, 'image': image, 'target': target, 'box': box,
                       'right': f'inside {box}' if box else 'not on the screen', 'grade': lambda got, box=box: hit(got, box)}


def hit(got, box):
    """GOT is the tool's result: found and x, y in pixels of the original screen."""
    if not isinstance(got, dict) or 'found' not in got:
        return False
    if box is None or not got['found']:
        return box is None and not got['found']
    return box[0] <= got['x'] <= box[2] and box[1] <= got['y'] <= box[3]


QUICK = [f'{g} {s}.{i}' for g, picks in (('large buttons', ((1, 1), (2, 1))), ('tab strip', ((1, 1), (2, 1))), ('row by rule', ((1, 1), (1, 2), (2, 1), (2, 2))),
         ('dense table', ((1, 1), (1, 2), (2, 1), (2, 2))), ('twin names', ((1, 1), (1, 3), (2, 1), (2, 3)))) for s, i in picks]


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--seed', default=os.environ.get('BENCH_SEED', '0'))
    ap.add_argument('--tier', choices=('control', 'harder'))
    ap.add_argument('--quick', action='store_true', help='the 16 targets of the quick set')
    ap.add_argument('--save-images', metavar='DIR', help='write the screens with their boxes drawn in; asks nothing')
    ap.add_argument('--json-out')
    a = ap.parse_args(argv)
    cases = [c for c in build(a.seed) if a.tier in (None, c['tier']) and (not a.quick or c['name'] in QUICK)]
    if a.save_images:
        folder = Path(a.save_images)
        folder.mkdir(parents=True, exist_ok=True)
        for c in cases:
            if c['box']:
                ImageDraw.Draw(c['image']).rectangle(c['box'], outline='red', width=2)
            c['image'].save(folder / f"{c['group'].replace(' ', '-')}-{c['screen']}.png")
        return 0
    os.environ.setdefault('AGENTIC_EYES_MAX_SIDE', '0')  # full size: this measures the model, not the tool's downscaling
    import media_look
    with tempfile.TemporaryDirectory() as tmp:
        def point(c):
            path = Path(tmp) / f"{c['group']}-{c['screen']}.png"
            if not path.exists():
                c['image'].save(path)
            return {k: v for k, v in media_look.look([str(path)], point=c['target']).items() if k in ('found', 'x', 'y')}
        return run_cases('clicks', cases, point, a.json_out, a.seed)


if __name__ == '__main__':
    sys.exit(main())
