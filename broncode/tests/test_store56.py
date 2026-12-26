"""Uitgave voor de Microsoft Store: instellingenmap, menu's, licentievenster en meldingen."""
import os, sys, tempfile, time, unittest
from pathlib import Path
from unittest.mock import patch
os.environ["ABEL_PDF_EDITION"] = "store"
_home = tempfile.mkdtemp(); os.environ["LOCALAPPDATA"] = _home
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import fitz, edition, app

def labels(menu, seen=None):
    out = []
    for i in range((menu.index("end") or 0) + 1):
        kind = menu.type(i)
        if kind in ("command", "cascade"): out.append(menu.entrycget(i, "label"))
        if kind == "cascade": out += labels(menu.nametowidget(menu.entrycget(i, "menu")))
    return out

class Store(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        app.App.first_run_pdf_association = lambda self: None
        cls.root = app.App(); cls.root.update()
        cls.labels = labels(cls.root.nametowidget(cls.root.cget("menu")))
    @classmethod
    def tearDownClass(cls): cls.root.destroy()
    def test_eigen_map(self):
        self.assertTrue(edition.STORE); self.assertEqual(app.CONFIG_DIR, os.path.join(_home, "ABEL PDF Pro Store"))
        self.assertTrue(app.LOG_FILE.startswith(app.CONFIG_DIR) and app.RECOVERY_DIR.startswith(app.CONFIG_DIR))
        app.save_settings({"recent": ["x"]}); self.assertEqual(app.load_settings()["recent"], ["x"])
    def test_menu(self):
        for name in ("Licentie en broncode...", "Privacyverklaring", "Over"): self.assertIn(name, self.labels)
        self.assertFalse([n for n in self.labels if "nog niet beschikbaar" in n])
    def test_licentie(self):
        w = edition.show_licence(self.root); w.update()
        text = [c for c in w.winfo_children() if c.winfo_class() == "Text"][0].get("1.0", "end")
        for part in ("AGPL-3.0", "PyMuPDF", "Tesseract", edition.SOURCE_URL, "GNU AFFERO GENERAL PUBLIC LICENSE"): self.assertIn(part, text)
        w.destroy()
    def test_links(self):
        with patch("os.startfile" if os.name == 'nt' else "webbrowser.open", return_value=True) as o:
            edition.open_url(edition.PRIVACY_URL); o.assert_called_once_with("https://abeltjoelker.nl/abelpdf/privacy.html")
    def test_geen_cmd_in_meldingen(self):
        self.assertNotIn(".cmd", edition.missing_ocr())
        with patch.object(self.root, "_tesseract_path", return_value=None), patch("app.messagebox.showwarning") as w, patch("app.messagebox.showinfo") as i:
            self.root.ocr_status(); self.root.office_prerequisites()
            said = " ".join(str(c) for c in w.call_args_list + i.call_args_list)
        self.assertTrue(said); self.assertNotIn(".cmd", said)
        with patch.object(self.root, "_tesseract_path", return_value=None), self.assertRaises(RuntimeError) as e: self.root._ensure_ocr()
        self.assertNotIn(".cmd", str(e.exception))
    def test_pdf_openen_bewerken_opslaan(self):
        path = os.path.join(_home, "brief met spatie é.pdf"); d = fitz.open(); d.new_page().insert_text((50, 100), "Factuur 2026"); d.save(path); d.close()
        t = self.root.load_pdf(path); end = time.monotonic() + 15
        while 0 not in t._photos and time.monotonic() < end: self.root.update(); time.sleep(.01)
        self.assertIn(0, t._photos)
        t.doc[0].insert_text((50, 200), "Betaald"); t.mark_modified(); self.root.save()
        with fitz.open(path) as c: self.assertTrue(c[0].search_for("Betaald") and c[0].search_for("Factuur"))
        t.cleanup()

class Gewoon(unittest.TestCase):
    def test_gewone_uitgave_ongewijzigd(self):
        with patch.object(edition, "STORE", False):
            self.assertTrue(edition.config_dir().endswith(os.path.join("AppData", "Roaming", "ABEL PDF Pro")))
            self.assertIn("INSTALLEER_OCR.cmd", edition.missing_ocr())
if __name__ == "__main__": unittest.main()
