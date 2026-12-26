import unittest, tempfile, os
from pathlib import Path
import fitz
from pdf_v5 import page_layout, scan_candidate, make_searchable

class UpgradeTests(unittest.TestCase):
    def test_120_pages_layout(self):
        d=fitz.open()
        for i in range(120): d.new_page().insert_text((50,50),f'ABEL pagina {i+1}')
        layout=page_layout(d,1,800)
        self.assertEqual(len(layout),120)
        self.assertGreater(layout[-1][1],100000)
        self.assertFalse(scan_candidate(d[0]))
        self.assertEqual(len(d[119].search_for('120')),1)
    def test_scan_ocr_preserves_pixels(self):
        from PIL import Image,ImageDraw,ImageFont
        import io
        image=Image.new('RGB',(1200,1600),'white')
        draw=ImageDraw.Draw(image)
        font=ImageFont.truetype('C:/Windows/Fonts/arial.ttf',40)
        draw.text((100,150),'Nederlands document. English searchable text.',fill='black',font=font)
        blob=io.BytesIO(); image.save(blob,format='PNG')
        d=fitz.open(); p=d.new_page(width=600,height=800); p.insert_image(p.rect,stream=blob.getvalue())
        self.assertTrue(scan_candidate(p))
        before=p.get_pixmap().samples
        with tempfile.TemporaryDirectory() as folder:
            out=Path(folder)/'out.pdf'
            make_searchable(d.tobytes(),str(out),os.environ.get('TESSERACT_CMD', 'C:/Program Files/Tesseract-OCR/tesseract.exe'),'eng')
            with fitz.open(out) as check:
                self.assertEqual(len(check),1)
                self.assertTrue(check[0].search_for('English'))
                self.assertEqual(before,check[0].get_pixmap().samples)

if __name__=='__main__': unittest.main()
