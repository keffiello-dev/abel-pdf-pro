"""Verschillen tussen de gewone uitgave en de uitgave voor de Microsoft Store."""
# SPDX-License-Identifier: AGPL-3.0-or-later
import os

STORE = False  # het bouwscript voor de Microsoft Store zet dit op True
if os.environ.get("ABEL_PDF_EDITION") == "store" and not getattr(__import__("sys"), "frozen", False):
    STORE = True

PRIVACY_URL = "https://abeltjoelker.nl/abelpdf/privacy.html"
SOURCE_URL = "https://abeltjoelker.nl/abelpdf/"
LICENCE_TEXT = (
    "ABEL PDF Pro is vrije software onder de GNU Affero General Public License, versie 3 of later (AGPL-3.0).\n\n"
    "Je mag het programma gebruiken, bekijken, aanpassen en doorgeven onder de voorwaarden van die licentie. "
    "Er wordt geen garantie gegeven.\n\n"
    "Het programma gebruikt onder meer PyMuPDF en MuPDF (Artifex Software, AGPL-3.0), Tesseract OCR (Apache-2.0), "
    "Leptonica (BSD) en Pillow (HPND). De volledige licentieteksten en de broncode staan in de map van het programma.")


def config_dir():
    """De Store-uitgave houdt eigen instellingen, los van een gewone installatie op dezelfde pc."""
    if STORE:
        base = os.environ.get("LOCALAPPDATA") or os.path.join(os.path.expanduser("~"), "AppData", "Local")
        return os.path.join(base, "ABEL PDF Pro Store")
    return os.path.join(os.path.expanduser("~"), "AppData", "Roaming", "ABEL PDF Pro")


def missing_ocr():
    if STORE:
        return "De tekstherkenning is niet gevonden. Herstel ABEL PDF Pro via Instellingen > Apps > Geïnstalleerde apps > ABEL PDF Pro > Geavanceerde opties > Herstellen."
    return "Tesseract OCR is niet gevonden. Start INSTALLEER_OCR.cmd in de programmamap en herstart ABEL PDF Pro."


def open_url(url):
    if os.name == "nt":
        os.startfile(url)
        return True
    import webbrowser
    return webbrowser.open(url)


def program_folder(name):
    """Licenties en broncode staan naast het programma; None als ze er niet zijn."""
    import sys
    base = os.path.dirname(sys.executable) if getattr(sys, "frozen", False) else os.path.dirname(os.path.abspath(__file__))
    path = os.path.join(base, name)
    return path if os.path.exists(path) else None


def show_licence(app):
    import tkinter as tk
    from tkinter import ttk
    win = tk.Toplevel(app)
    win.title("Licentie en broncode")
    win.geometry("720x560")
    win.minsize(520, 360)
    win.transient(app)
    bar = ttk.Frame(win, padding=(14, 10))
    bar.pack(side="bottom", fill="x")
    ttk.Button(bar, text="Sluiten", command=win.destroy).pack(side="right")
    ttk.Button(bar, text="Broncode op internet", command=lambda: open_url(SOURCE_URL)).pack(side="left")
    box = tk.Text(win, wrap="word", font=("Segoe UI", 10), padx=16, pady=14, relief="flat")
    scroll = ttk.Scrollbar(win, command=box.yview)
    box.configure(yscrollcommand=scroll.set)
    scroll.pack(side="right", fill="y")
    box.pack(side="left", fill="both", expand=True)
    box.insert("end", LICENCE_TEXT + f"\n\nBroncode: {SOURCE_URL}\n")
    full = program_folder("LICENSE.txt")
    if full:
        try:
            with open(full, encoding="utf-8") as stream:
                box.insert("end", "\n" + "=" * 60 + "\n\n" + stream.read())
        except OSError:
            pass
    box.configure(state="disabled")
    win.bind("<Escape>", lambda _event: win.destroy())
    return win
