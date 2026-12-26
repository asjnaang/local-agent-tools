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
import re
import shutil
import struct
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
FIXTURES = ROOT / 'benchmarks/fixtures'
MEDIA_PY = next((p for p in (Path(os.environ.get('AGENTIC_MEDIA_HOME') or Path.home() / '.local/share/agentic-media')
                             / '.venv/bin/python', ROOT / '.venv/bin/python') if p.exists()), None)


def media_has(*modules):
    """The media Python can import these. By exit code: Python 3.13 repeats the -c source, "ok" included, in its error."""
    return MEDIA_PY is not None and subprocess.run([str(MEDIA_PY), '-c', 'import ' + ', '.join(modules)],
                                                   capture_output=True).returncode == 0


def run(argv, cwd=None, env=None):
    r = subprocess.run(argv, cwd=cwd, capture_output=True, text=True, timeout=300, env={**os.environ, **(env or {})})
    return r.stdout + r.stderr


def text_tokens(text):
    return len(text) // 4


def image_tokens(width, height):
    scale = min(1.0, 1568 / max(width, height))
    return int(width * scale) * int(height * scale) // 750


CARD_PAGE = """<!doctype html><title>dashboard</title><body style="margin:0;font:16px sans-serif">
<header style="height:64px;background:#234"></header>
<main style="display:grid;grid-template-columns:repeat(3,1fr);gap:16px;padding:16px">
<div style="height:200px;background:#eee"></div><div id="card" style="height:120px;background:#c33"></div>
<div style="height:200px;background:#eee"></div><div style="height:260px;background:#eee"></div></main></body>"""


def png_size(path):
    with open(path, 'rb') as f:
        return struct.unpack('>II', f.read(24)[16:24])


def web_case(tmp):
    """A visual check of one dashboard card: the viewport screenshot the browser recipe used to lead to, against the
    card alone. Skipped without agent-browser and Chrome."""
    if os.environ.get('AGENTIC_SAVINGS_NO_BROWSER'):  # unit tests: no real Chrome under the agent
        print('AGENTIC_SAVINGS_NO_BROWSER set: dashboard row skipped', file=sys.stderr)
        return
    browser = os.environ.get('AGENT_BROWSER') or str(Path.home() / '.local/share/agentic-tools/browser/node_modules/.bin/agent-browser')
    browser = browser if Path(browser).exists() else shutil.which('agent-browser')
    if not browser:
        print('agent-browser not found: web row skipped', file=sys.stderr)
        return
    page = tmp / 'dashboard.html'
    page.write_text(CARD_PAGE)
    env = {**os.environ, 'TMPDIR': '/tmp'}  # Chrome's profile socket path must stay short
    ab = [browser, '--session', 'savings']
    shots = {'viewport': tmp / 'viewport.png', 'card': tmp / 'card.png'}

    def call(*args, **kw):
        return subprocess.run(ab + list(args), env=env, timeout=60, stdin=subprocess.DEVNULL, **kw).returncode

    try:
        call('open', page.as_uri(), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)  # the first call starts the daemon
        call('set', 'viewport', '1280', '720', stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        call('screenshot', str(shots['viewport']), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        call('screenshot', '#card', str(shots['card']), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    finally:
        call('close', stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    if not all(p.exists() for p in shots.values()):
        print('browser capture failed: web row skipped', file=sys.stderr)
        return
    yield ('Check one dashboard card visually: card, not viewport (estimate)', image_tokens(*png_size(shots['viewport'])),
           image_tokens(*png_size(shots['card'])), [])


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

    from code_fixture import write_repo
    repo = tmp / 'repo'
    refs = write_repo(repo)
    # Without: the best text route, a call regex, plus the reads that tell a call from the same text in a
    # string or comment and name the calling function.
    # The other text route: the call regex with three lines of context, which often shows the caller.
    # The row is scored against whichever of the two costs less.
    if shutil.which('rg'):  # the text route needs ripgrep (absent on a plain CI runner): no row without it
        hits = run(['rg', '-n', r'\b%s\s*\(' % refs['name'], '.'], cwd=repo)
        context = run(['rg', '-n', '-B3', r'\b%s\s*\(' % refs['name'], '.'], cwd=repo)
        yield (f"Find every caller of a function across a {sum(1 for _ in repo.rglob('*.py'))}-file repo",
               min(text_tokens(hits + confirm_reads(repo, hits)), text_tokens(context)),
               run(code + ['refs', refs['name'], '.'], cwd=repo),
               [f'{path}:{line}' for path, line, _ in refs['definitions'] + refs['calls']])
    from git_fixture import RENAMED, TARGET, TARGET_FACT, TARGET_FUNCTION, make_diff_repo
    repo = make_diff_repo(tmp / 'repo')
    # Without: the route already recommended for a diff, the changed names and then the one file's whole diff.
    scoped = run(['git', 'diff', '--staged', '--name-status'], cwd=repo) + run(['git', 'diff', '--staged', '--', TARGET], cwd=repo)
    # With: the list, the file's bounded view with its map of hunks, then the hunk the map names.
    listing, view = run(code + ['diff', '--staged'], cwd=repo), run(code + ['diff', TARGET, '--staged'], cwd=repo)
    hunk = re.search(rf'hunk (\d+) .*\b{TARGET_FUNCTION}\b', view)
    one = run(code + ['diff', TARGET, '--staged', '--hunk', hunk.group(1)], cwd=repo) if hunk else ''
    yield ("Find one function's change in a 40-file diff", text_tokens(scoped), listing + view + one,
           [TARGET_FACT, f'{RENAMED[0]} -> {RENAMED[1]}'])
    yield from web_case(tmp)

    yq = shutil.which('yq')
    if yq and shutil.which('rg'):
        workflow = tmp / 'ci.yml'
        workflow.write_text(ci_workflow())
        yield (f'Read one job\'s matrix from a {len(workflow.read_text().splitlines()):,}-line CI workflow',
               # Without: the cheaper of the whole file and a scoped read of the job (rg with 16 lines after).
               min(text_tokens(workflow.read_text()), text_tokens(run(['rg', '-n', '-A16', '^  test:', str(workflow)]))),
               run([yq, '.jobs.test | {"matrix": .strategy.matrix, "timeout-minutes": ."timeout-minutes"}',
                    str(workflow)]),
               ["'3.13'", 'macos-15', '45'])
    else:
        print('yq not installed: CI workflow row skipped', file=sys.stderr)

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

    # A real docs page (uv, MIT OR Apache-2.0): 171 KB of HTML, most of it navigation and markup.
    page = FIXTURES / 'docs-page.html'
    if media_has('trafilatura'):
        read, offset = [], 0
        while offset is not None and len(read) < 10:  # the whole page, in the tool's largest chunks
            out = run(media + ['web', str(page), '--chars', '12000', '--offset', str(offset)], env=menv)
            read.append(out)
            offset = next((int(m) for m in re.findall(r'"next_offset":(\d+)', out)), None)
        yield ('Read a whole docs page (171 KB of HTML)', text_tokens(page.read_text()), '\n'.join(read),
               ['$ uv add httpx', 'uv add --dev', 'importlib-metadata >=7.1.0', 'Managing dependencies'])
    else:
        print('trafilatura not in the agentic-media runtime: web page row skipped', file=sys.stderr)

    if media_has('markitdown', 'pptx', 'openpyxl'):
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


def confirm_reads(root, hits, context=10):
    """The `sed -n` ranges an agent reads to tell a real call from a look-alike: each hit +-10 lines,
    overlapping ranges in one file read once."""
    spans = {}
    for hit in hits.splitlines():
        path, line = hit.split(':')[:2]
        spans.setdefault(path, []).append((max(1, int(line) - context), int(line) + context))
    out = []
    for path, ranges in spans.items():
        lines = (root / path).read_text().splitlines()
        merged = []
        for start, stop in sorted(ranges):
            if merged and start <= merged[-1][1] + 1:
                merged[-1] = (merged[-1][0], max(merged[-1][1], stop))
            else:
                merged.append((start, stop))
        out += [line for start, stop in merged for line in lines[start - 1:stop]]
    return '\n'.join(out)

def ci_workflow():
    """A realistic multi-job GitHub Actions workflow: 12 jobs, one of them the `test` matrix the task asks about."""
    jobs = []
    for name in (f'service-{i:02d}' for i in range(11)):
        jobs.append(f"  {name}:\n    runs-on: ubuntu-24.04\n    timeout-minutes: 15\n    env:\n      SERVICE: {name}\n"
                    "    steps:\n      - uses: actions/checkout@v4\n"
                    + ''.join(f"      - name: Step {n} for {name}\n        run: make {name} STEP={n} --jobs 4\n"
                              f"        env:\n          CACHE_KEY: {name}-{n}-${{{{ hashFiles('{name}/**') }}}}\n"
                              for n in range(1, 13)))
    test = ("  test:\n    runs-on: ${{ matrix.os }}\n    timeout-minutes: 45\n    strategy:\n      fail-fast: false\n"
            "      matrix:\n        os: [ubuntu-24.04, macos-15]\n        python: ['3.9', '3.12', '3.13']\n"
            "    steps:\n      - uses: actions/checkout@v4\n      - uses: actions/setup-python@v5\n"
            "        with:\n          python-version: ${{ matrix.python }}\n      - run: python -m unittest discover -s tests\n")
    return "name: ci\non:\n  push:\n    branches: [main]\n  pull_request:\njobs:\n" + test + '\n'.join(jobs)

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
    yield from web_baselines(tmp, env, media)
    yield from office_baselines(tmp, env, media)


def web_baselines(tmp, env, media):
    """Web page against rg on the HTML."""
    page = FIXTURES / 'docs-page.html'
    if not (shutil.which('rg') and media_has('trafilatura')):
        return
    for term, lack in (('httpx', 'code split across tags: rg finds no "uv add httpx", only fragments'),
                       ('importlib-metadata', 'no ranking, no URL citation; markup in every hit')):
        manual = scoped(['rg', '-n', '-C2', '--', term, str(page)])
        tool = run(media + ['search', term, '--file', str(page), '--limit', '1'], env=env)
        yield (f'One term ("{term}") on the docs page, against rg -n -C2 on the HTML', manual, tool, lack)


def office_baselines(tmp, env, media):
    """Office files against unzip plus rg on their XML."""
    if not (shutil.which('rg') and shutil.which('unzip')
            and media_has('markitdown', 'pptx', 'openpyxl')):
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


def measure():
    """(rows, manual): rows are (task, tokens without, tokens with, missing facts); a row missing facts saves nothing."""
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
    return rows, manual


def main():
    rows, manual = measure()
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
