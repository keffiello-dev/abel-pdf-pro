import unittest
import os
import tempfile
from pathlib import Path
import fitz
from types import SimpleNamespace
from form_tools import list_fields, filled_candidate


def fixture():
    doc = fitz.open()
    for p in range(2):
        page = doc.new_page()
        for i, (name, kind, flags) in enumerate([
            ('name', fitz.PDF_WIDGET_TYPE_TEXT, 0),
            ('check', fitz.PDF_WIDGET_TYPE_CHECKBOX, 0),
            ('choice', fitz.PDF_WIDGET_TYPE_COMBOBOX, 0),
            ('list', fitz.PDF_WIDGET_TYPE_LISTBOX, 0),
            ('locked', fitz.PDF_WIDGET_TYPE_TEXT, 1),
            ('signature', fitz.PDF_WIDGET_TYPE_SIGNATURE, 0)]):
            w = fitz.Widget(); w.field_name = name; w.field_type = kind
            w.field_flags = flags; w.rect = fitz.Rect(30, 30+i*50, 220, 65+i*50)
            if name in ('choice','list'): w.choice_values = ['Red', 'Blue']; w.field_value = 'Red'
            if name == 'name': w.text_maxlen = 12; w.field_value = 'Before'
            page.add_widget(w)
    return doc


class FormsTests(unittest.TestCase):
    def test_failed_render_restores_revision_and_preserves_disk_redo(self):
        from form_ui import apply_form_changes
        from pdf_history import DiskHistory
        with fixture() as doc:
            store=DiskHistory()
            undo=[(store.snapshot(doc),0)]; redo=[(store.snapshot(doc),0)]
            tab=SimpleNamespace(doc=doc,page_index=0,history_undo=undo,history_redo=redo,_history_store=store,
                revision=3,modified=False,_ocr_review={'saved':1},_source_revision=3,_layout_key=('old',),_geometry_key=('old',),
                refresh_thumbnails=lambda:None)
            def remember():
                saved=(store.snapshot(tab.doc),tab.page_index)
                store.discard(tab.history_redo); tab.history_undo.append(saved); store.trim(tab.history_undo,tab.history_redo)
                return True
            def mark(): tab.revision+=1; tab.modified=True; tab._ocr_review={}
            def render():
                tab._source_revision=tab.revision
                if tab.revision==4: raise RuntimeError('renderer rejected candidate')
            tab.remember_before_edit=remember; tab.mark_modified=mark; tab.render=render
            app=SimpleNamespace(refresh_status=lambda:None,status=SimpleNamespace(set=lambda s:None))
            try:
                with self.assertRaises(RuntimeError): apply_form_changes(app,tab,{'name':'After'})
                self.assertEqual(tab.revision,3); self.assertFalse(tab.modified)
                self.assertEqual(tab._ocr_review,{'saved':1}); self.assertEqual(tab._source_revision,3)
                self.assertIs(tab.history_undo,undo); self.assertIs(tab.history_redo,redo)
                self.assertEqual(len(undo),1); self.assertEqual(len(redo),1)
                self.assertTrue(redo[0][0].exists()); self.assertEqual(len(list(store.folder.glob('*.pdf'))),2)
            finally: store.close()

    @unittest.skipUnless(os.environ.get('ABEL_GUI_TEST')=='1','Requires an interactive Tk desktop')
    def test_actual_tk_form_controls_refresh_viewer_and_undo(self):
        import app as application
        from form_ui import open_forms
        from tkinter import ttk
        class TestApp(application.App):
            def check_recovery_files(self): pass
            def first_run_pdf_association(self): pass
            def show_welcome(self): pass
            def restore_last_session(self): pass
        names=('CONFIG_DIR','CONFIG_FILE','RECOVERY_DIR','LOG_FILE')
        previous={name:getattr(application,name) for name in names}
        gui=None; tab=None
        with tempfile.TemporaryDirectory() as folder:
            application.CONFIG_DIR=folder; application.CONFIG_FILE=str(Path(folder)/'settings.json')
            application.RECOVERY_DIR=str(Path(folder)/'recovery'); application.LOG_FILE=str(Path(folder)/'log.txt')
            try:
                path=Path(folder)/'forms.pdf'
                with fixture() as doc: doc.save(path)
                gui=TestApp(); tab=gui.load_pdf(str(path)); gui.update(); tab.render()
                win=open_forms(gui); gui.update()
                tree=next(c for c in win.winfo_children() if isinstance(c,ttk.Treeview))
                tree.selection_set('0'); tree.event_generate('<<TreeviewSelect>>'); gui.update()
                def descendants(widget):
                    for child in widget.winfo_children():
                        yield child; yield from descendants(child)
                entry=next(c for c in descendants(win) if isinstance(c,ttk.Entry))
                entry.delete(0,'end'); entry.insert(0,'After')
                next(c for c in descendants(win) if isinstance(c,ttk.Button) and c.cget('text')=='Waarde klaarzetten').invoke()
                next(c for c in descendants(win) if isinstance(c,ttk.Button) and c.cget('text')=='Alle klaargezette waarden toepassen').invoke()
                gui.update()
                self.assertEqual(tab.revision,1); self.assertEqual(tab._source_revision,1)
                self.assertEqual(len(tab.history_undo),1)
                self.assertEqual(list_fields(tab.doc)[0]['value'],'After')
                self.assertTrue(tab.undo_edit())
                self.assertEqual(list_fields(tab.doc)[0]['value'],'Before')
            finally:
                if tab is not None: tab.cleanup()
                if gui is not None: gui.destroy()
                for name,value in previous.items(): setattr(application,name,value)

    def test_viewer_render_and_thumbnails_receive_new_revision(self):
        from form_ui import apply_form_changes
        doc=fixture(); history=[]; calls=[]
        tab=SimpleNamespace(doc=doc,page_index=0,history_undo=history,history_redo=[],revision=4,modified=False,
            _source_revision=4,_layout_key=('old',),_geometry_key=('old',),_ocr_review={'old':1})
        def remember(): tab.history_undo.append(('snapshot',0)); return True
        def mark(): tab.revision+=1; tab.modified=True; tab._ocr_review={}
        def render():
            if tab._source_revision!=tab.revision: tab._source_revision=tab.revision
            calls.append(('render',tab.revision,list_fields(tab.doc)[0]['value']))
        tab.remember_before_edit=remember; tab.mark_modified=mark; tab.render=render
        tab.refresh_thumbnails=lambda:calls.append(('thumb',tab.revision))
        app=SimpleNamespace(refresh_status=lambda:None,status=SimpleNamespace(set=lambda s:None))
        try:
            apply_form_changes(app,tab,{'name':'After'})
            self.assertEqual(calls,[('render',5,'After'),('thumb',5)])
            self.assertTrue(tab.modified); self.assertEqual(tab._source_revision,5)
        finally: tab.doc.close()

    def test_ui_transaction_uses_one_undo_and_restores_on_render_error(self):
        from form_ui import apply_form_changes
        doc = fixture()
        history = []
        tab = SimpleNamespace(doc=doc, page_index=0, history_undo=history,
            remember_before_edit=lambda: history.append(doc.tobytes(no_new_id=True)) or True,
            mark_modified=lambda: None, render=lambda: None,
            refresh_thumbnails=lambda: None)
        app = SimpleNamespace(refresh_status=lambda:None, status=SimpleNamespace(set=lambda s:None))
        apply_form_changes(app,tab,{'name':'After'})
        self.assertEqual(len(history),1)
        self.assertEqual(list_fields(tab.doc)[0]['value'],'After')
        tab.doc.close()
        with fixture() as doc:
            before=doc.tobytes(no_new_id=True)
            def fail(): raise RuntimeError('render failed')
            tab.doc=doc; tab.render=fail
            with self.assertRaises(RuntimeError): apply_form_changes(app,tab,{'name':'After'})
            self.assertIs(tab.doc,doc)
            self.assertEqual(doc.tobytes(no_new_id=True),before)

    def test_radio_group_selects_one_widget_and_parent_value(self):
        with fitz.open() as doc:
            page = doc.new_page(); refs = []
            for i, state in enumerate(('A','B')):
                w = fitz.Widget(); w.field_name = 'radio'; w.field_type = fitz.PDF_WIDGET_TYPE_CHECKBOX
                w.rect = fitz.Rect(30+i*50,30,60+i*50,60)
                w = page.add_widget(w); refs.append(w.xref)
                ap = int(doc.xref_get_key(w.xref,'AP/N')[1].split()[0]) if doc.xref_get_key(w.xref,'AP/N')[0]=='xref' else None
                if ap: doc.update_object(ap, doc.xref_object(ap).replace('/Yes','/'+state))
                else:
                    appearance = doc.xref_get_key(w.xref,'AP')[1].replace('/Yes','/'+state)
                    doc.xref_set_key(w.xref,'AP',appearance)
            parent = doc.get_new_xref()
            doc.update_object(parent, f'<< /FT /Btn /Ff 32768 /T (radio) /V /Off /Kids [{refs[0]} 0 R {refs[1]} 0 R] >>')
            for ref in refs:
                doc.xref_set_key(ref,'Parent',f'{parent} 0 R'); doc.xref_set_key(ref,'T','null')
                doc.xref_set_key(ref,'Ff','32768')
            with fitz.open(stream=doc.tobytes(),filetype='pdf') as source:
                self.assertEqual(list_fields(source)[0]['options'], ['A','B'])
                with filled_candidate(source, {'radio':'B'}) as candidate:
                    with fitz.open(stream=candidate.tobytes(),filetype='pdf') as reopened:
                        self.assertEqual(reopened.xref_get_key(parent,'V'), ('name','/B'))
                        self.assertEqual(reopened.xref_get_key(refs[0],'AS'), ('name','/Off'))
                        self.assertEqual(reopened.xref_get_key(refs[1],'AS'), ('name','/B'))

    def test_typed_values_sync_and_survive_reopen_with_appearances(self):
        with fixture() as doc:
            original = doc.tobytes(no_new_id=True)
            with filled_candidate(doc, {'name': 'After', 'check': True, 'choice': 'Blue','list':'Blue'}) as candidate:
                with fitz.open(stream=candidate.tobytes(), filetype='pdf') as reopened:
                    for page in reopened:
                        widgets = {w.field_name: w for w in page.widgets()}
                        self.assertEqual(widgets['name'].field_value, 'After')
                        self.assertEqual(widgets['choice'].field_value, 'Blue')
                        self.assertEqual(widgets['list'].field_value, 'Blue')
                        self.assertEqual(widgets['check'].field_value, 'Yes')
                        for name in ('name', 'check', 'choice'):
                            self.assertNotEqual(reopened.xref_get_key(widgets[name].xref, 'AP')[0], 'null')
                        self.assertIn('After', page.get_text())
            self.assertEqual(doc.tobytes(no_new_id=True), original)

    def test_checkbox_false_is_canonical_off_and_appearance_off(self):
        with fixture() as doc:
            with filled_candidate(doc,{'check':True}) as checked:
                with filled_candidate(checked,{'check':False}) as off:
                    for page in off:
                        w=next(w for w in page.widgets() if w.field_name=='check')
                        self.assertEqual(off.xref_get_key(w.xref,'V'),('name','/Off'))
                        self.assertEqual(off.xref_get_key(w.xref,'AS'),('name','/Off'))

    def test_multiselect_choice_is_protected_instead_of_losing_selections(self):
        with fixture() as doc:
            page=doc[0]; w=next(w for w in page.widgets() if w.field_name=='list')
            w.field_flags |= 1 << 21; w.update()
            self.assertTrue(next(f for f in list_fields(doc) if f['name']=='list')['protected'])
            with self.assertRaises(ValueError): filled_candidate(doc,{'list':'Blue'})

    def test_invalid_and_protected_values_leave_source_unchanged(self):
        with fixture() as doc:
            before = doc.tobytes(no_new_id=True)
            for changes in ({'choice':'Green'}, {'name':'x'*13}, {'check':'True'}, {'locked':'bad'}, {'signature':'bad'}, {'missing':'bad'}):
                with self.subTest(changes=changes), self.assertRaises(ValueError):
                    filled_candidate(doc, changes)
                self.assertEqual(doc.tobytes(no_new_id=True), before)
            fields = {f['name']:f for f in list_fields(doc)}
            self.assertTrue(fields['locked']['protected'])
            self.assertTrue(fields['signature']['protected'])


if __name__ == '__main__': unittest.main()


