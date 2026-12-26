"""Snapshot-based audit; only the completion callback touches Tk/viewer state."""
import os
import tkinter as tk
from tkinter import ttk, messagebox
from ocr_audit import audit_path
from ocr_ui import snapshot

def show_audit(app,tab,result,revision=None):
    if not result or getattr(tab,'_closed',False):return
    if revision is not None and getattr(tab,'revision',0)!=revision:
        messagebox.showinfo('Documentkwaliteit','Het document is gewijzigd tijdens de controle. Voer de controle opnieuw uit.');return
    win=tk.Toplevel(app);win.title('Documentkwaliteit en OCR-controle');win.geometry('1000x580')
    summary=(f"{result['page_count']} pagina’s • {len(result['missing_text_pages'])} zonder tekst • "
             f"{len(result['suspected_scan_pages'])} mogelijke scans/ontbrekende lagen • "
             f"{result['low_confidence_words']} twijfelwoorden • {result['corrected_words']} gecorrigeerd")
    ttk.Label(win,text=summary,wraplength=960).pack(anchor='w',padx=14,pady=12)
    ttk.Label(win,text=result['limitation'],wraplength=960).pack(anchor='w',padx=14,pady=4)
    columns=('page','kind','words','coverage','low','corrected','warning')
    tree=ttk.Treeview(win,columns=columns,show='headings',selectmode='browse')
    labels=('Pagina','Inhoud','Woorden','Tekstdekking','Twijfel','Gecorrigeerd','Controleren')
    for key,label in zip(columns,labels):tree.heading(key,text=label);tree.column(key,width=95 if key!='warning' else 300)
    names={'missing_text':'Geen tekst','very_low_text_coverage':'Zeer weinig tekst','suspected_scan_or_missing_layer':'Mogelijke scan/ontbrekende laag','invalid_ocr_tracking':'OCR-koppeling beschadigd','low_confidence_words':'Twijfelwoorden'}
    for row in result['pages']:
        tree.insert('','end',iid=str(row['page']),values=(row['page'],row['kind'],row['words'],f"{row['text_coverage']*100:.2f}%",row['low_confidence_words'] if row['confidence_available'] else '—',row['corrected_words'],', '.join(names[w] for w in row['warnings'])))
    tree.pack(fill='both',expand=True,padx=14,pady=12)
    def navigate(event=None):
        if getattr(tab,'_closed',False):messagebox.showinfo('Documentkwaliteit','Het document is gesloten.');return False
        if revision is not None and getattr(tab,'revision',0)!=revision:
            messagebox.showinfo('Documentkwaliteit','Het document is gewijzigd. Voer de controle opnieuw uit.');return False
        if not tree.selection():return False
        app.nb.select(tab.frame);tab.goto(int(tree.selection()[0])-1);return True
    def words():
        if navigate():app.ocr_edit_words()
    buttons=ttk.Frame(win);buttons.pack(fill='x',padx=14,pady=10)
    ttk.Button(buttons,text='Pagina bekijken',command=navigate).pack(side='left')
    ttk.Button(buttons,text='Bestaande OCR-woorden controleren/corrigeren',command=words).pack(side='left',padx=10)
    ttk.Button(buttons,text='Sluiten',command=win.destroy).pack(side='right')
    tree.bind('<Double-1>',navigate)
    if result['review_pages']:tree.selection_set(str(result['review_pages'][0]))
    return win

def install_ocr_audit(cls):
    def analyze(self):
        tab=self._require_pdf('Documentkwaliteit en OCR-controle')
        if not tab:return
        try:source=snapshot(tab)
        except Exception as error:messagebox.showerror('Documentkwaliteit',str(error));return
        revision=getattr(tab,'revision',0)
        def worker(progress,cancel):
            try:return audit_path(source,progress,cancel)
            finally:os.remove(source)
        self._run_background_job('Documentkwaliteit en OCR-controle',tab.page_count,worker,lambda result:show_audit(self,tab,result,revision))
    cls.ocr_analyze_document=analyze
