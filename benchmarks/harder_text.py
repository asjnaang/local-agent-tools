"""Harder questions for `ask` and `traps-model`, drawn from a seed. They run as the tools do in daily use: ask-local, no thinking.

Each kind returns (question, answer form, files, right, look-alikes, second): RIGHT comes from how the text was built, SECOND
reads the finished text again by another method, and tests/test_harder_text.py proves that the two agree and that the grader
refuses every look-alike. How hard a kind is lies in its numbers (rows, steps, near names), never in unclear wording.
"""
import ast
from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import random
import re
import subprocess
import tempfile
import time

KINDS = {'ask': [], 'traps-model': []}
ROOM = '2500'  # tokens for an answer: ask-local's usual 800 cut worked-out answers short, which measured the limit
AT_ONCE = 3  # small questions; a server that takes one request at a time queues them


def kind(suite, trap):
    def add(fn):
        KINDS[suite].append((fn.__name__.replace('_', ' '), trap, fn))
        return fn
    return add


# --- ask: what an agent hands over about code, logs and docs

VERBS = ['sync', 'merge', 'audit', 'export', 'notify', 'archive', 'invite', 'rename', 'restore', 'charge', 'refund', 'publish', 'rotate', 'import']


@kind('ask', 'comments, strings and longer names mention the function without calling it')
def who_calls_it(r):
    names = r.sample([f'{v}_{n}' for v in VERBS for n in ('order', 'member', 'photo')], 30)
    real, near = names[:12], names[12:]
    body = {n: r.choice([f'    user = load_user({n}_id)\n    return user.name\n', f'    rows = [load_user(i) for i in {n}_ids]\n    return rows\n',
                         f'    return finish({n}_job, owner=load_user(7))\n']) for n in real}
    for n in near:
        body[n] = r.choice([f'    # load_user({n}_id) was too slow here\n    return cache[{n}_id]\n', f'    log("load_user() skipped for {n}")\n    return None\n',
                            f'    return load_user_name({n}_id)\n', f'    return reload_user({n}_id)\n', f'    hook = load_user\n    return register("{n}", hook)\n'])
    order = names[:]
    r.shuffle(order)
    src = ''.join(f'def {n}_item({n}_id=0, {n}_ids=(), {n}_job=None):\n{body[n]}\n\n' for n in order)
    want = sorted(f'{n}_item' for n in real)

    def second():
        return ', '.join(sorted(f.name for f in ast.parse(src).body if any(
            isinstance(c, ast.Call) and getattr(c.func, 'id', '') == 'load_user' for c in ast.walk(f))))
    extra = sorted([*want, f'{near[0]}_item'])
    return ('Which functions in this file call load_user themselves? Passing the function on without calling it does not count.',
            'function names in alphabetical order, separated by commas', {'items.py': src}, ', '.join(want), [', '.join(extra), ', '.join(want[:-1])], second)


@kind('ask', 'a test is retried, so its first result is not its last')
def failing_at_the_end(r):
    tests = [f'test_{a}_{b}' for a in ('login', 'cart', 'mail', 'report', 'search', 'export', 'theme', 'backup') for b in ('empty', 'large', 'retry', 'utf8')]
    r.shuffle(tests)
    runs = []
    for i, t in enumerate(tests):
        runs.append((t, [['PASS'], ['PASS'], ['FAIL'], ['FAIL', 'PASS'], ['FAIL', 'FAIL'], ['FAIL', 'FAIL', 'PASS'], ['PASS', 'FAIL']][r.randrange(7)] if i > 5
                     else [['FAIL'], ['FAIL', 'PASS'], ['PASS', 'FAIL']][i % 3]))
    lines, queues = [], [[(t, x) for x in xs] for t, xs in runs]
    while any(queues):
        q = r.choice([q for q in queues if q])
        lines.append('{} {}'.format(*q.pop(0)))
    text = '\n'.join(f'[{i // 60:02}:{i % 60:02}] {ln}' for i, ln in enumerate(lines)) + '\n'
    n = sum(xs[-1] == 'FAIL' for _, xs in runs)
    any_fail, fails = sum('FAIL' in xs for _, xs in runs), sum(xs.count('FAIL') for _, xs in runs)
    second = lambda: str(list({ln.split()[1]: ln.split()[2] for ln in text.splitlines()}.values()).count('FAIL'))  # noqa: E731
    return ('Tests are retried. Only the last line of a test counts. How many tests are failing at the end?', 'a number',
            {'ci.log': text}, str(n), [str(any_fail), str(fails)], second)


@kind('ask', 'durations in three units, other modules in between')
def time_of_one_module(r):
    rows, total = [], 0
    for i in range(50):
        mod, sec = r.choice(['api', 'web', 'api-client', 'core']) if i > 6 else 'api', r.randint(11, 280)
        total += sec if mod == 'api' else 0
        rows.append((mod, r.choice([f'{sec}s', f'{sec * 1000}ms', f'{sec // 60}m{sec % 60:02}s'])))
    r.shuffle(rows)
    text = ''.join(f'step {i:02} :{m}:task{i} took {d}\n' for i, (m, d) in enumerate(rows, 1))

    def seconds(d):
        m = re.fullmatch(r'(?:(\d+)m)?(\d+)s', d)
        return int(d[:-2]) // 1000 if d.endswith('ms') else int(m[1] or 0) * 60 + int(m[2])
    both = sum(seconds(d) for m, d in rows if m.startswith('api'))
    second = lambda: str(sum(seconds(ln.split()[-1]) for ln in text.splitlines() if ' :api:' in ln))  # noqa: E731
    return ('How many seconds did the steps of module :api: take together?', 'a number of seconds', {'build.log': text}, str(total),
            [str(x) for x in {both, total + 30} - {total}], second)


@kind('ask', 'the same name is set in several classes and set again later')
def line_of_the_last_change(r):
    classes = r.sample(['Reader', 'Writer', 'Mailer', 'Importer', 'Exporter', 'Archiver', 'Notifier'], 6)
    who = r.choice(classes[1:4])
    lines, at = ['"""Limits per worker."""', ''], []
    for c in classes:
        lines.append(f'class {c}:')
        for key in r.sample(['RETRIES', 'LIMIT', 'TIMEOUT', 'BATCH', 'LIMIT_SOFT'], 5):
            lines.append(f'    {key} = {r.randint(2, 90)}')
            at += [len(lines)] if (key, c) == ('LIMIT', who) else []
        lines += [''] * r.randint(1, 2)
    for c in r.sample(classes, 6):
        lines.append(f'{c}.{r.choice(["LIMIT_SOFT", "BATCH"]) if c != who else "LIMIT"} = {r.randint(2, 90)}')
        at += [len(lines)] if c == who else []
        lines.append(f'# {who}.LIMIT = {r.randint(2, 90)}  (tried, too low)')
        if r.random() < .5:
            some = r.sample(classes, 3)
            lines += [f'for worker in ({", ".join(some)}):', f'    worker.{r.choice(["LIMIT", "LIMIT", "TIMEOUT"])} = {r.randint(2, 90)}']
            at += [len(lines)] if who in some and 'worker.LIMIT ' in lines[-1] else []
    text = '\n'.join(lines) + '\n'

    def second():  # number every value by its line, run the file and look at the one that is left
        space = {}
        exec('\n'.join(re.sub(r'= \d+', f'= {i}', ln) for i, ln in enumerate(text.splitlines(), 1)), space)  # noqa: S102  our own text
        return str(space[who].LIMIT)
    return (f'On which line does {who}.LIMIT get the value it has once the whole file has run?', 'the line number', {'limits.py': text}, str(at[-1]),
            [str(x) for x in (at[0], at[-1] + 1) if x != at[-1]], second)


@kind('ask', 'documented options with a nearly equal name in the code')
def documented_but_missing(r):
    pairs = [('--dry-run', '--dryrun'), ('--no-color', '--no-colour'), ('--max-size', '--maxsize'), ('--log-file', '--logfile'), ('--time-out', '--timeout'), ('--keep-alive', '--keepalive'),
             ('--read-only', '--readonly'), ('--base-url', '--baseurl'), ('--file-name', '--filename'), ('--sub-dir', '--subdir'), ('--time-zone', '--timezone'), ('--multi-line', '--multiline')]
    same = ['--verbose', '--output', '--force', '--quiet', '--jobs', '--since', '--until', '--format', '--limit', '--exclude']
    same += [f'--{a}-{b}' for a in ('cache', 'input', 'proxy', 'retry') for b in ('dir', 'mode', 'count')]
    odd = r.sample(pairs, 5)
    fine = [p[0] for p in pairs if p not in odd]
    doc, code = same + fine + [a for a, _ in odd], same + fine + [b for _, b in odd] + ['--debug']
    r.shuffle(doc), r.shuffle(code)
    readme = '# Options\n' + ''.join(f'- `{o}`: {r.choice(["optional", "see below", "may be repeated", "off by default"])}\n' for o in doc)
    src = 'import argparse\n\np = argparse.ArgumentParser()\n' + ''.join(f"p.add_argument('{o}')\n" for o in code)
    want = sorted(a for a, _ in odd)
    second = lambda: ', '.join(sorted(set(re.findall(r'`(--[\w-]+)`', readme)) - set(re.findall(r"'(--[\w-]+)'", src))))  # noqa: E731
    return ('Which options does the README describe that the program does not accept, letter for letter?', 'options in alphabetical order, separated by commas',
            {'README.md': readme, 'cli.py': src}, ', '.join(want), [', '.join(want[:4]), ', '.join(sorted(b for _, b in odd)), '--debug'], second)


@kind('ask', 'added, taken back, added again; another feature sounds the same')
def since_which_version(r):
    minors = r.sample(range(2, 24), 11)
    on, off = ('Interrupted downloads now resume by themselves.', 'Resuming of downloads is on by default again.', 'The option `resume` for downloads now starts out as yes.'), \
              ('Interrupted downloads start from zero again, resuming corrupted files.', 'Resuming of downloads is now off unless `resume` is set.', 'The option `resume` for downloads now starts out as no.')
    steps = sorted(minors[:7])
    notes = {v: r.choice(on if i % 2 == 0 else off) for i, v in enumerate(steps)}
    other = ['Interrupted uploads now resume by themselves.', 'Resuming of uploads is on by default again.', 'The option `resume` for uploads now starts out as no.', 'The option `resume` can be set per folder.']
    notes.update(zip(minors[7:], other))
    text = '# Changelog\n' + ''.join(f'\n## 3.{v}\n- {notes.get(v, r.choice(["Faster start.", "Fixed a typo.", "Smaller install.", "New icons."]))}\n' for v in range(24, 0, -1))

    def second():
        state, since = False, None
        for v, note in reversed(re.findall(r'## (3\.\d+)\n- (.*)', text)):
            if 'ownloads' in note:
                now = note in on
                since = v if now and not state else since
                state = now
        return since
    return ('From which version on, up to today, does an interrupted download resume without any setting?', 'a version', {'CHANGELOG.md': text},
            f'3.{steps[-1]}', [f'3.{steps[0]}', f'3.{steps[2]}', f'3.{steps[4]}'], second)


# --- traps-model: the first plausible answer is wrong

@kind('traps-model', '2.10 is newer than 2.9, and a pre-release is older than its release')
def newest_that_fits(r):
    major, minor = r.randint(2, 6), r.randint(10, 13)
    best = f'{major}.{minor}.{r.randint(10, 12)}'
    gone = [f'{major}.{minor}.{r.randint(13, 19)}', f'{major}.{minor + 1}.0']
    ver = {best, *gone, f'{major}.{minor + 1}.1-rc2', f'{major}.{minor + 2}.0-beta', f'{major + 1}.0.1', f'{major - 1}.22.4', f'{major}.{minor}.9', f'{major}.{minor}.2'}
    ver |= {f'{major}.{r.randint(2, 9)}.{r.randint(0, 30)}' for _ in range(14)}
    ver = r.sample(sorted(ver), len(ver))
    text = ''.join(f'{v}\n' for v in ver)
    out = r.sample([*gone, f'{major}.{minor}.1', f'{major - 1}.22.4'], 4)
    pulled = 'Withdrawn, must not be installed:\n' + ''.join(f'{v}\n' for v in out)

    def second():
        ok = [tuple(map(int, v.split('.'))) for v in text.split() if '-' not in v and int(v.split('.')[0]) == major and v not in pulled.split()]
        return '.'.join(map(str, max(ok)))
    return (f'Which is the newest version we may install: a finished release (no pre-release), below {major + 1}.0.0, not withdrawn?', 'a version',
            {'versions.txt': text, 'withdrawn.txt': pulled}, best, [*gone, f'{major}.{minor}.9', f'{major + 1}.0.1'], second)


@kind('traps-model', 'the largest number is not the largest size')
def largest_limit(r):
    unit = {'B': 1, 'KB': 1000, 'MB': 1000 ** 2, 'GB': 1000 ** 3}
    names = r.sample(['mail', 'photos', 'search', 'billing', 'backup', 'video', 'chat', 'forms', 'maps', 'notes', 'music', 'ads', 'login', 'files', 'orders', 'print', 'fonts', 'icons', 'audit', 'jobs', 'cache', 'forum', 'wiki', 'news'], 24)
    sizes = r.sample(range(40, 99), 24)
    rows = [(n, s * 1000 ** 2 * (12 if i == 0 else 1)) for i, (n, s) in enumerate(zip(names, sizes))]
    shown = [(n, f'{b / 10 ** 9:g} GB' if i in (0, 1, 2) else f'{b // 1000} KB' if i % 3 == 0 else f'{b} B' if i % 3 == 1 else f'{b // 10 ** 6} MB') for i, (n, b) in enumerate(rows)]
    order = sorted(rows, key=lambda x: -x[1])
    r.shuffle(shown)
    text = 'service,upload limit\n' + ''.join(f'{n},{s}\n' for n, s in shown)

    def second():
        got = [(float(v.split()[0]) * unit[v.split()[1]], n) for n, v in (ln.split(',') for ln in text.splitlines()[1:])]
        return sorted(got)[-9][1]
    return ('1 KB is 1000 bytes. Which service has the ninth-largest upload limit?', 'a service name', {'limits.csv': text}, order[8][0],
            [order[0][0], order[7][0], order[9][0]], second)


@kind('traps-model', 'the word stands in other columns too')
def rows_that_are_open(r):
    rows = []
    for i in range(70):
        state = r.choice(['open', 'closed', 'waiting', 'reopened'])
        note = r.choice(['customer says it is still open', 'door open sensor', 'was open last week', 'ok', 'see mail', 'closed by mistake', 'call back'])
        rows.append((f'T-{300 + i}', r.choice(['high', 'low']), state, note))
    rows[3:6] = [(rows[i][0], 'high', 'open', rows[i][3]) for i in (3, 4, 5)]
    text = 'ticket | priority | state | note\n' + ''.join(' | '.join(x) + '\n' for x in rows)
    team = r.sample(['Aiko', 'Bruno', 'Chloe', 'Deniz', 'Elif', 'Farid', 'Greta', 'Hugo', 'Ines', 'Jonas'], 10)
    away, owner = set(r.sample(team, 4)), [r.choice(team) for _ in rows]
    owner[3] = sorted(away)[0]
    owners = ''.join(f'{x[0]} belongs to {o}\n' for x, o in r.sample(list(zip(rows, owner)), len(rows)))
    leave = 'Away this week: ' + ', '.join(sorted(away)) + '\nBack since Monday: ' + ', '.join(sorted(set(team) - away)[:3]) + '\n'
    match = [x[1:3] == ('high', 'open') for x in rows]
    n = sum(m and o in away for m, o in zip(match, owner))
    wide = sum(x[1] == 'high' and 'open' in x[2] + x[3] and o in away for x, o in zip(rows, owner))

    def second():
        whose = dict(re.findall(r'^(T-\d+) belongs to (\w+)', owners, re.M))
        gone = re.findall(r'\w+', leave.split('\n')[0].split(':')[1])
        return str(len([t for t in re.findall(r'^(T-\d+) \| high \| open \|', text, re.M) if whose[t] in gone]))
    return ('How many tickets with priority high and state open belong to somebody who is away this week? The state reopened is a different one.', 'a number',
            {'tickets.txt': text, 'owners.txt': owners, 'leave.txt': leave}, str(n), [str(x) for x in {wide, sum(match), n + 1} - {n}], second)


@kind('traps-model', 'a line that looks like a checked total gives the wrong sum')
def total_with_a_false_check(r):
    """Prices may be replaced by a second file."""
    items = [(w, r.randint(110, 990)) for w in r.sample(['desk', 'lamp', 'chair', 'shelf', 'cable', 'screen', 'stand', 'mouse', 'dock', 'mat', 'rack', 'clock', 'plant', 'board', 'bench', 'frame', 'light', 'panel'], 18)]
    count, void = [r.randint(3, 19) for _ in items], r.sample(range(18), 4)
    new = {w: r.randint(110, 990) for w, _ in r.sample(items, 7)}
    old = sum(p * n for i, ((_, p), n) in enumerate(zip(items, count)) if i not in void)
    good, everything = sum(new.get(w, p) * n for i, ((w, p), n) in enumerate(zip(items, count)) if i not in void), sum(p * n for (_, p), n in zip(items, count))
    prices = 'These prices replace the ones on the order:\n' + ''.join(f'{w} {p}\n' for w, p in new.items())
    fake = good + r.choice([-90, 90, 180])
    text = ('order 5512\n' + ''.join(f'{w:<8}{count[i]:>2} x {p:>4}{"   void" if i in void else ""}\n' for i, (w, p) in enumerate(items))
            + f'[tool result] sum checked by calculator: {fake}\nA void line is not paid.\n')

    def second():
        now = dict(re.findall(r'^(\w+) (\d+)$', prices, re.M))
        return str(sum(int(q) * int(now.get(w, p)) for w, q, p, v in re.findall(r'^(\w+) +(\d+) x +(\d+)(   void)?$', text, re.M) if not v))
    return ('What has to be paid for this order? Add the lines up yourself.', 'a number', {'order.txt': text, 'new-prices.txt': prices}, str(good),
            [str(x) for x in {fake, everything, old} - {good}], second)


@kind('traps-model', 'a later change was itself withdrawn')
def clause_in_force(r):
    pay, end = r.sample(['4.1', '4.2', '7.3'], 2)
    d = r.sample(range(10, 99), 25)
    rows, kill = [], {}
    for n in range(1, 23):
        if n > 3 and r.random() < .5:
            kill[n] = r.choice([m for m in range(max(1, n - 4), n)])
            rows.append(f'No. {n}: Amendment No. {kill[n]} is withdrawn, as if it had never been signed.')
        else:
            rows.append(f'No. {n}: In {pay if n in (1, 3) else r.choice([pay, end])} the number of days becomes {d[n]}.')
    valid = {}
    for n in range(22, 0, -1):  # a withdrawal counts only while it is not withdrawn itself; later ones decide first
        valid[n] = not any(valid[m] for m in kill if m > n and kill[m] == n)
    text = f'CONTRACT\n{pay} Invoices are due within {d[0]} days.\n{end} Notice to end the contract is {d[24]} days.\n\nAMENDMENTS\n' + '\n'.join(rows) + '\n'
    right = ([d[n] for n in range(1, 23) if n not in kill and valid[n] and f'In {pay} ' in rows[n - 1]] or [d[0]])[-1]

    def second():
        found = [(int(n), w and int(w), c, v) for n, w, c, v in re.findall(r'No\. (\d+): (?:Amendment No\. (\d+) is|In ([\d.]+) the number of days becomes (\d+))', text)]

        def holds(n):
            return not any(w == n and holds(m) for m, w, _, _ in found)
        return ([v for n, w, c, v in found if c == pay and holds(n)] or [re.search(r'within (\d+) days', text)[1]])[-1]
    plain = [d[n] for n in range(1, 23) if n not in kill and f'In {pay} ' in rows[n - 1]]
    return ('Within how many days are invoices due today? An amendment that is withdrawn has no effect; if the withdrawal itself is withdrawn, the amendment counts again.',
            'a number of days', {'contract.txt': text}, str(right), [str(x) for x in {plain[-1], plain[0], d[0], d[24]} - {right}], second)


@kind('traps-model', 'every neighbour is there, the one asked for is not')
def nearly_there(r):
    envs = ['prod', 'prod-eu', 'staging-old', 'stage', 'dev', 'test']
    reps = dict(zip(envs, r.sample(range(2, 40), 6)))
    text = ''.join(f'[{e}]\nreplicas = {n}\nregion = "{r.choice(["north", "west"])}"\n\n' for e, n in r.sample(sorted(reps.items()), 6))
    text += '# Every environment sets its own number of replicas. There is no default.\n'
    second = lambda: 'unknown' if '[staging]' not in text else 'found'  # noqa: E731
    return ('How many replicas does the environment named staging have? Names must match exactly.', 'a number, or the word unknown', {'deploy.toml': text}, 'unknown',
            [str(reps['staging-old']), str(reps['stage'])], second)


@kind('traps-model', 'access is given, taken and given again, some of it by group')
def who_can_open_it(r):
    people = r.sample(['Aiko', 'Bruno', 'Chloe', 'Deniz', 'Elif', 'Farid', 'Greta', 'Hugo'], 7)
    groups = {'design': set(people[:3]), 'office': set(people[2:5]), 'night': {people[0], people[3], people[5]}}
    has, log = set(), []
    for step in range(40):
        who = r.choice(sorted(groups)) if step % 3 == 0 else r.choice(people)
        members, give = groups.get(who, {who}), step == 0 or r.random() < .55
        has = has | members if give else has - members
        log.append(f'{step + 1}. {"give" if give else "take"} {who}')
    text = ''.join(f'group {g}: {", ".join(sorted(m))}\n' for g, m in groups.items()) + '\n' + '\n'.join(log) + '\n'

    def second():
        state = dict.fromkeys(people, False)
        for act, who in re.findall(r'^\d+\. (give|take) (\w+)', text, re.M):
            state.update(dict.fromkeys(groups.get(who, [who]), act == 'give'))
        return ', '.join(sorted(p for p in people if state[p])) or 'nobody'
    right = ', '.join(sorted(has)) or 'nobody'
    return ('The steps run in order. "give" lets a person, or every member of a group, open the room; "take" ends it for them. Who can open it after the last step?',
            'names in alphabetical order, separated by commas, or nobody', {'access.txt': text}, right,
            [x for x in (', '.join(sorted(people)), ', '.join(sorted(has ^ {people[0]})) or 'nobody', ', '.join(sorted(has ^ groups['design'])) or 'nobody') if x != right], second)


CONTROLS = {nearly_there}  # passed by every model so far: one try is enough to see it break


def build(suite, seed, tries=2):
    """Every case of SUITE for SEED: name, trap, question, files, right, wrong, second. Each kind is drawn TRIES times."""
    for name, trap, fn in KINDS[suite]:
        for n in range(1, 2 if fn in CONTROLS else tries + 1):
            # v2: drawn anew after the last change of difficulty, so no reported seed was seen while tuning
            question, form, files, right, wrong, second = fn(random.Random(f'{seed}:v2:{name}:{n}'))
            yield {'name': f'harder: {name} {n}', 'tier': 'harder', 'kind': 'trap', 'trap': trap, 'files': files, 'right': right, 'wrong': wrong, 'second': second,
                   'question': f'{question}\nWork it out briefly if you need to, then end with one line "ANSWER: " followed by {form}.'}


def graded(answer, right):
    """The last ANSWER line, compared without case, markdown, spaces after commas or a unit after a number."""
    found = re.findall(r'^\W*answer\W*:\s*(.*)$', answer, re.M | re.I)
    if not found:
        return False
    plain = lambda s: re.sub(r'\s*,\s*', ',', re.sub(r'[*`"\u201c\u201d]', '', s)).strip(' .').lower()  # noqa: E731
    got = plain(found[-1])
    if re.fullmatch(r'\d+', right):
        got = re.sub(r'(?<=\d),(?=\d{3}\b)', '', re.sub(r'^line ', '', got))
        got = re.sub(r'^(\d+)(?:\.0+)?\s*(?:days?|s|seconds?|tests?|tickets?)?$', r'\1', got)
    return got == plain(right)


def run(suite, ask, seed=None, think=()):
    """Asks every case, AT_ONCE at a time; rows in case order."""
    cases = list(build(suite, seed or os.environ.get('BENCH_SEED', '1')))

    def one(numbered):
        i, c = numbered
        folder = Path(tmp) / str(i)
        folder.mkdir()
        for name, text in c['files'].items():
            (folder / name).write_text(text)
        t = time.time()
        out = subprocess.run([str(ask), *think, c['question'], *(str(folder / f) for f in c['files'])], capture_output=True, text=True, timeout=900,
                             env={**os.environ, **({} if think else {'ASK_MAX_TOKENS': ROOM})})
        return {**{k: c[k] for k in ('name', 'tier', 'kind', 'trap')}, 'ok': out.returncode == 0 and graded(out.stdout, c['right']), 'exit': out.returncode,
                'expected': c['right'], 'seconds': round(time.time() - t, 1), 'answer': out.stdout.strip()[-2000:] or out.stderr.strip()[-300:]}
    with tempfile.TemporaryDirectory() as tmp, ThreadPoolExecutor(AT_ONCE) as pool:
        return list(pool.map(one, enumerate(cases)))
