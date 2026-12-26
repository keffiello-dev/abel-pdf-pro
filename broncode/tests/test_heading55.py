import unittest,fitz
from heading_numbers import discover_headings,renumber_headings

class Heading55Tests(unittest.TestCase):
    def fixture(self,numbers=(6,7,7,8)):
        d=fitz.open()
        for n in numbers:
            p=d.new_page();p.insert_text((50,80),f'{n}. Hoofdstuk titel',fontname='tibo',fontsize=24)
            p.insert_text((50,140),'Gewone inhoud blijft gelijk. '*5,fontsize=12)
            p.insert_text((50,180),'1. Opsomming blijft gelijk.',fontsize=12)
        return d
    def test_repeated_heading_and_body_list(self):
        d=self.fixture();plan=discover_headings(d,1);self.assertEqual([x['new'] for x in plan],[1,2,2,3]);renumber_headings(d,plan)
        for p,n in zip(d,[1,2,2,3]):self.assertTrue(p.search_for(f'{n}.',clip=fitz.Rect(49,50,90,100)));self.assertTrue(p.search_for('Hoofdstuk titel'));self.assertTrue(p.search_for('1. Opsomming blijft gelijk.'))
        with fitz.open(stream=d.tobytes(),filetype='pdf') as saved:self.assertEqual(len(saved),4);self.assertTrue(saved[3].search_for('3.',clip=fitz.Rect(49,50,90,100)))
        d.close()
    def test_decreasing_headings_rejected(self):
        d=self.fixture((6,8,7))
        with self.assertRaises(ValueError):discover_headings(d,1)
        d.close()
    def test_stale_plan_rejected_without_edits(self):
        d=self.fixture();plan=discover_headings(d,1);p=d[0];r=p.search_for('6.')[0];p.add_redact_annot(r);p.apply_redactions();old=d.tobytes(no_new_id=True)
        with self.assertRaises(ValueError):renumber_headings(d,plan)
        self.assertEqual(d.tobytes(no_new_id=True),old);d.close()

    def test_mixed_prefix_style_rejected(self):
        d=fitz.open();p=d.new_page();p.insert_text((50,80),'6',fontname='tibo',fontsize=24,color=(1,0,0));p.insert_text((62,80),'. Titel',fontname='tibo',fontsize=24,color=(0,0,1));p.insert_text((50,140),'Body text. '*20,fontsize=12)
        with self.assertRaises(ValueError):discover_headings(d,1)
        d.close()
