"""Tk adapters for certificate signing and explicit offline inspection."""
import os
from tkinter import filedialog, messagebox, simpledialog
from signature_tools import sign_pdf, inspect_signatures, signature_backend_available

def digital_sign_pdf(app):
    tab=app.current()
    if not tab:
        messagebox.showinfo('Certificaatondertekening','Open eerst een PDF.'); return
    if tab.modified:
        messagebox.showwarning('Certificaatondertekening','Sla wijzigingen eerst op voordat u de PDF ondertekent.'); return
    if not signature_backend_available():
        messagebox.showwarning('Certificaatondertekening','Certificaatondertekening is niet beschikbaar in deze installatie: pyHanko ontbreekt. Er wordt geen handtekening gemaakt.'); return
    cert=filedialog.askopenfilename(title='Kies uw PFX/P12 certificaat',filetypes=[('PKCS#12','*.pfx *.p12')])
    if not cert: return
    password=simpledialog.askstring('PFX wachtwoord','Wachtwoord van het gekozen certificaat:',show='*',parent=app)
    if password is None: return
    out=filedialog.asksaveasfilename(title='Ondertekende PDF opslaan als nieuw bestand',defaultextension='.pdf',initialfile=os.path.splitext(os.path.basename(tab.path))[0]+'_ondertekend.pdf',filetypes=[('PDF','*.pdf')])
    if not out: password=None; return
    try:
        sign_pdf(tab.path,out,cert,password,modified=tab.modified)
        app.status.set('Ingebedde certificaathandtekening gemaakt: '+out)
        messagebox.showinfo('Certificaatondertekening','Handtekening gemaakt en integriteit gecontroleerd. Certificaatvertrouwen is niet vastgesteld; geen gekwalificeerde/TSA/LTV-status.')
    except Exception as exc:
        messagebox.showerror('Certificaatondertekening',str(exc))
    finally:
        password=None

def verify_signed_pdf(app):
    path=filedialog.askopenfilename(title='PDF offline controleren',filetypes=[('PDF','*.pdf')])
    if not path: return
    try:
        results=inspect_signatures(path)
        text='Geen ingebedde handtekeningstructuur aangetroffen. Er is geen cryptografische verificatie uitgevoerd.' if not results else '\n\n'.join(
            f'{r.field_name}\nIntegriteit: {r.integrity}\nVertrouwen: {r.trust}\nLatere wijzigingen: {"niet cryptografisch vastgesteld" if r.integrity=="unknown" else "ja / niet uitgesloten" if r.modified_after_signing else "nee"}\n{r.detail}' for r in results)
        messagebox.showinfo('Offline handtekeningcontrole',text)
        app.status.set('Offline handtekeningcontrole uitgevoerd')
    except Exception as exc:
        messagebox.showerror('Offline handtekeningcontrole',str(exc))
