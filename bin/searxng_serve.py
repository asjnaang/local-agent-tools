#!/usr/bin/env python3
"""Serve the local SearXNG on loopback until it has been idle for a while, then exit.

Run by agentic-media websearch inside the SearXNG runtime (./install.sh --with-websearch); never a
login item or a service. AGENTIC_SEARXNG_IDLE sets the idle seconds (default 900)."""
import os
from pathlib import Path
import socket
import sys
import threading
import time

IDLE_SECONDS = 900


def main():
    runtime = Path(os.environ.get('AGENTIC_SEARXNG_HOME') or Path(__file__).resolve().parents[1])
    os.environ.setdefault('SEARXNG_SETTINGS_PATH', str(runtime / 'settings.yml'))
    sys.path.insert(0, str(runtime / 'searxng'))
    idle = float(os.environ.get('AGENTIC_SEARXNG_IDLE') or IDLE_SECONDS)
    port = int(os.environ.get('AGENTIC_SEARXNG_PORT') or 8888)
    from searx.webapp import app  # noqa: E402  (reads the settings above)
    from werkzeug.serving import make_server
    last = [time.monotonic()]

    def touched(environ, start_response):
        last[0] = time.monotonic()
        return app(environ, start_response)

    socket.getfqdn = lambda name='': name  # HTTPServer looks this up before it listens; slow on some networks, unused here
    server = make_server('127.0.0.1', port, touched, threaded=True)
    pidfile = runtime / 'searxng.pid'
    pidfile.write_text(str(os.getpid()))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        while time.monotonic() - last[0] < idle:
            time.sleep(min(5.0, idle / 4))
    finally:
        server.shutdown()
        if pidfile.read_text() == str(os.getpid()):
            pidfile.unlink()


if __name__ == '__main__':
    main()
