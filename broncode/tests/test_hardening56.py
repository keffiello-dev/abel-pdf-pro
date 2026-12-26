import unittest,tempfile,threading
from pathlib import Path
from unittest.mock import patch
import fitz

class Hardening56(unittest.TestCase):
    def test_mixed_replacement_refuses_overlap_with_unselected_row(self):
        from selected_edit import replace_selected_text
        d=fitz.open();p=d.new_page();p.insert_text((50,100),'one',fontsize=12);p.insert_text((80,100),'two',fontsize=12,color=(1,0,0));p.insert_text((50,114),'KEEP THIS ROW',fontsize=12)
        rect=p.search_for('one')[0]|p.search_for('two')[0];old=d.tobytes(no_new_id=True)
        with self.assertRaisesRegex(ValueError,'andere regel'):replace_selected_text(d,0,rect,'new red')
        self.assertEqual(d.tobytes(no_new_id=True),old);d.close()

    def test_legacy_index_is_rebuilt_even_if_pdf_unchanged(self):
        from archive_index import connect,index_files,search,fingerprint
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);src=root/'source.pdf';db=root/'index.sqlite'
            d=fitz.open();d.new_page().insert_text((30,50),'Nieuwe correcte volgorde');d.save(src);d.close()
            connection=connect(db)
            connection.execute('INSERT INTO documents VALUES(?,?,?,?)',(str(src.resolve()),fingerprint(src),1,0))
            connection.execute('INSERT INTO texts VALUES(?,?,?)',(str(src.resolve()),1,'oude verkeerde volgorde'));connection.commit();connection.close()
            self.assertTrue(search(db,'verkeerde')[0]['stale'])
            self.assertEqual(index_files(db,[src])['indexed'],1)
            self.assertFalse(search(db,'verkeerde'));self.assertFalse(search(db,'correcte')[0]['stale'])
            self.assertEqual(index_files(db,[src])['unchanged'],1)

    def test_replacement_never_shrinks_to_unreadable_size(self):
        from selected_edit import replace_selected_text
        d=fitz.open();p=d.new_page();p.insert_text((40,70),'Kort',fontsize=24)
        old=d.tobytes(no_new_id=True)
        with self.assertRaises(ValueError):replace_selected_text(d,0,p.search_for('Kort')[0],'Veel langere tekst')
        self.assertEqual(d.tobytes(no_new_id=True),old);d.close()

    def test_redaction_removes_overlapping_widget_and_annotation_on_rotated_page(self):
        from office_tools import redact_area,verify_redaction_file
        with tempfile.TemporaryDirectory() as folder:
            d=fitz.open();p=d.new_page(width=600,height=300)
            w=fitz.Widget();w.field_name='secret';w.field_type=fitz.PDF_WIDGET_TYPE_TEXT;w.field_value='SECRET VALUE';w.rect=fitz.Rect(450,50,570,90);p.add_widget(w)
            p.add_text_annot((460,60),'SECRET NOTE');p.set_rotation(90)
            area=fitz.Rect(440,40,580,100);redact_area(d,0,area)
            out=Path(folder)/'clean.pdf';d.save(out,garbage=4,deflate=True);d.close()
            self.assertTrue(verify_redaction_file(out,0,area)['verified'])
            with fitz.open(out) as check:
                self.assertEqual(list(check[0].widgets() or []),[])
                self.assertEqual(list(check[0].annots() or []),[])

    def test_output_race_does_not_replace_existing_file(self):
        from office_tools import save_verified_version
        import os
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);src=root/'original.pdf';d=fitz.open();d.new_page();d.save(src)
            output=root/'original_bewerkt_v1.pdf';rename=os.rename
            def race(source,destination):
                output.write_bytes(b'keep existing file')
                return rename(source,destination)
            with patch('office_tools.os.rename',side_effect=race):
                with self.assertRaises(FileExistsError):save_verified_version(d,src)
            self.assertEqual(output.read_bytes(),b'keep existing file');d.close()
