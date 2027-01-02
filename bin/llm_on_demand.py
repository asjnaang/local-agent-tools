#!/usr/bin/env python3
"""Run a local model server only while it is used.

  llm_on_demand.py --port 8080 --idle 900 --at-once 1 --state FILE -- SERVER ARGS... --port {port}

Listens on 127.0.0.1:PORT. The first POST starts SERVER on a free port ({port}) and waits for it; after
IDLE seconds with no POST running, SERVER is stopped, so its weights, saved prompts and buffers all go back
to the Mac. (`optiq serve --idle-timeout` keeps them: its batch loop still holds the model, 0.8.4 to 0.9.1.)
GET requests never start the server or keep it awake: while it is stopped /v1/models is answered from
the last list it gave (STATE), and any other GET gets 503.

A server works through every request it was given, also when the client has given up, and the next one waits for that. So with
--at-once N only N POSTs are with SERVER at a time and the others wait here in order; one whose client has left is dropped before
SERVER sees it. 0 (the default) lets all through, for a server that works on many at once. Standard library only."""
from __future__ import annotations

import argparse
from collections import deque
import http.client
import http.server
import json
import os
from pathlib import Path
import select
import signal
import socket
import socketserver
import subprocess
import sys
import threading
import time

HOP = {'connection', 'keep-alive', 'proxy-connection', 'te', 'trailer', 'transfer-encoding', 'upgrade',
       'content-length', 'expect'}


def log(text):
    print(f'[on-demand] {text}', file=sys.stderr, flush=True)


class ClientLeft(Exception):
    pass


class Turns:
    """First come, first served: AT_ONCE requests at a time, 0 for no limit."""
    def __init__(self, at_once):
        self.at_once, self.busy, self.waiting, self.changed = at_once, 0, deque(), threading.Condition()

    def take(self, left):
        """Wait for a turn; ClientLeft as soon as LEFT() says that nobody waits for the answer any more."""
        me = object()
        with self.changed:
            self.waiting.append(me)
            try:
                while self.at_once and (self.waiting[0] is not me or self.busy >= self.at_once):
                    self.changed.wait(0.5)
                    if left():
                        raise ClientLeft
                self.busy += 1
            finally:
                self.waiting.remove(me)
                self.changed.notify_all()

    def give_back(self):
        with self.changed:
            self.busy -= 1
            self.changed.notify_all()


class Backend:
    def __init__(self, command, idle, state, start_timeout=300, at_once=0):
        self.turns = Turns(at_once)
        self.command, self.idle, self.state, self.start_timeout = command, idle, Path(state), start_timeout
        self.lock = threading.Lock()   # guards process start and stop, and the request count
        self.process, self.port, self.active, self.last = None, None, 0, time.monotonic()

    def running(self):
        return self.process is not None and self.process.poll() is None

    def _answers(self):
        try:
            c = http.client.HTTPConnection('127.0.0.1', self.port, timeout=5)
            c.request('GET', '/v1/models')
            reply = c.getresponse()
            body = reply.read()
            c.close()
        except (OSError, http.client.HTTPException):
            return False
        if reply.status == 200:
            self.remember(body)
        return True

    def ensure(self):
        """Start the server when it is not running and wait until it answers. Call with the lock held."""
        if not self.running():
            with socket.socket() as s:
                s.bind(('127.0.0.1', 0))
                self.port = s.getsockname()[1]
            began = time.monotonic()
            self.process = subprocess.Popen([a.replace('{port}', str(self.port)) for a in self.command])
            log(f'starting the model server (pid {self.process.pid})')
        else:
            began = None
        deadline = time.monotonic() + self.start_timeout
        while not self._answers():
            if not self.running():
                raise OSError(f'the model server stopped while starting (exit {self.process.returncode})')
            if time.monotonic() > deadline:
                self.stop()
                raise OSError(f'the model server did not answer within {self.start_timeout:.0f}s')
            time.sleep(0.1)
        if began is not None:
            log(f'model server ready after {time.monotonic() - began:.1f}s')

    def enter(self):
        with self.lock:
            self.ensure()
            self.active += 1

    def leave(self):
        with self.lock:
            self.active -= 1
            self.last = time.monotonic()

    def stop(self):
        if self.running():
            self.process.terminate()
            try:
                self.process.wait(15)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait()
        self.process = None

    def stop_when_idle(self):
        with self.lock:
            if self.running() and not self.active and time.monotonic() - self.last >= self.idle:
                self.stop()
                log(f'idle {self.idle:.0f}s: stopped the model server; the next request starts it again')

    def remember(self, body):
        """Keep the model list for this exact command, so another model never gets an old list."""
        try:
            saved = json.dumps({'command': self.command, 'models': json.loads(body)})
            if not self.state.is_file() or self.state.read_text() != saved:
                self.state.parent.mkdir(parents=True, exist_ok=True)
                self.state.write_text(saved)
        except (OSError, ValueError):
            pass

    def models(self):
        try:
            saved = json.loads(self.state.read_text())
            return json.dumps(saved['models']).encode() if saved['command'] == self.command else None
        except (OSError, ValueError, KeyError, TypeError):
            return None


class Handler(http.server.BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'
    backend: Backend

    def log_message(self, *args):
        pass  # the model server logs its own requests

    def reply(self, status, body):
        self.close_connection = True
        self.send_response(status)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Connection', 'close')
        self.end_headers()
        if self.command != 'HEAD':
            self.wfile.write(body)

    def fail(self, status, text):
        self.reply(status, json.dumps({'error': {'message': text, 'type': 'on_demand'}}).encode())

    def body(self):
        if 'chunked' in self.headers.get('Transfer-Encoding', '').lower():
            parts = []
            while True:
                size = int(self.rfile.readline().split(b';')[0], 16)
                if not size:
                    while self.rfile.readline().strip():
                        pass
                    return b''.join(parts)
                parts.append(self.rfile.read(size))
                self.rfile.readline()
        return self.rfile.read(int(self.headers.get('Content-Length') or 0))

    def look(self):
        """GET, HEAD, OPTIONS: never start the server and never count as use."""
        b = self.backend
        if not b.running():
            if self.path.split('?')[0].rstrip('/') != '/v1/models':
                return self.fail(503, 'the model server is stopped while idle; a POST request starts it')
            known = b.models()
            if known:
                return self.reply(200, known)
            try:
                with b.lock:  # first run for this command: the list can only come from the server
                    b.ensure()
                    b.last = time.monotonic()
            except OSError as error:
                return self.fail(503, str(error))
        self.forward(b'')

    do_GET = do_HEAD = do_OPTIONS = look

    def do_POST(self):
        try:
            data = self.body()
        except ValueError:
            return self.fail(400, 'unreadable request body')
        try:
            self.backend.turns.take(self.client_left)
        except ClientLeft:
            return self.drop()
        try:
            try:
                self.backend.enter()
            except OSError as error:
                return self.fail(503, str(error))
            try:
                if self.client_left():  # while the server started, which takes a minute for a big model
                    return self.drop()
                self.forward(data)
            finally:
                self.backend.leave()
        finally:
            self.backend.turns.give_back()

    def client_left(self):
        """The client closed its connection: there is something to read, and it is the end."""
        try:
            return bool(select.select([self.connection], [], [], 0)[0]) and not self.connection.recv(1, socket.MSG_PEEK)
        except (OSError, ValueError):
            return True

    def drop(self):
        self.close_connection = True
        log('dropped a request before the model server saw it: its client had left')

    def forward(self, data):
        self.close_connection = True
        upstream = http.client.HTTPConnection('127.0.0.1', self.backend.port)
        headers = {k: v for k, v in self.headers.items() if k.lower() not in HOP}
        try:
            try:
                upstream.request(self.command, self.path, body=data or None, headers=headers)
                answer = upstream.getresponse()
            except (OSError, http.client.HTTPException) as error:
                known = self.backend.models() if self.command == 'GET' and self.path.split('?')[0].rstrip('/') == '/v1/models' else None
                if known:  # it was just stopping after its idle time: the list is the same as a moment later
                    return self.reply(200, known)
                return self.fail(502, f'the model server dropped the request ({type(error).__name__})')
            self.send_response(answer.status)
            for k, v in answer.getheaders():
                if k.lower() not in HOP and k.lower() not in ('date', 'server'):
                    self.send_header(k, v)
            if answer.getheader('Content-Length') is not None:
                self.send_header('Content-Length', answer.getheader('Content-Length'))
            self.send_header('Connection', 'close')
            self.end_headers()
            while True:
                piece = answer.read1(65536)
                if not piece:
                    break
                self.wfile.write(piece)   # unbuffered, so streamed tokens arrive as they are made
        except (OSError, http.client.HTTPException):
            pass  # the client left or the server died mid-answer: closing both ends tells the other
        finally:
            upstream.close()


class Server(http.server.ThreadingHTTPServer):
    daemon_threads = True
    request_queue_size = 64

    def server_bind(self):
        # HTTPServer looks up its own name between taking the port and listening: with slow DNS the port is dead
        # that long, and nothing here uses the name.
        socketserver.TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address[:2]


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument('--port', type=int, required=True)
    p.add_argument('--idle', type=float, default=900)
    p.add_argument('--at-once', type=int, default=0, metavar='N', help='POSTs the server gets at a time; the others wait here (0: no limit)')
    p.add_argument('--state', default=str(Path.home() / '.local/share/agentic-llm/on-demand.json'))
    p.add_argument('command', nargs='+', help='the server command after --, with {port} where its port goes')
    a = p.parse_args(argv)
    if a.idle <= 0 or a.at_once < 0 or not any('{port}' in w for w in a.command):
        p.error('--idle must be above 0, --at-once not below 0, and the command must contain {port}')
    backend = Backend(a.command, a.idle, a.state, at_once=a.at_once)
    server = Server(('127.0.0.1', a.port), type('Bound', (Handler,), {'backend': backend}))

    def quit_(*_):
        if backend.running():
            backend.process.terminate()
        os._exit(0)
    signal.signal(signal.SIGTERM, quit_)
    signal.signal(signal.SIGINT, quit_)

    def watch():
        while True:
            time.sleep(min(15, a.idle / 4))
            backend.stop_when_idle()
    threading.Thread(target=watch, daemon=True).start()
    log(f'listening on 127.0.0.1:{a.port}; the model server starts with the first request')
    server.serve_forever()


if __name__ == '__main__':
    main()
