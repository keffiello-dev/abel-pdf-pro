import unittest,tempfile
import fitz
from PIL import Image

def word(text,x,y,w=40):
    return {'text':text,'confidence':20,'points':[fitz.Point(x,y),fitz.Point(x+w,y),fitz.Point(x+w,y+18),fitz.Point(x,y+18)]}

class OCR54Tests(unittest.TestCase):
    def test_numeric_table_rows_not_reordered_as_prose_columns(self):
        from reading_order import order_words
        words=[]
        for i in range(4):words.extend([word(str(i+1),30,70+i*30),word(str(100+i),300,70+i*30)])
        self.assertEqual(order_words(words,500),words)
    def test_multiword_heading_does_not_bridge_body_columns(self):
        from reading_order import order_words
        heading=[word(f'Head{i}',20+60*i,20) for i in range(6)]
        words=heading.copy()
        for i in range(4):words.extend([word(f'L{i}',30,70+i*30),word(f'R{i}',300,70+i*30)])
        self.assertEqual([w['text'] for w in order_words(words,500)],[w['text'] for w in heading]+[f'L{i}' for i in range(4)]+[f'R{i}' for i in range(4)])

    def test_small_word_height_differences_do_not_shuffle_line_text(self):
        from reading_order import order_words
        heading=[word(f'Head{i}',20+60*i,20+(i%2)*4) for i in range(6)]
        words=heading.copy()
        for i in range(4):words.extend([word(f'L{i}',30,70+i*30),word(f'R{i}',300,70+i*30+3)])
        self.assertEqual([w['text'] for w in order_words(words,500)],[w['text'] for w in heading]+[f'L{i}' for i in range(4)]+[f'R{i}' for i in range(4)])
    def test_exclusive_output_created_during_ocr_is_not_overwritten(self):
        from pathlib import Path
        from ocr_engine import make_searchable
        with tempfile.TemporaryDirectory() as folder:
            p=Path(folder);source=p/'src.pdf';out=p/'out.pdf';d=fitz.open();d.new_page().insert_text((40,40),'Existing searchable text');d.save(source);d.close()
            def progress(i,text):
                if i==1:out.write_bytes(b'Unrelated document')
            with self.assertRaises(FileExistsError):make_searchable(str(source),str(out),'unused',progress=progress,options={'exclusive_output':True})
            self.assertEqual(out.read_bytes(),b'Unrelated document')

    def test_repeated_correction_rolls_back_after_midway_failure(self):
        from unittest.mock import patch
        import ocr_correction
        from ocr_engine import add_text_layer
        d=fitz.open()
        for i in range(2):add_text_layer(d.new_page(),[word('rekeming',40,100)])
        original=ocr_correction.correct_word;calls=[0]
        def fail(page,*args,**kwargs):
            if not kwargs.get('validate_only'):
                calls[0]+=1
                if calls[0]==2:raise OSError('disk failure')
            return original(page,*args,**kwargs)
        with patch.object(ocr_correction,'correct_word',side_effect=fail):
            with self.assertRaises(OSError):ocr_correction.correct_repeated(d,'rekeming','rekening')
        self.assertTrue(all(p.search_for('rekeming') and not p.search_for('rekening') for p in d));d.close()

    def test_spanning_heading_and_footer_preserve_two_columns(self):
        from reading_order import order_words
        words=[word('heading',20,20,450)]
        for i in range(4):words.extend([word(f'L{i}',30,70+i*30),word(f'R{i}',300,70+i*30)])
        words.append(word('footer',20,250,450))
        self.assertEqual([w['text'] for w in order_words(words,500)],['heading']+[f'L{i}' for i in range(4)]+[f'R{i}' for i in range(4)]+['footer'])
    def test_recognition_candidates_keep_size_and_faint_ink(self):
        from scan_filters import recognition_candidates
        image=Image.new('L',(300,400),220)
        for x in range(50,150):image.putpixel((x,150),165)
        candidates=recognition_candidates(image)
        self.assertGreaterEqual(len(candidates),2)
        for name,candidate in candidates:self.assertEqual(candidate.size,image.size);self.assertLess(candidate.getpixel((100,150)),candidate.getpixel((10,10)))
    def test_repeated_correction_is_atomic_and_preserves_other_words(self):
        from ocr_engine import add_text_layer
        from ocr_correction import correct_repeated,list_words
        d=fitz.open()
        for i in range(2):add_text_layer(d.new_page(),[word('rekeming',40,100),word('betaald',120,100)])
        pixels=[p.get_pixmap().samples for p in d]
        count=correct_repeated(d,'rekeming','rekening');self.assertEqual(count,2)
        self.assertTrue(all(p.search_for('rekening') and p.search_for('betaald') for p in d))
        self.assertEqual(pixels,[p.get_pixmap().samples for p in d])
        with self.assertRaises(ValueError):correct_repeated(d,'rekening','😀')
        self.assertTrue(all(p.search_for('rekening') for p in d));d.close()

if __name__=='__main__':unittest.main()
