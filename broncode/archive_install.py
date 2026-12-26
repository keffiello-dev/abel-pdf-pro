"""Bind archive/queue and streaming export to the existing application."""
import os
from pathlib import Path
from tkinter import filedialog,messagebox
from ocr_ui import snapshot
from pdf_workers import run_document_job

def install_archive(cls):
    from archive_ui import open_archive
    from queue_ui import open_queue
    cls.open_archive=open_archive;cls.open_ocr_queue=open_queue
    def export(self):
        tab=self._require_pdf('Tekst exporteren')
        if not tab:return
        output=filedialog.asksaveasfilename(defaultextension='.txt',initialfile=Path(tab.path).stem+'_tekst.txt',filetypes=[('Tekst','*.txt')])
        if not output:return
        current=messagebox.askyesno('Tekst exporteren','Alleen tekst van de huidige pagina?\n\nKies Nee voor het hele document.')
        source=snapshot(tab);pages=[tab.page_index] if current else None
        def worker(progress,cancel):
            try:return run_document_job('export',{'source':source,'target':output,'pages':pages},progress,cancel)
            finally:os.remove(source)
        def done(result):
            if result:self.status.set('Tekst volledig geëxporteerd: '+result)
        self._run_background_job('Tekst exporteren',1,worker,done)
    cls.export_text=export
