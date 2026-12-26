import unittest,fitz
from selected_edit import replace_selected_text

class Rich56Tests(unittest.TestCase):
    def test_columns_follow_same_order_as_selection_text(self):
        from page_text import page_text
        d=fitz.open();p=d.new_page()
        for y in (100,130,160,190):
            p.insert_text((50,y),'AA',fontsize=12);p.insert_text((350,y),'BB',fontsize=12,color=(1,0,0))
        rect=fitz.Rect(40,80,390,200)
        self.assertEqual(page_text(p,rect).split(),['AA']*4+['BB']*4)
        replace_selected_text(d,0,rect,'aa aa aa aa bb bb bb bb')
        self.assertEqual(page_text(d[0],rect).split(),['aa']*4+['bb']*4);d.close()
    def fixture(self):
        d=fitz.open();p=d.new_page();p.insert_text((50,100),'Bold',fontname='hebo',fontsize=14,color=(0,0,1));p.insert_text((100,100),'rood',fontsize=14,color=(1,0,0));return d
    def test_two_styles_kept_at_word_positions(self):
        d=self.fixture();p=d[0];r=p.search_for('Bold')[0]|p.search_for('rood')[0];replace_selected_text(d,0,r,'Vet red')
        spans=[s for b in d[0].get_text('dict')['blocks'] for l in b.get('lines',[]) for s in l['spans']]
        first=next(s for s in spans if 'Vet' in s['text']);second=next(s for s in spans if 'red' in s['text'])
        self.assertIn('Bold',first['font']);self.assertEqual(first['color'],255);self.assertEqual(second['color'],16711680);self.assertEqual(second['origin'][0],100);d.close()
    def test_invalid_rich_text_keeps_original(self):
        d=self.fixture();p=d[0];r=p.search_for('Bold')[0]|p.search_for('rood')[0];old=d.tobytes(no_new_id=True)
        with self.assertRaises(ValueError):replace_selected_text(d,0,r,'Een enorm lange vervanging met veel woorden')
        self.assertEqual(d.tobytes(no_new_id=True),old);d.close()
