import sys
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import fitz
from selected_edit import replace_selected_text

class SelectedEditTest(unittest.TestCase):
    def test_empty_replacement_deletes_only_selection(self):
        doc = fitz.open()
        page = doc.new_page()
        page.insert_text((50,70), 'Wissen')
        page.insert_text((50,120), 'Bewaren')
        replace_selected_text(doc,0,page.search_for('Wissen')[0], '')
        self.assertFalse(doc[0].search_for('Wissen'))
        self.assertTrue(doc[0].search_for('Bewaren'))
        with fitz.open(stream=doc.tobytes(),filetype='pdf') as reopened:
            self.assertFalse(reopened[0].search_for('Wissen'))
            self.assertTrue(reopened[0].search_for('Bewaren'))
        doc.close()

    def test_only_selected_occurrence_changes(self):
        doc = fitz.open()
        page = doc.new_page()
        page.insert_text((50, 70), 'ABEL eerste')
        page.insert_text((50, 130), 'ABEL tweede')
        chosen = page.search_for('ABEL')[0]
        replace_selected_text(doc, 0, chosen, 'NIEUW')
        text = doc[0].get_text()
        self.assertIn('NIEUW', text)
        self.assertEqual(text.count('ABEL'), 1)
        doc.close()

    def test_long_replacement_raises(self):
        doc = fitz.open()
        page = doc.new_page()
        page.insert_text((50, 70), 'kort')
        chosen = page.search_for('kort')[0]
        with self.assertRaises(ValueError):
            replace_selected_text(doc, 0, chosen, 'lang ' * 200)
        doc.close()

if __name__ == '__main__': unittest.main()
