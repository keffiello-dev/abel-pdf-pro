import unittest,fitz
from heading_numbers import discover_headings
from heading_links import prepare_links,apply_links

class HeadingLinks56Tests(unittest.TestCase):
    def test_edited_heading_remains_discoverable_for_next_renumbering(self):
        from heading_numbers import renumber_headings
        d=fitz.open();p=d.new_page();p.insert_text((50,80),'6. Titel',fontname='tibo',fontsize=24);p.insert_text((50,140),'Body text. '*15,fontsize=12)
        renumber_headings(d,discover_headings(d,1))
        next_plan=discover_headings(d,2);self.assertEqual(len(next_plan),1);self.assertEqual(next_plan[0]['old'],1)
        renumber_headings(d,next_plan);self.assertTrue(search_text(d[0],'2. Titel'));d.close()
    def test_contents_changes_only_the_leading_number(self):
        from page_text import page_text
        d=fitz.open();p=d.new_page();p.insert_text((50,80),'6. Regel 16. en 6.',fontsize=12);d.new_page()
        links=prepare_links(d,[dict(old=6,new=1,page=1,title='6. Regel 16. en 6.',rect=(50,50,60,60))],contents=True)
        self.assertEqual(len(links['contents']),1);apply_links(d,links)
        self.assertIn('1. Regel 16. en 6.',page_text(d[0]));d.close()
    def test_reference_one_does_not_corrupt_ten_or_subsections(self):
        from page_text import page_text
        d=fitz.open();p=d.new_page();p.insert_text((50,80),'hoofdstuk 1 en hoofdstuk 10 en hoofdstuk 1.2',fontsize=12)
        links=prepare_links(d,[dict(old=1,new=2,page=0,title='1. Titel',rect=(0,0,1,1))],references=True)
        self.assertEqual(len(links['references']),1);apply_links(d,links)
        self.assertIn('hoofdstuk 2 en hoofdstuk 10 en hoofdstuk 1.2',page_text(d[0]));d.close()
    def test_matching_bookmark_and_explicit_reference(self):
        d=fitz.open();p=d.new_page();p.insert_text((50,80),'6. Inleiding',fontname='tibo',fontsize=24);p.insert_text((50,140),'Zie hoofdstuk 6. Het jaar 2026 blijft. '*5,fontsize=12);d.set_toc([[1,'6. Inleiding',1]])
        plan=discover_headings(d,1);links=prepare_links(d,plan,bookmarks=True,references=True);self.assertEqual(len(links['bookmarks']),1);self.assertTrue(links['references']);apply_links(d,links)
        self.assertEqual(d.get_toc()[0][1],'1. Inleiding');self.assertTrue(d[0].search_for('2026'));self.assertFalse(d[0].search_for('hoofdstuk 6'));d.close()
    def test_no_opt_in_means_no_changes(self):
        d=fitz.open();p=d.new_page();p.insert_text((50,80),'6. Inleiding',fontname='tibo',fontsize=24);p.insert_text((50,140),'Zie hoofdstuk 6. '*20,fontsize=12);d.set_toc([[1,'6. Inleiding',1]])
        links=prepare_links(d,discover_headings(d,1));self.assertFalse(links['references']);self.assertFalse(links['bookmarks']);d.close()

    def test_exact_contents_caption_updated_without_page_number(self):
        d=fitz.open();p=d.new_page();p.insert_text((50,80),'6. Inleiding',fontsize=12);p.insert_text((200,80),'.... 2',fontsize=12);p.insert_text((50,140),'Body text. '*20,fontsize=12)
        p=d.new_page();p.insert_text((50,80),'6. Inleiding',fontname='tibo',fontsize=24);p.insert_text((50,140),'Body text. '*20,fontsize=12)
        links=prepare_links(d,discover_headings(d,1),contents=True);self.assertEqual(len(links['contents']),1);apply_links(d,links)
        self.assertTrue(search_text(d[0],'1. Inleiding'));self.assertTrue(d[0].search_for('2'));d.close()

def search_text(page,term):
    from page_text import search_page
    return search_page(page,term)
