"""Current-page editor for safely tracked OCR words."""
import tkinter as tk
from tkinter import ttk,messagebox
from ocr_correction import list_words,correct_word,correct_repeated,rect_for_word
from PIL import Image,ImageTk
import fitz

def edit_words(app):
    tab=app._require_pdf('OCR-woorden corrigeren')
    if not tab:return
    win=tk.Toplevel(app);win.title('OCR-woorden corrigeren');win.geometry('820x560')
    number=tk.IntVar(value=tab.page_index+1);caption=tk.StringVar();entry=tk.StringVar();rows={}
    ttk.Label(win,text='Corrigeer de doorzoekbare tekstlaag. De oorspronkelijke scan blijft gelijk.',wraplength=780).pack(padx=12,pady=10)
    top=ttk.Frame(win);top.pack(fill='x',padx=12)
    treeframe=ttk.Frame(win);treeframe.pack(fill='both',expand=True,padx=12,pady=10)
    tree=ttk.Treeview(treeframe,columns=('text','confidence'),show='headings',selectmode='browse')
    tree.heading('text',text='Herkend woord');tree.heading('confidence',text='Herkenningsscore');tree.column('text',width=500)
    scroll=ttk.Scrollbar(treeframe,command=tree.yview);tree.configure(yscrollcommand=scroll.set);scroll.pack(side='right',fill='y');tree.pack(fill='both',expand=True)
    preview=ttk.Label(win,text='Selecteer een woord om de oorspronkelijke scan te bekijken.');preview.pack(padx=12,pady=5)
    ttk.Label(win,textvariable=caption,wraplength=780).pack(anchor='w',padx=12)
    ttk.Entry(win,textvariable=entry).pack(fill='x',padx=12,pady=10)
    def alive():
        if getattr(tab,'_closed',False):messagebox.showinfo('OCR-woorden','Het document is gesloten.');return False
        return True
    def load(delta=0):
        if not alive():return
        number.set(max(1,min(tab.page_count,number.get()+delta)))
        try:words=list_words(tab.doc[number.get()-1])
        except Exception as error:messagebox.showerror('OCR-woorden',str(error));return
        tree.delete(*tree.get_children());rows.clear();entry.set('')
        for word in words:
            rows[word['id']]=word;tree.insert('','end',iid=word['id'],values=(word['text'],'Handmatig gecorrigeerd' if word['corrected'] else word['confidence']))
        caption.set(f'Pagina {number.get()}/{tab.page_count}: {len(words)} corrigeerbare woorden.'+(' Maak deze PDF eerst doorzoekbaar met versie 5.3 als hier woorden ontbreken.' if not words else ' Selecteer een woord, pas de tekst aan en klik op Corrigeren.'))
        app.nb.select(tab.frame);tab.goto(number.get()-1);tab._ocr_review={};tab._paint_visible()
    def selected(event=None):
        if not alive() or not tree.selection():return
        word=rows[tree.selection()[0]];entry.set(word['text'])
        tab._ocr_review={number.get()-1:[{'rect':rect_for_word(word)}]};tab._paint_visible()
        page=tab.doc[number.get()-1];rect=fitz.Rect(rect_for_word(word))
        clip=(rect+(-12,-10,12,10)) & (page.rect*page.derotation_matrix)
        if page.rotation:clip=clip*page.rotation_matrix
        try:
            pix=page.get_pixmap(matrix=fitz.Matrix(min(3,700/max(1,clip.width)),min(3,700/max(1,clip.width))),clip=clip,alpha=False)
            image=Image.frombytes('RGB',(pix.width,pix.height),pix.samples);image.thumbnail((740,100))
            preview.photo=ImageTk.PhotoImage(image);preview.configure(image=preview.photo,text='')
        except Exception:preview.configure(image='',text='Voorbeeld niet beschikbaar.')
    def doubtful(direction=1):
        if not alive():return
        start=number.get()-1;selected_id=tree.selection()[0] if tree.selection() else None
        current=list(rows.values());position=next((i for i,w in enumerate(current) if w['id']==selected_id),-1 if direction>0 else len(current))
        for index in range(position+direction,len(current) if direction>0 else -1,direction):
            w=current[index]
            if not w['corrected'] and w['confidence'] is not None and w['confidence']<60:tree.selection_set(w['id']);tree.see(w['id']);selected();return
        for page_number in range(start+direction,tab.page_count if direction>0 else -1,direction):
            words=list_words(tab.doc[page_number]);words=words if direction>0 else list(reversed(words))
            match=next((w for w in words if not w['corrected'] and w['confidence'] is not None and w['confidence']<60),None)
            if match:
                number.set(page_number+1);load();tree.selection_set(match['id']);tree.see(match['id']);selected();return
        caption.set('Geen volgend twijfelwoord gevonden. Controleer belangrijke namen, bedragen en data ook bij hoge scores.')
    def repeat():
        if not alive() or not tree.selection():return
        word=rows[tree.selection()[0]];replacement=entry.get()
        try:
            correct_word(tab.doc[number.get()-1],word['id'],replacement,validate_only=True)
            if not tab.remember_before_edit():return
            count=correct_repeated(tab.doc,word['text'],replacement);tab.mark_modified();load()
            caption.set(f'{count} exact overeenkomende OCR-woorden gecorrigeerd. Controleer het resultaat en kies Opslaan als.')
        except Exception as error:messagebox.showerror('OCR-correcties',str(error))
    def apply():
        if not alive() or not tree.selection():return
        word_id=tree.selection()[0];text=entry.get()
        try:
            correct_word(tab.doc[number.get()-1],word_id,text,validate_only=True)
            if not tab.remember_before_edit():return
            correct_word(tab.doc[number.get()-1],word_id,text);tab.mark_modified();load()
            tree.selection_set(word_id);tree.see(word_id);selected();app.status.set('OCR-woord gecorrigeerd. Sla de PDF op onder een nieuwe naam.')
        except Exception as error:messagebox.showerror('OCR-correctie',str(error))
    ttk.Button(top,text='Vorige pagina',command=lambda:load(-1)).pack(side='left')
    ttk.Button(top,text='Volgende pagina',command=lambda:load(1)).pack(side='left',padx=8)
    ttk.Button(top,text='Vorig twijfelwoord',command=lambda:doubtful(-1)).pack(side='left',padx=3)
    ttk.Button(top,text='Volgend twijfelwoord',command=doubtful).pack(side='left',padx=3)
    bottom=ttk.Frame(win);bottom.pack(fill='x',padx=12,pady=(0,12))
    ttk.Button(bottom,text='Corrigeren',command=apply).pack(side='left')
    ttk.Button(bottom,text='Zelfde woord overal corrigeren',command=repeat).pack(side='left',padx=4)
    ttk.Button(bottom,text='Opslaan als…',command=lambda:(app.nb.select(tab.frame),app.save_as())).pack(side='left',padx=8)
    def close():
        tab._ocr_review={}
        if not getattr(tab,'_closed',False):tab._paint_visible()
        win.destroy()
    ttk.Button(bottom,text='Sluiten',command=close).pack(side='right');win.protocol('WM_DELETE_WINDOW',close)
    tree.bind('<<TreeviewSelect>>',selected);load();return win
