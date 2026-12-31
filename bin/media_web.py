"""Web pages to cited main text: trafilatura drops navigation and markup; cached by URL and content hash.

`web` accepts a URL or a saved .html file. The text is indexed with the PDFs, so `search` finds it and each
match cites the page URL and the character offset that `web TARGET --offset N` reads from.
`websearch QUERY` asks a local SearXNG (JSON format on) and returns a short result list; `web URL` reads one.
"""
import fcntl
import hashlib
import http.client
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request
import warnings

from media_common import BASE, bounded, cache_json, source
import media_pdf

EXTRACTOR = 'web2'  # bump when extraction output changes; old caches are then ignored
MAX_BYTES = 20 * 1024 * 1024  # larger downloads are cut and flagged, never silently
SECTION_CHARS = 3000  # search unit; a match's offset still points into the whole text
HTML_SUFFIXES = {'.html', '.htm', '.xhtml'}
HTML_TYPES = ('text/html', 'application/xhtml+xml')
SEARXNG_URL = 'http://127.0.0.1:8888'  # SearXNG's own default port; its Docker image publishes 8080
SEARXNG_SETUP = ('Set it up once with local-agent-tools\' ./install.sh --with-websearch (it then starts on demand), '
                 'or run your own SearXNG with JSON on and set AGENTIC_SEARXNG_URL if it is not at ' + SEARXNG_URL)
SEARXNG_WAIT = 45  # seconds for a cold SearXNG to answer (it loads its engines first); AGENTIC_SEARXNG_WAIT changes it


def local_searxng_url():
    """Where the SearXNG set up by --with-websearch listens (AGENTIC_SEARXNG_PORT moves it)."""
    return 'http://127.0.0.1:' + str(os.environ.get('AGENTIC_SEARXNG_PORT') or 8888)


def port_hint(base):
    """What to do when another app holds the port of the SearXNG that --with-websearch sets up; '' for any other address and
    when a SearXNG does answer there, because then the port is not the problem."""
    if base != local_searxng_url():
        return ''
    try:
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(base + '/healthz', timeout=2) as response:
            if response.read(16).strip().upper() == b'OK':
                return ''
    except (OSError, http.client.HTTPException):
        pass
    hint = f' Another app seems to use port {urllib.parse.urlsplit(base).port}: set AGENTIC_SEARXNG_PORT to a free port'
    if (searxng_home() / 'bin/searxng_serve.py').is_file():
        return hint + '; the local SearXNG then starts there.'
    return hint + ' and keep it set. ' + SEARXNG_SETUP


def searxng_home():
    return Path(os.environ.get('AGENTIC_SEARXNG_HOME') or Path.home() / '.local/share/agentic-searxng').expanduser()


def start_local_searxng(base):
    """Start the SearXNG that ./install.sh --with-websearch set up, if it is the one asked for; True once it answers.
    It runs detached and exits by itself after its idle time, so nothing stays behind. One start at a time: a search that
    finds another start under way waits for that one. A set-up server that exits or never answers raises RuntimeError:
    telling the user to install it again would not help."""
    home = searxng_home()
    python, serve = home / '.venv/bin/python', home / 'bin/searxng_serve.py'
    if base != local_searxng_url() or not (python.is_file() and serve.is_file()):
        return False
    wait = float(os.environ.get('AGENTIC_SEARXNG_WAIT') or SEARXNG_WAIT)
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    deadline = time.monotonic() + wait

    def answers():
        try:
            with opener.open(base + '/healthz', timeout=2):
                return True
        except (urllib.error.URLError, OSError):
            return False

    silent = f'SearXNG started but did not answer at {base} within {wait:g} s; see {home / "serve.log"}'
    with open(home / 'start.lock', 'w') as lock, open(home / 'serve.log', 'ab') as log:
        while True:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)  # released when the file closes
                break
            except BlockingIOError:
                if time.monotonic() > deadline:
                    raise RuntimeError(silent) from None
                time.sleep(0.2)
        if answers():
            return True
        deadline = time.monotonic() + wait
        proc = subprocess.Popen([str(python), str(serve)], stdin=subprocess.DEVNULL, stdout=log, stderr=log,
                                start_new_session=True, env={**os.environ, 'AGENTIC_SEARXNG_HOME': str(home)})
        while time.monotonic() < deadline:
            code = proc.poll()
            if answers():
                return True
            if code is not None:
                raise RuntimeError(f'SearXNG exited with code {code} while starting; see {home / "serve.log"}')
            time.sleep(0.5)
        stop_group(proc)
    raise RuntimeError(silent)


def stop_group(proc):
    """End a process started in its own session, and what it started."""
    for sig in (signal.SIGTERM, signal.SIGKILL):
        try:
            os.killpg(proc.pid, sig)
            proc.wait(timeout=3)
            return
        except ProcessLookupError:
            return
        except subprocess.TimeoutExpired:
            continue


TRACKING = ('utm_', 'fbclid', 'gclid', 'mc_cid', 'mc_eid', 'ref_src')
INSTALL_HINT = ('Web extraction needs the optional trafilatura package: run '
                'agentic-tools install --profile web --apply')


def is_web(target):
    target = str(target)
    return target.startswith(('http://', 'https://')) or any(target.lower().endswith(s) for s in HTML_SUFFIXES)


def load_trafilatura():
    try:
        with warnings.catch_warnings():  # urllib3 warns about optional SOCKS support on import
            warnings.simplefilter('ignore')
            import trafilatura
    except ImportError:
        raise RuntimeError(INSTALL_HINT) from None
    return trafilatura


def fetch(url):
    """(bytes, charset or None, truncated). Network failures raise ConnectionError; HTTP errors ValueError."""
    request = urllib.request.Request(url, headers={'User-Agent': 'agentic-media/1 (+local text extraction)'})
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            kind = response.headers.get_content_type()
            if kind not in HTML_TYPES:
                raise ValueError(f'{url} returned {kind}, not HTML; save it and run agentic-media index FILE')
            data = response.read(MAX_BYTES + 1)
            charset = response.headers.get_content_charset()
    except urllib.error.HTTPError as error:
        raise ValueError(f'HTTP {error.code} for {url}') from None
    except (urllib.error.URLError, OSError) as error:
        raise ConnectionError(f'could not fetch {url}: {getattr(error, "reason", error)}') from None
    return data[:MAX_BYTES], charset, len(data) > MAX_BYTES


def extract(raw, charset=None):
    """{'title', 'canonical', 'text'} from HTML bytes, or ValueError when there is no main text."""
    trafilatura = load_trafilatura()
    if b'\x00' in raw[:65536]:  # binary bytes, not markup: lxml would turn them into "text"
        raw = b''
    import lxml.etree
    import lxml.html
    if not charset and b'charset' not in raw[:4096].lower():
        try:  # no header or meta names a charset: valid UTF-8 is UTF-8 (lxml would read it as Latin-1)
            raw.decode('utf-8')
            charset = 'utf-8'
        except UnicodeDecodeError:
            pass
    try:
        parser = lxml.html.HTMLParser(encoding=charset) if charset else None
        tree = lxml.html.document_fromstring(raw, parser=parser)
    except (lxml.etree.ParserError, ValueError, LookupError):
        tree = None
    text = None
    if tree is not None:
        for pre in tree.iter('pre'):  # docs sites anchor every code line; the link density hid whole blocks
            code = pre.text_content()
            for child in list(pre):
                pre.remove(child)
            pre.text = code
        text = trafilatura.extract(tree, output_format='markdown', include_tables=True, include_links=False)
    if not text or not text.strip():
        raise ValueError('Found no main text in this page (empty, not HTML, or built by JavaScript); '
                         'use the browser recipe for script-rendered pages')
    canonical = tree.xpath('string(//link[@rel="canonical"]/@href)') or tree.xpath(
        'string(//meta[@property="og:url"]/@content)')
    return {'title': ' '.join((tree.findtext('.//title') or '').split()) or None,
            'canonical': canonical or None, 'text': text}


def sections(text):
    """Split at paragraph breaks into pieces of about SECTION_CHARS; ''.join(result) == text."""
    out, current = [], ''
    for piece in text.split('\n\n'):
        piece = piece + '\n\n'
        if current and len(current) + len(piece) > SECTION_CHARS:
            out.append(current)
            current = ''
        current += piece
    out.append(current)
    out[-1] = out[-1][:len(out[-1]) - 2]  # the last piece had no trailing break
    return [s for s in out if s] or ['']


def extracted(raw, charset, force=False):
    sha = hashlib.sha256(raw).hexdigest()
    cache = BASE / 'extracted' / f'{sha}-{EXTRACTOR}.json'
    if cache.exists() and not force:
        return sha, json.loads(cache.read_text()), True
    page = extract(raw, charset)
    cache_json(cache, page)
    return sha, page, False


def index_web(target, force=False):
    """Fetch (URL) or read (file), extract, cache and index. Returns metadata plus the extracted page."""
    target = str(target)
    remote = target.startswith(('http://', 'https://'))
    key, notes = target, {}
    if remote:
        try:
            raw, charset, cut = fetch(target)
        except ConnectionError as error:
            with media_pdf.connect() as db:
                row = db.execute('SELECT sha FROM documents WHERE path=?', (target,)).fetchone()
            db.close()
            cache = row and BASE / 'extracted' / (row[0].replace(':', '-') + '.json')
            if not cache or not row[0].endswith(':' + EXTRACTOR) or not cache.exists():
                raise
            page = json.loads(cache.read_text())
            return {'path': target, 'url': target, 'sha256': row[0].split(':')[0], 'cached': True, 'stale': True,
                    'fetch_error': str(error), 'warning': 'Network failed; this is the last fetched copy.',
                    **summary(page, None)}, page
        if cut:
            notes = {'download_truncated': True,
                     'warning': f'Page larger than {MAX_BYTES} bytes; text after the cut is missing.'}
    else:
        p = source(target)
        key, raw, charset = str(p), p.read_bytes(), None
    sha, page, cached = extracted(raw, charset, force)
    with media_pdf.connect() as db:
        existing = db.execute('SELECT sha FROM documents WHERE path=?', (key,)).fetchone()
        stamp = f'{sha}:{EXTRACTOR}'
        if force or not existing or existing[0] != stamp:
            parts = sections(page['text'])
            db.execute('DELETE FROM page_search WHERE path=?', (key,))
            db.executemany('INSERT INTO page_search VALUES (?,?,?)',
                           [(key, i + 1, text) for i, text in enumerate(parts)])
            db.execute('INSERT OR REPLACE INTO documents VALUES (?,?,?)', (key, stamp, len(parts)))
    db.close()
    out = {'path': key, 'url': target if remote else page['canonical'], 'sha256': sha, 'cached': cached,
           'changed': bool(existing and existing[0] != stamp), **notes, **summary(page, len(raw))}
    return out, page


def summary(page, html_chars):
    return {'title': page['title'], 'sections': len(sections(page['text'])), 'text_chars': len(page['text']),
            **({'html_chars': html_chars} if html_chars is not None else {})}


def web_page(target, chars=4000, offset=0, force=False):
    bounded(chars, minimum=100)
    bounded(offset, minimum=0, maximum=10000000)
    out, page = index_web(target, force)
    text = page['text']
    end = min(len(text), offset + chars)
    return {**out, 'offset': offset, 'text': text[offset:end], 'truncated': end < len(text),
            'next_offset': end if end < len(text) else None,
            'next': 'search "terms" --file TARGET for one fact; web TARGET --offset N for more.'}


def search_web(query, target, limit=5, chars=600):
    bounded(limit, maximum=15)
    bounded(chars, minimum=100, maximum=1000)
    out, page = index_web(target)
    matches, more = media_pdf.search_index(query, out['path'], limit, chars)
    starts = [0]
    for part in sections(page['text']):
        starts.append(starts[-1] + len(part))
    cited = [{'url': out['url'], 'file': m['file'], 'section': m['page'], 'offset': starts[m['page'] - 1] + m['start'],
              'excerpt': m['excerpt'], 'truncated': m['truncated']} for m in matches]
    return {'matches': cited, 'more_matches': more, 'query_mode': 'keyword_OR', 'title': out['title'],
            **{k: out[k] for k in ('stale', 'fetch_error', 'warning', 'download_truncated') if k in out},
            'coverage_note': 'Main text only: navigation, headers, footers and scripts were removed.',
            'next': 'web TARGET --offset N reads on from a match.'}


def page_key(url):
    """One key for one page: scheme, a leading www., a trailing slash, the fragment and tracking parameters dropped."""
    parts = urllib.parse.urlsplit(url.strip())
    host = (parts.hostname or '').lower()
    host = host[4:] if host.startswith('www.') else host
    if parts.port and parts.port not in (80, 443):
        host += f':{parts.port}'
    query = [(k, v) for k, v in urllib.parse.parse_qsl(parts.query, keep_blank_values=True)
             if not k.lower().startswith(TRACKING)]
    return host + (parts.path.rstrip('/') or '/') + ('?' + urllib.parse.urlencode(sorted(query)) if query else '')


def web_search(query, limit=8, chars=240, time_range=None, language=None, url=None):
    """A local SearXNG's results, cut to rank, title, URL, snippet and engines; one page under several addresses
    shows once with its engines merged. Engines that failed are named, never hidden."""
    bounded(limit, maximum=30)
    bounded(chars, minimum=40, maximum=1000)
    if not query.strip():
        raise ValueError('Empty query')
    from llm_client import is_loopback
    base = (url or os.environ.get('AGENTIC_SEARXNG_URL') or local_searxng_url()).rstrip('/')
    parts = urllib.parse.urlsplit(base)
    if parts.scheme not in ('http', 'https') or parts.username or parts.password:
        raise ValueError(f'Unsupported SearXNG URL: {base}')
    if not is_loopback(base) and os.environ.get('AGENTIC_SEARXNG_ALLOW_REMOTE') != '1':
        raise ValueError(f'Refusing a non-local SearXNG ({parts.hostname}): it would see every query. '
                         'Set AGENTIC_SEARXNG_ALLOW_REMOTE=1 only if you mean to send them there.')
    params = {'q': query, 'format': 'json', 'categories': 'general'}
    if time_range:
        params['time_range'] = time_range
    if language:
        params['language'] = language
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({})) if is_loopback(base) else \
        urllib.request.build_opener()
    request = urllib.request.Request(base + '/search?' + urllib.parse.urlencode(params),
                                     headers={'User-Agent': 'agentic-media/1 (+local search)',
                                              'Accept': 'application/json'})
    try:
        try:
            with opener.open(request, timeout=60) as response:
                data = json.load(response)
        except urllib.error.URLError as error:
            if isinstance(error, urllib.error.HTTPError) or not start_local_searxng(base):
                raise
            with opener.open(request, timeout=60) as response:
                data = json.load(response)
        if not isinstance(data, dict):
            raise ValueError('not a SearXNG reply')
    except urllib.error.HTTPError as error:
        hint = port_hint(base)
        if error.code == 403 and not hint:
            raise ValueError(f'SearXNG at {base} refused format=json (HTTP 403): add json to search: formats: '
                             'in its settings.yml and restart it') from None
        raise ValueError(f'HTTP {error.code} from SearXNG at {base}.{hint}') from None
    except (OSError, http.client.HTTPException) as error:
        # Anything but a URLError came after the connection was made, so something is listening there.
        hint = '' if isinstance(error, urllib.error.URLError) else port_hint(base)
        raise ConnectionError(f'No SearXNG at {base} ({str(getattr(error, "reason", error)).strip()}).{hint or " " + SEARXNG_SETUP}') from None
    except ValueError:
        raise ValueError(f'SearXNG at {base} did not answer JSON.{port_hint(base) or " " + SEARXNG_SETUP}') from None
    pages, order = {}, []
    for row in data.get('results') or []:
        link = row.get('url')
        if not link:
            continue
        key = page_key(link)
        engines = row.get('engines') or ([row['engine']] if row.get('engine') else [])
        if key in pages:
            seen = pages[key]
            seen['engines'] = sorted(set(seen['engines']) | set(engines))
            seen['addresses'] += 1
            continue
        snippet = ' '.join(str(row.get('content') or '').split())
        pages[key] = {'title': ' '.join(str(row.get('title') or '').split()), 'url': link,
                      'snippet': snippet[:chars] + ('…' if len(snippet) > chars else ''),
                      'engines': sorted(set(engines)), 'addresses': 1,
                      **({'published': str(row['publishedDate'])[:10]} if row.get('publishedDate') else {})}
        order.append(key)
    results = []
    for rank, key in enumerate(order[:limit], 1):
        page = pages[key]
        if page['addresses'] == 1:
            page.pop('addresses')
        results.append({'rank': rank, **page})
    failed = [f'{name}: {why}' for name, why in (data.get('unresponsive_engines') or [])]
    answers = [' '.join(str(a.get('answer') if isinstance(a, dict) else a).split())[:chars]
               for a in (data.get('answers') or [])][:2]
    return {'query': query, 'results': results, 'more_results': max(0, len(order) - limit),
            **({'answers': answers} if answers else {}),
            **({'failed_engines': failed} if failed else {}),
            **({'warning': 'No results; ' + ('every engine failed.' if failed and not order else
                                            'try other words.')} if not order else {}),
            'next': 'web URL reads one result as main text; search "terms" --file URL finds one fact in it.'}


FOLD = str.maketrans({'\u2018': "'", '\u2019': "'", '\u201a': "'", '\u201b': "'", '\u2032': "'",
                      '\u201c': '"', '\u201d': '"', '\u201e': '"', '\u2033': '"', '\u00ab': '"', '\u00bb': '"',
                      '\u2010': '-', '\u2011': '-', '\u2012': '-', '\u2013': '-', '\u2014': '-', '\u2212': '-',
                      '\u00a0': ' ', '\u2026': '...'})
COPY_SIMILARITY = 0.6  # share of 5-word shingles two texts have in common to count as copies of one text
# Codes that are also technical words in addresses (ts, ml, my, be, is, so, io) are left out on purpose.
LANGUAGES = frozenset('af ar az bg bn bs ca cs cy da de el en eo es et eu fa fi fil fr ga gl gu he hi hr hu hy id it ja ka '
                      'kk km kn ko lb lo lt lv mk mn mr ms nb ne nl nn no pl pt ro ru sk sl sq sr sv sw ta te th tr uk '
                      'ur uz vi zh'.split())
LANGUAGE_PARAMS = ('lang', 'hl', 'locale', 'language')


def is_language(part):
    head, *tail = part.lower().replace('_', '-').split('-')
    return head in LANGUAGES and len(tail) <= 2 and all(re.fullmatch('[a-z]{2,4}|[0-9]{3}', t) for t in tail)


def translation_key(source):
    """The address of a page with its language taken out (en.site/x, site/zh-cn/x, site/x?lang=ja all give site/x),
    so translations of one page count as one source; None for a local file. Only a known language code is
    taken out: /docs/js/ and /docs/py/ stay different pages."""
    parts = urllib.parse.urlsplit(str(source))
    if parts.scheme not in ('http', 'https') or not parts.hostname:
        return None
    labels = parts.hostname.lower().removeprefix('www.').split('.')
    if len(labels) > 2 and is_language(labels[0]):
        labels = labels[1:]
    path = tuple(p for p in parts.path.split('/') if p and not is_language(p))
    query = tuple(sorted((k, v) for k, v in urllib.parse.parse_qsl(parts.query) if k.lower() not in LANGUAGE_PARAMS))
    return '.'.join(labels), parts.port, path, query


def folded(text):
    """(folded text, original offset of each folded character): typography, spacing and case do not count."""
    out, where, space = [], [], False
    for index, char in enumerate(text):
        piece = char.translate(FOLD).lower()
        for c in piece:
            if c.isspace() or c in '*_`#>':  # markdown emphasis and spacing differ between a page and a quote
                if not space and out:
                    out.append(' ')
                    where.append(index)
                space = True
            else:
                out.append(c)
                where.append(index)
                space = False
    return ''.join(out).strip(), where


def shingles(text, size=5):
    words = folded(text)[0].split()
    return {' '.join(words[i:i + size]) for i in range(max(1, len(words) - size + 1))}


def bare(word):
    """A word without the punctuation around it: '"extension' and 'year",' compare as words."""
    return word.strip('\'".,;:!?()[]{}')


def closest(quote_words, page_words):
    """The longest run of the quote's words, in order, found in the page: (words matched, start index)."""
    best, at = 0, 0
    positions = {}
    for i, word in enumerate(page_words):
        positions.setdefault(word, []).append(i)
    for q in range(len(quote_words)):
        for start in positions.get(quote_words[q], []):
            n = 0
            while q + n < len(quote_words) and start + n < len(page_words) and page_words[start + n] == quote_words[q + n]:
                n += 1
            if n > best:
                best, at = n, start
    return best, at


def quote_check(quote, targets, chars=300):
    """Is QUOTE word for word in each source? Typography, spacing and case are folded; nothing else is. A missing
    quote names the closest passage. Sources whose main texts are mostly the same (copies of one story) are grouped,
    as are translations of one page (translation_key); `independent_sources` counts texts, not addresses."""
    bounded(chars, minimum=80, maximum=2000)
    needle, _ = folded(quote)
    if len(needle.split()) < 3:
        raise ValueError('Quote must have at least 3 words')
    rows, texts = [], {}
    for target in dict.fromkeys(targets):
        try:
            out, page = index_web(target)
        except (ValueError, ConnectionError, OSError, RuntimeError) as error:
            rows.append({'source': target, 'error': str(error)})
            continue
        text = page['text']
        hay, where = folded(text)
        texts[target] = text
        row = {'source': target, 'title': out['title'], **({'stale': True} if out.get('stale') else {})}
        found = hay.find(needle)
        if found >= 0:
            start = where[found]
            end = where[min(found + len(needle), len(where)) - 1] + 1
            row.update(found=True, offset=start, text=text[start:end])
        else:
            tokens = list(re.finditer(r'\S+', hay))
            words = [bare(w) for w in needle.split()]
            matched, at = closest(words, [bare(t.group()) for t in tokens])
            row.update(found=False, matched_words=f'{matched} of {len(words)}')
            if matched:
                start = where[tokens[at].start()]
                row.update(offset=start, closest=' '.join(text[max(0, start - 40):start + chars].split()))
        rows.append(row)
    groups = {}
    sets = {t: shingles(x) for t, x in texts.items()}
    order = list(texts)
    parent = {t: t for t in order}

    def root(t):
        while parent[t] != t:
            t = parent[t]
        return t
    for i, a in enumerate(order):
        for b in order[i + 1:]:
            union = len(sets[a] | sets[b]) or 1
            if len(sets[a] & sets[b]) / union >= COPY_SIMILARITY:
                parent[root(b)] = root(a)
    translations = {}
    for t in order:  # one page in several languages: its texts differ, its address does not
        key = translation_key(t)
        if key and root(translations.setdefault(key, t)) != root(t):
            parent[root(t)] = root(translations[key])
    for t in order:
        groups.setdefault(root(t), []).append(t)
    copies = [g for g in groups.values() if len(g) > 1]
    holding = {root(r['source']) for r in rows if r.get('found')}
    return {'quote': quote, 'sources': rows, 'found_in': sum(1 for r in rows if r.get('found')),
            'independent_sources': len(holding),
            **({'copies': copies} if copies else {}),
            'note': 'Found means word for word with typography, spacing and case folded. Copies of one text, and '
                    'translations of one page, count once in independent_sources.'}
