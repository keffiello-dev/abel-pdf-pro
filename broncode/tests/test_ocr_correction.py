import unittest,tempfile,io
from pathlib import Path
import fitz
from PIL import Image
from ocr_engine import add_text_layer

def word(text,x,confidence=20):
    return {'text':text,'confidence':confidence,'points':[fitz.Point(x,100),fitz.Point(x+90,100),fitz.Point(x+90,118),fitz.Point(x,118)]}

class CorrectionTests(unittest.TestCase):
    def fixture(self):
        d=fitz.open();p=d.new_page(width=500,height=600)
        image=Image.new('RGB',(500,600),'white');b=io.BytesIO();image.save(b,format='PNG');p.insert_image(p.rect,stream=b.getvalue())
        p.insert_text((40,40),'Existing visible digital title')
        add_text_layer(p,[word('rekeming',40),word('betaald',180,98)])
        return d

    def test_correction_after_save_reopen_preserves_everything(self):
        from ocr_correction import list_words,correct_word
        with tempfile.TemporaryDirectory() as folder:
            d=self.fixture();p=d[0];p.insert_link({'kind':fitz.LINK_URI,'from':fitz.Rect(40,40,120,60),'uri':'https://example.com'})
            p.set_rotation(90);p.set_cropbox(fitz.Rect(10,10,490,590));d.set_toc([[1,'Start',1]])
            before=p.get_pixmap().samples;source=Path(folder)/'source.pdf';d.save(source,garbage=4,deflate=True);d.close()
            d=fitz.open(source);words=list_words(d[0]);self.assertEqual(len(words),2)
            item=next(w for w in words if w['text']=='rekeming')
            correct_word(d[0],item['id'],'rekening')
            self.assertTrue(d[0].search_for('rekening'));self.assertFalse(d[0].search_for('rekeming'))
            self.assertTrue(d[0].search_for('betaald'));self.assertTrue(d[0].search_for('Existing'))
            self.assertEqual(before,d[0].get_pixmap().samples)
            self.assertEqual(len(d[0].get_links()),1);self.assertEqual(d.get_toc()[0][1],'Start')
            out=Path(folder)/'corrected.pdf';d.save(out,garbage=4,deflate=True);d.close()
            with fitz.open(out) as check:
                revised=next(w for w in list_words(check[0]) if w['id']==item['id'])
                self.assertEqual(revised['text'],'rekening');self.assertTrue(revised['corrected']);self.assertIsNone(revised['confidence'])
                self.assertEqual(before,check[0].get_pixmap().samples)

    def test_stale_stream_and_unsupported_text_rejected(self):
        from ocr_correction import list_words,correct_word
        d=self.fixture();item=list_words(d[0])[0];before=d[0].get_text()
        with self.assertRaises(ValueError):correct_word(d[0],item['id'],'😀')
        self.assertEqual(before,d[0].get_text())
        d.update_stream(item['stream_xref'],b'q Q')
        with self.assertRaisesRegex(ValueError,'gewijzigd'):correct_word(d[0],item['id'],'rekening')
        d.close()

    def test_untracked_page_cannot_be_changed(self):
        from ocr_correction import list_words,correct_word
        d=fitz.open();d.new_page().insert_text((40,40),'visible')
        self.assertEqual(list_words(d[0]),[])
        with self.assertRaises(ValueError):correct_word(d[0],'fake','other')
        self.assertTrue(d[0].search_for('visible'));d.close()

    def test_new_crop_does_not_move_corrected_word(self):
        from ocr_correction import list_words,correct_word
        d=self.fixture();d[0].set_cropbox(fitz.Rect(10,10,490,590))
        old=d[0].search_for('rekeming')[0];item=list_words(d[0])[0]
        correct_word(d[0],item['id'],'rekening');new=d[0].search_for('rekening')[0]
        self.assertAlmostEqual(old.x0,new.x0,places=2);self.assertAlmostEqual(old.y0,new.y0,places=2);d.close()

    def test_unicode_correction_reopens_without_losing_characters(self):
        from ocr_correction import list_words,correct_word
        d=self.fixture();item=list_words(d[0])[0];text='€ œ Č α Ж'
        correct_word(d[0],item['id'],text)
        with fitz.open(stream=d.tobytes(garbage=4),filetype='pdf') as check:
            self.assertIn(text,check[0].get_text());self.assertEqual(list_words(check[0])[0]['text'],text)
        d.close()

    def test_foreign_font_with_same_resource_name_cannot_corrupt_ocr(self):
        import hashlib
        from ocr_correction import list_words,correct_word
        d=fitz.open();p=d.new_page();name='ABELocr'+hashlib.sha256(fitz.Font('helv').buffer).hexdigest()[:16]
        p.insert_font(fontname=name,fontbuffer=fitz.Font('symb').buffer)
        add_text_layer(p,[word('rekeming',40)])
        self.assertIn('rekeming',p.get_text());item=list_words(p)[0];correct_word(p,item['id'],'rekening')
        self.assertIn('rekening',p.get_text());d.close()

    def test_redaction_does_not_retain_word_in_private_metadata(self):
        d=self.fixture();page=d[0];page.add_redact_annot(page.search_for('rekeming')[0]);page.apply_redactions(images=0,graphics=0)
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'redacted.pdf';d.save(path,garbage=4,deflate=True);d.close()
            with fitz.open(path) as check:
                for xref in range(1,check.xref_length()):
                    self.assertNotIn('rekeming',check.xref_object(xref))

if __name__=='__main__':unittest.main()
