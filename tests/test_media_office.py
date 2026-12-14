import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'bin'))
sys.path.insert(0, str(ROOT / 'benchmarks'))
import media_office  # noqa: E402

HAVE_MARKITDOWN = media_office.load_markitdown() is not None


def media(*args, home):
    r = subprocess.run([sys.executable, str(ROOT / 'bin/media.py'), *map(str, args)], capture_output=True, text=True,
                       env={**os.environ, 'AGENTIC_MEDIA_HOME': str(home)}, timeout=120)
    return r.returncode, json.loads(r.stdout or r.stderr)


def write_docx(path, text):
    ns = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
    with zipfile.ZipFile(path, 'w') as z:
        z.writestr('[Content_Types].xml', '<?xml version="1.0"?><Types xmlns="http://schemas.openxmlformats.org/'
                   'package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-'
                   'package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override '
                   'PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.'
                   'wordprocessingml.document.main+xml"/></Types>')
        z.writestr('_rels/.rels', '<?xml version="1.0"?><Relationships xmlns="http://schemas.openxmlformats.org/'
                   'package/2006/relationships"><Relationship Id="r1" Type="http://schemas.openxmlformats.org/'
                   'officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/></Relationships>')
        z.writestr('word/document.xml', f'<?xml version="1.0"?><w:document {ns}><w:body><w:p><w:r><w:t>{text}'
                   '</w:t></w:r></w:p></w:body></w:document>')


def write_epub(path, text):
    with zipfile.ZipFile(path, 'w') as z:
        z.writestr('mimetype', 'application/epub+zip')
        z.writestr('META-INF/container.xml', '<?xml version="1.0"?><container version="1.0" xmlns="urn:oasis:names:'
                   'tc:opendocument:xmlns:container"><rootfiles><rootfile full-path="content.opf" media-type='
                   '"application/oebps-package+xml"/></rootfiles></container>')
        z.writestr('content.opf', '<?xml version="1.0"?><package xmlns="http://www.idpf.org/2007/opf" version="3.0">'
                   '<metadata xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:title>Guide</dc:title></metadata>'
                   '<manifest><item id="c1" href="c1.xhtml" media-type="application/xhtml+xml"/></manifest>'
                   '<spine><itemref idref="c1"/></spine></package>')
        z.writestr('c1.xhtml', f'<html xmlns="http://www.w3.org/1999/xhtml"><body><p>{text}</p></body></html>')


class MissingDependencyTest(unittest.TestCase):
    def test_without_markitdown_a_deck_names_the_install_step(self):
        with tempfile.TemporaryDirectory() as tmp:
            deck = Path(tmp) / 'deck.pptx'
            deck.write_bytes(b'PK')
            with mock.patch.object(media_office, 'load_markitdown', return_value=None):
                with self.assertRaises(RuntimeError) as caught:
                    media_office.convert(deck)
        self.assertIn('agentic-tools install --profile office', str(caught.exception))

    def test_pandoc_fallback_runs_without_markitdown_and_reports_its_failure(self):
        """The fallback path with pandoc mocked, so it is tested where pandoc is not installed."""
        import subprocess
        with tempfile.TemporaryDirectory() as tmp:
            doc = Path(tmp) / 'memo.docx'
            doc.write_bytes(b'PK')
            ok = subprocess.CompletedProcess(['pandoc'], 0, 'Launch date is 4 March\n', '')
            bad = subprocess.CompletedProcess(['pandoc'], 64, '', 'pandoc: not a zip archive')
            with mock.patch.object(media_office, 'load_markitdown', return_value=None), \
                    mock.patch.object(media_office.shutil, 'which', return_value='/usr/bin/pandoc'):
                with mock.patch.object(media_office.subprocess, 'run', return_value=ok) as run:
                    out = media_office.convert(doc)
                with mock.patch.object(media_office.subprocess, 'run', return_value=bad):
                    with self.assertRaises(ValueError) as caught:
                        media_office.convert(doc)
        self.assertEqual(run.call_args[0][0][:4], ['pandoc', str(doc), '-t', 'plain'])
        self.assertEqual((out['engine'], out['units'][0]['text'].strip()), ('pandoc', 'Launch date is 4 March'))
        self.assertIn('not a zip archive', str(caught.exception))

    @unittest.skipUnless(shutil.which('pandoc'), 'pandoc not installed')
    def test_without_markitdown_a_word_file_falls_back_to_pandoc(self):
        with tempfile.TemporaryDirectory() as tmp:
            doc = Path(tmp) / 'memo.docx'
            write_docx(doc, 'Launch date is 4 March')
            with mock.patch.object(media_office, 'load_markitdown', return_value=None):
                out = media_office.convert(doc)
        self.assertEqual(out['engine'], 'pandoc')
        self.assertIn('4 March', out['units'][0]['text'])


@unittest.skipUnless(HAVE_MARKITDOWN, 'markitdown not installed: sync requirements-office.lock to run Office tests')
class OfficeTest(unittest.TestCase):
    def setUp(self):
        from office_fixture import write_deck, write_workbook
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)
        self.home = self.tmp / 'home'
        self.deck, self.book = self.tmp / 'deck.pptx', self.tmp / 'book.xlsx'
        write_deck(self.deck)
        write_workbook(self.book)

    def test_deck_search_cites_the_slide(self):
        code, out = media('search', 'churn target', '--file', self.deck, '--limit', 1, home=self.home)
        self.assertEqual(code, 0, out)
        self.assertEqual(out['matches'][0]['slide'], 27)
        self.assertIn('3.5 percent', out['matches'][0]['excerpt'])

    def test_hidden_sheet_is_named_but_never_matched(self):
        code, indexed = media('index', self.book, home=self.home)
        self.assertEqual((indexed['unit'], indexed['units'], indexed['hidden_sheets']), ('sheet', 2, ['Old prices']))
        code, out = media('search', 'SKU-7', '--file', self.book, home=self.home)
        self.assertEqual(out['matches'][0]['sheet'], 'Prices')
        self.assertNotIn('99.25', json.dumps(out))
        self.assertEqual(out['hidden_sheets'], ['Old prices'])

    def test_word_and_epub_are_searchable(self):
        doc, book = self.tmp / 'memo.docx', self.tmp / 'guide.epub'
        write_docx(doc, 'Launch date is 4 March')
        write_epub(book, 'The ferry leaves at 06:40 from pier 3')
        self.assertIn('4 March', media('search', 'launch', '--file', doc, home=self.home)[1]['matches'][0]['excerpt'])
        self.assertIn('pier 3', media('search', 'ferry', '--file', book, home=self.home)[1]['matches'][0]['excerpt'])

    def test_cache_hit_then_a_changed_file_is_reindexed(self):
        self.assertFalse(media('index', self.deck, home=self.home)[1]['cached'])
        self.assertTrue(media('index', self.deck, home=self.home)[1]['cached'])
        from office_fixture import write_deck
        write_deck(self.deck, needle_slide=5)
        self.assertFalse(media('index', self.deck, home=self.home)[1]['cached'])
        out = media('search', 'churn target', '--file', self.deck, '--limit', 1, home=self.home)[1]
        self.assertEqual(out['matches'][0]['slide'], 5)

    def test_garbled_and_empty_files_are_clear_errors(self):
        bad = self.tmp / 'bad.xlsx'
        bad.write_bytes(os.urandom(4000))
        code, err = media('index', bad, home=self.home)
        self.assertEqual(code, 1)
        self.assertIn('Cannot read bad.xlsx', err['error'])
        from pptx import Presentation
        empty = self.tmp / 'empty.pptx'
        Presentation().save(str(empty))
        code, err = media('index', empty, home=self.home)
        self.assertEqual(code, 1)
        self.assertIn('Found no text', err['error'])

    def test_huge_text_is_cut_with_a_notice(self):
        import media_pdf
        with mock.patch.object(media_office, 'MAX_TEXT_CHARS', 500), \
                mock.patch.object(media_office, 'BASE', self.home), mock.patch.object(media_pdf, 'BASE', self.home):
            out, _ = media_office.index_office(self.book)
        self.assertTrue(out['text_truncated'])
        self.assertIn('was cut', out['warning'])
        self.assertLessEqual(out['text_chars'], 500)

    def test_the_old_route_cannot_tell_the_hidden_sheet_from_a_visible_one(self):
        """unzip plus rg over every sheet returns both prices for SKU-7, with nothing marking one hidden."""
        import re
        with zipfile.ZipFile(self.book) as z:
            prices = [price for name in z.namelist() if name.startswith('xl/worksheets/')
                      for price in re.findall(r'SKU-7</t></is></c><c [^>]*><v>([^<]*)</v>', z.read(name).decode())]
        self.assertEqual(sorted(prices), ['10.5', '99.25'])


if __name__ == '__main__':
    unittest.main()
