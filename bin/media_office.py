"""Word, PowerPoint, Excel and EPUB text through MarkItDown, cached by content hash and indexed with the PDFs.

Search units follow the document: one per slide, one per visible sheet, about 3,000 characters of a
Word or EPUB text. Hidden sheets are left out of the index and named in the result, since Excel never
shows them. Without MarkItDown, .docx and .epub fall back to pandoc when it is installed.
"""
import json
import re
import shutil
import subprocess
import warnings

from media_common import BASE, bounded, cache_json, digest, source
import media_pdf

EXTRACTOR = 'office1'  # bump when extraction output changes; old caches are then ignored
OFFICE_SUFFIXES = {'.docx': 'section', '.pptx': 'slide', '.xlsx': 'sheet', '.epub': 'section'}
SECTION_CHARS = 3000
MAX_TEXT_CHARS = 2_000_000  # beyond this the text is cut and the result says so
INSTALL_HINT = ('Office files need the optional MarkItDown package in the agentic-media runtime: run '
                'uv pip install --require-hashes --python <agentic-media runtime>/.venv/bin/python '
                '-r requirements-office.lock (from the local-agent-tools checkout)')


def is_office(name):
    return str(name).lower().endswith(tuple(OFFICE_SUFFIXES))


def load_markitdown():
    try:
        with warnings.catch_warnings():
            warnings.simplefilter('ignore')
            from markitdown import MarkItDown
    except ImportError:
        return None
    return MarkItDown


def chunks(text):
    out, current = [], ''
    for piece in text.split('\n\n'):
        if current and len(current) + len(piece) > SECTION_CHARS:
            out.append(current.strip())
            current = ''
        current += piece + '\n\n'
    out.append(current.strip())
    return [c for c in out if c]


def hidden_sheets(p):
    from openpyxl import load_workbook
    book = load_workbook(str(p), read_only=True)
    try:
        return [ws.title for ws in book.worksheets if ws.sheet_state != 'visible']
    finally:
        book.close()


def convert(p):
    """{'engine', 'units': [{'label', 'text'}], 'hidden_sheets'} or ValueError/RuntimeError."""
    suffix = p.suffix.lower()
    engine = load_markitdown()
    if engine is None:
        if suffix in ('.docx', '.epub') and shutil.which('pandoc'):
            r = subprocess.run(['pandoc', str(p), '-t', 'plain', '--wrap=none'], capture_output=True, text=True,
                               timeout=300)
            if r.returncode:
                raise ValueError(f'pandoc could not read {p.name}: {r.stderr.strip()[-300:]}')
            return {'engine': 'pandoc', 'hidden_sheets': [],
                    'units': [{'label': i + 1, 'text': c} for i, c in enumerate(chunks(r.stdout))]}
        raise RuntimeError(INSTALL_HINT)
    try:
        text = engine().convert(str(p)).text_content or ''
    except Exception as error:  # MarkItDown wraps zip, XML and format errors in its own types
        reason = str(error).splitlines()[0][:300] if str(error) else type(error).__name__
        raise ValueError(f'Cannot read {p.name} as {suffix}: {reason}') from None
    hidden = []
    if suffix == '.pptx':
        parts = re.split(r'<!-- Slide number: (\d+) -->', text)
        units = [{'label': int(n), 'text': body.strip()} for n, body in zip(parts[1::2], parts[2::2])]
    elif suffix == '.xlsx':
        hidden = hidden_sheets(p)
        parts = re.split(r'^## (.+)$', text, flags=re.M)
        units = [{'label': name.strip(), 'text': f'## {name.strip()}\n{body.strip()}'}
                 for name, body in zip(parts[1::2], parts[2::2]) if name.strip() not in hidden]
    else:
        units = [{'label': i + 1, 'text': c} for i, c in enumerate(chunks(text))]
    return {'engine': 'markitdown', 'hidden_sheets': hidden, 'units': [u for u in units if u['text'].strip()]}


def extracted(p, force=False):
    sha = digest(p)
    cache = BASE / 'extracted' / f'{sha}-{EXTRACTOR}.json'
    if cache.exists() and not force:
        return sha, json.loads(cache.read_text()), True
    doc = convert(p)
    total, kept = 0, []
    for unit in doc['units']:
        room = MAX_TEXT_CHARS - total
        if room <= 0:
            break
        kept.append({**unit, 'text': unit['text'][:room]})
        total += len(kept[-1]['text'])
    doc['text_truncated'] = sum(len(u['text']) for u in doc['units']) > total
    doc['units'] = kept
    if not kept:
        raise ValueError(f'Found no text in {p.name} (empty, or only images); render it or open it in its app')
    cache_json(cache, doc)
    return sha, doc, False


def index_office(filename, force=False):
    p = source(filename)
    sha, doc, cached = extracted(p, force)
    unit = OFFICE_SUFFIXES[p.suffix.lower()]
    with media_pdf.connect() as db:
        stamp = f'{sha}:{EXTRACTOR}'
        existing = db.execute('SELECT sha FROM documents WHERE path=?', (str(p),)).fetchone()
        if force or not existing or existing[0] != stamp:
            db.execute('DELETE FROM page_search WHERE path=?', (str(p),))
            db.executemany('INSERT INTO page_search VALUES (?,?,?)',
                           [(str(p), i + 1, u['text']) for i, u in enumerate(doc['units'])])
            db.execute('INSERT OR REPLACE INTO documents VALUES (?,?,?)', (str(p), stamp, len(doc['units'])))
    db.close()
    out = {'path': str(p), 'sha256': sha, 'cached': cached, 'engine': doc['engine'], 'unit': unit,
           'units': len(doc['units']), 'text_chars': sum(len(u['text']) for u in doc['units']),
           'extraction': str(BASE / 'extracted' / f'{sha}-{EXTRACTOR}.json')}
    if doc['hidden_sheets']:
        out['hidden_sheets'] = doc['hidden_sheets']
        out['hidden_note'] = 'Hidden sheets are not indexed; Excel does not show them. Their text is in no match.'
    if doc['text_truncated']:
        out['text_truncated'] = True
        out['warning'] = f'Text beyond {MAX_TEXT_CHARS} characters was cut; later content is not searchable.'
    return out, doc


def search_office(query, filename, limit=5, chars=600):
    bounded(limit, maximum=15)
    bounded(chars, minimum=100, maximum=1000)
    out, doc = index_office(filename)
    matches, more = media_pdf.search_index(query, out['path'], limit, chars)
    labels = [u['label'] for u in doc['units']]
    cited = [{'file': m['file'], out['unit']: labels[m['page'] - 1], 'excerpt': m['excerpt'],
              'truncated': m['truncated']} for m in matches]
    return {'matches': cited, 'more_matches': more, 'query_mode': 'keyword_OR',
            **{k: out[k] for k in ('hidden_sheets', 'hidden_note', 'text_truncated', 'warning') if k in out},
            'next': 'Narrow keywords or raise --chars for more context around a match.'}
