import io
import tempfile
import hashlib
import threading
from pathlib import Path
import unittest
import fitz
from PIL import Image, ImageDraw
from ocr_audit import audit_document, audit_path
from ocr_correction import track_word, correct_word

class AuditTests(unittest.TestCase):
    def test_path_read_only_and_cancellation(self):
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'source.pdf'
            with fitz.open() as doc:
                doc.new_page().insert_text((20,30),'Searchable document')
                doc.save(path)
            before=hashlib.sha256(path.read_bytes()).hexdigest()
            progress=[]
            result=audit_path(path,lambda number,text:progress.append(number))
            self.assertEqual(result['page_count'],1)
            self.assertEqual(progress,[1])
            self.assertEqual(before,hashlib.sha256(path.read_bytes()).hexdigest())
            cancel=threading.Event();cancel.set()
            self.assertIsNone(audit_path(path,cancel=cancel))

    def test_blank_sparse_rotated_noisy_and_digital(self):
        doc=fitz.open(); doc.new_page()
        page=doc.new_page(); page.insert_text((50,50),'Sparse title')
        image=Image.new('RGB',(400,600),'white'); draw=ImageDraw.Draw(image)
        for y in range(40,540,40): draw.text((20,y),'Scanned page words 123',fill='black')
        for i in range(1000): draw.point((i*37%400,i*71%600),fill='gray')
        blob=io.BytesIO(); image.save(blob,format='PNG')
        page=doc.new_page(); page.insert_image(page.rect,stream=blob.getvalue());page.set_rotation(90)
        page=doc.new_page();page.insert_text((30,60),'Normal searchable document text '*8)
        result=audit_document(doc)
        self.assertEqual(result['missing_text_pages'],[1,3])
        self.assertEqual(result['suspected_scan_pages'],[3])
        self.assertEqual(doc[2].rotation,90)
        self.assertIn('very_low_text_coverage',result['pages'][1]['warnings'])
        self.assertIsNone(result['recognition_accuracy'])
        self.assertNotIn('text',result['pages'][3])
        doc.close()

    def test_tracked_low_and_corrected_words(self):
        doc=fitz.open();page=doc.new_page()
        page.insert_text((30,60),'wrong',render_mode=3)
        word={'confidence':32,'points':[fitz.Point(30,40),fitz.Point(90,40),fitz.Point(90,65),fitz.Point(30,65)]}
        ident=track_word(page,word,page.get_contents()[-1])
        result=audit_document(doc)
        self.assertEqual(result['low_confidence_words'],1)
        correct_word(page,ident,'right')
        result=audit_document(doc)
        self.assertEqual(result['corrected_words'],1)
        self.assertEqual(result['low_confidence_words'],0)
        doc.close()

if __name__=='__main__':unittest.main()
