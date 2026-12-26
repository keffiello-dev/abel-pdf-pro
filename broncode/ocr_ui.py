"""All OCR entry points share the same isolated, preserving recognition engine."""
import os,json,tempfile,shutil
from pathlib import Path
import tkinter as tk
from tkinter import filedialog,messagebox,ttk
from pdf_workers import run_ocr_job
from ocr_reports import Report,page_details
from ocr_word_ui import edit_words

def snapshot(tab):
    fd,path=tempfile.mkstemp(prefix='abel-ocr-source-',suffix='.pdf');os.close(fd)
    try:tab.doc.save(path,garbage=0,deflate=False,no_new_id=True)
    except Exception:
        os.remove(path);raise
    return path

def settings(app):
    return {'dpi':int(app.settings.get('ocr_dpi',300)),'preprocess':bool(app.settings.get('ocr_preprocess',True)),
            'orient':bool(app.settings.get('ocr_auto_rotate',True)),'deskew':True,'enhance':True,
            'force':not bool(app.settings.get('ocr_skip_text_pages',True))}

def install_ocr(cls):
    def review(self,tab=None,report=None):
        tab=tab or self._require_pdf('OCR-resultaat controleren')
        if not tab:return
        if report is None:
            path=Path(tab.path+'.ocr-rapport.json')
            if not path.exists():
                messagebox.showinfo('OCR controleren','Er is geen OCR-rapport bij deze PDF. Maak eerst een doorzoekbare PDF.');return
            try:report=Report(tab.path)
            except Exception as error:messagebox.showerror('OCR controleren',str(error));return
        tab._ocr_review={}
        tab._paint_visible()
        win=tk.Toplevel(self);win.title('OCR-resultaat controleren');win.geometry('900x540')
        ttk.Label(win,text='Een herkenningsscore is een aanwijzing, geen garantie. Controleer namen, bedragen en data.',wraplength=850).pack(anchor='w',padx=14,pady=12)
        columns=('page','score','words','low','status')
        frame=ttk.Frame(win);frame.pack(fill='both',expand=True,padx=14)
        tree=ttk.Treeview(frame,columns=columns,show='headings',selectmode='browse')
        for key,label,width in [('page','Pagina',65),('score','Score',70),('words','Woorden',75),('low','Twijfelwoorden',100),('status','Controle',410)]:
            tree.heading(key,text=label);tree.column(key,width=width,stretch=key=='status')
        scroll=ttk.Scrollbar(frame,command=tree.yview);tree.configure(yscrollcommand=scroll.set);scroll.pack(side='right',fill='y');tree.pack(fill='both',expand=True)
        rows={}
        for row in report['pages']:
            number=row['page']
            if not 1<=number<=tab.page_count:continue
            rows[str(number)]=row
            text='Controleren' if row.get('review') or number in report.get('review_pages',[]) else 'Geen lage score gevonden'
            if 'mean_confidence' not in row:text='Bestaande tekst / geen OCR uitgevoerd'
            if row.get('quality_missing'):text='Kwaliteitsrapport ontbreekt — controleren'
            tree.insert('', 'end',iid=str(number),values=(number,row.get('mean_confidence','—'),row.get('words',0),row.get('low_confidence_words',0),text))
        info=tk.StringVar(value='Selecteer een pagina en klik op Pagina bekijken. Oranje kaders tonen twijfelwoorden.')
        ttk.Label(win,textvariable=info,wraplength=850).pack(anchor='w',padx=14,pady=10)
        def select(event=None):
            selected=tree.selection()
            if selected:
                row=page_details(report,int(selected[0]));words=row.get('uncertain_words',[])
                tab._ocr_review={row['page']-1:words};tab._paint_visible()
                suffix=f" • {row['uncertain_words_truncated']} extra twijfelwoorden niet gemarkeerd" if row.get('uncertain_words_truncated') else ''
                info.set('Twijfelwoorden: '+(', '.join(w['text'] for w in words[:30]) if words else 'geen gemarkeerde woorden')+suffix+' • '+row.get('recognition_method','bestaande tekstlaag'))
        def view(event=None):
            if getattr(tab,'_closed',False):messagebox.showinfo('OCR controleren','Het document is gesloten. Open het opnieuw.');return
            if tree.selection():self.nb.select(tab.frame);tab.goto(int(tree.selection()[0])-1)
        tree.bind('<<TreeviewSelect>>',select);tree.bind('<Double-1>',view)
        buttons=ttk.Frame(win);buttons.pack(fill='x',padx=14,pady=(0,12))
        ttk.Button(buttons,text='Pagina bekijken',command=view).pack(side='left')
        def hide():
            tab._ocr_review={}
            if not getattr(tab,'_closed',False):tab._paint_visible()
        ttk.Button(buttons,text='Markeringen verbergen',command=hide).pack(side='left',padx=8)
        ttk.Button(buttons,text='Sluiten',command=win.destroy).pack(side='right')
        checks=[str(i) for i in report.get('review_pages',[]) if str(i) in rows]
        if checks:tree.selection_set(checks[0]);tree.see(checks[0]);select()
        return win
    def prepare(self,tab,output=None):
        if output and os.path.normcase(os.path.abspath(tab.path))==os.path.normcase(os.path.abspath(output)):
            raise RuntimeError('Kies een nieuwe uitvoernaam om het originele document te behouden.')
        self._ensure_ocr();langs=self._ocr_language_candidates()
        if not langs:raise RuntimeError('Geen bruikbare Nederlandse/Engelse OCR-taalpakketten.')
        return snapshot(tab),self._tesseract_path(),langs[0],settings(self)
    def searchable(self):
        tab=self._require_pdf('PDF doorzoekbaar maken')
        if not tab:return
        output=filedialog.asksaveasfilename(defaultextension='.pdf',initialfile=Path(tab.path).stem+'_doorzoekbaar.pdf',filetypes=[('PDF','*.pdf')])
        if not output:return
        try:source,executable,language,opts=self._ocr_prepare(tab,output)
        except Exception as error:messagebox.showerror('OCR',str(error));return
        def worker(progress,cancel):
            try:return run_ocr_job(source,output,executable,language,progress,cancel,opts)
            finally:os.remove(source)
        def done(result):
            if not result:return
            report=Report(result)
            pages=report['review_pages']
            self.status.set('Doorzoekbare PDF opgeslagen; kwaliteitsrapport naast het bestand.')
            messagebox.showinfo('OCR voltooid',f'Doorzoekbare PDF opgeslagen.\n{result}\n\n'+(f'{len(pages)} pagina’s controleren: '+', '.join(map(str,pages[:20])) if pages else 'Geen lage herkenningsscores gevonden. Controleer belangrijke namen, bedragen en data.')+'\n\nOpen het nieuwe bestand om de tekst te zoeken.')
            new_tab=self.load_pdf(result)
            if new_tab:self.ocr_review_report(new_tab,report)
        self._run_background_job('PDF doorzoekbaar maken — hervatbaar',tab.page_count,worker,done)
    def batch(self):
        paths=filedialog.askopenfilenames(title='Kies PDF’s voor OCR',filetypes=[('PDF','*.pdf')])
        if not paths:return
        folder=filedialog.askdirectory(title='Uitvoer en OCR-rapporten')
        if not folder:return
        try:
            self._ensure_ocr();language=self._ocr_language_candidates()[0];executable=self._tesseract_path();opts=settings(self)
        except Exception as error:messagebox.showerror('OCR',str(error));return
        def worker(progress,cancel):
            lines=[]
            for index,path in enumerate(paths):
                if cancel.is_set():break
                output=str(Path(folder)/(Path(path).stem+'_OCR.pdf'));serial=2
                while os.path.exists(output):output=str(Path(folder)/(Path(path).stem+f'_OCR_{serial}.pdf'));serial+=1
                try:
                    def page_progress(i,text):progress(index,f'{index+1}/{len(paths)}: {Path(path).name} — {text}')
                    result=run_ocr_job(path,output,executable,language,page_progress,cancel,opts)
                    if result:
                        report=Report(result)
                        lines.append(f'OK | {Path(path).name} | {len(report["pages"])} pagina’s | {len(report["review_pages"])} controleren | {result}')
                    else:lines.append(f'GEANNULEERD | {Path(path).name} | opnieuw starten met dezelfde uitvoermap hervat de voortgang')
                except Exception as error:lines.append(f'FOUT | {Path(path).name} | {error}')
                progress(index+1,f'{index+1}/{len(paths)} bestanden verwerkt')
            report_path=Path(folder)/'ABEL_OCR_batchrapport.txt';report_path.write_text('\n'.join(lines),encoding='utf-8');return str(report_path)
        def done(result):messagebox.showinfo('Batch OCR',f'Verwerking klaar. Rapport:\n{result}')
        self._run_background_job('Meerdere PDF’s — originele lay-out behouden',len(paths),worker,done)
    def to_text(self,current=False):
        tab=self._require_pdf('OCR huidige pagina' if current else 'OCR document naar tekst')
        if not tab:return
        output=None
        if not current:
            output=filedialog.asksaveasfilename(defaultextension='.txt',initialfile=Path(tab.path).stem+'_OCR.txt',filetypes=[('Tekst','*.txt')])
            if not output:return
        try:source,executable,language,opts=self._ocr_prepare(tab,output)
        except Exception as error:messagebox.showerror('OCR',str(error));return
        page=tab.page_index
        if current:opts['only_pages']=[page]
        def worker(progress,cancel):
            try:
                with tempfile.TemporaryDirectory(prefix='abel-ocr-text-') as folder:
                    pdf=(output+'.abel-ocr.pdf') if output else str(Path(folder)/'recognized.pdf');text=output or str(Path(folder)/'recognized.txt')
                    result=run_ocr_job(source,pdf,executable,language,progress,cancel,opts,text_output=text,text_pages=[page] if current else None)
                    if not result:return None
                    if output:
                        shutil.copyfile(pdf+'.ocr-rapport.json',output+'.ocr-rapport.json')
                        if Path(pdf+'.ocr-paginas.jsonl').exists():
                            shutil.copyfile(pdf+'.ocr-paginas.jsonl',output+'.ocr-paginas.jsonl');os.remove(pdf+'.ocr-paginas.jsonl')
                        os.remove(pdf);os.remove(pdf+'.ocr-rapport.json');return output
                    quality=Report(pdf).page(page+1)
                    return {'text':Path(text).read_text(encoding='utf-8'),'quality':quality}
            finally:os.remove(source)
        def done(result):
            if result is None:return
            if output:messagebox.showinfo('OCR',f'Tekst en kwaliteitsrapport opgeslagen:\n{output}');return
            win=tk.Toplevel(self);win.title(f'OCR pagina {page+1}');win.geometry('850x600')
            quality=result['quality'];score=quality.get('mean_confidence')
            info=('Gemiddelde herkenningsscore: '+str(score)+'/100'+(' — controleren' if quality.get('review') else '')) if score is not None else 'Bestaande tekstlaag gebruikt.'
            ttk.Label(win,text=info).pack(anchor='w',padx=10,pady=(10,0))
            box=tk.Text(win,wrap='word',font=('Segoe UI',10));box.pack(fill='both',expand=True,padx=10,pady=10);box.insert('1.0',result['text'])
            def copy():self.clipboard_clear();self.clipboard_append(box.get('1.0','end-1c'))
            buttons=ttk.Frame(win);buttons.pack(fill='x',padx=10,pady=8)
            ttk.Button(buttons,text='Kopiëren',command=copy).pack(side='left')
            ttk.Button(buttons,text='Opslaan',command=lambda:self._save_text(box.get('1.0','end-1c'))).pack(side='left',padx=8)
        self._run_background_job('OCR huidige pagina' if current else 'OCR naar tekst',tab.page_count,worker,done)
    def analyze(self):
        tab=self._require_pdf('Volledige scancontrole')
        if not tab:return
        self.status.set('Alle pagina’s controleren op scans en gemengde inhoud…')
        def check():
            if tab._closed:return
            scanned=len(tab._scan_counts)
            if scanned<tab.page_count:
                self.status.set(f'Scancontrole: {scanned}/{tab.page_count} pagina’s');self.after(200,check);return
            scans=[i+1 for i,result in tab._scan_counts.items() if result['needs_ocr']]
            mixed=sum(result['kind']=='mixed' for result in tab._scan_counts.values())
            messagebox.showinfo('Volledige scancontrole',f'{tab.page_count} pagina’s gecontroleerd.\n{len(scans)} pagina’s kunnen OCR nodig hebben, waarvan {mixed} met gemengde inhoud.\n\n'+', '.join(map(str,sorted(scans)[:80])))
        check()
    cls._ocr_prepare=prepare;cls.ocr_document_to_searchable_pdf=searchable;cls.ocr_batch=batch
    cls.ocr_current_page=lambda self:to_text(self,True);cls.ocr_document_to_text=lambda self:to_text(self,False)
    cls.ocr_analyze_document=analyze
    cls.ocr_review_report=review
    cls.ocr_edit_words=edit_words
