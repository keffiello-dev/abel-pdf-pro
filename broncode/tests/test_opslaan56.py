"""Opslaan mag niets weggooien en vraagt alleen om bevestiging bij echt ondertekende PDF's."""
import os, sys, tempfile, unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("ABEL_PDF_EDITION", "store"); os.environ["LOCALAPPDATA"] = tempfile.mkdtemp()
import fitz, app, full_save

def make(path, password=None):
    d = fitz.open()
    for i in range(4): d.new_page().insert_text((50, 100), f"Hoofdstuk {i+1}")
    d.set_toc([[1, "Een", 1], [2, "Twee", 2], [1, "Drie", 3]])
    d[0].insert_link({"kind": fitz.LINK_GOTO, "from": fitz.Rect(50, 80, 200, 110), "page": 2, "to": fitz.Point(0, 0)})
    w = fitz.Widget(); w.field_name = "naam"; w.field_type = fitz.PDF_WIDGET_TYPE_TEXT; w.field_value = "Jan"; w.rect = fitz.Rect(50, 300, 200, 330); d[1].add_widget(w)
    d[2].add_text_annot((50, 50), "notitie"); d.embfile_add("bijlage.txt", b"inhoud")
    d.set_page_labels([{"startpage": 0, "prefix": "A-", "style": "D", "firstpagenum": 1}]); d.set_metadata({"title": "Titel"})
    d.save(path, **(dict(encryption=fitz.PDF_ENCRYPT_AES_256, owner_pw=password, user_pw=password) if password else {})); d.close()

def info(path, password=None):
    with fitz.open(path) as x:
        if password: assert x.needs_pass and x.authenticate(password)
        return dict(toc=x.get_toc(), links=[(l["kind"], l.get("page")) for l in x[0].get_links()], velden=[(w.field_name, w.field_value) for p in x for w in p.widgets()],
                    notities=sum(len(list(p.annots())) for p in x), bijlagen=x.embfile_names(), inhoud=x.embfile_get(0), labels=x.get_page_labels(), titel=x.metadata["title"], paginas=len(x))

class Opslaan(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        app.App.first_run_pdf_association = lambda s: None
        cls.root = app.App(); cls.root.update()
    @classmethod
    def tearDownClass(cls): cls.root.destroy()
    def setUp(self):
        self.folder = tempfile.mkdtemp(); self.path = os.path.join(self.folder, "stuk.pdf")
        self.ask = patch("app.messagebox.askyesno", return_value=True).start(); self.err = patch("app.messagebox.showerror").start()
        patch("app.messagebox.showinfo").start(); self.addCleanup(patch.stopall)
    def open(self, password=None):
        make(self.path, password); self.before = info(self.path, password)
        with patch("app.simpledialog.askstring", return_value=password): t = self.root.load_pdf(self.path)
        self.assertIsNotNone(t, self.err.call_args); return t
    def edit(self, t): t.doc[3].insert_text((50, 300), "nieuw"); t.mark_modified()
    def leftovers(self): return [n for n in os.listdir(self.folder) if n.startswith(".abel") or "abeltmp" in n]
    def check(self, path, password=None):
        self.assertFalse(self.err.called, self.err.call_args); self.assertEqual(info(path, password), self.before); self.assertEqual(self.leftovers(), [])
    def test_gewoon_opslaan(self):
        t = self.open(); self.edit(t); self.assertTrue(self.root.save()); self.check(self.path)
        self.assertFalse(self.ask.called); self.assertTrue(t.doc[3].search_for("nieuw"))
        self.edit(t); self.assertTrue(self.root.save()); self.check(self.path)          # nog een keer
    def test_opslaan_als_en_doorwerken(self):
        t = self.open(); self.edit(t); out = os.path.join(self.folder, "ander.pdf")
        with patch("app.filedialog.asksaveasfilename", return_value=out): self.assertTrue(self.root.save_as())
        self.check(out); self.check(self.path); self.edit(t); self.assertTrue(self.root.save()); self.check(out)
    def test_wachtwoord_blijft(self):
        t = self.open("geheim"); self.edit(t); self.assertTrue(self.root.save()); self.check(self.path, "geheim")
        self.edit(t); self.assertTrue(self.root.save()); self.check(self.path, "geheim"); self.assertTrue(t.doc[3].search_for("nieuw"))
    def test_wachtwoord_na_ongedaan_maken(self):
        t = self.open("geheim"); self.assertTrue(t.remember_before_edit()); self.edit(t); self.assertTrue(t.undo_edit())
        t.mark_modified(); self.assertTrue(self.root.save()); self.check(self.path, "geheim")
    def test_kopieen(self):
        self.open(); out = os.path.join(self.folder, "kopie.pdf")
        with patch("app.filedialog.asksaveasfilename", return_value=out):
            self.assertTrue(self.root.make_manual_backup()); self.check(out)
            with patch("app.simpledialog.askstring", return_value="pw"): self.root.save_encrypted()
        self.check(out, "pw")
    def test_herstelbestand(self):
        t = self.open(); self.edit(t); t.autosave_recovery(); self.check(t.recovery_path())
    def test_zwartgemaakt_is_echt_weg(self):
        from office_tools import redact_area
        t = self.open(); redact_area(t.doc, 0, fitz.Rect(40, 80, 220, 115)); t.mark_modified(); self.assertTrue(self.root.save())
        with fitz.open(self.path) as c:
            self.assertFalse(c[0].search_for("Hoofdstuk")); self.assertFalse(any(b"Hoofdstuk 1" in (c.xref_stream(x) or b"") for x in range(1, c.xref_length()) if c.xref_is_stream(x)))
    def test_alleen_echte_handtekening_waarschuwt(self):
        t = self.open()
        with patch.object(type(t.doc), "get_sigflags", return_value=3): self.assertTrue(self.root._document_has_digital_signatures(t.doc))
        for flag in (-1, 0):
            with patch.object(type(t.doc), "get_sigflags", return_value=flag): self.assertFalse(self.root._document_has_digital_signatures(t.doc))
    def test_mislukte_opslag_laat_origineel_staan(self):
        t = self.open(); self.edit(t); was = Path(self.path).read_bytes()
        with patch("app.full_save.write", side_effect=OSError("schijf vol")): self.assertFalse(self.root.save())
        self.assertEqual(Path(self.path).read_bytes(), was)
if __name__ == "__main__": unittest.main()
