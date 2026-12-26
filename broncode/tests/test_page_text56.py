import unittest,fitz
from selected_edit import replace_selected_text
from heading_numbers import discover_headings,renumber_headings
from page_text import page_text,search_page

class PageText56Tests(unittest.TestCase):
    def test_phrase_and_copy_across_replacement(self):
        d=fitz.open();p=d.new_page();p.insert_text((50,100),'Dit is oude tekst vandaag.',fontsize=12)
        replace_selected_text(d,0,p.search_for('oude')[0],'nieuwe')
        self.assertIn('Dit is nieuwe tekst vandaag.',page_text(d[0]));self.assertTrue(search_page(d[0],'nieuwe tekst'));d.close()
    def test_heading_number_plus_original_title(self):
        d=fitz.open();p=d.new_page();p.insert_text((50,100),'6. Inleiding',fontname='tibo',fontsize=24);p.insert_text((50,150),'Veel gewone tekst. '*20,fontsize=12)
        renumber_headings(d,discover_headings(d,1))
        self.assertIn('1. Inleiding',page_text(d[0]));hits=search_page(d[0],'1. Inleiding');self.assertEqual(len(hits),1);self.assertLess(hits[0].y0,100);d.close()
    def test_columns_are_not_joined_as_one_phrase(self):
        d=fitz.open();p=d.new_page(width=600,height=600)
        for i in range(4):
            p.insert_text((50,100+i*30),f'Links regel {i}',fontsize=12);p.insert_text((350,100+i*30),f'Rechts tekst {i}',fontsize=12)
        self.assertFalse(search_page(p,'regel 0 Rechts'));self.assertLess(page_text(p).index('Links regel 3'),page_text(p).index('Rechts tekst 0'));d.close()

    def test_wrapped_phrase_on_adjacent_lines(self):
        d=fitz.open();p=d.new_page();p.insert_text((50,100),'eerste regel',fontsize=12);p.insert_text((50,117),'Tweede zin',fontsize=12)
        self.assertTrue(search_page(p,'regel Tweede'));d.close()
