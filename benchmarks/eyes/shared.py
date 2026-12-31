"""What the three seeing suites (screens, clicks, video) share: reading answers, and running cases one at a time."""
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import re
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import live  # noqa: E402

WORDS = {w: i for i, w in enumerate('zero one two three four five six seven eight nine ten eleven twelve'.split())}
WORDS.update(once=1, twice=2)


def first_number(answer):
    """The number an answer starts with, as digits or a word; the questions ask for it first."""
    worked_out = re.match(r'\W*\d+(?:\s*\+\s*\d+)+\s*=\W*(\d+)', answer)   # "25 + 35 = 60" says 60
    if worked_out:
        return int(worked_out[1])
    found = re.search(r'\d+|\b(?:' + '|'.join(WORDS) + r')\b', answer.lower())
    return None if not found else int(found[0]) if found[0].isdigit() else WORDS[found[0]]


def order_named(options, answer):
    """The options an answer names, each once, in the order of their first mention."""
    at = {o: re.search(rf'\b{re.escape(o)}\b', answer, re.I) for o in options}
    return sorted((o for o in options if at[o]), key=lambda o: at[o].start())


def run_cases(suite, cases, answer_for, json_out=None, seed='0', at_once=1, **extra):
    """Each case: {name, tier, right, grade}. ANSWER_FOR(case) returns the model's answer. An error fails that case
    and the run goes on. AT_ONCE questions are open at a time. Exit status 1 when any case fails."""
    live.phase_start(suite, [c['name'] for c in cases])
    rows, start = [], time.time()

    def ask(c):
        began, error = time.time(), None
        try:
            answer = answer_for(c)
        except Exception as exc:  # noqa: BLE001
            answer, error = '', f'{type(exc).__name__}: {exc}'[:200]
        return answer, error, round(time.time() - began, 1)
    pool = ThreadPoolExecutor(at_once)
    for c, asked in [(c, pool.submit(ask, c)) for c in cases]:
        live.item_start(c['name'])
        answer, error, took = asked.result()
        ok = error is None and bool(c['grade'](answer))
        rows.append({'name': c['name'], 'tier': c['tier'], 'ok': ok, 'answer': str(answer)[:300], 'expected': str(c['right']),
                     'seconds': took, **({'error': error} if error else {})})
        live.item_end(c['name'], 'pass' if ok else 'fail', rows[-1]['seconds'])
        print(f"{'pass' if ok else 'FAIL'}  {c['name']}: {(error or str(answer))[:110]!r}" + ('' if ok else f"  want {c['right']!s:.60}"), flush=True)
    passed, seconds = sum(r['ok'] for r in rows), round(time.time() - start, 1)
    print(f'{passed}/{len(rows)} passed in {seconds} s')
    live.phase_end(f'passed {passed} of {len(rows)} in {seconds} s')
    if json_out:
        Path(json_out).write_text(json.dumps({'passed': passed, 'total': len(rows), 'skipped': 0, 'seconds': seconds, 'seed': seed, 'cases': rows, **extra}))
    return 0 if passed == len(rows) else 1
