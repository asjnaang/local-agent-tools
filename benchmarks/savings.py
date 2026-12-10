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

    yq = shutil.which('yq')
    if yq:
        workflow = tmp / 'ci.yml'
        workflow.write_text(ci_workflow())
        yield (f'Read one job\'s matrix from a {len(workflow.read_text().splitlines()):,}-line CI workflow',
               text_tokens(workflow.read_text()),
               run([yq, '.jobs.test | [.strategy.matrix, ."timeout-minutes"]', str(workflow)]),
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

    run([str(MEDIA_PY), '-c', "import sys\nfrom PIL import Image\nImage.new('RGB', (2880, 1800), (40, 40, 40)).save(sys.argv[1])",
         str(tmp / 'screen.png')])
    run(media + ['crop', str(tmp / 'screen.png'), str(tmp / 'crop.png'), '--box', '0,0,800,300'], env=menv)
    size = run([str(MEDIA_PY), '-c', "import sys\nfrom PIL import Image\nprint(*Image.open(sys.argv[1]).size)",
                str(tmp / 'crop.png')]).split()
    yield ('Read one panel of a Retina screenshot (estimate)', image_tokens(2880, 1800),
           image_tokens(*map(int, size)) if len(size) == 2 else 0, [])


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
    print('| Task | Without the tools | With the tools | Saved |')
    print('| --- | ---: | ---: | ---: |')
    for task, before, after, missing in rows:
        note = f' (missing {missing})' if missing else ''
        print(f'| {task} | {before:,} | {after:,} | {saved(before, after)}{note} |')
    total_before, total_after = sum(r[1] for r in rows), sum(r[2] for r in rows)
    print(f'| **All tasks** | **{total_before:,}** | **{total_after:,}** | **{saved(total_before, total_after)}** |')
    return 1 if any(r[3] for r in rows) else 0


if __name__ == '__main__':
    sys.exit(main())
