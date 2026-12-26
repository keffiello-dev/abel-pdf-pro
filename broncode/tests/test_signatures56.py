import unittest, tempfile
from pathlib import Path
from signature_tools import signature_backend_available, sign_pdf, inspect_signatures, SignatureDependencyError

class SignatureTests(unittest.TestCase):
    def test_missing_backend_preserves_source_and_output(self):
        if signature_backend_available(): self.skipTest('backend installed')
        with tempfile.TemporaryDirectory() as d:
            source, out = Path(d)/'source.pdf', Path(d)/'out.pdf'
            source.write_bytes(b'original'); out.write_bytes(b'preserved')
            with self.assertRaises(SignatureDependencyError):
                sign_pdf(source, out, Path(d)/'certificate.pfx', 'transient')
            self.assertEqual(source.read_bytes(), b'original')
            self.assertEqual(out.read_bytes(), b'preserved')
    def test_unsigned_pdf(self):
        import fitz
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/'unsigned.pdf'
            doc=fitz.open(); doc.new_page(); doc.save(path); doc.close()
            self.assertEqual(inspect_signatures(path), [])
    def test_signature_structure_is_not_reported_as_verified(self):
        import fitz
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/'structure.pdf'
            doc=fitz.open(); doc.new_page()
            x=doc.get_new_xref(); doc.update_object(x, '<< /Type /Sig /ByteRange [0 10 20 30] /Contents <0102> >>')
            doc.xref_set_key(doc.pdf_catalog(), 'TestSignature', f'{x} 0 R')
            doc.save(path); doc.close()
            results=inspect_signatures(path)
            self.assertEqual(len(results),1)
            self.assertEqual(results[0].integrity, 'unknown')
            self.assertTrue(results[0].modified_after_signing)
            self.assertNotEqual(results[0].trust, 'trusted')
    def test_same_output_rejected(self):
        with self.assertRaises(ValueError): sign_pdf('same.pdf','same.pdf','key.pfx','')

if __name__=='__main__': unittest.main()
