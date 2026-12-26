"""Local archive search window; indexing runs in an isolated PDF process."""
import tkinter as tk
import os
from tkinter import ttk,filedialog,messagebox
from pathlib import Path
from archive_index import search,is_current
from pdf_workers import run_archive_job

def open_archive(app):
    import app as program
    database=Path(program.CONFIG_DIR)/'archief.sqlite';database.parent.mkdir(parents=True,exist_ok=True)
    win=tk.Toplevel(app);win.title('Zoeken in PDF-archief');win.geometry('1050x630');busy=[False];rows={}
    ttk.Label(win,text='Voeg PDF’s toe aan het lokale zoekarchief. Scans hebben eerst een doorzoekbare tekstlaag nodig.',wraplength=1000).pack(padx=12,pady=12,anchor='w')
    top=ttk.Frame(win);top.pack(fill='x',padx=12);query=tk.StringVar();status=tk.StringVar(value='Zoek op een woord of een exacte woordgroep. Maximaal 200 resultaten per zoekopdracht.')
    ttk.Entry(top,textvariable=query).pack(side='left',fill='x',expand=True)
    frame=ttk.Frame(win);frame.pack(fill='both',expand=True,padx=12,pady=10)
    tree=ttk.Treeview(frame,columns=('file','page','text','state'),show='headings')
    for key,label,width in [('file','Bestand',250),('page','Pagina',60),('text','Gevonden tekst',540),('state','Status',150)]:tree.heading(key,text=label);tree.column(key,width=width)
    scroll=ttk.Scrollbar(frame,command=tree.yview);tree.configure(yscrollcommand=scroll.set);scroll.pack(side='right',fill='y');tree.pack(fill='both',expand=True)
    ttk.Label(win,textvariable=status,wraplength=1000).pack(padx=12,anchor='w')
    bottom=ttk.Frame(win);bottom.pack(fill='x',padx=12,pady=12)
    def find():
        if busy[0]:messagebox.showinfo('Archief','Wacht tot het bijwerken klaar is.');return
        try:results=search(database,query.get())
        except Exception as error:messagebox.showerror('Archief',str(error));return
        tree.delete(*tree.get_children());rows.clear()
        for i,row in enumerate(results):
            key=str(i);rows[key]=row;tree.insert('','end',iid=key,values=(Path(row['path']).name,row['page'],row['excerpt'],'Opnieuw indexeren' if row['stale'] else 'Actueel'))
        status.set(f'{len(results)} resultaten. Maximaal 200 getoond; verfijn de zoekterm bij meer resultaten.')
    def index(paths):
        if not paths or busy[0]:return
        busy[0]=True
        def worker(progress,cancel):
            try:return run_archive_job(database,paths,progress,cancel)
            finally:busy[0]=False
        def done(result):
            text=f"{result['indexed']} bestanden bijgewerkt, {result['unchanged']} ongewijzigd, {len(result['errors'])} fouten, {result['scans']} pagina’s zonder tekstlaag."
            if result['cancelled']:text+=' Onderbroken; eerder geïndexeerde documenten blijven beschikbaar.'
            if win.winfo_exists():status.set(text)
            if result['errors']:messagebox.showinfo('Archiefcontrole',text+'\n\n'+'\n'.join(Path(r['path']).name+': '+r['error'] for r in result['errors'][:10]))
        app._run_background_job('PDF-archief bijwerken',len(paths),worker,done)
    def folder():
        chosen=filedialog.askdirectory(title='Kies een map met PDF’s')
        if chosen:
            paths=[str(p) for p in Path(chosen).rglob('*.pdf') if not p.name.endswith('.abel-ocr.work.pdf') and not p.is_symlink()]
            index(paths)
    def open_hit(event=None):
        if not tree.selection():return
        row=rows[tree.selection()[0]]
        if row['stale'] or not is_current(row):messagebox.showinfo('Archief','Dit bestand is gewijzigd of verplaatst. Werk het archief eerst bij.');return
        for tab in app.tabs.values():
            if tab and tab.modified and os.path.normcase(os.path.abspath(tab.path))==os.path.normcase(row['path']):
                messagebox.showinfo('Archief','Dit document heeft niet opgeslagen wijzigingen. Sla de wijzigingen op en werk het archief bij voordat je dit resultaat opent.');return
        tab=app.load_pdf(row['path'])
        if tab:
            page_number=row['page']-1;term=query.get().strip('"');tab.goto(page_number)
            from page_text import search_page
            rects=search_page(tab.doc[page_number],term);tab.render(rects)
            app.status.set(f'Archiefresultaat: {Path(row["path"]).name}, pagina {row["page"]}')
    ttk.Button(top,text='Zoeken',command=find).pack(side='left',padx=8)
    ttk.Button(bottom,text='PDF’s toevoegen/bijwerken',command=lambda:index(filedialog.askopenfilenames(filetypes=[('PDF','*.pdf')]))).pack(side='left')
    ttk.Button(bottom,text='Map toevoegen/bijwerken',command=folder).pack(side='left',padx=8)
    ttk.Button(bottom,text='Resultaat openen',command=open_hit).pack(side='left')
    ttk.Button(bottom,text='Sluiten',command=win.destroy).pack(side='right')
    tree.bind('<Double-1>',open_hit);win.bind('<Return>',lambda event:find());return win
