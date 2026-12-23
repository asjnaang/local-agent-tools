#!/usr/bin/env python3
"""Fixed evaluator for the improvement loop (see IMPROVE.md). Do not edit to make a change pass.

Runs the repo's tools (not the installed copies) on deterministic fixtures and prints one line:
    score_tokens=N correct=K/M
score_tokens is what an agent would read (characters/4); lower is better, but only when every
correctness check passes. A smaller output that loses a required fact is a regression.
"""
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import live  # noqa: E402  live progress page under temp/ (benchmarks/live.py)

ROOT = Path(__file__).resolve().parents[2]
# A frozen source file for the code cases: outlining a live bin/ file scored that file's growth, not the tool.
SAMPLE = Path(__file__).resolve().parent / 'fixtures/sample_tool.py'
BIN = ROOT / 'bin'
MEDIA_PY = next((p for p in (Path(os.environ.get('AGENTIC_MEDIA_HOME') or Path.home() / '.local/share/agentic-media')
                             / '.venv/bin/python', ROOT / '.venv/bin/python') if p.exists()), None)


def run(argv, cwd=None, stdin=None, env=None):
    r = subprocess.run(argv, cwd=cwd, input=stdin, capture_output=True, text=True, timeout=120,
                       env={**os.environ, **(env or {})})
    return r.stdout + r.stderr


def cases(tmp):
    """(name, output text, list of facts that must appear)."""
    env = {'AGENTIC_RUN_DIR': str(tmp / 'runs')}
    gradle = ("import sys, pathlib\n"
              "for i in range(400): print(f'> Task :app:step{i} UP-TO-DATE')\n"
              "print('WARNING: A restricted method in java.lang.System has been called')\n"
              "print('* What went wrong:'); print('Execution failed for task :app:testDebugUnitTest.')\n"
              "print('* Try:'); print('> Run with --stacktrace option.')\n"
              "p = pathlib.Path('build/test-results'); p.mkdir(parents=True, exist_ok=True)\n"
              "(p / 'TEST-x.xml').write_text('<testsuite><testcase classname=\"w.WallTest\" name=\"pans\">"
              "<failure message=\"expected offset 12\"/></testcase></testsuite>')\n"
              "sys.exit(1)\n")
    proj = tmp / 'proj'
    proj.mkdir()
    yield ('run: gradle failure', run([sys.executable, str(BIN / 'agentic_run.py'), '--', sys.executable,
                                       '-c', gradle], cwd=proj, env=env),
           ['FAILED exit=1', 'testDebugUnitTest', 'w.WallTest.pans', 'expected offset 12'])
    noisy = "for i in range(2000): print('ok', i)\n"
    yield ('run: long success', run([sys.executable, str(BIN / 'agentic_run.py'), '--', sys.executable,
                                     '-c', noisy], env=env), ['ok exit=0', 'lines=2000'])
    yield ('code: outline', run([sys.executable, str(BIN / 'agentic_code.py'), 'outline',
                                 str(SAMPLE)]), ['def summarize', 'def main'])
    yield ('code: symbol', run([sys.executable, str(BIN / 'agentic_code.py'), 'symbol', 'clip',
                                str(SAMPLE)]), ['def clip'])
    event = json.dumps({'tool_name': 'Read', 'tool_input': {'file_path': '/x/report.pdf'}})
    yield ('guard: pdf', run([sys.executable, str(BIN / 'agentic_guard.py')], stdin=event),
           ['pdf-efficient', 'agentic-media index'])
    big = tmp / 'big.py'
    big.write_text('x = 1\n' * 20_000)
    event = json.dumps({'tool_name': 'Read', 'tool_input': {'file_path': str(big)}})
    yield ('guard: large text', run([sys.executable, str(BIN / 'agentic_guard.py')], stdin=event),
           ['agentic-code symbol', 'rg -n', 'explicit offset and limit'])
    if not MEDIA_PY:
        return
    sys.path.insert(0, str(ROOT / 'tests'))
    from pdf_fixture import write_pdf
    write_pdf(tmp / 'r.pdf', ['Intro text', 'Quarterly revenue rose 14 percent', 'Appendix'])
    make = "import sys\nfrom PIL import Image\nfor i in range(3): Image.new('RGB', (1200, 2400), (i * 60, 90, 90)).save(f'{sys.argv[1]}/s{i}.png')\n"
    run([str(MEDIA_PY), '-c', make, str(tmp)])
    media = [str(MEDIA_PY), str(BIN / 'media.py')]
    menv = {'AGENTIC_MEDIA_HOME': str(tmp / 'media-home')}
    yield ('media: pdf search', run(media + ['search', 'revenue', '--file', str(tmp / 'r.pdf')], env=menv),
           ['"page":2', 'Quarterly revenue'])
    yield ('media: sheet', run(media + ['sheet', str(tmp / 'sheet.png'), *(str(tmp / f's{i}.png') for i in range(3))],
                               env=menv), ['"output"', 'sheet.png'])
    yield ('media: info', run(media + ['info', str(tmp / 's0.png')], env=menv), ['"width":1200'])
    with searxng(ROOT / 'benchmarks/fixtures/searxng-results.json') as url:  # 24 results, 3 addresses of one page
        yield ('media: websearch', run(media + ['websearch', 'deploy timeout default'],
                                       env={**menv, 'AGENTIC_SEARXNG_URL': url}),
               ['https://docs.example.org/deploy/timeouts/', '"addresses":3', 'google: Suspended', '"more_results":14'])


class searxng:
    """A loopback stand-in for a local SearXNG that answers every search with one saved JSON response."""

    def __init__(self, fixture):
        import http.server
        import threading
        body = fixture.read_bytes()

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(200)
                self.send_header('Content-Type', 'application/json')
                self.send_header('Content-Length', str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):
                pass

        self.httpd = http.server.HTTPServer(('127.0.0.1', 0), Handler)
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def __enter__(self):
        return f'http://127.0.0.1:{self.httpd.server_port}'

    def __exit__(self, *exc):
        self.httpd.shutdown()
        self.httpd.server_close()


def normalize(text, temp):
    """Score tool output, not the machine: temp roots, repo root, home, pids, times and Python version vary."""
    for root in sorted({temp, os.path.realpath(temp)}, key=len, reverse=True):
        text = text.replace(root, '<tmp>')
    for root in sorted({str(ROOT), os.path.realpath(ROOT)}, key=len, reverse=True):
        text = text.replace(root, '<repo>')  # checkouts and base worktrees live at different paths
    text = text.replace(str(Path.home()), '~')
    text = re.sub(r'\b\d{8}-\d{6}-\d+', '<stamp>', text)       # agentic-run log names: date-time-pid
    text = re.sub(r'\bpython3\.\d+', 'python3', text)          # interpreter version in log names
    text = re.sub(r'\b\d+\.\ds\b', 'Ns', text)                  # wall-clock durations
    return re.sub(r'\b(pid[=: ]+)\d+', r'\1N', text)


def main():
    with tempfile.TemporaryDirectory() as temp:
        results = []
        live.phase_start('efficiency', auto_next=True)  # a case runs before it is named; plan from the last run
        for name, text, facts in cases(Path(temp)):
            missing = [f for f in facts if f not in text]
            results.append((name, len(normalize(text, temp)) // 4, missing))
            live.item_end(name, 'fail' if missing else 'pass', detail=f'{results[-1][1]} tokens' +
                          (f'; missing {missing}' if missing else ''))
    score = sum(r[1] for r in results)
    correct = sum(1 for r in results if not r[2])
    if '--verbose' in sys.argv:
        for name, tokens, missing in results:
            print(f"{'ok  ' if not missing else 'MISS'} {tokens:>6} {name}" + (f" missing {missing}" if missing else ''))
    print(f'score_tokens={score} correct={correct}/{len(results)}')
    live.phase_end(f'{correct} of {len(results)} correct, {score} tokens')
    if '--json-out' in sys.argv:
        Path(sys.argv[sys.argv.index('--json-out') + 1]).write_text(json.dumps(
            {'score_tokens': score, 'correct': correct, 'total': len(results),
             'cases': {name: {'tokens': tokens, 'missing': missing} for name, tokens, missing in results}}))
    if '--min-cases' in sys.argv:  # CI: a skipped case group must fail, not shrink the denominator
        need = int(sys.argv[sys.argv.index('--min-cases') + 1])
        if len(results) < need:
            print(f'only {len(results)} cases ran; expected at least {need}', file=sys.stderr)
            return 1
    return 0 if correct == len(results) else 1


if __name__ == '__main__':
    sys.exit(main())
