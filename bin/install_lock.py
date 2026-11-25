#!/usr/bin/env python3
"""One install, repair or uninstall of local-agent-tools at a time.

Runs on the system python3 (3.9 on a new Mac): stdlib only. The lock is an flock on the ~/.local
folder itself, so it leaves no lock file behind after an uninstall, and the kernel releases it
when the holder exits or is killed.

    install_lock.py run -- CMD...   run CMD (and everything it starts) under one lock

install.sh uses `run` so its whole apply phase (tools, rules, model runtime, health check) is one
turn. The installers it calls see the inherited lock and do not wait for themselves.
"""
import contextlib
import fcntl
import os
import subprocess
import sys
import time
from pathlib import Path

BUSY = ('another install, repair or uninstall of local-agent-tools is running; '
        'nothing was changed. Try again when it finishes.')
INHERITED = 'LOCAL_AGENT_TOOLS_LOCK_FD'


def _folder():
    folder = Path.home() / '.local'
    folder.mkdir(exist_ok=True)
    return folder


def _inherited(folder):
    """The lock fd a parent `run` passed down, if it is really an open handle on this folder that
    holds the lock (flock on the same open file succeeds at once; any other handle would not)."""
    try:
        fd = int(os.environ[INHERITED])
        mine, ref = os.fstat(fd), os.stat(folder)
        if (mine.st_dev, mine.st_ino) != (ref.st_dev, ref.st_ino):
            return None
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return fd
    except (KeyError, ValueError, OSError):
        return None


@contextlib.contextmanager
def held(wait=0.0):
    folder = _folder()
    fd = _inherited(folder)
    if fd is not None:
        yield fd  # the parent's lock; it is released when the parent's handle closes
        return
    fd = os.open(folder, os.O_RDONLY)
    try:
        deadline = time.monotonic() + wait
        while True:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() >= deadline:
                    raise SystemExit(BUSY)
                time.sleep(0.5)
        yield fd
    finally:
        os.close(fd)


def run_locked(main, argv, wait=0.0):
    """Run main() under the lock unless argv only asks for a read-only check or help."""
    if {'--check', '--dry-run', '-h', '--help'} & set(argv):
        return main()
    with held(wait):
        return main()


def run_command(command):
    with held() as fd:
        child = subprocess.Popen(command, pass_fds=(fd,), env={**os.environ, INHERITED: str(fd)})
        while True:
            try:
                return child.wait()
            except KeyboardInterrupt:  # Ctrl-C reaches the child too; wait for it to stop
                continue


if __name__ == '__main__':
    args = sys.argv[1:]
    if args[:1] != ['run'] or len(args) < 2:
        sys.exit(__doc__)
    command = args[2:] if args[1] == '--' else args[1:]
    sys.exit(run_command(command))
