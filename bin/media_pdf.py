"""Content-addressed extraction and page-aware lexical retrieval."""
import io
import json
import re
import sqlite3
import subprocess
import tempfile
from pathlib import Path

import pypdfium2 as pdfium
from media_common import BASE, bounded, cache_json, digest, output_path, source, write_new


EXTRACTOR = 'pdfium1'  # bump when extraction output changes; old caches are then ignored


def open_pdf(p):
    """Open with PDFium; a password-protected file is a clear error, not empty text."""
    try:
        return pdfium.PdfDocument(str(p))
    except pdfium.PdfiumError as error:
        if 'password' in str(error).lower():
            raise ValueError('Encrypted PDF requires an unlocked copy') from None
        raise ValueError(f'Cannot open PDF: {error}') from None


def page_text(doc, index):
    textpage = doc[index].get_textpage()
    try:
        return textpage.get_text_bounded().replace('\r\n', '\n').replace('\r', '\n')
    finally:
        textpage.close()


def connect():
    BASE.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(BASE / 'pages.sqlite3', timeout=30)
    db.execute('CREATE TABLE IF NOT EXISTS documents (path TEXT PRIMARY KEY, sha TEXT, pages INTEGER)')
    db.execute('CREATE VIRTUAL TABLE IF NOT EXISTS page_search USING fts5(path UNINDEXED, page UNINDEXED, content)')
    return db


def extracted(p, force=False):
    sha = digest(p)
    cache = BASE / 'extracted' / f'{sha}-{EXTRACTOR}.json'
    if cache.exists() and not force:
        return sha, json.loads(cache.read_text()), True
    doc = open_pdf(p)
    try:
        texts = [page_text(doc, i) for i in range(len(doc))]
    finally:
        doc.close()
    cache_json(cache, texts)
    return sha, texts, False


def index_pdf(filename, force=False):
    p = source(filename)
    sha, texts, cached = extracted(p, force)
    with connect() as db:
        existing = db.execute('SELECT sha FROM documents WHERE path=?', (str(p),)).fetchone()
        if force or not existing or existing[0] != f'{sha}:{EXTRACTOR}':
            db.execute('DELETE FROM page_search WHERE path=?', (str(p),))
            db.executemany('INSERT INTO page_search VALUES (?,?,?)',
                           [(str(p), i + 1, text) for i, text in enumerate(texts)])
            db.execute('INSERT OR REPLACE INTO documents VALUES (?,?,?)', (str(p), f'{sha}:{EXTRACTOR}', len(texts)))
    db.close()
    candidates = [i + 1 for i, text in enumerate(texts) if len(text.strip()) < 30]
    return {'path': str(p), 'sha256': sha, 'pages': len(texts), 'cached': cached,
            'text_chars': sum(map(len, texts)), 'extraction': str(BASE / 'extracted' / f'{sha}-{EXTRACTOR}.json'),
            'scanned_page_candidates': candidates[:25], 'candidate_count': len(candidates),
            'note': 'Low text is a heuristic; blank pages and diagrams also qualify.'}


def search_pdf(query, filename=None, limit=5, chars=600):
    bounded(limit, maximum=15)
    bounded(chars, minimum=100, maximum=1000)
    coverage = index_pdf(filename) if filename else None
    words = re.findall(r'[^\W_]+', query, flags=re.UNICODE)
    if not words or len(words) > 12:
        raise ValueError('Use 1–12 keyword terms')
    fts = ' OR '.join('"' + w + '"' for w in words)
    filters = ['page_search MATCH ?']
    params = [fts]
    if filename:
        filters.append('path=?')
        params.append(str(source(filename)))
    with connect() as db:
        rows = db.execute('SELECT path,page,content FROM page_search WHERE ' + ' AND '.join(filters)
                          + ' ORDER BY bm25(page_search) LIMIT ?', params + [limit + 1]).fetchall()
    db.close()
    results = []
    remaining = 6000
    for path, page, body in rows[:limit]:
        if remaining <= 0:
            break
        match = re.search('|'.join(re.escape(w) for w in words), body, re.I)
        start = max(0, (match.start() if match else 0) - 100)
        excerpt = body[start:start + min(chars, remaining)]
        remaining -= len(excerpt)
        results.append({'file': path, 'page': int(page), 'excerpt': excerpt, 'start': start,
                        'truncated': start > 0 or start + len(excerpt) < len(body),
                        'next_offset': start + len(excerpt) if start + len(excerpt) < len(body) else None})
    return {'matches': results, 'low_text_page_count': coverage['candidate_count'] if coverage else None,
            'coverage_note': 'Embedded text only; low-text pages may need native text --page or OCRmyPDF.',
            'more_matches': len(rows) > len(results), 'query_mode': 'keyword_OR',
            'scope': 'refreshed_named_file' if filename else 'indexed_snapshot_not_freshness_verified',
            'next': 'Use pages FILE PAGE --offset N for more context; narrow keywords for other matches.'}


def read_pages(filename, pages, chars=12000, offset=0):
    bounded(chars)
    bounded(len(pages), maximum=5)
    bounded(offset, minimum=0, maximum=10000000)
    p = source(filename)
    out = []
    remaining = chars
    doc = open_pdf(p)
    try:
        for num in pages:
            if not 1 <= num <= len(doc):
                raise ValueError(f'Page out of range: {num}')
        for num in pages:
            if remaining <= 0:
                break
            text = page_text(doc, num - 1)
            part = text[offset:offset + remaining]
            remaining -= len(part)
            out.append({'file': str(p), 'page': num, 'text': part, 'offset': offset,
                        'total_chars': len(text), 'truncated': offset > 0 or offset + len(part) < len(text),
                        'next_offset': offset + len(part) if offset + len(part) < len(text) else None})
    finally:
        doc.close()
    return {'pages': out, 'unreturned_pages': pages[len(out):], 'character_budget': chars}


def render_page(filename, page, output, dpi=144, preview_width=0):
    """preview_width > 0 scales the page down to that many pixels wide: a whole-page look that stays under the image guard."""
    bounded(dpi, minimum=36, maximum=300)
    if preview_width:
        bounded(preview_width, minimum=200, maximum=2000)
    p = source(filename)
    target = output_path(output, [p])
    doc = open_pdf(p)
    try:
        if not 1 <= page <= len(doc):
            raise ValueError('Page out of range')
        width, height = doc[page - 1].get_size()
        if (width * dpi / 72) * (height * dpi / 72) > 40000000:
            raise ValueError('Page render exceeds 40 megapixels; reduce DPI')
        doc.init_forms()  # draw filled form fields, as a viewer would
        image = doc[page - 1].render(scale=dpi / 72, may_draw_forms=True).to_pil().convert('RGB')
        if image.width * image.height > 40000000:
            raise ValueError('Page render exceeds 40 megapixels; reduce DPI')
        if preview_width and image.width > preview_width:
            image = image.resize((preview_width, max(1, round(image.height * preview_width / image.width))))
        if preview_width:
            image = image.quantize(256)  # a 256-colour preview keeps text legible at a fraction of the bytes
        buffer = io.BytesIO()
        image.save(buffer, 'PNG', optimize=True)
        write_new(target, buffer.getvalue())
    finally:
        doc.close()
    return {'path': str(target), 'source': str(p), 'page': page, 'dpi': dpi, 'width': image.width, 'bytes': target.stat().st_size}


def ocr_pdf(filename, output=None):
    p = source(filename)
    default = BASE / 'ocr' / f'{digest(p)}-eng-skip-v1.pdf'
    target = output_path(output, [p]) if output else default
    if output or not default.exists():
        target.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=target.parent) as temp:
            stage = Path(temp) / 'ocr.pdf'
            proc = subprocess.run(['ocrmypdf', '--skip-text', '--output-type', 'pdf', '-l', 'eng',
                                   str(p), str(stage)], capture_output=True, text=True, timeout=300)
            if proc.returncode:
                raise RuntimeError(f'OCRmyPDF failed ({proc.returncode}): {proc.stderr[-2000:]}')
            write_new(target, stage.read_bytes())
    return {'ocr_pdf': str(target), 'original': str(p), 'language': 'eng', 'index': index_pdf(target)}
