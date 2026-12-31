"""Prove that private terms are gone from files, scans and git history; redact them on a copy.

find-all reads every place it knows and says `incomplete` when it could not read one: absence is only claimed for
what was read. Terms are never printed, and nothing it reads is cached.
"""
from concurrent.futures import ThreadPoolExecutor
import hashlib
import io
import json
import os
from pathlib import Path
import re
import statistics
import subprocess
import tempfile
import time
import unicodedata
import zipfile
import zlib

from PIL import Image, ImageDraw, ImageFont, ImageOps
import pypdfium2 as pdfium
import pypdfium2.raw as pdfium_c

from media_common import BASE, cache_json, output_path, source, write_new
from media_local import native_binary
from media_pdf import connect, open_pdf

IMAGE_MAGIC = (b'\x89PNG', b'\xff\xd8\xff', b'GIF8', b'II*\0', b'MM\0*', b'BM')
MIN_IMAGE = 8  # pixels; no letter is readable below this: rules, bullets and masks
MAX_UNPACKED = 500 * 1024 * 1024
OCR_FOLD = str.maketrans({'0': 'o', '1': 'l', 'i': 'l', '|': 'l', '!': 'l', '5': 's', '8': 'b'})
LETTER = r'[^\W\d_]'
NOTE = ('Clean covers only the places listed in the skill. OCR can miss handwriting, stamps, logos and rotated text: '
        'look at a contact sheet of the pages before saying done.')


def fold(text):
    """Case, accents and width removed, with the original index of every kept character."""
    kept, index = [], []
    for i, char in enumerate(text):
        for part in unicodedata.normalize('NFKD', char).casefold():
            if not unicodedata.combining(part):
                kept.append(part)
                index.append(i)
    return ''.join(kept), index


def distance(a, b):
    row = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        new = [i]
        for j, y in enumerate(b, 1):
            new.append(min(row[j] + 1, new[-1] + 1, row[j - 1] + (x != y)))
        row = new
    return row[-1]


def read_terms(terms=(), terms_file=None):
    """[(term, replacement or None)] from the command line and a file of `term` or `term => replacement` lines."""
    lines = list(terms or ())
    if terms_file:
        lines += [l for l in source(terms_file).read_text().splitlines() if l.strip() and not l.lstrip().startswith('#')]
    pairs = []
    for line in lines:
        term, arrow, new = line.partition('=>')
        if len(re.sub(r'[\W_]', '', term)) < 3:
            raise ValueError('Each term needs at least 3 letters or digits')
        pairs.append((term.strip(), new.strip() if arrow else None))
    if not pairs:
        raise ValueError('Give --terms-file FILE or --term TERM')
    return pairs


class Matcher:
    """exact: the term as a word. inside: part of a longer word. similar: one or two letters off, as OCR reads it."""

    def __init__(self, terms, allow=()):
        self.exact, self.words = [], []
        for number, term in enumerate(terms, 1):
            plain = fold(term)[0].strip()
            chars = [re.escape(c) for c in re.sub(r'[\W_]', '', plain)]
            if any(c.isdigit() for c in plain):  # numbers are printed with changing separators
                pattern = r'(?<![^\W_])' + r'[\W_]*'.join(chars) + r'(?![^\W_])'
            else:
                parts = [re.escape(p) for p in re.split(r'[\W_]+', plain) if p]
                pattern = r'[\W_]*'.join(parts)
                if len(chars) > 3:
                    pattern = f"(?:{pattern}|{r'[ ._-]'.join(chars)})"  # also spaced out: N A M E
                pattern = rf'(?<!{LETTER}){pattern}(?!{LETTER})'
                if len(chars) > 3:
                    self.words.append((number, ''.join(parts), len(parts)))
            self.exact.append((number, re.compile(pattern)))
        self.allow = []
        for phrase in allow or ():
            plain = fold(phrase)[0].strip()
            if any(rx.fullmatch(plain) for _, rx in self.exact):
                raise ValueError('--allow would hide a term itself; allow the longer phrase it stands in')
            self.allow.append(re.compile(r'(?<![^\W_])' + r'[\W_]+'.join(map(re.escape, re.split(r'[\W_]+', plain)))
                                         + r'(?![^\W_])'))

    def _text(self, text):
        folded, index = fold(text)
        for rx in self.allow:
            folded = rx.sub(lambda m: '\n' * len(m.group()), folded)
        return folded, index

    def spans(self, text):
        """Original (start, end, term number) of each exact match; where terms overlap, the longest one only."""
        folded, index = self._text(text)
        found = [(index[m.start()], index[m.end() - 1] + 1, n) for n, rx in self.exact for m in rx.finditer(folded)]
        kept = []
        for span in sorted(found, key=lambda s: (s[0] - s[1], s[0], s[2])):
            if all(span[1] <= other[0] or span[0] >= other[1] for other in kept):
                kept.append(span)
        return sorted(kept)

    def hits(self, text, near=True):
        """[(kind, term number, word or None)]; the word is given only when it is not the term itself."""
        folded, _ = self._text(text)
        found = []
        for number, rx in self.exact:
            found += [('exact', number, None)] * len(rx.findall(folded))
        if near and self.words:
            tokens = re.findall(r'[^\W_]+', folded)
            sets = {n: {''.join(tokens[i:i + n]) for i in range(len(tokens) - n + 1)} for n in {1, *(n for *_, n in self.words)}}
            for number, term, size in self.words:  # a full name is compared with as many words in a row, and with one joined word
                for word in sets[1] | sets[size]:
                    if word == term:
                        continue
                    if term in word:
                        found.append(('inside', number, word))
                    elif abs(len(word) - len(term)) < 3 and (
                            word.translate(OCR_FOLD).replace('rn', 'm') == term.translate(OCR_FOLD).replace('rn', 'm')
                            or distance(word, term) <= (0 if len(term) < 5 else 1 if len(term) < 9 else 2)):
                        found.append(('similar', number, word))
        return found

    def mask(self, text):
        for start, end, number in sorted(self.spans(text), reverse=True):
            text = f'{text[:start]}[term {number}]{text[end:]}'
        for number, term, _ in self.words:
            text = re.sub(re.escape(term), f'[term {number}]', text, flags=re.I)
        return text


def ocr(path):
    done = subprocess.run([str(native_binary()), str(path), '--mode', 'text'], capture_output=True, text=True, timeout=180)
    if done.returncode:
        raise RuntimeError(f'OCR failed: {done.stderr[-200:]}')
    return json.loads(done.stdout)


def pdf_strings(data):
    """Text of raw PDF objects in the forms a string can take: plain, UTF-16, escaped, hexadecimal."""
    def hexed(match):
        digits = re.sub(rb'\s', b'', match.group(1))
        return b' ' + bytes.fromhex((digits + b'0' * (len(digits) % 2)).decode()) + b' '
    data = re.sub(rb'<([0-9A-Fa-f\s]{6,})>', hexed, data)
    data = re.sub(rb'\\([0-3][0-7]{2})', lambda m: bytes([int(m.group(1), 8)]), data)
    plain = data.replace(b'\0', b'').decode('utf-8', 'replace')
    if data.isascii():
        return plain
    # Names in other scripts are UTF-16, which starts at an even or an odd byte here.
    wide = [data[at:].decode('utf-16-be', 'ignore') for at in (0, 1)] if b'\xfe\xff' in data or b'\0' in data else []
    return '\n'.join([plain, *wide])


class Checker:
    def __init__(self, matcher, dpi=200, workers=4):
        self.m, self.dpi, self.workers = matcher, dpi, workers
        self.findings, self.unchecked, self.seen, self.jobs = {}, [], {}, []
        self.first, self.copies = {}, {}  # content digest -> first name; first name -> other names
        self.unpacked = 0  # bytes from archives in the file being read, nested ones included
        self.counts = {'files': 0, 'pages': 0, 'images_read': 0, 'git_objects': 0}
        self.temp = tempfile.TemporaryDirectory(prefix='privacy-')  # private (0700) and gone at the end

    def note(self, name, where, text, near=True):
        for kind, term, word in self.m.hits(text, near):
            key = (name, where, kind, term, word)
            self.findings[key] = self.findings.get(key, 0) + 1

    def miss(self, name, where, reason):
        self.unchecked.append({'file': self.m.mask(name), 'where': where, 'reason': reason})

    # Images wait in a list, so OCR runs on several at once.
    def image(self, name, where, picture):
        if min(picture.size) < MIN_IMAGE:
            return
        picture = picture.convert('RGB')
        key = hashlib.sha256(picture.tobytes() + str(picture.size).encode()).hexdigest()
        if key in self.seen:
            self.seen[key].append((name, where))
            return
        self.seen[key] = [(name, where)]
        path = Path(self.temp.name) / f'{key}.png'
        if min(picture.size) < 64:  # OCR needs some height around a low strip
            picture = ImageOps.expand(picture, 32, 'white')
        picture.save(path)
        self.jobs.append((key, path))
        if len(self.jobs) >= 64:
            self.flush()

    def flush(self):
        def one(job):
            try:
                return ocr(job[1])['text'], None
            except Exception as error:
                return '', str(error)[:200]
            finally:
                job[1].unlink(missing_ok=True)
        with ThreadPoolExecutor(self.workers) as pool:
            results = list(pool.map(one, self.jobs))
        for (key, _), result in zip(self.jobs, results):
            self.seen[key + ':text'] = result
        self.jobs = []

    def finish(self):
        self.flush()
        for key, places in self.seen.items():
            if key.endswith(':text'):
                continue
            text, error = self.seen[key + ':text']
            self.counts['images_read'] += not error
            for name, where in places:
                self.miss(name, where, error) if error else self.note(name, where, text)
        self.temp.cleanup()

    def picture_file(self, name, where, data):
        try:
            with Image.open(io.BytesIO(data)) as im:
                self.note(name, f'{where}image metadata', ' '.join(map(str, [im.info, dict(im.getexif())])))
                for frame in range(getattr(im, 'n_frames', 1)):
                    im.seek(frame)
                    self.image(name, f'{where}picture' + (f' frame {frame + 1}' if frame else ''), ImageOps.exif_transpose(im))
        except Exception as error:
            self.miss(name, f'{where}picture', f'cannot open image: {type(error).__name__}')

    def pdf(self, name, where, data):
        try:
            doc = pdfium.PdfDocument(data)
        except pdfium.PdfiumError as error:
            return self.miss(name, f'{where}PDF', 'encrypted' if 'password' in str(error).lower() else 'cannot open')
        shown = set()
        try:
            doc.init_forms()
            for field, value in doc.get_metadata_dict().items():
                self.note(name, f'{where}metadata {field}', value)
            for i in range(len(doc)):
                at, page = f'{where}page {i + 1}', doc[i]
                self.counts['pages'] += 1
                textpage = page.get_textpage()
                self.note(name, f'{at} text layer', textpage.get_text_range())
                textpage.close()
                width, height = page.get_size()
                scale = min(self.dpi / 72, (40000000 / max(1, width * height)) ** 0.5)
                self.image(name, f'{at} as shown', page.render(scale=scale, may_draw_forms=True).to_pil())
                for n, item in enumerate(page.get_objects(filter=[pdfium_c.FPDF_PAGEOBJ_IMAGE]), 1):
                    try:
                        shown.add(hashlib.sha256(bytes(item.get_data(decode_simple=False))).hexdigest())
                        self.image(name, f'{at} stored image {n}', item.get_bitmap(render=False).to_pil())
                    except Exception as error:
                        self.miss(name, f'{at} stored image {n}', f'cannot decode: {type(error).__name__}')
            for n in range(doc.count_attachments()):
                attached = doc.get_attachment(n)
                self.note(name, f'{where}attachment {n + 1} name', attached.get_name())
                self.content(name, f'{where}attachment {n + 1} ', bytes(attached.get_data()))
        except Exception as error:
            self.miss(name, f'{where}PDF', f'stopped: {type(error).__name__}: {error}'[:200])
        finally:
            doc.close()
        self.pdf_raw(name, where, data, shown)

    def pdf_raw(self, name, where, data, shown):
        """What no viewer shows: XMP metadata, notes, form values, earlier saves, images no page uses."""
        masks = {int(n) for n in re.findall(rb'/S?Mask\s+(\d+)\s+\d+\s+R', data)}
        outside, end = [], 0
        for match in re.finditer(rb'stream\r?\n(.*?)\r?\n?endstream', data, re.S):
            start = max(data.rfind(b' obj', end, match.start()), end)
            head = data[start:match.start()]
            outside.append(data[end:match.start()])
            end = match.end()
            body, number = match.group(1), re.search(rb'(\d+)\s+\d+$', data[max(0, start - 24):start])
            if re.search(rb'/Subtype\s*/Image', head):
                if hashlib.sha256(body).hexdigest() in shown or (number and int(number.group(1)) in masks):
                    continue
                if body.startswith(b'\xff\xd8'):
                    self.picture_file(name, f'{where}image no page shows, ', body)
                else:
                    self.miss(name, f'{where}image no page shows', 'not a JPEG; redact the file to drop it')
                continue
            if b'/FlateDecode' in head or re.search(rb'/Fl\b', head):
                try:
                    body = zlib.decompressobj().decompress(body)
                except zlib.error:
                    self.miss(name, f'{where}hidden data', 'a compressed part could not be read')
                    continue
            elif re.search(rb'/(?:LZWDecode|ASCII85Decode|ASCIIHexDecode|RunLengthDecode|Crypt)\b', head):
                self.miss(name, f'{where}hidden data', 'uses an encoding this check cannot read')
                continue
            if re.search(rb'/Type\s*/Metadata', head) or body.lstrip().startswith(b'<?xpacket'):
                self.note(name, f'{where}hidden XMP metadata', pdf_strings(body))
            else:
                self.note(name, f'{where}hidden data', pdf_strings(body), near=False)
        outside.append(data[end:])
        self.note(name, f'{where}notes, form values or older saves', pdf_strings(b'\n'.join(outside)), near=False)

    def package(self, name, where, data, depth):
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                self.unpacked += sum(i.file_size for i in z.infolist())
                if self.unpacked > MAX_UNPACKED or depth > 3:
                    return self.miss(name, f'{where}archive', 'too large or nested too deep')
                self.note(name, f'{where}archive names', '\n'.join(z.namelist()) + '\n' + z.comment.decode('utf-8', 'replace'))
                for info in z.infolist():
                    if not info.is_dir():
                        self.content(name, f'{where}{self.m.mask(info.filename)}: ', z.read(info), depth + 1)
        except Exception as error:
            self.miss(name, f'{where}archive', f'cannot read: {type(error).__name__}')

    def whole(self, name, where, data):
        """A complete file. The same bytes elsewhere (its git blob, a second copy) are read once."""
        first = self.first.setdefault(hashlib.sha256(data).hexdigest(), name)
        if first != name:
            self.copies.setdefault(first, []).append(name)
        else:
            self.unpacked = 0
            self.content(name, where, data)

    def content(self, name, where, data, depth=0):
        head = data[:1024]
        if b'%PDF-' in head:
            self.pdf(name, where, data)
        elif head.startswith(IMAGE_MAGIC) or head[8:12] == b'WEBP':
            self.picture_file(name, where, data)
        elif head.startswith(b'PK\x03\x04'):
            self.package(name, where, data, depth)
        elif head.startswith((b'\xff\xfe', b'\xfe\xff')):
            self.note(name, f'{where}text', data.decode('utf-16', 'replace'))
        elif b'\0' not in data[:8192]:
            text = data.decode('utf-8', 'replace')
            if re.match(r'\s*<', text):  # a name split by markup, <b>Na</b>me, still reads as one word
                self.note(name, f'{where}text between tags', re.sub(r'<[^>]*>', '', text))
            for number, line in enumerate(text.splitlines(), 1):
                self.note(name, f'{where}line {number}', line)
            if b'\0' in data:  # such as a Git bundle: a list of refs, then packed objects
                self.miss(name, f'{where}binary data', 'starts as text, then goes on in an unknown format')
        else:
            self.note(name, f'{where}binary data', pdf_strings(data), near=False)
            if name.rsplit('/', 1)[-1] not in ('.DS_Store', 'index'):  # these hold file names, read above
                self.miss(name, f'{where}binary data', 'unknown format: only its plain bytes were read')

    def folder(self, root, history):
        stores = []
        closed = lambda error: self.miss(str(Path(error.filename).relative_to(root)), 'folder', 'cannot open')
        for folder, names, files in os.walk(root, onerror=closed):
            if '.git' in names or '.git' in files:
                if '.git' in names:
                    names.remove('.git')
                stores.append(Path(folder))
            for entry in names + files:
                path = Path(folder) / entry
                shown = str(path.relative_to(root))
                self.note(shown, 'file name', entry)
                if path.is_symlink():
                    self.note(shown, 'link target', os.readlink(path))
                    if path.exists() and not path.resolve().is_relative_to(root):
                        self.miss(shown, 'link target', 'leads outside this folder: check that place too')
                elif entry in files and entry != '.git':
                    self.file(path, shown)
        for store in stores if history else ():  # after the files, so a copy is reported under its file name
            self.git(store)

    def file(self, path, name):
        self.counts['files'] += 1
        try:
            self.whole(name, '', path.read_bytes())
        except OSError as error:
            self.miss(name, 'file', f'cannot read: {type(error).__name__}')

    def git(self, root):
        """Every stored object, reachable or not, and what .git keeps beside them."""
        def run(*args, stdin=None):
            done = subprocess.run(['git', '-C', str(root), *args], input=stdin, capture_output=True)
            if done.returncode:
                raise RuntimeError(done.stderr.decode('utf-8', 'replace')[-200:])
            return done.stdout
        try:
            paths = dict(line.split(' ', 1) for line in run('rev-list', '--objects', '--all', '--reflog').decode(
                'utf-8', 'replace').splitlines() if ' ' in line)
            rows = run('cat-file', '--batch-all-objects', '--batch-check=%(objectname) %(objecttype)').decode().split('\n')
            for sha, kind in (row.split() for row in rows if row):
                data = run('cat-file', kind, sha)
                name = f'git {kind} {sha[:10]}' + (f' ({paths[sha]})' if paths.get(sha) else ', no commit uses it' * (kind == 'blob'))
                self.counts['git_objects'] += 1
                if kind == 'tree':
                    names = re.findall(rb'[0-7]{5,6} ([^\0]+)\0.{%d}' % (len(sha) // 2), data, re.S)
                    self.note(name, 'file name', b'\n'.join(names).decode('utf-8', 'replace'))
                else:
                    self.whole(name, 'message or author, ' if kind != 'blob' else '', data)
            store = Path(run('rev-parse', '--path-format=absolute', '--git-common-dir').decode().strip())
            for path in sorted(store.rglob('*')):
                part = path.relative_to(store)
                if part.parts[0] != 'objects' and path.suffix != '.sample' and path.is_file():
                    self.note(f'.git/{part}', 'file name', str(part))
                    self.content(f'.git/{part}', '', path.read_bytes())
        except (RuntimeError, OSError) as error:
            self.miss(str(root), 'git history', str(error)[:200])

    def result(self):
        self.finish()
        rows = []
        for (name, where, kind, term, word), count in self.findings.items():
            also = self.copies.get(name, []) if where not in ('file name', 'link target') else []
            rows.append({'file': self.m.mask(name), 'where': where, 'kind': kind, 'term': term, **({'word': self.m.mask(word)} if word else {}),
                         'count': count, **({'same_content_in': [self.m.mask(n) for n in also[:5]], 'copies': len(also)} if also else {})})
        rows.sort(key=lambda r: (r['kind'] != 'exact', r['file'], r['where']))
        exact = sum(r['kind'] == 'exact' for r in rows)
        status = 'found' if exact else 'incomplete' if self.unchecked else 'review' if rows else 'clean'
        return {'status': status, 'exact': exact, 'to_review': len(rows) - exact, 'unchecked': len(self.unchecked),
                'checked': self.counts, 'findings': rows, 'not_checked': self.unchecked}


def find_all(targets, terms=(), terms_file=None, allow=(), history=True, limit=40):
    matcher = Matcher([t for t, _ in read_terms(terms, terms_file)], allow)
    checker = Checker(matcher)
    for target in targets:
        path = Path(target).expanduser().resolve(strict=True)
        if path.is_dir():
            checker.folder(path, history)
            top = subprocess.run(['git', '-C', str(path), 'rev-parse', '--show-toplevel'], capture_output=True, text=True).stdout.strip()
            if history and top and Path(top).resolve() != path:
                checker.miss(path.name, 'git history', 'this folder is part of a repository: run on its top folder')
        else:
            checker.note(path.name, 'file name', path.name)
            checker.file(path, path.name)
    out = {**checker.result(), **({} if history else {'history': 'not checked, as asked'})}
    report = BASE / 'privacy' / f'{time.time_ns()}.json'
    cache_json(report, out)  # terms are masked in it too
    more = {key: len(out[key]) - limit for key in ('findings', 'not_checked') if len(out[key]) > limit}
    return {**out, 'findings': out['findings'][:limit], 'not_checked': out['not_checked'][:limit],
            **({'more_in_report': more} if more else {}), 'report': str(report), 'note': NOTE}


def paint(picture, box, text):
    """Cover a pixel box with the colour around it, then write the replacement inside."""
    left, top, right, bottom = [round(v) for v in box]
    left, top = max(0, left), max(0, top)
    right, bottom = min(picture.width, max(right, left + 1)), min(picture.height, max(bottom, top + 1))
    if left >= right or top >= bottom:
        return
    edge = [picture.getpixel((x, y)) for x in range(left, right, 3) for y in (max(0, top - 2), min(picture.height - 1, bottom + 1))]
    colour = tuple(int(statistics.median(p[c] for p in edge)) for c in range(3))
    draw = ImageDraw.Draw(picture)
    draw.rectangle((left, top, right - 1, bottom - 1), fill=colour)
    if text:
        size = max(6, int((bottom - top) * 0.75))
        while size > 6 and draw.textlength(text, ImageFont.load_default(size)) > right - left:
            size -= 1
        draw.text((left + 1, (top + bottom) / 2), text, font=ImageFont.load_default(size), anchor='lm',
                  fill=(0, 0, 0) if sum(colour) > 380 else (255, 255, 255))


def clean_picture(picture, matcher, replacements, boxes=()):
    """Cover each term OCR finds, look again, and cover the whole line where a term survives."""
    picture = picture.convert('RGB')
    width, height = picture.size
    for x, y, w, h in boxes:
        paint(picture, (x * width, y * height, (x + w) * width, (y + h) * height), '')
    with tempfile.TemporaryDirectory(prefix='privacy-') as temp:
        for attempt in range(4):
            path = Path(temp) / f'{attempt}.png'
            picture.save(path)
            left = [(b, matcher.spans(b['text'])) for b in ocr(path)['blocks']]
            left = [(block, spans) for block, spans in left if spans]
            if not left:
                return picture
            for block, spans in left:
                x, y, w, h = block['bounds']
                top, bottom = (1 - y - h) * height - 2, (1 - y) * height + 2
                step = w * width / max(1, len(block['text']))
                for start, end, number in spans if attempt < 2 else [(0, len(block['text']), spans[0][2])]:
                    paint(picture, (x * width + (start - 1) * step, top, x * width + (end + 1) * step, bottom),
                          replacements[number - 1] or '')
    raise RuntimeError('A term is still readable after 4 passes; cover it with --box')


def redact(filename, output, terms=(), terms_file=None, allow=(), boxes=(), all_pages=False, dpi=200):
    """A copy without the terms. PDF pages that held one become images; the rest are copied without file metadata."""
    pairs = read_terms(terms, terms_file)
    matcher, new = Matcher([t for t, _ in pairs], allow), [r for _, r in pairs]
    p = source(filename)
    target = output_path(output, [p])
    data, manual = p.read_bytes(), {}
    for text in boxes or ():
        page, _, numbers = text.rpartition(':')
        box = [float(v) for v in numbers.split(',')]
        if len(box) != 4 or not all(0 <= v <= 1 for v in box):
            raise ValueError('--box is PAGE:x,y,width,height as fractions of the page from its top left')
        manual.setdefault(int(page or 1), []).append(box)
    changed, buffer = [], io.BytesIO()
    if b'%PDF-' in data[:1024]:
        before = Checker(matcher, dpi)
        before.pdf(p.name, '', data)
        before.finish()
        hit = {int(m.group(1)) for (_, where, kind, _, _) in before.findings if kind == 'exact'
               for m in [re.match(r'page (\d+)', where)] if m}
        old, doc = open_pdf(p), pdfium.PdfDocument.new()
        try:
            old.init_forms()
            for i in range(len(old)):
                if not all_pages and i + 1 not in hit and i + 1 not in manual:
                    doc.import_pages(old, [i])
                    continue
                changed.append(i + 1)
                width, height = old[i].get_size()
                shown = old[i].render(scale=dpi / 72, may_draw_forms=True).to_pil()
                jpeg = io.BytesIO()
                clean_picture(shown, matcher, new, manual.get(i + 1, ())).save(jpeg, 'JPEG', quality=88)
                page, item = doc.new_page(width, height), pdfium.PdfImage.new(doc)
                item.load_jpeg(jpeg, inline=True)
                item.set_matrix(pdfium.PdfMatrix().scale(width, height))
                page.insert_obj(item)
                page.gen_content()
            doc.save(buffer)
        finally:
            doc.close()
            old.close()
    elif data.startswith(IMAGE_MAGIC) or data[8:12] == b'WEBP':
        with Image.open(io.BytesIO(data)) as im:
            kind = im.format
            clean = clean_picture(ImageOps.exif_transpose(im), matcher, new, manual.get(1, ()))
        clean.save(buffer, kind, **({'quality': 92} if kind in ('JPEG', 'WEBP') else {}))
    elif b'\0' not in data[:8192]:
        text = data.decode('utf-8')
        for start, end, number in sorted(matcher.spans(text), reverse=True):
            text = text[:start] + (new[number - 1] or '[removed]') + text[end:]
        buffer.write(text.encode())
    else:
        raise ValueError('redact handles PDF, images and text; edit other formats in their own app, then run find-all')
    write_new(target, buffer.getvalue())
    check = Checker(matcher)
    check.note(target.name, 'file name', target.name)
    check.file(target, target.name)
    after = check.result()
    return {'output': matcher.mask(str(target)), 'pages_changed': changed, 'verified': after['status'], 'findings': after['findings'][:20],
            'not_checked': after['not_checked'][:20],
            'note': 'The original is unchanged and still holds the terms. Changed PDF pages are images now, without selectable text.'}


def forget(terms=(), terms_file=None, apply=False):
    """Remove cached page text, renders and OCR results of this tool that hold a term."""
    matcher = Matcher([t for t, _ in read_terms(terms, terms_file)])
    held = lambda path: bool(matcher.spans(path.read_text(errors='replace')))
    gone = [path for folder in ('extracted', 'vision', 'answers', 'privacy') for path in (BASE / folder).glob('*.json') if held(path)]
    names = {path.name.split('-')[0] for path in gone}
    for path in list((BASE / 'rendered').glob('*')) + list((BASE / 'ocr').glob('*.pdf')):
        if path.name.split('-')[0] in names or hashlib.sha256(path.read_bytes()).hexdigest() in names:
            gone.append(path)
    rows = 0
    if (BASE / 'pages.sqlite3').exists():
        with connect() as db:
            paths = {row[0] for row in db.execute('SELECT path, content FROM page_search') if matcher.spans(f'{row[0]}\n{row[1]}')}
            shas = {row[0] for row in db.execute('SELECT sha, content FROM page_ocr') if matcher.spans(row[1])}
            rows = len(paths) + len(shas)
            if apply:
                for path in paths:
                    db.execute('DELETE FROM page_search WHERE path=?', (path,))
                    db.execute('DELETE FROM documents WHERE path=?', (path,))
                for sha in shas:
                    db.execute('DELETE FROM page_ocr WHERE sha=?', (sha,))
        if apply:
            db.execute("INSERT INTO page_search(page_search) VALUES('optimize')")
            db.commit()
            db.execute('VACUUM')
        db.close()
    if apply:
        for path in gone:
            path.unlink(missing_ok=True)
    return {'cache': str(BASE), 'files': len(gone), 'indexed_documents': rows, 'removed': apply,
            **({} if apply else {'next': 'Add --apply to remove them; the original files are not touched.'})}
