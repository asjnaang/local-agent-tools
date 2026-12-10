"""Web pages to cited main text: trafilatura drops navigation and markup; cached by URL and content hash.

`web` accepts a URL or a saved .html file. The text is indexed with the PDFs, so `search` finds it and each
match cites the page URL and the character offset that `web TARGET --offset N` reads from.
"""
import hashlib
import json
import urllib.error
import urllib.request
import warnings

from media_common import BASE, bounded, cache_json, source
import media_pdf

EXTRACTOR = 'web1'  # bump when extraction output changes; old caches are then ignored
MAX_BYTES = 20 * 1024 * 1024  # larger downloads are cut and flagged, never silently
SECTION_CHARS = 3000  # search unit; a match's offset still points into the whole text
HTML_SUFFIXES = {'.html', '.htm', '.xhtml'}
HTML_TYPES = ('text/html', 'application/xhtml+xml')
INSTALL_HINT = ('Web extraction needs the optional trafilatura package in the agentic-media runtime: run '
                'uv pip install --require-hashes --python <agentic-media runtime>/.venv/bin/python '
                '-r requirements-web.lock (from the local-agent-tools checkout)')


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
