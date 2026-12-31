import http.server
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'bin'))

import media_web  # noqa: E402

try:
    media_web.load_trafilatura()
    HAVE_TRAFILATURA = True
except RuntimeError:
    HAVE_TRAFILATURA = False

PAGE = ('<!doctype html><html><head><title>Deploy guide</title>'
        '<link rel="canonical" href="https://docs.example.org/deploy/"></head><body>'
        '<nav>' + ''.join(f'<a href="/p{i}">Deploy timeout 10 seconds (old)</a>' for i in range(30)) + '</nav>'
        '<main><article><h1>Deploy guide</h1>'
        + ''.join(f'<p>Step {i}: the release pipeline builds, signs and uploads the bundle for review.</p>'
                  for i in range(20))
        + '<p>The deploy timeout is 45 seconds.</p>'
        '<div class="highlight"><pre><code><a id="l1" href="#l1"></a>$ deploy --wait</code></pre></div>'
        '</article></main></body></html>')


class Server:
    """Loopback HTTP server whose page body the test can change."""

    def __init__(self, body, content_type='text/html; charset=utf-8', status=200):
        self.body, self.content_type, self.status = body, content_type, status
        outer = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                data = outer.body.encode() if isinstance(outer.body, str) else outer.body
                self.send_response(outer.status)
                self.send_header('Content-Type', outer.content_type)
                self.send_header('Content-Length', str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, *args):
                pass

        self.httpd = http.server.HTTPServer(('127.0.0.1', 0), Handler)
        self.url = f'http://127.0.0.1:{self.httpd.server_port}/deploy/'
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()


def media(*args, home):
    r = subprocess.run([sys.executable, str(ROOT / 'bin/media.py'), *map(str, args)], capture_output=True, text=True,
                       env={**os.environ, 'AGENTIC_MEDIA_HOME': str(home)}, timeout=60)
    return r.returncode, json.loads(r.stdout or r.stderr)


class MissingDependencyTest(unittest.TestCase):
    def test_missing_trafilatura_names_the_install_step(self):
        import media_web
        with mock.patch.dict(sys.modules, {'trafilatura': None}):
            with self.assertRaises(RuntimeError) as caught:
                media_web.load_trafilatura()
        self.assertIn('agentic-tools install --profile web', str(caught.exception))


@unittest.skipUnless(HAVE_TRAFILATURA, 'trafilatura not installed: sync requirements-web.lock to run web tests')
class WebPageTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.home = self.tmp / 'home'

    def test_saved_page_keeps_article_and_code_and_drops_navigation(self):
        page = self.tmp / 'deploy.html'
        page.write_text(PAGE)
        code, out = media('web', page, home=self.home)
        self.assertEqual(code, 0, out)
        self.assertIn('45 seconds', out['text'])
        self.assertIn('$ deploy --wait', out['text'])  # line anchors in code blocks must not drop the block
        self.assertNotIn('10 seconds', out['text'])
        self.assertEqual(out['url'], 'https://docs.example.org/deploy/')
        self.assertEqual(out['title'], 'Deploy guide')
        self.assertLess(out['text_chars'], out['html_chars'])

    def test_index_and_search_cite_the_url_and_offset(self):
        page = self.tmp / 'deploy.html'
        page.write_text(PAGE)
        code, indexed = media('index', page, home=self.home)
        self.assertEqual(code, 0, indexed)
        code, found = media('search', 'timeout', '--file', page, home=self.home)
        self.assertEqual(code, 0, found)
        hit = found['matches'][0]
        self.assertIn('45 seconds', hit['excerpt'])
        self.assertEqual(hit['url'], 'https://docs.example.org/deploy/')
        code, more = media('web', page, '--offset', hit['offset'], '--chars', 200, home=self.home)
        self.assertTrue(more['text'].startswith(found['matches'][0]['excerpt'][:50]))

    def test_url_is_cached_by_content_and_refreshed_when_it_changes(self):
        server = Server(PAGE)
        self.addCleanup(server.close)
        code, first = media('web', server.url, home=self.home)
        self.assertEqual((code, first['cached'], first['url']), (0, False, server.url))
        code, again = media('web', server.url, home=self.home)
        self.assertTrue(again['cached'])
        server.body = PAGE.replace('45 seconds', '90 seconds')
        code, changed = media('web', server.url, home=self.home)
        self.assertEqual((changed['cached'], changed['changed']), (False, True))
        code, found = media('search', 'timeout', '--file', server.url, home=self.home)
        self.assertIn('90 seconds', found['matches'][0]['excerpt'])
        self.assertNotIn('45 seconds', json.dumps(found))

    def test_http_404_is_an_error_naming_the_status(self):
        server = Server('<html><body>Not here</body></html>', status=404)
        self.addCleanup(server.close)
        code, out = media('web', server.url, home=self.home)
        self.assertEqual(code, 1, out)
        self.assertIn('HTTP 404', out['error'])

    def test_force_extracts_an_unchanged_page_again(self):
        server = Server(PAGE)
        self.addCleanup(server.close)
        media('web', server.url, home=self.home)
        code, again = media('web', server.url, home=self.home)
        self.assertTrue(again['cached'])
        code, forced = media('web', server.url, '--force', home=self.home)
        self.assertEqual((code, forced['cached']), (0, False))
        self.assertIn('45 seconds', forced['text'])

    def test_network_failure_returns_last_copy_marked_stale_or_a_clear_error(self):
        server = Server(PAGE)
        url = server.url
        media('web', url, home=self.home)
        server.close()
        code, stale = media('web', url, home=self.home)
        self.assertEqual(code, 0, stale)
        self.assertTrue(stale['stale'])
        self.assertIn('fetch_error', stale)
        self.assertIn('45 seconds', stale['text'])
        code, err = media('web', url.replace('/deploy/', '/never-fetched/'), home=self.home)
        self.assertEqual(code, 1)
        self.assertIn('could not fetch', err['error'])

    def test_non_html_url_is_refused_with_the_right_route(self):
        server = Server(b'%PDF-1.4 fake', 'application/pdf')
        self.addCleanup(server.close)
        code, err = media('web', server.url, home=self.home)
        self.assertEqual(code, 1)
        self.assertIn('agentic-media index', err['error'])

    def test_empty_and_garbled_pages_are_clear_errors(self):
        for name, data in (('empty.html', b''), ('garbled.html', bytes(range(256)) * 40)):
            page = self.tmp / name
            page.write_bytes(data)
            code, err = media('web', page, home=self.home)
            self.assertEqual(code, 1, err)
            self.assertIn('no main text', err['error'])

    def test_long_page_and_capped_download_say_they_are_truncated(self):
        page = self.tmp / 'long.html'
        page.write_text(PAGE.replace('</article>', '<p>' + 'More text here. ' * 2000 + '</p></article>'))
        code, out = media('web', page, '--chars', 1000, home=self.home)
        self.assertTrue(out['truncated'])
        self.assertEqual(out['next_offset'], 1000)
        import media_web
        server = Server(PAGE)
        self.addCleanup(server.close)
        import media_pdf
        with mock.patch.object(media_web, 'MAX_BYTES', 400), mock.patch.object(media_web, 'BASE', self.home), \
                mock.patch.object(media_pdf, 'BASE', self.home):
            out = media_web.web_page(server.url)
        self.assertTrue(out['download_truncated'])
        self.assertIn('warning', out)


class TrapValidityTest(unittest.TestCase):
    def test_the_old_route_is_misled_by_the_navigation_trap(self):
        """The trap page must fool curl plus rg: every early hit is the old value, the answer comes late."""
        import importlib.util
        import re
        spec = importlib.util.spec_from_file_location('traps', ROOT / 'benchmarks/traps/run.py')
        traps = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(traps)
        with tempfile.TemporaryDirectory() as tmp:
            page = Path(tmp) / 'limits.html'
            traps.docs_page(page)
            hits = re.findall(r'.{0,40}rate limit.{0,80}', page.read_text(), re.I)  # rg -o -i 'rate limit'
        self.assertTrue(all('100 requests' in h for h in hits[:10]), hits[:3])
        self.assertTrue(any('600 requests' in h for h in hits))
        self.assertFalse(any('600 requests' in h for h in hits[:10]))


if __name__ == '__main__':
    unittest.main()


SEARXNG = (ROOT / 'benchmarks/fixtures/searxng-results.json').read_text()


class WebSearchTest(unittest.TestCase):
    """websearch: a local SearXNG's results, short, one page once, failures named."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: __import__('shutil').rmtree(self.tmp))

    def search(self, *args, body=SEARXNG, status=200, content_type='application/json', url=None, extra=None):
        """(exit code, parsed JSON, raw stdout) of `media.py websearch` against a fake SearXNG."""
        server = None
        if url is None:
            server = Server(body, content_type=content_type, status=status)
            self.addCleanup(server.close)
            url = server.url.rsplit('/deploy/', 1)[0]
        env = {k: v for k, v in os.environ.items() if k != 'AGENTIC_SEARXNG_ALLOW_REMOTE'}
        env.update({'AGENTIC_MEDIA_HOME': str(self.tmp), 'AGENTIC_SEARXNG_URL': url, **(extra or {})})
        r = subprocess.run([sys.executable, str(ROOT / 'bin/media.py'), 'websearch', *args], capture_output=True,
                           text=True, env=env, timeout=60)
        return r.returncode, json.loads(r.stdout or r.stderr), r.stdout

    def test_one_page_under_several_addresses_shows_once_with_engines_merged(self):
        code, out, _ = self.search('deploy timeout default')
        self.assertEqual(code, 0, out)
        first = out['results'][0]
        self.assertEqual(first['url'], 'https://docs.example.org/deploy/timeouts/')
        self.assertEqual(first['addresses'], 3)
        self.assertEqual(first['engines'], ['brave', 'duckduckgo', 'qwant', 'startpage'])
        self.assertEqual(first['published'], '2026-11-02')
        self.assertNotIn('timeouts', ' '.join(r['url'] for r in out['results'][1:]))
        self.assertEqual(out['failed_engines'], ['bing: timeout', 'google: Suspended: access denied'])

    def test_output_is_bounded_and_far_smaller_than_the_raw_json(self):
        code, out, stdout = self.search('deploy timeout default', '--limit', '5', '--chars', '120')
        self.assertEqual(code, 0, out)
        self.assertEqual([r['rank'] for r in out['results']], [1, 2, 3, 4, 5])
        self.assertEqual(out['more_results'], 17)
        self.assertTrue(all(len(r['snippet']) <= 121 for r in out['results']))
        self.assertLess(len(stdout), len(SEARXNG) / 5)

    def test_json_off_down_remote_and_empty_are_clear(self):
        code, out, _ = self.search('x', status=403, body='forbidden', content_type='text/plain')
        self.assertEqual(code, 1)
        self.assertIn('formats', out['error'])
        code, out, _ = self.search('x', url='http://127.0.0.1:9')
        self.assertIn('No SearXNG at http://127.0.0.1:9', out['error'])
        code, out, _ = self.search('x', url='https://searx.example.org')
        self.assertIn('Refusing a non-local SearXNG', out['error'])
        code, out, _ = self.search('x', body='<html>not json</html>', content_type='text/html')
        self.assertIn('did not answer JSON', out['error'])
        empty = json.dumps({'results': [], 'unresponsive_engines': [['brave', 'timeout']]})
        code, out, _ = self.search('x', body=empty)
        self.assertEqual(code, 0)
        self.assertEqual(out['results'], [])
        self.assertIn('every engine failed', out['warning'])
        code, out, _ = self.search('   ')
        self.assertEqual(code, 1)

    def test_installed_searxng_starts_on_demand_and_a_missing_one_says_how_to_set_it_up(self):
        code, out, _ = self.search('x', url='http://127.0.0.1:9')
        self.assertIn('--with-websearch', out['error'])
        home = self.tmp / 'searxng-home'
        (home / '.venv/bin').mkdir(parents=True)
        (home / 'bin').mkdir()
        # A wrapper, not a symlink: a linked venv interpreter may not start outside its venv.
        (home / '.venv/bin/python').write_text(f'#!/bin/sh\nexec "{sys.executable}" "$@"\n')
        (home / '.venv/bin/python').chmod(0o755)
        (home / 'fixture.json').write_text(SEARXNG)
        # A stand-in for searxng_serve.py: answers on the asked port and exits after 20 s.
        # Not after a set number of requests: a slow first health check is asked again and would use up the count.
        (home / 'bin/searxng_serve.py').write_text(
            'import faulthandler, sys\n'
            'print("stand-in started", file=sys.stderr, flush=True)\n'
            'faulthandler.dump_traceback_later(8)\n'  # where it is stuck, if it does not answer
            'import http.server, os, pathlib, threading, time\n'
            'slow = [3]\n'
            'home = pathlib.Path(os.environ["AGENTIC_SEARXNG_HOME"])\n'
            'class H(http.server.BaseHTTPRequestHandler):\n'
            '    def do_GET(self):\n'
            '        time.sleep(slow.pop() if slow else 0)\n'
            '        body = b"ok" if self.path == "/healthz" else (home / "fixture.json").read_bytes()\n'
            '        self.send_response(200); self.send_header("Content-Type", "application/json"); self.end_headers()\n'
            '        self.wfile.write(body)\n'
            '    def log_message(self, *a): pass\n'
            's = http.server.ThreadingHTTPServer(("127.0.0.1", int(os.environ["AGENTIC_SEARXNG_PORT"])), H)\n'
            'threading.Timer(20, os._exit, (0,)).start()\n'
            's.serve_forever()\n')
        import socket
        with socket.socket() as probe:
            probe.bind(('127.0.0.1', 0))
            port = probe.getsockname()[1]
        code, out, _ = self.search('deploy timeout default', url=f'http://127.0.0.1:{port}',
                                   extra={'AGENTIC_SEARXNG_HOME': str(home), 'AGENTIC_SEARXNG_PORT': str(port)})
        log = (home / 'serve.log').read_text() if (home / 'serve.log').exists() else 'no serve.log'
        if code:
            ps = subprocess.run(['ps', '-axo', 'pid,ppid,etime,stat,command'], capture_output=True, text=True).stdout
            log += '\n'.join(line for line in ps.splitlines() if 'searxng-home' in line)
        self.assertEqual(code, 0, f'{out}\n{log}')
        self.assertEqual(out['results'][0]['url'], 'https://docs.example.org/deploy/timeouts/')
        # Only the set-up local address is started; any other URL is left alone.
        code, out, _ = self.search('x', url='http://127.0.0.1:9',
                                   extra={'AGENTIC_SEARXNG_HOME': str(home), 'AGENTIC_SEARXNG_PORT': str(port)})
        self.assertIn('No SearXNG at http://127.0.0.1:9', out['error'])
        # One that is set up but dies while starting says so, and does not ask to be installed again.
        (home / 'bin/searxng_serve.py').write_text('raise SystemExit(3)\n')
        with socket.socket() as probe:
            probe.bind(('127.0.0.1', 0))
            port = probe.getsockname()[1]
        code, out, _ = self.search('x', url=f'http://127.0.0.1:{port}',
                                   extra={'AGENTIC_SEARXNG_HOME': str(home), 'AGENTIC_SEARXNG_PORT': str(port)})
        self.assertEqual(code, 1)
        self.assertIn('SearXNG exited with code 3', out['error'])
        self.assertNotIn('--with-websearch', out['error'])

    def stand_in(self, script):
        """(home, port, environment) of a set-up SearXNG whose server is `script`."""
        import socket
        home = self.tmp / 'searxng-stand-in'
        (home / '.venv/bin').mkdir(parents=True)
        (home / 'bin').mkdir()
        (home / '.venv/bin/python').write_text(f'#!/bin/sh\nexec "{sys.executable}" "$@"\n')
        (home / '.venv/bin/python').chmod(0o755)
        (home / 'bin/searxng_serve.py').write_text(script)
        with socket.socket() as probe:
            probe.bind(('127.0.0.1', 0))
            port = probe.getsockname()[1]
        return home, port, {'AGENTIC_SEARXNG_HOME': str(home), 'AGENTIC_SEARXNG_PORT': str(port)}

    def test_another_app_on_the_port_is_named_with_the_setting_that_moves_it(self):
        from urllib.parse import urlsplit
        home = self.tmp / 'searxng-home'
        (home / 'bin').mkdir(parents=True)

        def ask(port, own=True):
            extra = {'AGENTIC_SEARXNG_HOME': str(home), **({'AGENTIC_SEARXNG_PORT': str(port)} if own else {})}
            code, out, _ = self.search('x', url=f'http://127.0.0.1:{port}', extra=extra)
            self.assertEqual(code, 1)
            return out['error']
        for status, body in ((404, 'no such page'), (403, 'log in'), (502, 'bad gateway'), (200, '<html>an app</html>'), (200, '[]')):
            server = Server(body, content_type='text/plain', status=status)
            self.addCleanup(server.close)
            port = urlsplit(server.url).port
            error = ask(port)
            self.assertIn(f'Another app seems to use port {port}: set AGENTIC_SEARXNG_PORT', error)
            self.assertIn('--with-websearch', error)  # not set up yet, so the port alone would not help
            self.assertNotIn('AGENTIC_SEARXNG_PORT', ask(port, own=False))  # your own SearXNG: the setting would not move it
        # Apps that speak another protocol: one hangs up, one answers in its own words.
        (home / 'bin/searxng_serve.py').write_text('')
        for reply in (b'', b'-ERR unknown command\r\n'):
            with socket.create_server(('127.0.0.1', 0)) as other:
                port = other.getsockname()[1]

                def serve():
                    try:
                        while True:
                            client = other.accept()[0]
                            client.recv(65536)
                            client.sendall(reply)
                            client.close()
                    except OSError:
                        pass  # closed at the end of the test
                threading.Thread(target=serve, daemon=True).start()
                error = ask(port)
            self.assertIn(f'Another app seems to use port {port}: set AGENTIC_SEARXNG_PORT', error)
            self.assertNotIn('--with-websearch', error)

    def test_a_searxng_that_refuses_a_search_is_not_taken_for_another_app(self):

        class Limited(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                healthy = self.path == '/healthz'
                self.send_response(200 if healthy else 429)
                self.end_headers()
                self.wfile.write(b'OK' if healthy else b'too many requests')

            def log_message(self, *args):
                pass
        server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Limited)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        port = server.server_port
        code, out, _ = self.search('x', url=f'http://127.0.0.1:{port}', extra={'AGENTIC_SEARXNG_PORT': str(port)})
        self.assertEqual((code, out['error']), (1, f'HTTP 429 from SearXNG at http://127.0.0.1:{port}.'))

    def test_a_server_that_never_answers_is_stopped(self):
        home, port, env = self.stand_in('import os, pathlib, time\n'
                                        'pathlib.Path(os.environ["AGENTIC_SEARXNG_HOME"], "pid").write_text(str(os.getpid()))\n'
                                        'time.sleep(60)\n')
        code, out, _ = self.search('x', url=f'http://127.0.0.1:{port}', extra={**env, 'AGENTIC_SEARXNG_WAIT': '3'})
        self.assertEqual(code, 1)
        self.assertIn('did not answer', out['error'])
        with self.assertRaises(ProcessLookupError):
            os.kill(int((home / 'pid').read_text()), 0)

    def test_a_slow_name_lookup_does_not_delay_the_server(self):
        # HTTPServer, which werkzeug builds on, looks up the name of 127.0.0.1 before it listens: seconds on some networks.
        home, port, env = self.stand_in((ROOT / 'bin/searxng_serve.py').read_text())
        fakes = {'searx/webapp.py': 'import socket, time\n'
                                    'socket.getfqdn = lambda name="": time.sleep(8) or name\n'
                                    'def app(environ, start_response):\n'
                                    '    start_response("200 OK", [("Content-Type", "application/json")])\n'
                                    '    return [open(__file__ + ".json", "rb").read()]\n',
                 'searx/webapp.py.json': SEARXNG,
                 'werkzeug/serving.py': 'from wsgiref.simple_server import make_server as make\n'
                                        'def make_server(host, port, app, threaded): return make(host, port, app)\n'}
        for name, text in fakes.items():
            (home / 'searxng' / name).parent.mkdir(parents=True, exist_ok=True)
            (home / 'searxng' / name).write_text(text)
        code, out, _ = self.search('deploy', url=f'http://127.0.0.1:{port}',
                                   extra={**env, 'AGENTIC_SEARXNG_WAIT': '5', 'AGENTIC_SEARXNG_IDLE': '2'})
        self.assertEqual(code, 0, f'{out}\n{(home / "serve.log").read_text()}')

    def test_parallel_first_searches_start_one_server(self):
        from concurrent.futures import ThreadPoolExecutor
        home, port, env = self.stand_in(
            'import http.server, os, pathlib, socketserver, threading, time\n'
            'home = pathlib.Path(os.environ["AGENTIC_SEARXNG_HOME"])\n'
            'with open(home / "starts", "a") as f: f.write("start\\n")\n'
            'class H(http.server.BaseHTTPRequestHandler):\n'
            '    def do_GET(self):\n'
            '        self.send_response(200); self.end_headers(); self.wfile.write((home / "fixture.json").read_bytes())\n'
            '    def log_message(self, *a): pass\n'
            's = socketserver.ThreadingTCPServer(("127.0.0.1", int(os.environ["AGENTIC_SEARXNG_PORT"])), H, False)\n'
            's.server_bind(); time.sleep(2); s.server_activate()\n'  # bound, not listening yet: a second start exits
            'threading.Timer(15, os._exit, (0,)).start()\n'
            's.serve_forever()\n')
        (home / 'fixture.json').write_text(SEARXNG)
        with ThreadPoolExecutor(3) as pool:
            runs = list(pool.map(lambda _: self.search('deploy', url=f'http://127.0.0.1:{port}', extra=env), range(3)))
        self.assertEqual([code for code, _, _ in runs], [0, 0, 0], [out for _, out, _ in runs])
        self.assertEqual((home / 'starts').read_text().split(), ['start'])

    def test_page_key_keeps_real_differences(self):
        self.assertEqual(media_web.page_key('https://www.A.org/x/?utm_source=1#top'), media_web.page_key('http://a.org/x'))
        self.assertNotEqual(media_web.page_key('https://a.org/x?page=2'), media_web.page_key('https://a.org/x'))
        self.assertNotEqual(media_web.page_key('https://a.org:8443/x'), media_web.page_key('https://a.org/x'))
        self.assertNotEqual(media_web.page_key('https://a.org/x'), media_web.page_key('https://b.org/x'))


STORY = ('<p>The city council voted on Tuesday to extend the night bus service to every district from March. '
         'The mayor said the \u201cextension will cost about 4 million a year\u201d and would be paid from parking fees. '
         'Riders had asked for later buses for three years, and a petition gathered more than 20,000 names. '
         'The transport office will publish the new timetable in February, after a review of driver rotas.</p>'
         '<p>Opposition members said the parking fees were already promised to road repairs and asked for a '
         'second vote once the budget is final. The council rejected that request by twelve votes to nine.</p>')
OTHER = ('<p>Road crews began repairs on the harbour bridge this week. The engineer said the extension will cost '
         'about 4 million a year in closures, a figure the port disputes, and the work runs until the summer. '
         'Lorries will use the eastern ring road while the deck is replaced section by section.</p>'
         '<p>Shops near the bridge asked for help with lost trade, and the port offered free parking at weekends.</p>')


def page(body, site):
    nav = ''.join(f'<a href="/{site}/{i}">{site} section {i}</a>' for i in range(12))
    return (f'<!doctype html><html><head><meta charset="utf-8"><title>{site} news</title></head><body><nav>{nav}</nav><main><article>'
            f'<h1>Night buses</h1>{body}</article></main><footer>{site} footer, all rights reserved</footer>'
            '</body></html>')


class TranslationsTest(unittest.TestCase):
    """quote-check: translations of one page are one source; different pages on one site are not."""

    def test_translation_key_drops_only_a_language(self):
        key = media_web.translation_key
        same = ['https://qwen.readthedocs.io/en/latest/deployment/vllm.html',
                'https://qwen.readthedocs.io/zh-cn/latest/deployment/vllm.html',
                'https://qwen.readthedocs.io/zh_CN/latest/deployment/vllm.html',
                'https://en.qwen.readthedocs.io/latest/deployment/vllm.html',
                'https://www.qwen.readthedocs.io/latest/deployment/vllm.html?lang=ja']
        self.assertEqual(len({key(u) for u in same}), 1)
        different = ['https://qwen.readthedocs.io/en/latest/deployment/vllm.html',
                     'https://qwen.readthedocs.io/en/latest/deployment/sglang.html',
                     'https://other.readthedocs.io/en/latest/deployment/vllm.html',
                     'https://site.org/docs/js/intro', 'https://site.org/docs/py/intro',
                     'https://site.org/page?id=1', 'https://site.org/page?id=2', 'https://de.org/x']
        self.assertEqual(len({key(u) for u in different}), len(different))
        self.assertIsNone(key('/tmp/page.html'))

    def test_less_common_languages_and_longer_tags_count_as_translations(self):
        key = media_web.translation_key
        for tag in ('ca', 'sr', 'sr-Latn', 'hr', 'lt', 'et', 'ka', 'es-419', 'zh-Hans-CN', 'pt_BR'):
            self.assertEqual(key(f'https://a.org/{tag}/guide'), key('https://a.org/en/guide'), tag)
        for name in ('ts', 'ml', 'my', 'js', 'go', 'en-2024'):  # also technical words: not taken as a language
            self.assertNotEqual(key(f'https://a.org/{name}/guide'), key('https://a.org/en/guide'), name)

    def test_a_translation_counts_once(self):
        texts = {'https://qwen.readthedocs.io/en/latest/a.html': 'Run vllm serve with the default port and flags.',
                 'https://qwen.readthedocs.io/zh-cn/latest/a.html': '\u4f7f\u7528 vllm serve with the default port \u542f\u52a8',
                 'https://blog.example.org/post': 'We ran vllm serve with the default port and it worked.'}
        with mock.patch.object(media_web, 'index_web', lambda t: ({'title': t}, {'text': texts[t]})):
            out = media_web.quote_check('vllm serve with the default port', list(texts))
        self.assertEqual(out['found_in'], 3)
        self.assertEqual(out['independent_sources'], 2)
        self.assertEqual(out['copies'], [list(texts)[:2]])


@unittest.skipUnless(HAVE_TRAFILATURA, 'needs trafilatura (agentic-tools install --profile web --apply)')
class QuoteCheckTest(unittest.TestCase):
    """quote-check: word for word or not, closest passage when not, copies of one story count once."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: __import__('shutil').rmtree(self.tmp))
        for name, body, site in (('a.html', STORY, 'citypaper'), ('copy.html', STORY, 'wirefeed'),
                                 ('other.html', OTHER, 'harbourtimes')):
            (self.tmp / name).write_text(page(body, site))

    def check(self, quote, *names):
        return media('quote-check', quote, *(self.tmp / n for n in names), home=self.tmp / 'home')

    def test_typography_spacing_and_case_fold_but_words_do_not(self):
        code, out = self.check('the "Extension will cost about\n4 million a year"', 'a.html')
        self.assertEqual(code, 0, out)
        self.assertTrue(out['sources'][0]['found'])
        self.assertIn('\u201cextension will cost about 4 million a year\u201d', out['sources'][0]['text'])
        code, out = self.check('the extension will cost roughly 4 million a year', 'a.html')
        row = out['sources'][0]
        self.assertFalse(row['found'])
        self.assertEqual(row['matched_words'], '4 of 9')
        self.assertIn('extension will cost about 4 million', row['closest'])
        self.assertIn('The mayor said the', row['closest'])  # 40 characters of lead-in before the match

    def test_an_invented_quote_is_not_found_anywhere(self):
        code, out = self.check('the council promised free buses for students', 'a.html', 'copy.html')
        self.assertEqual(code, 0, out)
        self.assertEqual(out['found_in'], 0)
        self.assertEqual(out['independent_sources'], 0)

    def test_a_syndicated_copy_counts_once_and_a_shared_phrase_in_another_story_counts_twice(self):
        code, out = self.check('will cost about 4 million a year', 'a.html', 'copy.html', 'other.html')
        self.assertEqual(code, 0, out)
        self.assertEqual(out['found_in'], 3)
        self.assertEqual(out['independent_sources'], 2)
        self.assertEqual([sorted(Path(p).name for p in g) for g in out['copies']], [['a.html', 'copy.html']])

    def test_utf8_without_a_declared_charset_reads_as_utf8_from_a_file_and_a_server(self):
        bare = page(STORY, 'citypaper').replace('<meta charset="utf-8">', '')
        (self.tmp / 'bare.html').write_text(bare, encoding='utf-8')
        server = Server(bare.encode('utf-8'), content_type='text/html')  # no charset in the header either
        self.addCleanup(server.close)
        for source in (self.tmp / 'bare.html', server.url):
            code, out = media('quote-check', 'the \u201cextension will cost about 4 million a year\u201d', source,
                              home=self.tmp / 'home')
            self.assertEqual(code, 0, out)
            self.assertTrue(out['sources'][0]['found'], out['sources'][0])
            self.assertIn('\u201cextension', out['sources'][0]['text'])
        latin = page('<p>Caf\xe9 prices rose by a third over the winter months.</p>', 'x').replace('<meta charset="utf-8">', '')
        (self.tmp / 'latin.html').write_bytes(latin.encode('latin-1'))
        code, out = media('quote-check', 'Caf\xe9 prices rose by a third', self.tmp / 'latin.html', home=self.tmp / 'home')
        self.assertTrue(out['sources'][0]['found'], out)

    def test_an_unreadable_source_is_reported_and_the_rest_still_checked(self):
        (self.tmp / 'empty.html').write_text('<html><body></body></html>')
        code, out = self.check('voted on Tuesday to extend the night bus service', 'empty.html', 'a.html')
        self.assertEqual(code, 0, out)
        self.assertIn('error', out['sources'][0])
        self.assertTrue(out['sources'][1]['found'])
        code, out = self.check('two words', 'a.html')
        self.assertEqual(code, 1)
        self.assertIn('at least 3 words', out['error'])
