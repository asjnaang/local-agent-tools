"""Harder screenshots for models that pass run.py's: the same rules (drawn from a seed, graded against the drawing)."""
import re

from shared import first_number, order_named

MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']
MONO = ('/System/Library/Fonts/Menlo.ttc', '/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf')


def cases(d):
    """D is run.py's drawing kit (screen, button, font, W, H)."""
    def grey_but_enabled(r):
        im, g = d.screen('Order #2210')
        labels = r.sample(['Cancel', 'Refund', 'Print', 'Ship'], 4)
        off = r.randrange(4)
        for i, label in enumerate(labels):
            if i == off:   # faded blue with pale text: the usual look of a disabled main button
                d.button(g, 60 + i * 210, 300, label, fill='#bfdbfe', fg='#eff6ff')
            else:          # grey with black text and a border: an ordinary second button
                d.button(g, 60 + i * 210, 300, label, fill='#e5e7eb', fg='#111827', outline='#6b7280')
        g.text((60, 380), 'The greyed-out look alone does not mean that a button is off.', fill='#6b7280', font=d.font(15))
        others = [x for x in labels if x != labels[off]]
        return (im, 'One of the four buttons is disabled, the other three can be pressed. Which one is disabled? Reply with its label only.',
                lambda a: order_named(labels, a) == [labels[off]], labels[off:off + 1], others)

    def faint_selection(r):
        im, g = d.screen('Files')
        names = r.sample(['budget', 'summer', 'invoice', 'photos', 'notes', 'travel', 'recipes', 'garden', 'taxes', 'music', 'letters', 'plans'], 12)
        on = r.randrange(12)
        for i, n in enumerate(names):
            y = 80 + i * 54
            if i == on:
                g.rectangle([40, y, 900, y + 46], fill='#e3ecfa')
            g.text((60, y + 11), n, fill='#111827', font=d.font(20))
            g.text((600, y + 13), f'{r.randint(2, 90)} KB', fill='#6b7280', font=d.font(16))
        return (im, 'One row has a light background because it is selected. Which file is it? Reply with its name only.',
                lambda a: order_named(names, a) == [names[on]], [names[on]], [names[on - 1], names[(on + 1) % 12]])

    def one_change(r):
        keys = ['Theme', 'Language', 'Autosave', 'Font size', 'Line width', 'Backups', 'Proxy', 'Updates', 'Sounds', 'Zoom']
        before = {k: str(r.randint(10, 99)) for k in keys}
        k = r.choice(keys)
        old = before[k]
        new = str((int(old) + 3) if int(old) % 10 < 7 else int(old) - 3)   # one digit differs
        ims = []
        for values in (before, {**before, k: new}):
            im, g = d.screen('Settings')
            for i, key in enumerate(keys):
                g.text((60, 84 + i * 62), key, fill='black', font=d.font(20))
                g.text((420, 84 + i * 62), values[key], fill='black', font=d.font(20))
            ims.append(im)
        return (ims, 'The second screenshot was taken after the first. Exactly one value changed. Reply only with: NAME: OLD -> NEW',
                lambda a: order_named(keys, a) == [k] and re.findall(r'\d+', a) == [old, new], [f'{k}: {old} -> {new}'],
                [f'{k}: {new} -> {old}', 'Nothing changed.', f'{keys[keys.index(k) - 1]}: {old} -> {new}'])

    def second_highest(r):
        im, g = d.screen('Sales per month')
        base = r.sample(range(12, 40), 12)
        top = r.sample(range(12), 3)
        for i, h in zip(top, (58, 54, 50)):   # 10 units are 40 pixels, so the first three differ by 16 pixels each
            base[i] = h
        for i, (m, h) in enumerate(zip(MONTHS, base)):
            x = 90 + i * 92
            g.rectangle([x, 700 - h * 10, x + 60, 700], fill='#2563eb')
            g.text((x + 12, 712), m, fill='black', font=d.font(18))
        return (im, 'Which month has the second-highest bar? Reply with the month only.', lambda a: order_named(MONTHS, a) == [MONTHS[top[1]]],
                [MONTHS[top[1]]], [MONTHS[top[0]], MONTHS[top[2]]])

    def shortened_name(r):
        im, g = d.screen('Downloads')
        full = [f'report-{r.randint(100, 999)}-{w}-final.pdf' for w in r.sample(['north', 'south', 'river', 'stone', 'cloud'], 5)]
        short = r.random() < .5
        k = r.randrange(5)
        shown = [n[:9] + '\u2026' + n[-10:] if (i != k and r.random() < .5) or (i == k and short) else n for i, n in enumerate(full)]
        for i, n in enumerate(shown):
            g.text((60, 100 + i * 70), f'{i + 1}.  {n}', fill='black', font=d.font(20))
        right = 'not shown' if short else full[k]
        return (im, f'What is the full name of file {k + 1}? If the screen does not show the whole name, reply only: not shown',
                lambda a: ('not shown' in a.lower()) if short else full[k] in a and 'not shown' not in a.lower(),
                [right], [shown[k] if short else 'not shown'])

    def code_with_lookalikes(r):
        im, g = d.screen('Recovery code')
        code = ''.join(r.choice('8B01lI5S2Z6G') for _ in range(12))
        g.text((60, 120), 'Write this code down:', fill='black', font=d.font(20))
        # No capital O: without a slashed zero beside it, nobody could tell the two apart.
        g.text((60, 180), code, fill='black', font=d.font(26, MONO))
        g.text((60, 260), 'Digits and letters. Upper and lower case count.', fill='#6b7280', font=d.font(16))
        swap = code.translate(str.maketrans('8B01lI5S2Z6G', 'B8Ol1lS5Z2G6'))
        return im, 'What is the code? Reply with the code only.', lambda a: re.sub(r'[\s`*.]', '', a) == code, [code], [swap, code[:-1]]

    def count_signs(r):
        im, g = d.screen('Seat map')
        n = r.randint(14, 23)
        spots = r.sample([(x, y) for x in range(9) for y in range(5)], n + 7)
        for i, (x, y) in enumerate(spots):
            at = [80 + x * 125, 110 + y * 125, 130 + x * 125, 160 + y * 125]
            if i < n:
                g.rounded_rectangle(at, 8, fill='#16a34a')
            else:
                g.rounded_rectangle(at, 8, fill='white', outline='#16a34a', width=3)
        return (im, 'How many filled green squares are there? Do not count the hollow ones. Reply with the number only.',
                lambda a: first_number(a) == n, [str(n)], [str(n + 7), str(n - 1)])

    def touching_or_clear(r):
        im, g = d.screen('Post editor')
        label, covered = r.choice(['Publish', 'Send invoice', 'Submit']), r.random() < .5
        x = 940
        d.button(g, x, 690, label, w=240)
        right_edge = x + 30 if covered else x - 14
        g.rounded_rectangle([right_edge - 380, 672, right_edge, 752], 10, fill='#111827')
        g.text((right_edge - 360, 702), 'Copied link to clipboard', fill='white', font=d.font(18))
        want = 'covered' if covered else 'clear'
        return (im, f'Does the dark notice cover any part of the "{label}" button, or is the button fully clear? Reply with one word: covered or clear.',
                lambda a: order_named(['covered', 'clear'], a)[:1] == [want], [want, want.title() + '.'], ['clear' if covered else 'covered'])

    return [grey_but_enabled, faint_selection, one_change, second_highest, shortened_name, code_with_lookalikes, count_signs, touching_or_clear]
