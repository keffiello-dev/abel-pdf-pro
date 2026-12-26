import sys, tempfile, unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import fitz
from office_tools import save_verified_version, redact_area, validate_pdfa_report

class OfficeToolsTest(unittest.TestCase):
    def test_safe_version_does_not_touch_original(self):
        with tempfile.TemporaryDirectory() as td:
            original=Path(td)/'stuk.pdf'
            doc=fitz.open(); doc.new_page().insert_text((50,50),'voor'); doc.save(original); doc.close()
            edited=fitz.open(original); edited[0].insert_text((50,80),'na')
            output=save_verified_version(edited, original)
            self.assertNotEqual(output, original)
            self.assertNotIn('na', fitz.open(original)[0].get_text())
            self.assertIn('na', fitz.open(output)[0].get_text())
            edited.close()

    def test_redaction_removes_data_from_saved_pdf(self):
        with tempfile.TemporaryDirectory() as td:
            doc=fitz.open(); page=doc.new_page(); page.insert_text((50,50),'BSN 123456789')
            rect=page.search_for('123456789')[0]
            redact_area(doc,0,rect)
            out=Path(td)/'clean.pdf'; doc.save(out,garbage=4,deflate=True); doc.close()
            self.assertNotIn('123456789', out.read_bytes().decode('latin1','ignore'))
            self.assertNotIn('123456789', fitz.open(out)[0].get_text())

    def test_validator_requires_compliant_report(self):
        self.assertTrue(validate_pdfa_report('<validationReport isCompliant="true"/>'))
        self.assertFalse(validate_pdfa_report('<validationReport isCompliant="false"/>'))
        self.assertFalse(validate_pdfa_report('no report'))

if __name__=='__main__': unittest.main()

class OfficeVerificationTest(unittest.TestCase):
    def test_selected_redaction_allows_same_text_elsewhere(self):
        from office_tools import verify_redaction_file
        with tempfile.TemporaryDirectory() as td:
            doc = fitz.open(); page = doc.new_page()
            page.insert_text((50, 70), 'GEHEIM 123')
            page.insert_text((50, 140), 'GEHEIM 123')
            rect = page.search_for('GEHEIM 123')[0]
            redact_area(doc, 0, rect)
            out = Path(td) / 'een_plek.pdf'; doc.save(out, garbage=4, deflate=True); doc.close()
            evidence = verify_redaction_file(out, 0, rect, 'GEHEIM 123')
            self.assertTrue(evidence['verified'])
            with fitz.open(out) as reopened:
                self.assertEqual(reopened[0].get_text().count('GEHEIM 123'), 1)

    def test_redaction_removes_pixels_from_embedded_scan(self):
        from office_tools import verify_redaction_file
        from PIL import Image
        import io
        with tempfile.TemporaryDirectory() as td:
            image = Image.new('RGB', (200, 100), 'red')
            buffer = io.BytesIO(); image.save(buffer, format='PNG')
            doc = fitz.open(); page = doc.new_page(width=200, height=100)
            page.insert_image(page.rect, stream=buffer.getvalue())
            area = fitz.Rect(20, 20, 180, 80)
            redact_area(doc, 0, area)
            out = Path(td) / 'scan_clean.pdf'; doc.save(out, garbage=4, deflate=True); doc.close()
            self.assertTrue(verify_redaction_file(out, 0, area)['verified'])
            with fitz.open(out) as reopened:
                pix = reopened[0].get_pixmap(clip=fitz.Rect(90, 45, 110, 55))
                self.assertLess(max(pix.samples), 41)

    def test_redaction_reopen_verifies_selected_area(self):
        from office_tools import verify_redaction_file
        with tempfile.TemporaryDirectory() as td:
            doc=fitz.open(); p=doc.new_page(); p.insert_text((50,50),'BSN 123456789')
            rect=p.search_for('123456789')[0]
            redact_area(doc,0,rect)
            out=Path(td)/'redacted.pdf'; doc.save(out,garbage=4,deflate=True); doc.close()
            evidence=verify_redaction_file(out,0,rect)
            self.assertTrue(evidence['verified'])
            self.assertEqual(evidence['page'],1)

    def test_ocr_page_requires_review_when_sparse(self):
        from office_tools import ocr_page_quality
        self.assertEqual(ocr_page_quality('kort'), 'CONTROLEREN')
        self.assertEqual(ocr_page_quality('Dit is een leesbare factuur met voldoende tekstregels.'), 'OK')

class OfficeFailClosedTest(unittest.TestCase):
    def test_failed_verifier_does_not_publish(self):
        with tempfile.TemporaryDirectory() as td:
            src=Path(td)/'original.pdf'
            doc=fitz.open(); doc.new_page().insert_text((50,50),'test'); doc.save(src)
            with self.assertRaises(RuntimeError):
                save_verified_version(doc,src,verifier=lambda path: {'verified':False})
            self.assertFalse((Path(td)/'original_bewerkt_v1.pdf').exists())
            doc.close()

class PdfaDiscoveryTest(unittest.TestCase):
    def test_discovers_installed_helpers(self):
        from office_tools import discover_pdfa_tools
        with tempfile.TemporaryDirectory() as td:
            root=Path(td)
            for name in ('gs/gs10.0/bin/gswin64c.exe','veraPDF/bin/verapdf.bat','color/sRGB.icc'):
                path=root/name; path.parent.mkdir(parents=True,exist_ok=True); path.touch()
            found=discover_pdfa_tools([root])
            self.assertTrue(found['ghostscript'].endswith('gswin64c.exe'))
            self.assertTrue(found['verapdf'].endswith('verapdf.bat'))
            self.assertTrue(found['icc_profile'].endswith('sRGB.icc'))
