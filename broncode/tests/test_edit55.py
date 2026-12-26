import unittest
import fitz
from selected_edit import replace_selected_text

class Edit55Tests(unittest.TestCase):
    def test_original_style_and_baseline(self):
        d=fitz.open();p=d.new_page();p.insert_text((50,100),'Oorspronkelijk',fontname='tibo',fontsize=24,color=(.7,.1,.2))
        before=p.get_text('dict')['blocks'][0]['lines'][0]['spans'][0]
        replace_selected_text(d,0,p.search_for('Oorspronkelijk')[0],'Nieuw')
        span=next(s for b in d[0].get_text('dict')['blocks'] for l in b.get('lines',[]) for s in l['spans'] if 'Nieuw' in s['text'])
        self.assertAlmostEqual(span['size'],24);self.assertEqual(span['color'],before['color']);self.assertAlmostEqual(span['origin'][1],100)
        self.assertIn('Bold',span['font']);d.close()

    def test_rotated_page_edit(self):
        d=fitz.open();p=d.new_page(width=600,height=300);p.insert_text((480,100),'Oude');p.set_rotation(90)
        replace_selected_text(d,0,p.search_for('Oude')[0],'Nieuw')
        self.assertTrue(d[0].search_for('Nieuw'));self.assertFalse(d[0].search_for('Oude'));self.assertEqual(d[0].rotation,90);d.close()

    def test_unsupported_glyph_does_not_mutate(self):
        d=fitz.open();p=d.new_page();p.insert_text((50,100),'Origineel');old=d.tobytes(no_new_id=True)
        with self.assertRaises(ValueError):replace_selected_text(d,0,p.search_for('Origineel')[0],'\U0001f47d')
        self.assertEqual(d.tobytes(no_new_id=True),old);d.close()

    def test_missing_base14_control_glyph_rejected(self):
        d=fitz.open();p=d.new_page();p.insert_text((50,100),'Origineel');old=d.tobytes(no_new_id=True)
        with self.assertRaises(ValueError):replace_selected_text(d,0,p.search_for('Origineel')[0],'A\u0080B')
        self.assertEqual(d.tobytes(no_new_id=True),old);d.close()

    def test_leading_selection_spaces_keep_text_position(self):
        d=fitz.open();p=d.new_page();p.insert_text((50,100),'  Original',fontsize=18)
        rect=fitz.Rect(p.get_text('dict')['blocks'][0]['lines'][0]['bbox'])
        expected=50+fitz.get_text_length('  ',fontsize=18)
        replace_selected_text(d,0,rect,'Nieuw')
        span=d[0].get_text('dict')['blocks'][0]['lines'][0]['spans'][0]
        self.assertAlmostEqual(span['origin'][0],expected,places=3);d.close()
