# ABEL PDF Pro 5.6.1

PDF-programma voor Windows: lezen, bewerken, samenvoegen, formulieren invullen en scans doorzoekbaar maken.

Copyright (C) 2026 Abel Tjoelker (Abel Software). Vrije software onder de **GNU Affero General Public License v3 of later** (`LICENSE.txt`), zonder garantie. Onderdelen van anderen: `THIRD-PARTY-NOTICES.txt`.

## Starten vanuit de broncode (Windows, Python 3.12)

    py -3.12 -m pip install -r requirements.txt
    py -3.12 app.py

Voor tekstherkenning is Tesseract OCR 5 met de talen `nld` en `eng` nodig, in `ocr\` naast `app.py` of gewoon geïnstalleerd.

## Bouwen

    py -3.12 -m pip install pyinstaller
    py -3.12 -m PyInstaller --windowed --name "ABEL PDF Pro" --icon abel_pdf_pro.ico --add-data "abel_pdf_pro.ico;." --add-data "abel_pdf_pro.png;." --add-data "ocr;ocr" app.py

De uitgave voor de Microsoft Store is dezelfde code met `STORE = True` in `edition.py`: eigen instellingenmap en aangepaste meldingen. `build_store.py` zet die code in een bestaand gebouwd programma; het MSIX-pakket wordt gemaakt met `AppxManifest.xml` en MakeAppx.

## Testen

    py -3.12 -m unittest discover -s tests

Vragen: info@abeltjoelker.nl
