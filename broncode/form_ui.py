"""AcroForm controls and one undoable candidate transaction."""
import tkinter as tk
from tkinter import ttk, messagebox
import fitz
from form_tools import list_fields, filled_candidate


def apply_form_changes(app, tab, changes):
    candidate = filled_candidate(tab.doc, changes)
    original = tab.doc
    old_page = tab.page_index
    undo_count = len(tab.history_undo)
    state = {name:getattr(tab,name) for name in ('revision','modified','_ocr_review','_dimensions','render_x','render_y','render_zoom') if hasattr(tab,name)}
    history_store = getattr(tab,'_history_store',None)
    old_undo = tab.history_undo
    old_redo = getattr(tab,'history_redo',None)
    fresh_undo = None
    try:
        # This is independent of revision-keyed asynchronous viewer snapshots.
        for pno in {p for f in list_fields(original) if f['name'] in changes for p,x in f['widgets']}:
            candidate[pno].get_pixmap(matrix=fitz.Matrix(1,1),annots=True)
        # Keep existing disk history intact until the viewer accepts the edit.
        if history_store is not None:
            tab.history_undo = []; tab.history_redo = []
        if not tab.remember_before_edit():
            raise RuntimeError('Er kon geen Undo-kopie worden gemaakt.')
        if history_store is not None:
            fresh_undo = tab.history_undo
            tab.history_undo = old_undo; tab.history_redo = old_redo
        tab.doc = candidate
        tab.mark_modified()
        tab.render()
        tab.refresh_thumbnails()
        app.refresh_status()
        app.status.set('Formuliervelden bijgewerkt. Sla de PDF op; Ctrl+Z maakt dit ongedaan.')
        if fresh_undo is not None:
            history_store.discard(old_redo)
            old_undo.extend(fresh_undo)
            history_store.trim(old_undo,old_redo)
    except Exception:
        tab.doc = original; tab.page_index = old_page
        if history_store is not None:
            if fresh_undo is None and tab.history_undo is not old_undo: fresh_undo = tab.history_undo
            tab.history_undo=old_undo; tab.history_redo=old_redo
            if fresh_undo: history_store.discard(fresh_undo)
        else:
            del tab.history_undo[undo_count:]
        for name,value in state.items(): setattr(tab,name,value)
        # Candidate worker responses must never paint over the restored document.
        for name in ('_source_revision','_layout_key','_geometry_key','_last_render_key'):
            if hasattr(tab,name): setattr(tab,name,None)
        for name in ('_pending','_cache','_photos'):
            if hasattr(tab,name): getattr(tab,name).clear()
        if hasattr(tab,'_cache_bytes'): tab._cache_bytes=0
        if hasattr(tab,'_generation'):
            tab._generation+=1
            if hasattr(tab,'_service'): tab._service.generation=tab._generation
        candidate.close()
        try:
            tab.render(); tab.refresh_thumbnails(); app.refresh_status()
            if hasattr(app,'update_tab_title'): app.update_tab_title(tab)
        except Exception: pass
        raise
    original.close()


def open_forms(app):
    tab = app.current()
    if not tab: return
    try: fields = list_fields(tab.doc)
    except Exception as exc:
        messagebox.showerror('Formulieren', str(exc), parent=app); return
    if not fields:
        messagebox.showinfo('Formulieren','Geen ondersteunde AcroForm-velden gevonden.',parent=app); return
    revision = tab.revision
    win = tk.Toplevel(app); win.title('PDF-formuliervelden'); win.geometry('780x520'); win.transient(app)
    win.grab_set()
    ttk.Label(win,text='Gelijke veldnamen worden samen bijgewerkt. Handtekeningen en alleen-lezen velden zijn beschermd.',wraplength=730).pack(fill='x',padx=12,pady=8)
    tree = ttk.Treeview(win,columns=('page','name','type','value'),show='headings')
    for name,label,width in [('page','Pagina',65),('name','Naam',220),('type','Type',150),('value','Waarde',280)]:
        tree.heading(name,text=label); tree.column(name,width=width)
    tree.pack(fill='both',expand=True,padx=12)
    pending = {}; editors = ttk.Frame(win,padding=12); editors.pack(fill='x')
    editor = None; variable = None; active = None
    def refresh():
        for item in tree.get_children(): tree.delete(item)
        for i,f in enumerate(fields):
            tree.insert('','end',iid=str(i),values=(', '.join(str(p+1) for p,x in f['widgets']),f['name'],f['type_name']+(' (beschermd)' if f['protected'] else ''),pending.get(f['name'],f['value'])))
    def select(event=None):
        nonlocal editor, variable, active
        for child in editors.winfo_children(): child.destroy()
        selection = tree.selection()
        if not selection: return
        active = fields[int(selection[0])]
        if active['protected']:
            ttk.Label(editors,text='Dit veld is beschermd of wordt niet ondersteund.').pack(); return
        value = pending.get(active['name'],active['value'])
        ttk.Label(editors,text=active['name']).pack(side='left',padx=(0,12))
        if active['type'] == fitz.PDF_WIDGET_TYPE_CHECKBOX:
            variable = tk.BooleanVar(value=value not in (None,'Off',False,''))
            editor = ttk.Checkbutton(editors,text='Aangevinkt',variable=variable)
        elif active['type'] == fitz.PDF_WIDGET_TYPE_TEXT:
            variable = tk.StringVar(value=value or '')
            editor = ttk.Entry(editors,textvariable=variable,width=45)
        else:
            variable = tk.StringVar(value=value or '')
            editor = ttk.Combobox(editors,textvariable=variable,values=active['options'],state='readonly',width=40)
        editor.pack(side='left',fill='x',expand=True)
        def stage():
            pending[active['name']] = variable.get()
            tree.set(str(fields.index(active)),'value',str(variable.get()))
        ttk.Button(editors,text='Waarde klaarzetten',command=stage).pack(side='right',padx=8)
    def apply():
        if not pending: return
        try:
            if tab.doc.is_closed or tab.revision != revision: raise ValueError('Het document is gewijzigd. Open het formulier opnieuw.')
            apply_form_changes(app,tab,pending); win.destroy()
        except Exception as exc: messagebox.showerror('Formulieren',str(exc),parent=win)
    refresh(); tree.bind('<<TreeviewSelect>>',select)
    buttons=ttk.Frame(win,padding=12); buttons.pack(fill='x')
    ttk.Button(buttons,text='Annuleren',command=win.destroy).pack(side='right')
    ttk.Button(buttons,text='Alle klaargezette waarden toepassen',command=apply).pack(side='right',padx=8)
    return win
