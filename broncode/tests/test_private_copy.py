import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import fitz

from office_tools import create_private_copy


class PrivateCopyTest(unittest.TestCase):
    def test_multiple_terms_removed_in_one_new_copy(self):
        with tempfile.TemporaryDirectory() as td:
            source = Path(td) / 'meerdere.pdf'
            doc = fitz.open()
            doc.new_page().insert_text((50, 70), 'Code 123 en Rekening 987')
            doc.new_page().insert_text((50, 70), 'Code 123')
            doc.save(source)
            output, report = create_private_copy(doc, source, ['Code 123', 'Rekening 987'])
            self.assertEqual(report['hits'], 3)
            with fitz.open(output) as clean:
                text = ''.join(page.get_text() for page in clean)
                self.assertNotIn('Code 123', text)
                self.assertNotIn('Rekening 987', text)
            doc.close()

    def test_missing_one_of_multiple_terms_does_not_publish(self):
        with tempfile.TemporaryDirectory() as td:
            source = Path(td) / 'stuk.pdf'
            doc = fitz.open(); doc.new_page().insert_text((50, 70), 'Code 123')
            doc.save(source)
            with self.assertRaisesRegex(ValueError, 'niet gevonden'):
                create_private_copy(doc, source, ['Code 123', 'Onbekend 987'])
            self.assertFalse(list(Path(td).glob('*_bewerkt_v*.pdf')))
            doc.close()

    def test_image_only_page_requires_ocr_before_privacy_export(self):
        from PIL import Image
        import io
        with tempfile.TemporaryDirectory() as td:
            source = Path(td) / 'scan.pdf'
            image = Image.new('RGB', (200, 100), 'white')
            buffer = io.BytesIO(); image.save(buffer, format='PNG')
            doc = fitz.open()
            doc.new_page().insert_text((50, 70), 'Geheim 123')
            page = doc.new_page(); page.insert_image(page.rect, stream=buffer.getvalue())
            doc.save(source)
            with self.assertRaisesRegex(ValueError, 'OCR'):
                create_private_copy(doc, source, 'Geheim 123')
            self.assertFalse(list(Path(td).glob('*_bewerkt_v*.pdf')))
            doc.close()

    def test_removes_all_search_hits_metadata_and_embedded_files(self):
        with tempfile.TemporaryDirectory() as td:
            source = Path(td) / 'dossier.pdf'
            doc = fitz.open()
            doc.new_page().insert_text((50, 70), 'Geheim 123 en Geheim 123')
            doc.new_page().insert_text((50, 70), 'Geheim 123')
            doc.set_metadata({'title': 'Geheim 123', 'author': 'Testpersoon'})
            doc.embfile_add('secret.txt', b'Geheim 123')
            doc.save(source)
            doc.close()
            with fitz.open(source) as opened:
                output, report = create_private_copy(opened, source, 'Geheim 123')
            self.assertEqual(report['hits'], 3)
            self.assertEqual(report['pages'], [1, 2])
            self.assertEqual(report['attachments_removed'], 1)
            self.assertNotEqual(output, source)
            with fitz.open(source) as original:
                self.assertEqual(original.embfile_count(), 1)
                self.assertIn('Geheim 123', original[0].get_text())
            with fitz.open(output) as clean:
                self.assertEqual(clean.embfile_count(), 0)
                self.assertFalse(clean.metadata.get('title'))
                self.assertFalse(clean.metadata.get('author'))
                self.assertNotIn('geheim 123', ''.join(p.get_text() for p in clean).lower())

    def test_no_match_does_not_publish_or_modify_source(self):
        with tempfile.TemporaryDirectory() as td:
            source = Path(td) / 'dossier.pdf'
            doc = fitz.open()
            doc.new_page().insert_text((50, 70), 'Niets vertrouwelijks')
            doc.save(source)
            before = source.read_bytes()
            with self.assertRaisesRegex(ValueError, 'niet gevonden'):
                create_private_copy(doc, source, 'Zoekterm')
            self.assertEqual(source.read_bytes(), before)
            self.assertEqual(list(Path(td).glob('*_bewerkt_v*.pdf')), [])
            doc.close()


if __name__ == '__main__':
    unittest.main()
