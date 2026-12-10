#!/usr/bin/env python3
"""How much less an agent reads with the tools than without them, on realistic deterministic inputs.

For each task: the tokens of what the agent would read without the tools (the whole log, file, PDF
text or screenshot) beside the tokens our tool returns, and whether every required fact survived.
Text tokens are characters/4, as in benchmarks/efficiency. Image tokens use Anthropic's published
estimate (width*height/750 after scaling the long edge to 1568 px), so that row is an estimate.
A row whose facts are missing counts as no saving. Prints a Markdown table:
    python3 benchmarks/savings.py
"""
import importlib.util
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parents[1]
BIN = ROOT / 'bin'
sys.path.insert(0, str(ROOT / 'tests'))
_spec = importlib.util.spec_from_file_location('efficiency_run', ROOT / 'benchmarks/efficiency/run.py')
_eff = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_eff)
normalize = _eff.normalize  # same rule as the efficiency suite: paths, pids and times don't count
MEDIA_PY = next((p for p in (Path(os.environ.get('AGENTIC_MEDIA_HOME') or Path.home() / '.local/share/agentic-media')
                             / '.venv/bin/python', ROOT / '.venv/bin/python') if p.exists()), None)


def run(argv, cwd=None, env=None):
    r = subprocess.run(argv, cwd=cwd, capture_output=True, text=True, timeout=300, env={**os.environ, **(env or {})})
    return r.stdout + r.stderr


def text_tokens(text):
    return len(text) // 4


def image_tokens(width, height):
    scale = min(1.0, 1568 / max(width, height))
    return int(width * scale) * int(height * scale) // 750


def cases(tmp):
    """(task, tokens without the tools, tool output text or image tokens, facts the output must keep)."""
    env = {'AGENTIC_RUN_DIR': str(tmp / 'runs')}
    suite = ("import sys\n"
             "for i in range(1500): print(f'tests/test_mod{i // 50}.py::test_case_{i} PASSED [{i * 100 // 1500:3d}%]')\n"
             "print('_' * 30 + ' test_checkout_total ' + '_' * 30)\n"
             "print('    assert total == 120')\n"
             "print('E   assert 118 == 120')\n"
             "print('tests/test_cart.py:42: AssertionError')\n"
             "print('FAILED tests/test_cart.py::test_checkout_total - assert 118 == 120')\n"
             "print('1 failed, 1500 passed in 12.31s')\n"
             "sys.exit(1)\n")
    raw = run([sys.executable, '-c', suite])
    tool = run([sys.executable, str(BIN / 'agentic_run.py'), '--', sys.executable, '-c', suite], env=env)
    yield ('Failing test run, 1,500 tests', text_tokens(raw), tool,
           ['FAILED', 'test_checkout_total', 'assert 118 == 120', 'test_cart.py:42'])

    source = BIN / 'agentic_usage.py'
    code = [sys.executable, str(BIN / 'agentic_code.py')]
    yield (f'Find one function in a {len(source.read_text().splitlines()):,}-line file',
           text_tokens(source.read_text()), run(code + ['symbol', 'records', str(source)]), ['def records'])
    yield ('Map a large file before editing', text_tokens(source.read_text()),
           run(code + ['outline', str(source)]), ['def records', 'def claude_sessions'])

    if not MEDIA_PY:
        print('agentic-media runtime not found: PDF and screenshot rows skipped', file=sys.stderr)
        return
    from pdf_fixture import write_pdf
    filler = ('The committee reviewed operating procedures, staffing levels and supplier contracts for '
              'the period and recorded no exceptions. ') * 18
    pages = [f'Section {i}. {filler}' for i in range(1, 121)]
    pages[86] = 'Section 87. Pricing: the enterprise tier costs 42 dollars per seat per month. ' + filler
    write_pdf(tmp / 'report.pdf', pages)
    media = [str(MEDIA_PY), str(BIN / 'media.py')]
    menv = {'AGENTIC_MEDIA_HOME': str(tmp / 'media-home')}
    run(media + ['index', str(tmp / 'report.pdf')], env=menv)
    yield ('Answer one question from a 120-page PDF', text_tokens('\n'.join(pages)),
           run(media + ['search', 'enterprise pricing', '--file', str(tmp / 'report.pdf')], env=menv),
           ['"page":87', '42 dollars per seat'])

    if 'ok' in run([str(MEDIA_PY), '-c', 'import markitdown, pptx, openpyxl; print("ok")']):
        # Without the tools an agent unzips the package and reads its XML parts.
        make = ('import sys; sys.path.insert(0, sys.argv[1]); from office_fixture import write_deck, write_workbook; '
                'write_deck(sys.argv[2]); write_workbook(sys.argv[3])')
        run([str(MEDIA_PY), '-c', make, str(ROOT / 'benchmarks'), str(tmp / 'deck.pptx'), str(tmp / 'book.xlsx')])
        for name, task, query, facts in (
                ('deck.pptx', 'Answer one question from a 40-slide deck', 'churn target', ['"slide":27', '3.5 percent']),
                ('book.xlsx', 'Find one row in a 3-sheet, 800-row workbook', 'SKU-7', ['"sheet":"Prices"', '10.5'])):
            with zipfile.ZipFile(tmp / name) as z:
                raw = '\n'.join(z.read(n).decode('utf-8', 'replace') for n in z.namelist() if n.endswith('.xml'))
            yield (task, text_tokens(raw),
                   run(media + ['search', query, '--file', str(tmp / name), '--limit', '1'], env=menv), facts)
    else:
        print('markitdown not in the agentic-media runtime: Office rows skipped', file=sys.stderr)

    run([str(MEDIA_PY), '-c', "import sys\nfrom PIL import Image\nImage.new('RGB', (2880, 1800), (40, 40, 40)).save(sys.argv[1])",
         str(tmp / 'screen.png')])
    run(media + ['crop', str(tmp / 'screen.png'), str(tmp / 'crop.png'), '--box', '0,0,800,300'], env=menv)
    size = run([str(MEDIA_PY), '-c', "import sys\nfrom PIL import Image\nprint(*Image.open(sys.argv[1]).size)",
                str(tmp / 'crop.png')]).split()
    yield ('Read one panel of a Retina screenshot (estimate)', image_tokens(2880, 1800),
           image_tokens(*map(int, size)) if len(size) == 2 else 0, [])


def scoped(*stages):
    """Output of a pipeline of argv lists: the narrowest manual route an agent already knows."""
    data = None
    for argv in stages:
        data = subprocess.run(argv, input=data, capture_output=True, timeout=120).stdout
    return (data or b'').decode('utf-8', 'replace')


def baselines(tmp):
    """(task, manual route's output, tool output, what the manual route lacks): the honest comparison.

    The manual route already knows the term and the file, so its output is a lower bound on what an
    agent reads without the tools; the tool may cost more there and earns its place on facts instead."""
    env = {'AGENTIC_MEDIA_HOME': str(tmp / 'media-home')}
    media = [str(MEDIA_PY), str(BIN / 'media.py')] if MEDIA_PY else None
    if not media:
        return
    if not (shutil.which('rg') and shutil.which('unzip')
            and 'ok' in run([str(MEDIA_PY), '-c', 'import markitdown, pptx, openpyxl; print("ok")'])):
        return
    make = ('import sys; sys.path.insert(0, sys.argv[1]); from office_fixture import write_deck, write_workbook; '
            'write_deck(sys.argv[2]); write_workbook(sys.argv[3])')
    deck, book = tmp / 'deck.pptx', tmp / 'book.xlsx'
    run([str(MEDIA_PY), '-c', make, str(ROOT / 'benchmarks'), str(deck), str(book)])
    yield ('One answer from the 40-slide deck, against unzip -p then rg -o',
           scoped(['unzip', '-p', str(deck), 'ppt/slides/*.xml'], ['rg', '-o', '<a:t>[^<]*hurn[^<]*</a:t>']),
           run(media + ['search', 'churn target', '--file', str(deck), '--limit', '1'], env=env),
           'no slide number: the hit cannot be cited')
    yield ('One row from the workbook, against unzip -p then rg -o',
           scoped(['unzip', '-p', str(book), 'xl/worksheets/*.xml'],
                  ['rg', '-o', '<c [^>]*><is><t>SKU-7</t></is></c>.{0,80}']),
           run(media + ['search', 'SKU-7', '--file', str(book), '--limit', '1'], env=env),
           'two hits with no sheet name; the hidden sheet is indistinguishable')


def saved(before, after):
    return f'{int((1 - after / before) * 1000) / 10:.1f}%'  # rounded down: never overclaim


def main():
    rows = []
    with tempfile.TemporaryDirectory() as temp:
        for task, before, output, facts in cases(Path(temp)):
            after = output if isinstance(output, int) else text_tokens(normalize(output, temp))
            missing = [f for f in facts if isinstance(output, str) and f not in output]
            if missing or not after:
                after = before
            rows.append((task, before, after, missing))
        manual = [(task, text_tokens(normalize(raw, temp)), text_tokens(normalize(tool, temp)), lack)
                  for task, raw, tool, lack in baselines(Path(temp))]
    print('| Task | Without the tools | With the tools | Saved |')
    print('| --- | ---: | ---: | ---: |')
    for task, before, after, missing in rows:
        note = f' (missing {missing})' if missing else ''
        print(f'| {task} | {before:,} | {after:,} | {saved(before, after)}{note} |')
    total_before, total_after = sum(r[1] for r in rows), sum(r[2] for r in rows)
    print(f'| **All tasks** | **{total_before:,}** | **{total_after:,}** | **{saved(total_before, total_after)}** |')
    if manual:
        print('\nAgainst the narrowest manual route (it already knows the term and the file; a lower bound):\n')
        print('| Task | Manual route | With the tools | Tools read | What the manual route lacks |')
        print('| --- | ---: | ---: | ---: | --- |')
        for task, before, after, lack in manual:
            print(f'| {task} | {before:,} | {after:,} | {after / before:.2f}x | {lack} |')
    return 1 if any(r[3] for r in rows) else 0


if __name__ == '__main__':
    sys.exit(main())
