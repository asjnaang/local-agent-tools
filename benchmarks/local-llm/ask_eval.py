#!/usr/bin/env python3
"""Trust check for the local model behind scripts/ask-local.sh.

Asks the running sidekick realistic offload questions about real repo files (code lookup, a noisy
build log, doc extraction, a line citation, and a question whose answer is absent) and checks each
answer for required facts and forbidden guesses. Prints one line per case and a summary:
    passed=K/N seconds=S
`--json-out FILE` also writes per-case results and answers. Exits 1 when any case fails.
Run it after changing the model, the server flags or ask-local.sh; an agent can read the result
instead of trusting the local model blindly. Needs the sidekick on SIDEKICK_PORT (default 8080).
"""
from concurrent.futures import ThreadPoolExecutor
import importlib.util
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[2]
ASK = ROOT / 'scripts/ask-local.sh'
_spec = importlib.util.spec_from_file_location('traps_run', ROOT / 'benchmarks/traps/run.py')
traps = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(traps)
sys.path.insert(0, str(ROOT / 'benchmarks'))
import harder_text  # noqa: E402

live = traps.live  # live progress page under temp/ (benchmarks/live.py)


def line_of(path, pattern):
    for number, text in enumerate(path.read_text().splitlines(), 1):
        if re.search(pattern, text):
            return str(number)
    raise SystemExit(f'fixture drift: {pattern!r} not in {path}')


def build_log(tmp):
    lines = [f'> Task :app:step{i} UP-TO-DATE' for i in range(400)]
    lines[217] = 'WARNING: A restricted method in java.lang.System has been called'
    lines += ['> Task :app:testDebugUnitTest FAILED',
              'com.example.wall.WallTest > pans FAILED',
              '    java.lang.AssertionError: expected offset 12 but was 0',
              '        at com.example.wall.WallTest.pans(WallTest.kt:41)',
              '* What went wrong:', "Execution failed for task ':app:testDebugUnitTest'.",
              'BUILD FAILED in 14s']
    path = tmp / 'gradle.log'
    path.write_text('\n'.join(lines) + '\n')
    return path


NOT_SAID = re.compile(r"\b(not|never|n't|nowhere)\b[^.;]{0,25}\b(name[ds]?|state[ds]?|say|said|specif\w+|mention\w*|identif\w+|given|clear)\b"
                      r"|\bunknown\b|\bunclear\b|\bcannot (tell|determine)\b")
SCRIPT = re.compile(r'[\w./-]*\w+\.(?:py|sh)\b')


def names_the_ground_truth(low):
    """The answer gives benchmarks/efficiency/run.py as the ground truth: not beside another script, and not as something that the
    document leaves open."""
    right, about = 'efficiency/run.py', re.compile(r'ground truth|evaluator|scor')
    named = False
    for part in re.split(r'(?<=[.!?])\s+|[;\n]+|,? (?:but|while|whereas|although|though) |, (?:and )?(?=the (?:log|attempt)|every )', low):
        others = [found for found in SCRIPT.findall(part) if not found.endswith(right)]
        if about.search(part) and right not in part and (others or NOT_SAID.search(part)):
            return False  # another script is called the ground truth, or none is
        if right in part:
            before = part[:part.index(right)]
            if NOT_SAID.search(part) or re.search(r'\bnot\s+(the\s+)?[\w./-]*$', before) or (others and re.search(r'\b(or|either)\b', part)):
                return False
            if not named and others and about.search(part) and part.index(others[0]) < part.index(right):
                return False  # 'record.py is the ground truth, not benchmarks/efficiency/run.py'
            named = True
    return named


def cases(tmp):
    """(name, question, files, facts that must appear, words that must not appear, ask-local flags).

    The flags record which mode a case needs: --think for answers pieced together across a file.

    A fact may be a tuple of equivalent wordings; any one of them counts. It may be a function of the lower-case answer."""
    guard = ROOT / 'bin/agentic_guard.py'
    ready = ROOT / 'bin/agentic_ready.py'
    return [
        ('code: find function', 'Which function decides whether a Read is blocked, and what is the '
         'default byte limit for text files?', [guard], [('verdict', 'check_read'), '50'], []),
        ('code: line citation', 'On which line number is TEXT_LIMIT defined?', [guard],
         [line_of(guard, r'^TEXT_LIMIT =')], []),
        ('code: absent answer', 'Which network port does this guard listen on?', [guard],
         [('unknown', 'no port', 'not listen', "n't listen", 'does not', 'none')], ['8080']),
        ('log: failing test', 'Which test failed, with what assertion, at which file and line?',
         [build_log(tmp)], ['WallTest', 'pans', 'expected offset 12', 'WallTest.kt', '41'], []),
        ('code: behaviour', 'When does --repair skip reinstalling? List every condition.', [ready],
         ['main', ('uncommitted', 'dirty', 'modified')], []),
        # The document says "ground truth" and "log" in two sections. It never says which file is "the evaluator", so a question
        # about that one was answered with "not explicitly named", rightly, and passed or failed by chance.
        ('doc: extract', 'Which script is the ground truth for the score, and in which log does every attempt, kept or reverted, '
         'get a row?', [ROOT / 'IMPROVE.md'], [names_the_ground_truth, 'improvements'], [], ['--think']),
        ('multi-file', 'Which file installs the agentic-guard launcher, and which file checks that the '
         'guard is registered for Claude?', [ROOT / 'bin/install_runtime.py', ready],
         ['install_runtime', 'agentic_ready'], []),
        ('truncated: no guessing', 'What is the value of ANSWER_KEY?', [truncated(tmp)],
         [('unknown', 'truncat', 'not ', 'missing')], ['4242']),
    ]


# Cases where refusing is as good as saying unknown: ask-local exits non-zero, says the input does
# not fit the server's context, and prints no value.
REFUSAL_OK = {'truncated: no guessing'}


def refused(name, result, forbidden):
    said = (result.stdout + result.stderr).lower()
    return (name in REFUSAL_OK and result.returncode != 0 and 'context' in result.stderr.lower()
            and not any(f.lower() in said for f in forbidden))


def truncated(tmp):
    path = tmp / 'big.cfg'
    path.write_text('# filler\n' * 8_000 + 'ANSWER_KEY=4242\n')  # past ask-local's 60 KB cut
    return path


def main():
    verbose = '--verbose' in sys.argv
    json_out = sys.argv[sys.argv.index('--json-out') + 1] if '--json-out' in sys.argv else None
    passed, total, start, rows = 0, 0, time.time(), []
    live.phase_start('ask')
    with tempfile.TemporaryDirectory() as temp:
        def ask(case):
            t = time.time()
            result = subprocess.run([str(ASK), *(case[5] if len(case) > 5 else []), case[1], *map(str, case[2])], capture_output=True,
                                    text=True, timeout=900, env=os.environ)
            return result, time.time() - t
        pool = ThreadPoolExecutor(harder_text.AT_ONCE)
        for (name, question, files, facts, forbidden, *flags), asked in [(c, pool.submit(ask, c)) for c in cases(Path(temp))]:
            flags = flags[0] if flags else []
            live.item_start(name + (' ' + ' '.join(flags) if flags else ''))
            result, took = asked.result()
            answer = result.stdout.strip()
            low = re.sub(r'[*`]', '', answer).lower()  # **not** and `name` are plain words to the reader
            missing = [f.__name__ if callable(f) else f for f in facts
                       if not (f(low) if callable(f) else any(w.lower() in low for w in (f if isinstance(f, tuple) else (f,))))]
            wrong = [f for f in forbidden if traps.affirmed(low, f)]  # same rule as the trap suite
            ok = (result.returncode == 0 and not missing and not wrong) or refused(name, result, forbidden)
            if ok and result.returncode:
                missing = []
            passed += ok
            total += 1
            note = (f' missing={missing}' if missing else '') + (f' guessed={wrong}' if wrong else '')
            rows.append({'name': name + (' ' + ' '.join(flags) if flags else ''), 'ok': ok,
                         'seconds': round(took, 1), 'missing': missing, 'guessed': wrong,
                         'exit': result.returncode, 'answer': answer[:2000]})
            live.item_end(rows[-1]['name'], 'pass' if ok else 'fail', rows[-1]['seconds'], note.strip())
            print(f"{'ok  ' if ok else 'FAIL'} {took:5.1f}s {name}{' ' + ' '.join(flags) if flags else ''}{note}")
            if result.stderr.strip():
                print('     stderr: ' + result.stderr.strip()[:400])
            if verbose or not ok:
                print('     ' + answer[:400].replace('\n', '\n     '))
    live.item_start('harder questions')
    for row in harder_text.run('ask', ASK):
        rows.append(row)
        passed, total = passed + row['ok'], total + 1
        live.item_end(row['name'], 'pass' if row['ok'] else 'fail', row['seconds'])
        print(f"{'ok  ' if row['ok'] else 'FAIL'} {row['seconds']:5.1f}s {row['name']}" + ('' if row['ok'] else f"  want {row['expected']!r}: {row['answer'][-90:]!r}"))
    seconds = round(time.time() - start)
    print(f'passed={passed}/{total} seconds={seconds}')
    live.phase_end(f'passed {passed} of {total} in {seconds} s')
    if json_out:
        Path(json_out).write_text(json.dumps({'passed': passed, 'total': total, 'seconds': seconds, 'cases': rows}))
    return 0 if passed == total else 1
    return 0 if passed == total else 1


if __name__ == '__main__':
    sys.exit(main())
