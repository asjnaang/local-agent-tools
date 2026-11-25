"""One install, repair or uninstall of local-agent-tools at a time.

Runs on the system python3 (3.9 on a new Mac): stdlib only. The lock is an flock on the ~/.local
folder itself, so it leaves no lock file behind after an uninstall, and the kernel releases it
when the holder exits or is killed.
"""
import contextlib
import fcntl
import os
import time
from pathlib import Path

BUSY = ('another install, repair or uninstall of local-agent-tools is running; '
        'nothing was changed. Try again when it finishes.')


@contextlib.contextmanager
def held(wait=0.0):
    folder = Path.home() / '.local'
    folder.mkdir(exist_ok=True)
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
        yield
    finally:
        os.close(fd)


def run_locked(main, argv, wait=0.0):
    """Run main() under the lock unless argv only asks for a read-only check or help."""
    if {'--check', '--dry-run', '-h', '--help'} & set(argv):
        return main()
    with held(wait):
        return main()
