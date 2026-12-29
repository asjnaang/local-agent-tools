#!/usr/bin/env python3
"""Run a command, keep its full output on disk, print a bounded summary.

    agentic-run [options] -- COMMAND [ARGS...]
    agentic-run [options] --shell 'COMMAND | PIPELINE'

The summary always shows the exit status, duration, line count and log path,
then matching error lines and the last lines. Short output is printed whole.
The exit status is the command's own (124 on --timeout), so failures are never
hidden. Logs go to $AGENTIC_RUN_DIR or $TMPDIR/agentic-runs on this machine.
"""
import argparse
from datetime import datetime
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
import tempfile
import time
from xml.etree import ElementTree

ERROR = re.compile(r"error|fail|exception|traceback|panic|fatal|assert|denied|not found|"
                   r"cannot|segmentation|✗|✘", re.I)
# Summary counters such as "0 failed" or "errors: 0" are not errors.
BENIGN = re.compile(r"\b0 (?:failed|failures|errors?)\b|\b(?:failed|failures|errors?)[=:]\s*0\b|"
                    r"^WARNING: |VM warning|^w: ", re.I)  # JVM/Kotlin warnings are not failures
# Tool-specific failure sections: (start marker, end marker). Shown first on a failed run.
BLOCKS = ((re.compile(r"^\* What went wrong:"), re.compile(r"^\* (Try|Get more help)")),       # Gradle
          (re.compile(r"short test summary info"), re.compile(r"^=+ .*(passed|failed|error)")),  # pytest
          (re.compile(r"^Failing tests:"), re.compile(r"^\s*$")),                              # xcodebuild
          (re.compile(r"^\[ERROR\] (Tests run|Failures):"), re.compile(r"^\[INFO\]")))           # Maven
SKIP_DIRS = {".git", "node_modules", ".gradle", ".venv", "venv", "__pycache__", "Pods", ".build"}


def log_dir():
    base = os.environ.get("AGENTIC_RUN_DIR") or str(Path(tempfile.gettempdir()) / "agentic-runs")
    path = Path(base).expanduser()
    path.mkdir(parents=True, exist_ok=True)
    return path


def label_for(command, explicit):
    raw = explicit or Path(command[0]).name + ("-" + command[1] if len(command) > 1 else "")
    return re.sub(r"[^A-Za-z0-9._-]+", "-", raw).strip("-")[:40] or "run"


def clip(line, width):
    return line if len(line) <= width else line[:width] + f" …[+{len(line) - width} chars]"


def summarize(lines, args):
    total = len(lines)
    if total <= args.tail + args.errors:
        return [], list(enumerate(lines, 1))
    tail_start = total - args.tail + 1
    errors = [(n, l) for n, l in enumerate(lines[:tail_start - 1], 1)
              if ERROR.search(l) and not BENIGN.search(l)]
    if len(errors) > args.errors:  # keep the first and last matches; both ends matter
        half = args.errors // 2
        errors = errors[:args.errors - half] + [(None, f"… {len(errors) - args.errors} more matches "
                                                 "in the log")] + errors[-half:]
    return errors, collapse(list(enumerate(lines[tail_start - 1:], tail_start)))


def collapse(numbered, keep=6):
    """Fold runs of `keep`+ lines that differ only in numbers (PASSED, UP-TO-DATE, ok N) into first,
    a marker and last. Error-like lines never fold: each one can be a different failure."""
    out, run = [], []

    def flush():
        if len(run) >= keep:
            out.extend([run[0], (None, f"… {len(run) - 2} similar lines ({run[1][0]}–{run[-2][0]}) in the log"), run[-1]])
        else:
            out.extend(run)
        run.clear()

    shape = None
    for n, line in numbered:
        s = None if ERROR.search(line) and not BENIGN.search(line) else re.sub(r"\d+", "#", line)
        if s is None or s != shape:
            flush()
        shape = s
        run.append((n, line))
        if s is None:
            flush()
    flush()
    return out


def failure_digest(lines, since, root, limit=25):
    """Failure sections from the output plus failed test cases from JUnit XML written by this run."""
    digest = []
    for start, end in BLOCKS:
        for index, line in enumerate(lines):
            if start.search(line):
                block = [line]
                for following in lines[index + 1:index + limit]:
                    if end.search(following):
                        break
                    block.append(following)
                digest += [l for l in block if l.strip()]
                break
    cases, scanned = [], 0
    for folder, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
        scanned += len(files)
        if scanned > 20000:
            break
        for name in files:
            path = Path(folder) / name
            if not name.endswith(".xml") or path.stat().st_mtime < since:
                continue
            try:
                tree = ElementTree.parse(path)
            except (ElementTree.ParseError, OSError):
                continue
            for case in tree.iter("testcase"):
                bad = case.find("failure")
                bad = bad if bad is not None else case.find("error")
                if bad is not None:
                    message = (bad.get("message") or bad.text or "").strip().splitlines()
                    cases.append(f"{case.get('classname', '')}.{case.get('name', '')}: "
                                 + (message[0] if message else bad.tag))
    if cases:
        digest.append(f"failed tests from JUnit XML ({len(cases)}):")
        digest += cases[:limit] + ([f"… {len(cases) - limit} more"] if len(cases) > limit else [])
    return digest


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    command = []
    if "--" in argv:
        split = argv.index("--")
        argv, command = argv[:split], argv[split + 1:]
    parser = argparse.ArgumentParser(prog="agentic-run", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--shell", metavar="STRING", help="run STRING with /bin/sh -c (pipes, &&)")
    parser.add_argument("--tail", type=int, help="last lines shown (default 40 on failure; 10 on success or with a failure digest)")
    parser.add_argument("--errors", type=int, default=20, help="error lines shown (default 20)")
    parser.add_argument("--width", type=int, default=240, help="max characters per shown line")
    parser.add_argument("--timeout", type=float, help="seconds before stopping (exit 124)")
    parser.add_argument("--label", help="log file label")
    parser.add_argument("--json", action="store_true", help="print the summary as JSON")
    args = parser.parse_args(argv)
    if bool(args.shell) == bool(command):
        parser.error("give a command after -- or a --shell string (not both)")
    argv_to_run = ["/bin/sh", "-c", args.shell] if args.shell else command
    label = label_for(["sh", args.shell.split()[0]] if args.shell else command, args.label)
    log = log_dir() / f"{datetime.now():%Y%m%d-%H%M%S}-{os.getpid()}-{label}.log"

    started, wall = time.monotonic(), time.time() - 1
    timed_out = False
    with open(log, "w", encoding="utf-8", errors="replace") as stream:
        stream.write(f"# cwd: {os.getcwd()}\n# command: {json.dumps(argv_to_run)}\n")
        stream.flush()
        try:
            process = subprocess.Popen(argv_to_run, stdout=stream, stderr=subprocess.STDOUT,
                                       stdin=subprocess.DEVNULL, start_new_session=True)
        except OSError as error:
            print(f"agentic-run: cannot start {argv_to_run[0]}: {error}", file=sys.stderr)
            return 127
        try:
            code = process.wait(timeout=args.timeout)
        except subprocess.TimeoutExpired:
            timed_out = True
            os.killpg(process.pid, signal.SIGTERM)
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                os.killpg(process.pid, signal.SIGKILL)
                process.wait()
            code = 124
        except KeyboardInterrupt:
            os.killpg(process.pid, signal.SIGINT)
            process.wait()
            code = 130
    if code < 0:  # killed by a signal
        code = 128 - code
    duration = time.monotonic() - started
    lines = log.read_text(encoding="utf-8", errors="replace").splitlines()[2:]
    digest = failure_digest(lines, wall, Path.cwd()) if code and not timed_out else []
    if args.tail is None:
        args.tail = 10 if digest or code == 0 else 40  # success needs little context
    errors, tail = summarize(lines, args)

    if args.json:
        print(json.dumps({"exit": code, "timed_out": timed_out, "seconds": round(duration, 2),
                          "lines": len(lines), "log": str(log),
                          "failures": [clip(l, args.width) for l in digest],
                          "errors": [{"line": n, "text": clip(l, args.width)} for n, l in errors],
                          "tail": [{"line": n, "text": clip(l, args.width)} for n, l in tail]}))
        return code
    status = "TIMEOUT" if timed_out else ("ok" if code == 0 else "FAILED")
    print(f"{status} exit={code} {duration:.1f}s lines={len(lines)} log={log}")
    if digest:
        for line in digest:
            print(f"         {clip(line, args.width)}")
    if errors:
        print(f"-- error-like lines ({sum(1 for n, _ in errors if n)} shown):")
        for number, line in errors:
            print(f"{number:>7}: {clip(line, args.width)}" if number else f"         {line}")
    shown = len(lines) - tail[0][0] + 1 if tail else 0
    if tail and shown < len(lines):
        print(f"-- last {shown} lines:")
    for number, line in tail:
        print(f"{number:>7}: {clip(line, args.width)}" if number else f"         {line}")
    if code:  # last and on stderr: still seen after `| tail`, `| head`, `| grep` and `2>&1 | tail`
        sys.stdout.flush()
        print(f"{status} exit={code}", file=sys.stderr)
    return code


if __name__ == "__main__":
    sys.exit(main())
