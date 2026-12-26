"""More hard questions, for models that pass nearly all of run.py's: the same rules (seeded files, a computed answer)."""
import contextlib
import datetime as dt
import io
import sqlite3

NEW = []
NAMES = ['Mara', 'Tariq', 'Ilse', 'Bruno', 'Yuki', 'Nadia', 'Oscar', 'Priya']

# The quick set leaves out the two slowest to read: the long minutes and the disagreeing sources.
QUICK = ('only one fault counts', 'layer switched off', 'exception to an exception', 'first in real time', 'job across a clock change', 'empty values in sql',
         'iterators in your head', 'the caller it breaks', 'ledger with a repeat', 'tests to run', 'needle in many files', 'place in exact form')


def case(trap):
    def add(fn):
        NEW.append((fn.__name__.replace('_', ' '), trap, fn))
        return fn
    return add


def ran(source, call):
    """What CALL prints when SOURCE really runs."""
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        exec(source + '\n' + call, {'__name__': 'case'})  # our own generated code, never the model's
    return out.getvalue().strip()


@case('every function breaks its rule, but only one matters for this order')
def only_one_fault_counts(r):
    k = r.choice([80, 100, 120, 150])
    first, price = r.choice([(('shipping', 'discount'), k - 5), (('discount', 'shipping'), k + 10)])
    steps = ['gift', *first, 'member', 'rounding']
    right_code = {'gift': f't - 3 if t > {k * 3} else t', 'shipping': f't + 5 if t < {k} else t', 'discount': f't - 10 if t >= {k} else t',
                  'member': f't - 1 if member and t > 20 else t', 'rounding': 'int(t)'}
    code = {'gift': f't - 3 if t >= {k * 3} else t', 'shipping': f't + 5 if t <= {k} else t', 'discount': f't - 10 if t > {k} else t',
            'member': 't - 1 if t > 20 and member is not False else t', 'rounding': 'round(t)'}

    def total(use):
        t = price
        for s in steps:
            t = eval(use[s], {'t': t, 'member': False, 'int': int, 'round': round})  # our own text, above
        return t
    good = total(right_code)
    fixes = [s for s in steps if total({**code, s: right_code[s]}) == good]
    assert len(fixes) == 1 and total(code) != good
    order = list(code)
    r.shuffle(order)
    return (f'An order of {price} by a customer who is not a member comes out as {total(code)}, but the rules in RULES.md give {good}. Correcting exactly one '
            'function in steps.py gives the right total for this order. Which one?', 'the function name',
            {'steps.py': '\n\n'.join(f'def {s}(t, member):\n    return {code[s]}' for s in order) + '\n',
             'pipeline.txt': '# the order in which steps.py is applied\n' + '\n'.join(steps) + '\n',
             'RULES.md': f'- gift: 3 off when the total is over {k * 3}\n- shipping: 5 is added when the total is under {k}\n- discount: 10 off when the total is '
                         f'{k} or more\n- member: members get 1 off when the total is over 20; others do not\n- rounding: always down\n'},
            fixes[0], [s for s in steps if s != fixes[0]])


@case('a layer that switches another layer off')
def layer_switched_off(r):
    v = dict(zip(('defaults', 'team', 'user', 'project'), r.sample(range(11, 99), 4)))
    off = r.choice(['user', 'project'])
    where = r.choice(['team', 'defaults'])
    layers = ['defaults', 'team', 'user', 'project']
    files = {f'{n}.toml': (f'skip_layers = ["{off}"]\n' if n == where else '') + f'[network]\ntimeout = {v[n]}\nretries = {r.randint(1, 5)}\n' for n in layers}
    if off == 'user':  # the skipped file tries to switch off a layer itself, which must not count
        files['user.toml'] = 'skip_layers = ["project"]\n' + files['user.toml']
    files['CONFIG.md'] = ('Layers are read in this order, and a later one wins: defaults, team, user, project.\nA layer named in `skip_layers` is not read '
                          'at all, so nothing in it counts.\nThe command line wins over every file, except when the value is 0: then the files decide.\n')
    files['start.sh'] = 'exec app --network.timeout=0 --network.retries=3\n'
    right = [v[n] for n in layers if n != off][-1]
    return 'Which network timeout does the app started by start.sh use?', 'a number', files, str(right), ['0', *(str(x) for x in v.values() if x != right)]


@case('an exception to an exception')
def exception_to_an_exception(r):
    rows = []
    while True:
        rows = [(f'R{i + 1}', r.choice(['book', 'phone', 'gift card', 'lamp']), r.choice([5, 12, 16, 28, 33, 44]), r.choice(['yes', 'no']), r.choice(['yes', 'no']),
                 r.choice(['yes', 'no'])) for i in range(9)]

        def ok(x):
            _, item, days, opened, faulty, member = x
            if item == 'gift card':
                return False
            if opened == 'yes':
                return faulty == 'yes' and (days <= 14 or (member == 'yes' and days <= 30))
            return days <= (45 if member == 'yes' else 30)
        fits = [x[0] for x in rows if ok(x)]
        careless = [x[0] for x in rows if x[2] <= 30 and (x[3] == 'no' or x[4] == 'yes')]
        if 3 <= len(fits) <= 5 and careless != fits:
            break
    return ('Which requests in requests.csv are accepted?', 'the ids in any order, separated by commas',
            {'requests.csv': 'id,item,days_since_purchase,opened,faulty,member\n' + '\n'.join(','.join(map(str, x)) for x in rows) + '\n',
             'POLICY.md': '1. Goods can be returned up to 30 days after purchase. Members have 45 days.\n2. Opened goods are not taken back.\n3. Exception to rule 2: opened goods that are faulty can be returned, within 14 days '
                          'after purchase. Unopened goods, faulty or not, follow rule 1.\n4. For members the 14 days in rule 3 are 30 days.\n5. Gift cards are never '
                          'taken back, whatever the other rules say.\n'}, ', '.join(fits), [', '.join(careless)])


@case('clocks that disagree: the first line in the log is not the first in time')
def first_in_real_time(r):
    ahead, behind = r.randint(40, 90), r.randint(40, 90)
    skew = {'w1': 0, 'w2': ahead, 'w3': -behind}
    base = dt.datetime(2026, 5, 4, r.randint(8, 18), 20, 0)
    real = {w: base + dt.timedelta(seconds=s) for w, s in zip(r.sample(list(skew), 3), (0, 12, 25))}
    jobs = dict(zip(skew, r.sample(['index', 'thumbs', 'mail', 'sync', 'export'], 3)))
    lines = []
    for w, t in real.items():
        shown = t + dt.timedelta(seconds=skew[w])
        lines += [(shown - dt.timedelta(seconds=100), w, f'{jobs[w]} started'), (shown - dt.timedelta(seconds=9), w, f'{jobs[w]} WARN slow disk'),
                  (shown, w, f'{jobs[w]} FAILED exit 1')]
    lines.sort()
    first = min(real, key=real.get)
    wrong = [jobs[w] for w in skew if w != first]
    return ('Which job really failed first?', 'the job name alone, without the worker',
            {'all.log': '\n'.join(f'{t:%H:%M:%S} {w} {m}' for t, w, m in lines) + '\n',
             'clocks.md': f'The log shows each worker\'s own clock. Checked against the time server today: w1 is right, w2 is {ahead} s ahead, w3 is {behind} s behind.\n'},
            jobs[first], wrong)


@case('two time zones and a clock change in between')
def job_across_a_clock_change(r):
    change = r.choice([dt.datetime(2026, 3, 29, 1), dt.datetime(2026, 10, 25, 1), dt.datetime(2026, 3, 8, 7), dt.datetime(2026, 11, 1, 6)])

    def berlin(u):
        return u + dt.timedelta(hours=2 if dt.datetime(2026, 3, 29, 1) <= u < dt.datetime(2026, 10, 25, 1) else 1)

    def york(u):
        return u - dt.timedelta(hours=4 if dt.datetime(2026, 3, 8, 7) <= u < dt.datetime(2026, 11, 1, 6) else 5)
    start = change - dt.timedelta(minutes=r.randint(300, 900))
    minutes = r.randint(1000, 1900)
    end = start + dt.timedelta(minutes=minutes)
    a, b = berlin(start), york(end)
    naive = int((b - a).total_seconds() // 60) + 360
    text = lambda m: f'{m // 60}:{m % 60:02d}'  # noqa: E731
    return ('How long did the job run?', 'hours and minutes as H:MM',
            {'job.log': f'started {a:%Y-%m-%d %H:%M} (Berlin time)\nfinished {b:%Y-%m-%d %H:%M} (New York time)\n',
             'zones.md': 'Berlin: UTC+1, and UTC+2 from 2026-03-29 01:00 UTC to 2026-10-25 01:00 UTC.\nNew York: UTC-5, and UTC-4 from 2026-03-08 07:00 UTC to '
                         '2026-11-01 06:00 UTC.\n'}, text(minutes), [text(naive), text(minutes + 60), text(minutes - 60)])


@case('empty values in SQL: NOT IN and a LEFT JOIN with a condition')
def empty_values_in_sql(r):
    who = r.sample(NAMES, 6)
    boss = [None, who[0], who[0], who[1], who[1], r.choice([None, who[2]])]
    pay = [(r.choice(who[1:]), r.choice(['paid', 'open', None])) for _ in range(7)]
    schema = ('CREATE TABLE staff(name TEXT, boss TEXT);\nCREATE TABLE claims(name TEXT, state TEXT);\n'
              + ''.join(f'INSERT INTO staff VALUES({a!r}, {"NULL" if b is None else repr(b)});\n' for a, b in zip(who, boss))
              + ''.join(f'INSERT INTO claims VALUES({a!r}, {"NULL" if b is None else repr(b)});\n' for a, b in pay))
    queries = ['SELECT count(*) FROM staff WHERE name NOT IN (SELECT boss FROM staff)',
               "SELECT count(*) FROM staff s LEFT JOIN claims c ON c.name = s.name WHERE c.state <> 'paid'",
               "SELECT count(*) FROM staff s LEFT JOIN claims c ON c.name = s.name AND c.state = 'open'",
               'SELECT count(state) + count(DISTINCT state) FROM claims']
    db = sqlite3.connect(':memory:')
    db.executescript(schema)
    got = [db.execute(q).fetchone()[0] for q in queries]
    db.close()
    bosses = len([w for w in who if w not in boss])
    return ('What do the four queries in q.sql return, in order?', 'four numbers separated by commas',
            {'data.sql': schema, 'q.sql': ';\n'.join(queries) + ';\n'}, ', '.join(map(str, got)), [', '.join(map(str, [bosses, *got[1:]]))])


@case('an iterator used twice, a late-bound name and a shadowed one')
def iterators_in_your_head(r):
    a, b, c, d = r.sample(range(2, 12), 4)
    src = (f'def rows():\n    for n in ({a}, {b}, {c}, {d}):\n        yield n\n\n\ndef main():\n    data = rows()\n    big = (n for n in data if n > limit)\n    limit = {sorted((a, b, c, d))[1]}\n'
           f'    first = next(big)\n    pairs = list(zip(data, big))\n    left = sum(data)\n    calls = [lambda: k for k in range({a})]\n    k = {b}\n'
           f'    twice = map(str, [first, left])\n    joined = "".join(twice) + "".join(twice)\n    return first, len(pairs), left, calls[0]() + k, len(joined)\n')
    right = ran(src, 'print(*main(), sep=", ")')
    v = right.split(', ')
    return 'What does main() return?', 'five numbers separated by commas', {'rows.py': src}, right, \
        [', '.join([*v[:3], str(int(v[3]) - a + 1), v[4]]), ', '.join([*v[:4], str(2 * int(v[4]))])]


@case('a change that is safe for every caller but one')
def the_caller_it_breaks(r):
    safe = ['i = find(n)\n    return 0 if i is None or i == -1 else i', 'return (find(n) or 0) > 0', 'return find(n) == 0', 'return NAMES[find(n)] if n in NAMES else ""',
            'return [i for i in (find(n),) if i in range(9)]', 'return max(find(n) or 0, 0)']
    bad = r.choice(['return "missing" if find(n) == -1 else "there"', 'return {-1: "new"}.get(find(n), "known")', 'return find(n) in (0, 2, -1)'])
    bodies = r.sample(safe, 5) + [bad]
    r.shuffle(bodies)
    names = r.sample(['label', 'route', 'badge', 'order', 'group', 'title'], 6)
    stock = r.sample(NAMES, 4)
    old = f'NAMES = {stock!r}\n\n\ndef find(n):\n    return NAMES.index(n) if n in NAMES else -1\n'
    new = old.replace('else -1', 'else None')
    callers = '\n\n'.join(f'def {k}(n):\n    {b}' for k, b in zip(names, bodies)) + '\n'
    call = f'print([[f(n) for n in NAMES + ["Zed"]] for f in ({", ".join(names)})])'
    before, after = eval(ran(old + callers, call)), eval(ran(new + callers, call))  # lists our own code printed
    broken = [k for k, x, y in zip(names, before, after) if x != y]
    assert len(broken) == 1
    return ('After change.diff, exactly one function in callers.py returns something different for some name. Which one?', 'the function name',
            {'change.diff': '--- a/find.py\n+++ b/find.py\n@@ def find(n):\n-    return NAMES.index(n) if n in NAMES else -1\n+    return NAMES.index(n) if n in NAMES else None\n',
             'find.py': new, 'callers.py': 'from find import NAMES, find\n\n\n' + callers}, broken[0], [k for k in names if k != broken[0]])


@case('refunds, two currencies and a row that was sent twice')
def ledger_with_a_repeat(r):
    rate = r.choice([1.25, 1.2, 1.5])
    rows = [(f'T{r.randint(100, 999)}{chr(97 + i)}', r.choice(['sale', 'sale', 'sale', 'refund']), r.randint(2, 30) * 4, r.choice(['EUR', 'EUR', 'USD']),
             r.choice(['settled', 'settled', 'settled', 'pending'])) for i in range(16)]
    twice = next(x for x in rows if x[1] == 'sale' and x[4] == 'settled')
    total = lambda rs: sum((1 if x[1] == 'sale' else -1) * x[2] * (rate if x[3] == 'EUR' else 1) for x in rs if x[4] == 'settled')  # noqa: E731
    text = lambda n: f'{n:.2f}'  # noqa: E731
    shown = rows + [twice]
    return ('What is the settled balance in USD?', 'the amount with two decimals and no currency sign',
            {'ledger.csv': 'id,kind,amount,currency,state\n' + '\n'.join(','.join(map(str, x)) for x in shown) + '\n',
             'NOTES.md': f'1 EUR = {rate} USD. A refund is subtracted; its amount is written without a minus sign.\nThe export can repeat a row: rows with the same id are '
                         'one transaction and count once.\nPending rows are not part of the balance.\n'},
            text(total(rows)), [text(total(shown)), text(total([(*x[:4], 'settled') for x in rows]))])


@case('a late note takes back one of several changes')
def change_taken_back(r):
    start = r.randint(20, 60) * 10
    steps = r.sample(range(1, 9), 3)
    topics = ['parking', 'the coffee machine', 'desk plants', 'the summer party', 'badge photos', 'meeting rooms', 'the newsletter', 'recycling']
    notes = [f'We talked about {r.choice(topics)}. {r.choice(NAMES)} will look into it and report in week {r.randint(20, 50)}. Cost so far: {r.randint(20, 90) * 10} euro.'
             for _ in range(170)]
    notes[8] = f'The upload limit is set to {start} MB per day for every customer.'
    notes[45] = f'Customers complained about the daily cap on what they can send us. It goes up by {steps[0] * 10} MB.'
    notes[90] = f'The storage team asked for relief: the same cap goes down by {steps[1] * 10} MB until further notice.'
    notes[120] = f'The download limit is set to {start + 70} MB per day.'
    notes[133] = f'One more step for customers who send a lot: the cap from entry 9 rises by another {steps[2] * 10} MB.'
    notes[160] = 'The storage team has its new disks. What was decided for them in entry 91 no longer holds.'
    right = start + 10 * (steps[0] + steps[2])
    return ('How many MB may a customer upload per day after the last entry?', 'a number',
            {'minutes.md': '# Minutes\n' + '\n'.join(f'{i + 1}. {n}' for i, n in enumerate(notes)) + '\n'}, str(right),
            [str(right - 10 * steps[1]), str(start), str(start + 70)])


@case('two sources disagree; sometimes a third settles it, sometimes nothing does')
def sources_that_disagree(r):
    a, b = r.sample([8443, 9443, 7443, 8843, 9843], 2)
    settled = r.random() < .5
    third = (f'2026-06-02: the gateway moved to its new port. The deploy file was changed the same day; the handbook was not.\n' if settled else
             '2026-06-02: the gateway moved to its new port. One of the two files was changed the same day.\n')
    return ('Which port does the gateway listen on today?', 'the port number, or "unknown" when the files do not settle which one is right',
            {'handbook.md': f'The gateway listens on port {a}.\n', 'deploy.yaml': f'gateway:\n  port: {b}\n', 'log.md': third},
            str(b) if settled else 'unknown', [str(a), 'unknown' if settled else str(b)])


@case('tests that reach a file through other files')
def tests_to_run(r):
    mods = r.sample(['paths', 'cache', 'render', 'mail', 'users', 'money', 'dates', 'store'], 8)
    target = mods[0]
    uses = {mods[1]: [target], mods[2]: [mods[1]], mods[3]: [mods[4]], mods[4]: [], mods[5]: [mods[2], mods[4]], mods[6]: [], mods[7]: [mods[6]]}
    src = {f'{m}.py': ''.join(f'import {u}\n' for u in uses.get(m, [])) + f'\n\ndef run_{m}(x):\n    return x\n' for m in mods}
    lazy, fake = mods[7], mods[3]
    src[f'{lazy}.py'] = f'import {mods[6]}\n\n\ndef run_{lazy}(x):\n    import {target}\n    return {target}.run_{target}(x)\n'
    src[f'{fake}.py'] = f'import {mods[4]}\n# import {target}  (not needed since the rewrite)\n\n\ndef run_{fake}(x):\n    return "{target}"\n'
    uses[lazy].append(target)

    def reach(m, seen=()):
        return m == target or any(reach(u) for u in uses.get(m, []))
    order = mods[1:]
    r.shuffle(order)
    src['tests.txt'] = '\n'.join(f'test_{i + 1}: imports {m}' for i, m in enumerate(order)) + '\n'
    fits = [f'test_{i + 1}' for i, m in enumerate(order) if reach(m)]
    direct = [f'test_{i + 1}' for i, m in enumerate(order) if target in uses.get(m, [])]
    return (f'{target}.py changed. Which tests must run, if a test must run whenever it reaches that file through imports, directly or through other files? An import '
            'inside a function counts.', 'the test names in any order, separated by commas', src, ', '.join(fits), [', '.join(direct)])


@case('one fact spread over many small files')
def needle_in_many_files(r):
    hosts = ['db-north', 'db-south', 'db-old']
    alias = {'main': 'db-north', 'archive': 'db-old', 'reports': 'archive', 'billing': 'main', 'audit': 'reports', 'search': 'db-south'}
    services = r.sample(['cart', 'login', 'stock', 'offers', 'rating', 'invoice', 'refund', 'export', 'import', 'alerts', 'chat', 'maps', 'photos', 'queue', 'quota', 'tags', 'teams',
                         'theme', 'tokens', 'trends', 'video', 'wallet', 'wishlist', 'zones'], 24)
    pick = {s: r.choice(['main', 'billing', 'search', 'db-north', 'db-south']) for s in services}
    chosen = r.sample(services, 3)
    pick.update({chosen[0]: 'audit', chosen[1]: 'reports', chosen[2]: 'archive'})
    switched_off = chosen[2]

    def host(x):
        while x not in hosts:
            x = alias[x]
        return x
    files = {f'{s}.yaml': f'service: {s}\nenabled: {"false" if s == switched_off else "true"}\nreplicas: {r.randint(1, 6)}\nconnects_to: {pick[s]}\n' for s in services}
    files['aliases.yaml'] = ''.join(f'{k}: {v}\n' for k, v in alias.items())
    fits = sorted(s for s in services if host(pick[s]) == 'db-old' and s != switched_off)
    return ('db-old is switched off tonight. Which enabled services lose their database? A connects_to value is a host or a name in aliases.yaml.',
            'the service names in any order, separated by commas', files, ', '.join(fits), [', '.join(sorted(chosen)), fits[0], fits[1]])


@case('an exact place in an exact form')
def place_in_exact_form(r):
    n = r.sample(range(10, 90), 4)
    pad = lambda k: ''.join(f'OPTION_{r.randint(100, 999)} = {r.randint(1, 99)}\n' for _ in range(k))  # noqa: E731
    text = (pad(r.randint(4, 9)) + f'BATCH_SIZE = {n[0]}\n' + pad(r.randint(3, 8)) + f'# BATCH_SIZE = {n[1]}\n' + pad(r.randint(3, 8)) + f'BATCH_SIZE = {n[2]}\n'
            + pad(r.randint(3, 8)) + f'MAX_BATCH_SIZE = {n[3]}\n' + pad(3))
    lines = text.splitlines()
    at = lines.index(f'BATCH_SIZE = {n[2]}') + 1
    first = lines.index(f'BATCH_SIZE = {n[0]}') + 1
    return ('Which line of settings.py sets the BATCH_SIZE that other files get when they import it?', 'the place and the value in exactly this form: settings.py:LINE=VALUE, '
            'with no spaces', {'settings.py': text}, f'settings.py:{at}={n[2]}', [f'settings.py:{first}={n[0]}', f'settings.py:{len(lines) - 3}={n[3]}'])
