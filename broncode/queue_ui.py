"""Persistent OCR queue management; PDF work remains process isolated."""
import tkinter as tk
from tkinter import ttk,filedialog,messagebox
from pathlib import Path
import threading
from ocr_queue import Queue,run_queue
from ocr_ui import settings

def open_queue(app):
    import app as program
    queue=Queue(Path(program.CONFIG_DIR)/'ocr-wachtrij.sqlite')
    try:queue.recover()
    except RuntimeError:pass
    win=tk.Toplevel(app);win.title('Blijvende OCR-wachtrij');win.geometry('1100x590');busy=[False];cancel=[None];rows={}
    ttk.Label(win,text='Taken blijven bewaard na afsluiten. Hervatten gebruikt dezelfde bron, uitvoernaam, taal en OCR-instellingen.',wraplength=1050).pack(padx=12,pady=12,anchor='w')
    frame=ttk.Frame(win);frame.pack(fill='both',expand=True,padx=12)
    tree=ttk.Treeview(frame,columns=('file','state','output','error'),show='headings',selectmode='browse')
    for key,label,width in [('file','Bronbestand',230),('state','Status',100),('output','Uitvoer',360),('error','Aandachtspunt',350)]:tree.heading(key,text=label);tree.column(key,width=width)
    scroll=ttk.Scrollbar(frame,command=tree.yview);tree.configure(yscrollcommand=scroll.set);scroll.pack(side='right',fill='y');tree.pack(fill='both',expand=True)
    bottom=ttk.Frame(win);bottom.pack(fill='x',padx=12,pady=12)
    labels={'queued':'Wacht','running':'Bezig','paused':'Gepauzeerd','failed':'Mislukt','completed':'Klaar'}
    def refresh():
        if not win.winfo_exists():return
        selected=tree.selection();tree.delete(*tree.get_children());rows.clear()
        for row in queue.jobs():
            key=str(row['id']);rows[key]=row;tree.insert('','end',iid=key,values=(Path(row['source']).name,labels[row['state']],row['output'],row['error']))
        if selected and selected[0] in rows:tree.selection_set(selected[0])
    def add():
        if busy[0]:return
        paths=filedialog.askopenfilenames(title='PDF’s toevoegen',filetypes=[('PDF','*.pdf')])
        if not paths:return
        folder=filedialog.askdirectory(title='Nieuwe OCR-bestanden opslaan in')
        if not folder:return
        try:
            app._ensure_ocr();opts=settings(app);opts['queue_language']=app._ocr_language_candidates()[0]
            queue.add(paths,folder,opts);refresh()
        except Exception as error:messagebox.showerror('Wachtrij',str(error))
    def start():
        if busy[0]:return
        try:app._ensure_ocr();executable=app._tesseract_path();language=app._ocr_language_candidates()[0]
        except Exception as error:messagebox.showerror('Wachtrij',str(error));return
        busy[0]=True
        def worker(progress,event):
            cancel[0]=event
            try:return run_queue(queue.path,executable,language,progress,event)
            finally:busy[0]=False;cancel[0]=None
        def done(result):refresh();app.status.set('Wachtrij verwerkt; controleer de status en de OCR-resultaten.')
        app._run_background_job('OCR-wachtrij — hervatbaar',max(1,sum(row['state'] in {'queued','paused','running'} for row in queue.jobs())),worker,done)
    def pause():
        if cancel[0]:cancel[0].set()
    def retry():
        if tree.selection() and not busy[0]:queue.retry(int(tree.selection()[0]));refresh()
    def open_result():
        if tree.selection():
            row=rows[tree.selection()[0]]
            if row['state']=='completed' and Path(row['output']).exists():app.load_pdf(row['output'])
            else:messagebox.showinfo('Wachtrij','Deze taak heeft nog geen voltooid resultaat.')
    for text,command in [('PDF’s toevoegen',add),('Starten / hervatten',start),('Pauzeren',pause),('Mislukte taak opnieuw',retry),('Verversen',refresh),('Resultaat openen',open_result)]:ttk.Button(bottom,text=text,command=command).pack(side='left',padx=3)
    ttk.Button(bottom,text='Sluiten',command=win.destroy).pack(side='right')
    tree.bind('<Double-1>',lambda event:open_result());refresh();return win
