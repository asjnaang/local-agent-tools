"""find-all, redact and forget on made-up files that hide the invented name 'Quillon Marsh'."""
import importlib.util
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
import unittest.mock
import zipfile
import zlib

from PIL import Image, ImageDraw, ImageFont
from test_media import ensure_native

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'bin'))
from media_privacy import Checker, Matcher  # noqa: E402

NAME = 'Quillon'


def scan(text, size=(1000, 500)):
    picture = Image.new('RGB', size, 'white')
    draw = ImageDraw.Draw(picture)
    for n, line in enumerate(text.splitlines()):
        draw.text((40, 40 + n * 70), line, font=ImageFont.load_default(40), fill='black')
    return picture


def jpeg(picture):
    out = io.BytesIO()
    picture.save(out, 'JPEG', quality=92)
    return out.getvalue()


def hiding_pdf(path, places):
    """A two-page PDF with NAME only in the named places; page 1 has a real text layer, page 2 is a scan."""
    has = lambda place, other='Nobody': NAME if place in places else other
    stream = lambda head, body: b'<< %s /Length %d >>\nstream\n' % (head, len(body)) + body + b'\nendstream'
    image = lambda text: stream(b'/Type /XObject /Subtype /Image /Width 1000 /Height 500 /ColorSpace /DeviceRGB '
                                b'/BitsPerComponent 8 /Filter /DCTDecode', jpeg(scan(text)))
    text = f'BT /F1 12 Tf 40 700 Td (Report for {has("text layer")} with a long normal text layer) Tj ET\n'.encode()
    covered = b'q 500 0 0 250 40 300 cm /Im1 Do Q 1 1 1 rg 40 300 500 250 re f\n'
    xmp = f'<?xpacket begin=""?><x><dc:title>{has("xmp")} report</dc:title></x>'.encode()
    objects = [
        b'<< /Type /Catalog /Pages 2 0 R /Metadata 9 0 R >>',
        b'<< /Type /Pages /Kids [4 0 R 6 0 R] /Count 2 >>',
        b'<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>',
        b'<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Annots [10 0 R] /Contents 5 0 R '
        b'/Resources << /Font << /F1 3 0 R >> /XObject << /Im1 8 0 R >> >> >>',
        stream(b'/Filter /FlateDecode', zlib.compress(text + covered)),
        b'<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 306] /Contents 7 0 R /Resources << /XObject << /Im2 11 0 R >> >> >>',
        stream(b'', b'q 612 0 0 306 0 0 cm /Im2 Do Q'),
        image(f'Covered {has("covered image")} here'),
        stream(b'/Type /Metadata /Subtype /XML /Filter /FlateDecode', zlib.compress(xmp)),
        b'<< /Type /Annot /Subtype /Text /Rect [10 10 20 20] /F 2 /Contents <FEFF%s> >>' % has('note').encode('utf-16-be').hex().encode(),
        image(f'Patient {has("scan")}\nGlucose 5.4 normal'),
        b'<< /Title (Report) /Author (%s) >>' % has('info').encode(),
        image(f'Unused {has("unused image")} picture'),
    ]
    out, offsets = bytearray(b'%PDF-1.5\n'), []
    for index, body in enumerate(objects, 1):
        offsets.append(len(out))
        out += b'%d 0 obj\n' % index + body + b'\nendobj\n'
    xref = len(out)
    out += b'xref\n0 %d\n0000000000 65535 f \n' % (len(objects) + 1) + b''.join(b'%010d 00000 n \n' % o for o in offsets)
    out += b'trailer\n<< /Size %d /Root 1 0 R /Info 12 0 R >>\nstartxref\n%d\n%%%%EOF\n' % (len(objects) + 1, xref)
    path.write_bytes(out)
    return path


PLACES = {'text layer': 'page 1 text layer', 'scan': 'page 2 as shown', 'covered image': 'page 1 stored image',
          'xmp': 'XMP', 'info': 'metadata Author', 'note': 'notes, form values', 'unused image': 'image no page shows'}


class Privacy(unittest.TestCase):
    def setUp(self):
        ensure_native(self)
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        self.folder = self.home / 'files'
        self.folder.mkdir()
        self.terms = self.home / 'terms.txt'
        self.terms.write_text(f'# private\n{NAME} => Alex\nMarsh => Doe\n')
        self.env = dict(os.environ, AGENTIC_MEDIA_HOME=str(self.home / 'cache'))

    def run_cli(self, *args, code=0, env=None):
        done = subprocess.run([sys.executable, str(ROOT / 'bin/media.py'), *map(str, args)], capture_output=True, text=True,
                              env={**self.env, **(env or {})}, timeout=120)
        self.assertEqual(done.returncode, code, done.stdout[-1500:] + done.stderr[-1500:])
        return json.loads(done.stdout or done.stderr)

    def find(self, *args, code=0, **kw):
        return self.run_cli('find-all', *args, '--terms-file', self.terms, code=code, **kw)

    def test_every_hiding_place_in_a_pdf(self):
        hiding_pdf(self.folder / 'none.pdf', ())
        self.assertEqual(self.find(self.folder)['status'], 'clean')
        for place, reported in PLACES.items():
            with self.subTest(place):
                out = self.find(hiding_pdf(self.home / 'one.pdf', (place,)), code=3)
                self.assertEqual(out['status'], 'found')
                self.assertTrue(any(reported in f['where'] for f in out['findings'] if f['kind'] == 'exact'), out['findings'])

    def test_redact_gives_a_clean_copy(self):
        original = hiding_pdf(self.folder / 'all.pdf', PLACES)
        before, copy = original.read_bytes(), self.home / 'copy.pdf'
        out = self.run_cli('redact', original, copy, '--terms-file', self.terms)
        self.assertEqual((out['verified'], out['pages_changed']), ('clean', [1, 2]))
        self.assertEqual(original.read_bytes(), before)
        self.assertEqual(self.find(copy)['status'], 'clean')
        shown = self.run_cli('text', copy, '--page', 2)['text']
        self.assertIn('Glucose 5.4 normal', shown)
        self.assertIn('Alex', shown)
        self.run_cli('redact', original, copy, '--terms-file', self.terms, code=1)  # never overwrites

    def test_redact_keeps_untouched_pages_and_covers_a_given_box(self):
        original, copy = hiding_pdf(self.folder / 'scan.pdf', ('scan',)), self.home / 'copy.pdf'
        self.assertEqual(self.run_cli('redact', original, copy, '--terms-file', self.terms)['pages_changed'], [2])
        self.assertIn('normal text layer', self.run_cli('pages', copy, '1')['pages'][0]['text'])
        picture = self.folder / 'a.png'
        scan('Signature\nKeep this line').save(picture)
        self.run_cli('redact', picture, self.home / 'b.png', '--terms-file', self.terms, '--box', '1:0,0,1,0.2')
        text = self.run_cli('text', self.home / 'b.png')['text']
        self.assertNotIn('Signature', text)
        self.assertIn('Keep this line', text)

    def test_files_names_office_and_text(self):
        (self.folder / f'{NAME.upper()}_scan.md').write_text('nothing\nDr. Q u i l l o n came\n')
        with zipfile.ZipFile(self.folder / 'a.docx', 'w') as z:
            z.writestr('word/document.xml', '<w:p><w:t>Quil</w:t><w:t>lon</w:t></w:p>')
        where = {(f['file'], f['where']) for f in self.find(self.folder, code=3)['findings']}
        self.assertEqual({('[term 1]_scan.md', 'file name'), ('[term 1]_scan.md', 'line 2'),
                          ('a.docx', 'word/document.xml: text between tags')}, where)
        note = self.folder / 'note.txt'
        note.write_text('QUILLON marsh was here')
        self.run_cli('redact', note, self.home / 'note.txt', '--terms-file', self.terms)
        self.assertEqual((self.home / 'note.txt').read_text(), 'Alex Doe was here')

    def test_unchecked_is_never_clean(self):
        (self.folder / 'data.bin').write_bytes(b'\0\1\2' * 50)
        self.assertEqual(self.find(self.folder, code=4)['status'], 'incomplete')
        (self.folder / 'data.bin').unlink()
        hiding_pdf(self.folder / 'none.pdf', ())
        out = self.find(self.folder, code=4, env={'AGENTIC_MEDIA_NATIVE': '/nonexistent'})
        self.assertEqual(out['status'], 'incomplete')
        (self.folder / 'none.pdf').write_bytes(b'%PDF-1.4 broken')
        self.assertEqual(self.find(self.folder, code=4)['status'], 'incomplete')

    def test_packed_data_that_starts_like_text_is_not_clean(self):
        repo, box = self.home / 'packed-repo', self.home / 'packed'
        repo.mkdir()
        box.mkdir()
        git = lambda *args: subprocess.run(['git', '-C', str(repo), '-c', 'user.name=T', '-c', 'user.email=t@example.invalid', *args],
                                           check=True, capture_output=True)
        git('init', '-q')
        (repo / 'a.txt').write_text(NAME)
        git('add', '.')
        git('commit', '-qm', 'one')
        for number in range(200):  # the list of tags pushes the packed part past the first 8 KB
            git('tag', f'release-number-{number}')
        git('bundle', 'create', str(box / 'old.bundle'), '--all')
        self.assertNotIn(b'\0', (box / 'old.bundle').read_bytes()[:8192])
        packed = {'old.bundle': (box / 'old.bundle').read_bytes(), 'late.dat': b'x' * 9000 + b'\0' + zlib.compress(NAME.encode())}
        for name, data in packed.items():
            with self.subTest(name=name):
                folder = self.home / f'only-{name}'
                folder.mkdir()
                (folder / name).write_bytes(data)
                out = self.find(folder, code=4)
                self.assertEqual((out['status'], [m['file'] for m in out['not_checked']]), ('incomplete', [name]))

    def test_words_that_only_contain_the_term_need_review(self):
        (self.folder / 'a.txt').write_text('Quillonite is a mineral. Marsh Lane clinic.')
        out = self.find(self.folder, '--allow', 'Marsh Lane', code=3)
        self.assertEqual((out['status'], [f['word'] for f in out['findings']]), ('review', ['[term 1]ite']))  # the name is not printed, even inside a longer word
        self.assertEqual(self.find(self.folder, '--allow', 'Marsh Lane', '--allow', 'Quillonite')['status'], 'clean')
        self.run_cli('find-all', self.folder, '--terms-file', self.terms, '--allow', 'quillon', code=1)

    def test_output_never_prints_the_term(self):
        (self.folder / f'{NAME}.txt').write_text(f'{NAME} Marsh')
        out = json.dumps(self.find(self.folder, code=3)).lower()
        self.assertNotIn('quillon', out)
        self.assertNotIn('marsh', out)
        self.assertNotIn('quillon', ''.join(p.read_text().lower() for p in (self.home / 'cache').rglob('*.json')))

    def test_history_covers_unreachable_objects(self):
        git = lambda *a: subprocess.run(['git', '-C', str(self.folder), '-c', 'user.name=t', '-c', 'user.email=t@example.com',
                                         '-c', 'commit.gpgsign=false', *a], check=True, capture_output=True)
        git('init', '-q')
        note = self.folder / 'note.txt'
        for text in (f'one {NAME}', f'two {NAME}'):
            note.write_text(text)
            git('add', '.')
            git('commit', '-qm', 'note')
        note.write_text('Alex')
        git('add', '.')
        git('commit', '-q', '--amend', '-m', 'clean')
        (self.folder / 'copy.txt').write_text(f'two {NAME}')  # the same bytes as a blob: read once, both named
        found = self.find(self.folder, code=3)['findings']
        copy = next(f for f in found if f['file'] == 'copy.txt')
        self.assertEqual(copy['copies'], 1)
        (self.folder / 'copy.txt').unlink()
        blobs = {f['file'] for f in self.find(self.folder, code=3)['findings'] if f['file'].startswith('git blob')}
        self.assertEqual(len(blobs), 2, blobs)  # both versions, one of them only in the reflog
        self.assertEqual(self.find(self.folder, '--no-history')['status'], 'clean')
        self.assertEqual(self.find(self.folder, '--no-history')['history'], 'not checked, as asked')
        (self.folder / 'sub').mkdir()
        (self.folder / 'sub/a.txt').write_text('nothing')
        self.assertIn('top folder', self.find(self.folder / 'sub', code=4)['not_checked'][0]['reason'])
        shutil.rmtree(self.folder / '.git')
        git('init', '-q')
        git('add', '.')
        git('commit', '-qm', 'fresh')
        self.assertEqual(self.find(self.folder)['status'], 'clean')

    def test_forget_removes_cached_text(self):
        original = hiding_pdf(self.folder / 'all.pdf', PLACES)
        self.run_cli('recognize', original)
        self.run_cli('text', original, '--page', 1)
        cache = self.home / 'cache'
        self.assertFalse(self.run_cli('forget', '--terms-file', self.terms)['removed'])
        self.assertTrue(any(cache.glob('rendered/*')))
        self.run_cli('forget', '--terms-file', self.terms, '--apply')
        self.assertFalse([p for p in cache.rglob('*') if p.is_file() and NAME.lower() in p.read_bytes().decode('utf-8', 'ignore').lower()])
        self.assertFalse(any(cache.glob('rendered/*')))
        self.assertTrue(original.exists())

    def test_overlapping_terms_replace_the_longest_once(self):
        self.terms.write_text('Quillon B Marsh => Al Doe\nMarsh => Doe\nQuillon => Al\n')
        note = self.folder / 'note.txt'
        note.write_text('Seen: Quillon B Marsh, stable. Marsh left.')
        self.run_cli('redact', note, self.home / 'new.txt', '--terms-file', self.terms)
        self.assertEqual((self.home / 'new.txt').read_text(), 'Seen: Al Doe, stable. Doe left.')

    def test_a_folder_it_cannot_open_is_not_clean(self):
        closed = self.folder / 'closed'
        closed.mkdir()
        (closed / 'a.txt').write_text(NAME)
        closed.chmod(0)
        self.addCleanup(closed.chmod, 0o700)
        self.assertEqual(self.find(self.folder, code=4)['status'], 'incomplete')

    def test_a_link_that_leaves_the_folder_is_not_clean(self):
        (self.home / 'other').mkdir()
        (self.folder / 'link').symlink_to(self.home / 'other')
        self.assertEqual(self.find(self.folder, code=4)['status'], 'incomplete')

    def test_a_low_strip_with_a_name_is_read(self):
        strip = Image.new('RGB', (300, 20), 'white')
        ImageDraw.Draw(strip).text((4, 1), f'Signed {NAME}', font=ImageFont.load_default(15), fill='black')
        strip.save(self.folder / 'strip.png')
        self.assertEqual(self.find(self.folder, code=3)['status'], 'found')

    def test_a_name_in_another_script_in_a_pdf_note(self):
        self.terms.write_text('\u0905\u0928\u093f\u0915\u093e => X\n')
        path = hiding_pdf(self.folder / 'note.pdf', ())
        old, new = 'Nobody'.encode('utf-16-be').hex().encode(), '\u0905\u0928\u093f\u0915\u093e '.encode('utf-16-be').hex().encode()
        self.assertEqual(len(old), len(new))
        path.write_bytes(path.read_bytes().replace(old, new))
        self.assertEqual(self.find(self.folder, code=3)['status'], 'found')

    def test_nested_archives_share_one_size_limit(self):
        def packed(files):
            out = io.BytesIO()
            with zipfile.ZipFile(out, 'w', zipfile.ZIP_DEFLATED) as z:
                for name, data in files.items():
                    z.writestr(name, data)
            return out.getvalue()
        inner = packed({'a.txt': b'a' * 600})
        checker = Checker(Matcher([NAME]))
        self.addCleanup(checker.temp.cleanup)
        with unittest.mock.patch('media_privacy.MAX_UNPACKED', 1500):
            checker.content('x.zip', '', packed({f'{n}.zip': inner for n in range(4)}))
        self.assertTrue(checker.unchecked)


class Matching(unittest.TestCase):
    def kinds(self, term, text):
        return sorted({k for k, _, _ in Matcher([term]).hits(text)})

    def test_term_forms(self):
        for text in ('ANIKA', 'Aníka', 'anika_2', 'A N I K A', 'file-anika.pdf'):
            self.assertEqual(self.kinds('Anika', text), ['exact'], text)
        self.assertEqual(self.kinds('Anika', 'An1ka'), ['similar'])
        self.assertEqual(self.kinds('Anika', 'an ink anchor'), [])
        self.assertEqual(self.kinds('Eli', 'believe Eli'), ['exact'])
        self.assertEqual(self.kinds('Jo Ann Lee', 'jo-ann  LEE'), ['exact'])
        self.assertEqual(self.kinds('0866-2439', '(0866) 2439'), ['exact'])
        self.assertEqual(self.kinds('Jo Ann Lee', 'joannleeson'), ['inside'])
        self.assertEqual(self.kinds('Anika Marsh', 'An1ka Marsh'), ['similar'])
        self.assertEqual(self.kinds('Anika Marsh', 'the marsh and Annika'), [])
        self.assertEqual(self.kinds('0866-2439', '10866 2439'), [])


if __name__ == '__main__':
    unittest.main()
