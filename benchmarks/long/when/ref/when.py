import calendar
from datetime import date, datetime, timedelta
import re

DAYS = {d: i for i, d in enumerate('mon tue wed thu fri sat sun'.split(), 1)}
MONTHS = {m: i for i, m in enumerate('jan feb mar apr may jun jul aug sep oct nov dec'.split(), 1)}
FIELDS = (('minute', 0, 59, {}), ('hour', 0, 23, {}), ('day', 1, 31, {}), ('month', 1, 12, MONTHS), ('weekday', 1, 7, DAYS))


def number(text, low, high, names):
    n = names.get(text.lower())
    if n is None:
        if not re.fullmatch(r'[0-9]+', text):
            raise ValueError
        n = int(text)
    if not low <= n <= high:
        raise ValueError
    return n


def part(text, name, low, high, names):
    """A set of numbers, or a tuple for the forms that depend on the month."""
    if name == 'day':
        if m := re.fullmatch(r'L(?:-([0-9]+))?', text):
            back = int(m[1] or 0)
            if back > 30:
                raise ValueError
            return ('last', back)
        if m := re.fullmatch(r'([0-9]+)W', text):
            return ('near', number(m[1], low, high, names))
    if name == 'weekday' and (m := re.fullmatch(r'(\w+)#([1-5]|L)', text)):
        return ('nth', number(m[1], low, high, names), m[2])
    m = re.fullmatch(r'(\*|\w+-\w+)/([0-9]+)|(\w+)-(\w+)|(\w+)', text)
    if not m:
        raise ValueError
    if m[5]:
        return {number(m[5], low, high, names)}
    span, step = m[1] or text, int(m[2] or 1)
    if step == 0:
        raise ValueError
    a, b = (low, high) if span == '*' else (number(x, low, high, names) for x in span.split('-'))
    return set((list(range(a, b + 1)) if a <= b else [*range(a, high + 1), *range(low, b + 1)])[::step])


def field(text, spec):
    if text == '*':
        return None
    try:
        return [part(p, *spec) for p in text.split(',')]
    except ValueError:
        raise ValueError(f'bad {spec[0]}: {text}') from None


def clauses(parts):
    found = {}
    for text in map(str.strip, parts):
        name, eq, value = (x.strip() for x in text.partition('='))
        try:
            if name in found or not eq:
                raise ValueError
            if name in ('from', 'until'):
                if not re.fullmatch(r'\d{4}-\d\d-\d\d', value):
                    raise ValueError
                found[name] = date.fromisoformat(value)
            elif name == 'every' and re.fullmatch(r'0*[1-9][0-9]*w', value):
                found[name] = (int(value[:-1]), text)
            elif name == 'closed' and value in ('skip', 'run', 'next'):
                found[name] = value
            else:
                raise ValueError
        except ValueError:
            raise ValueError(f'bad clause: {text}') from None
    if 'every' in found and 'from' not in found:
        raise ValueError(f"bad clause: {found['every'][1]}")
    return found


def next_times(rule, after, count, closed=()):
    head, *rest = rule.split(';')
    texts = head.split()
    if len(texts) != 5:
        raise ValueError(f'bad rule: {head.strip()}')
    minute, hour, day, month, weekday = (field(t, s) for t, s in zip(texts, FIELDS))
    has = clauses(rest)
    closed = {date.fromisoformat(d) for d in closed}
    mode = has.get('closed', 'skip')
    start = datetime.strptime(after, '%Y-%m-%d %H:%M')

    def day_fits(d, p):
        last = calendar.monthrange(d.year, d.month)[1]
        if isinstance(p, set):
            return d.day in p
        if p[0] == 'last':
            return d.day == last - p[1]
        if p[1] > last:
            return False
        work = [n for n in range(1, last + 1) if date(d.year, d.month, n).weekday() < 5 and date(d.year, d.month, n) not in closed]
        return bool(work) and d.day == min(work, key=lambda n: (abs(n - p[1]), n))

    def weekday_fits(d, p):
        if isinstance(p, set):
            return d.isoweekday() in p
        if d.isoweekday() != p[1]:
            return False
        return d.day + 7 > calendar.monthrange(d.year, d.month)[1] if p[2] == 'L' else (d.day - 1) // 7 + 1 == int(p[2])

    def fits(d):
        if month and not any(d.month in p for p in month) or day and not any(day_fits(d, p) for p in day) or weekday and not any(weekday_fits(d, p) for p in weekday):
            return False
        if d < has.get('from', d) or d > has.get('until', d):
            return False
        if 'every' in has:
            monday = lambda x: x - timedelta(x.weekday())  # noqa: E731
            return (monday(d) - monday(has['from'])).days // 7 % has['every'][0] == 0
        return True
    minutes = sorted(set().union(*minute)) if minute else range(60)
    hours = sorted(set().union(*hour)) if hour else range(24)
    runs, back = set(), len(closed) + 1  # a run can move over at most every closed day
    for n in range(-back, 1831):
        d = start.date() + timedelta(n)
        if not fits(d):
            continue
        if d in closed and mode == 'skip':
            continue
        while d in closed and mode == 'next':
            d += timedelta(1)
        runs |= {t for h in hours for m in minutes if (t := datetime(d.year, d.month, d.day, h, m)) > start}
        if len(runs) >= count + 1440 * 2 * back:
            break
    return [t.strftime('%Y-%m-%d %H:%M') for t in sorted(runs)[:count]]
