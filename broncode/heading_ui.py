"""Preview all chapter-number changes before one undoable edit."""
import tkinter as tk
from tkinter import ttk,simpledialog,messagebox
import fitz
from heading_numbers import discover_headings,renumber_headings
from heading_links import prepare_links,apply_links

def open_heading_numbers(app):
    tab=app.current()
    if not tab:return
    start=simpledialog.askinteger('Hoofdstukken nummeren','Begin bij nummer:',initialvalue=1,minvalue=1,maxvalue=9999,parent=app)
    if start is None:return
    candidate=None
    try:
        plan=discover_headings(tab.doc,start)
        changes=[v for v in plan if v['old']!=v['new']]
        if not changes:messagebox.showinfo('Hoofdstukken nummeren','Geen te wijzigen grote, genummerde koppen gevonden.',parent=app);return
        candidate=fitz.open(stream=tab.doc.tobytes(garbage=0,deflate=False,no_new_id=True),filetype='pdf');renumber_headings(candidate,changes)
    except Exception as exc:
        if candidate is not None:candidate.close()
        messagebox.showerror('Hoofdstukken nummeren',str(exc),parent=app);return
    revision=tab.revision;win=tk.Toplevel(app);win.title('Controleer hoofdstuknummering');win.transient(app);win.geometry('900x480');win.grab_set()
    description=tk.StringVar(value=f'{len(changes)} koppen worden aangepast. Kies hieronder of passende verwijzingen ook meegaan.')
    ttk.Label(win,textvariable=description,wraplength=860).pack(fill='x',padx=12,pady=12)
    bookmarks=tk.BooleanVar(value=False);references=tk.BooleanVar(value=False)
    options=ttk.Frame(win);options.pack(fill='x',padx=12)
    def summary():
        try:
            linked=prepare_links(tab.doc,changes,bookmarks=bookmarks.get(),references=references.get(),contents=bookmarks.get())
            description.set(f"{len(changes)} koppen, {len(linked['bookmarks'])} bladwijzers, {len(linked['contents'])} inhoudsopgaveregels en {len(linked['references'])} tekstverwijzingen. Alleen ondubbelzinnige overeenkomsten worden aangepast.")
        except Exception as exc:messagebox.showerror('Nummeringsoverzicht',str(exc),parent=win)
    ttk.Checkbutton(options,text='Passende inhoudsopgave en bladwijzers bijwerken',variable=bookmarks,command=summary).pack(anchor='w')
    ttk.Checkbutton(options,text='Verwijzingen “hoofdstuk N” / “paragraaf N” bijwerken',variable=references,command=summary).pack(anchor='w')
    frame=ttk.Frame(win);frame.pack(fill='both',expand=True,padx=12)
    tree=ttk.Treeview(frame,columns=('page','old','new','title'),show='headings')
    for col,label,width in [('page','Pagina',60),('old','Oud',60),('new','Nieuw',60),('title','Koptekst',650)]:tree.heading(col,text=label);tree.column(col,width=width)
    scrollbar=ttk.Scrollbar(frame,orient='vertical',command=tree.yview);tree.configure(yscrollcommand=scrollbar.set);tree.pack(side='left',fill='both',expand=True);scrollbar.pack(side='right',fill='y')
    for i,v in enumerate(changes):tree.insert('', 'end',iid=str(i),values=(v['page']+1,v['old'],v['new'],v['title']))
    tree.selection_set('0');buttons=ttk.Frame(win);buttons.pack(fill='x',padx=12,pady=12)
    def close():
        nonlocal candidate
        if candidate is not None:candidate.close();candidate=None
        win.destroy()
    def apply():
        nonlocal candidate
        try:
            if tab.doc.is_closed or tab.revision!=revision:raise ValueError('Het document is gewijzigd. Open opnieuw het nummeringsoverzicht.')
            linked=prepare_links(tab.doc,changes,bookmarks=bookmarks.get(),references=references.get(),contents=bookmarks.get())
            fresh=fitz.open(stream=tab.doc.tobytes(garbage=0,deflate=False,no_new_id=True),filetype='pdf')
            try:apply_links(fresh,linked);renumber_headings(fresh,changes)
            except Exception:fresh.close();raise
            candidate.close();candidate=fresh
            selected=changes[int(tree.selection()[0])] if tree.selection() else changes[0]
            if not app._confirm_edit_preview(tab.doc,candidate,selected['page'],selected['rect']):return
            if not tab.remember_before_edit():raise RuntimeError('Er kon geen Undo-kopie worden gemaakt.')
            previous=tab.doc;tab.doc=candidate;candidate=None;previous.close();tab.clear_text_selection();tab.mark_modified();tab.render();tab.refresh_thumbnails();app.refresh_status()
            app.status.set(f'{len(changes)} hoofdstukkoppen hernummerd. Sla de PDF op; Ctrl+Z maakt alles ongedaan.');win.destroy()
        except Exception as exc:messagebox.showerror('Hoofdstukken nummeren',str(exc),parent=win)
    ttk.Button(buttons,text='Annuleren',command=close).pack(side='right')
    ttk.Button(buttons,text='Nummering toepassen…',command=apply).pack(side='right',padx=8)
    win.protocol('WM_DELETE_WINDOW',close)
    return win

