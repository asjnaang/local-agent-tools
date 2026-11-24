"""Real native OCR contract tests; generated inputs contain no private data."""
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
BINARY = ROOT / 'artifacts/native-vision'

class NativeVisionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        BINARY.parent.mkdir(parents=True, exist_ok=True)
        sdk = subprocess.run(['xcrun', '--sdk', 'macosx', '--show-sdk-version'], capture_output=True, text=True)
        if sdk.returncode or int((sdk.stdout.strip() or '0').split('.')[0]) < 26:
            raise unittest.SkipTest('native OCR adapter needs the macOS 26 SDK')
        result = subprocess.run(['swiftc', '-O', str(ROOT/'native/vision.swift'), '-o', str(BINARY)], capture_output=True, text=True)
        if result.returncode:
            raise AssertionError('Native adapter build failed: ' + result.stderr[-3000:])

    def fixture(self, path):
        im = Image.new('RGB', (1200, 500), 'white')
        draw = ImageDraw.Draw(im)
        font = ImageFont.truetype('/System/Library/Fonts/Supplemental/Arial.ttf', 42)
        draw.text((40, 40), 'ERROR 429 RETRY LATER', fill='black', font=font)
        draw.text((40, 140), 'Request limit reached.', fill='black', font=font)
        im.save(path)

    def recognize(self, mode):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp)/'screenshot.png'
            self.fixture(path)
            process = subprocess.run([str(BINARY), str(path), '--mode', mode], capture_output=True, text=True, timeout=180)
            self.assertEqual(process.returncode, 0, process.stderr)
            data = json.loads(process.stdout)
            (ROOT/'artifacts'/f'native-{mode}.json').write_text(json.dumps(data, indent=2))
            return data

    def test_line_ocr_text_and_normalized_bounds(self):
        data = self.recognize('text')
        self.assertIn('ERROR 429 RETRY LATER', data['text'])
        self.assertEqual(data['coordinates'], 'normalized-bottom-left')
        self.assertTrue(data['blocks'])
        for block in data['blocks']:
            self.assertEqual(len(block['bounds']), 4)
            self.assertTrue(all(0 <= value <= 1 for value in block['bounds']))
            self.assertTrue(0 <= block['confidence'] <= 1)

    def test_structured_document_text(self):
        data = self.recognize('document')
        self.assertIn('ERROR 429 RETRY LATER', data['text'])
        self.assertEqual(data['engine'], 'apple-vision-document')
        self.assertIsInstance(data['tables'], list)
        self.assertIsInstance(data['lists'], list)
        self.assertTrue(data['blocks'])

    def test_document_table_cells(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp)/'table.png'
            image = Image.new('RGB', (1400, 900), 'white')
            draw = ImageDraw.Draw(image)
            font = ImageFont.truetype('/System/Library/Fonts/Supplemental/Arial.ttf', 40)
            draw.text((80, 50), 'Quarterly Revenue', fill='black', font=font)
            for y in (160, 300, 440, 580):
                draw.line((80, y, 1320, y), fill='black', width=3)
            for x in (80, 700, 1320):
                draw.line((x, 160, x, 580), fill='black', width=3)
            for y, values in zip((200, 340, 480), (('Quarter', 'Revenue'), ('Q1', '12345'), ('Q2', '67890'))):
                for x, value in zip((110, 740), values):
                    draw.text((x, y), value, fill='black', font=font)
            image.save(path)
            process = subprocess.run([str(BINARY), str(path), '--mode', 'document'], capture_output=True, text=True, timeout=180)
            self.assertEqual(process.returncode, 0, process.stderr)
            data = json.loads(process.stdout)
            (ROOT/'artifacts/native-table.json').write_text(json.dumps(data, indent=2))
            self.assertTrue(data['tables'], 'Synthetic ruled table not recognized')
            values = [cell['text'] for table in data['tables'] for row in table['rows'] for cell in row]
            self.assertIn('12345', values)
            self.assertIn('67890', values)

    def test_missing_image_reports_json_error(self):
        process = subprocess.run([str(BINARY), '/nonexistent/media-fixture.png', '--mode', 'text'], capture_output=True, text=True)
        self.assertNotEqual(process.returncode, 0)
        self.assertIn('error', json.loads(process.stderr))

if __name__ == '__main__':
    unittest.main()
