"""Controleerbare kantoorbewerkingen, los van de vensterinterface."""

import os
import re
import tempfile
import subprocess
import shutil
import hashlib
import xml.etree.ElementTree as ET
from pathlib import Path

import fitz


def save_verified_version(doc, original, verifier=None):
    original = Path(original)
    number = 1
    while True:
        output = original.with_name(f"{original.stem}_bewerkt_v{number}{original.suffix}")
        if not output.exists():
            break
        number += 1
    fd, temp = tempfile.mkstemp(prefix=".abel-", suffix=".pdf", dir=original.parent)
    os.close(fd)
    try:
        doc.save(temp, garbage=4, deflate=True)
        with fitz.open(temp) as check:
            if len(check) != len(doc):
                raise RuntimeError("De opgeslagen PDF heeft een andere paginatelling.")
            for page in check:
                page.get_text("text")
        if verifier is not None and not verifier(temp).get("verified", False):
            raise RuntimeError("Controle van de nieuwe PDF is mislukt. Er is geen uitvoerbestand gepubliceerd.")
        # Windows rename fails if another writer created this name in the meantime.
        os.rename(temp, output)
        return output
    finally:
        if os.path.exists(temp):
            os.unlink(temp)


def redact_area(doc, page_number, area):
    page = doc[page_number]
    rect = fitz.Rect(area) & (page.rect * page.derotation_matrix)
    if rect.is_empty or rect.width < 2 or rect.height < 2:
        raise ValueError("Selecteer eerst een gebied binnen de PDF-pagina.")
    for widget in list(page.widgets() or []):
        if widget.rect.intersects(rect):page.delete_widget(widget)
    for annotation in list(page.annots() or []):
        if annotation.rect.intersects(rect):page.delete_annot(annotation)
    page.add_redact_annot(rect, fill=(0, 0, 0))
    # Ook pixels en vectoren onder de selectie daadwerkelijk verwijderen.
    page.apply_redactions(images=2, graphics=2)


def count_text_matches(doc, term):
    """Aantal selecteerbare zoektreffers per pagina; scans zonder OCR tellen niet mee."""
    if not term or not term.strip():
        raise ValueError("Vul eerst tekst in om te zoeken.")
    if len(term.strip()) < 3:
        raise ValueError("Gebruik minimaal drie tekens voor een veilige zoekactie.")
    result = {}
    for i, page in enumerate(doc):
        count = len(page.search_for(term.strip()))
        if count:
            result[i + 1] = count
    return result


def create_private_copy(doc, original, term):
    """Verwijder alle vindbare tekstreffers en verborgen extra gegevens in een nieuwe PDF."""
    terms = [term] if isinstance(term, str) else list(term)
    terms = [value.strip() for value in terms if isinstance(value, str) and value.strip()]
    terms = list(dict((value.casefold(), value) for value in terms).values())
    if not terms or len(terms) > 20:
        raise ValueError("Geef één tot twintig zoektermen op.")
    matches_by_term = []
    for index, value in enumerate(terms, 1):
        matches = count_text_matches(doc, value)
        if not matches:
            raise ValueError(f"Zoekterm {index} is niet gevonden in selecteerbare tekst. Controleer de spelling en voer eerst OCR uit voor scans.")
        matches_by_term.append(matches)
    attachments = doc.embfile_count()
    scanned = [i + 1 for i, page in enumerate(doc)
               if not page.get_text().strip() and page.get_images(full=True)]
    if scanned:
        raise ValueError("Scanpagina's zonder tekstlaag gevonden op pagina(s) " +
                         ", ".join(map(str, scanned)) + ". Voer eerst OCR uit en controleer de herkende tekst.")
    candidate = fitz.open(stream=doc.tobytes(garbage=0, deflate=False, no_new_id=True), filetype="pdf")
    try:
        for page in candidate:
            rectangles = [rect for value in terms for rect in page.search_for(value)]
            if rectangles:
                for rect in rectangles:redact_area(candidate,page.number,rect)
        candidate.scrub()

        def verify(path):
            with fitz.open(path) as check:
                fields = ("title", "author", "subject", "keywords", "creator")
                verified = (len(check) == len(doc) and
                            not any(page.search_for(value) for value in terms for page in check) and
                            check.embfile_count() == 0 and
                            not any(check.metadata.get(field) for field in fields))
                return {"verified": verified}

        output = save_verified_version(candidate, original, verifier=verify)
        return output, {"hits": sum(sum(matches.values()) for matches in matches_by_term),
                        "pages": sorted({page for matches in matches_by_term for page in matches}),
                        "term_counts": [sum(matches.values()) for matches in matches_by_term],
                        "attachments_removed": attachments, "pages_without_text": scanned,
                        "sha256": hashlib.sha256(Path(output).read_bytes()).hexdigest()}
    finally:
        candidate.close()


def verify_redaction_file(path, page_number, area, expected_text=""):
    """Heropen de uitvoer en controleer tekst plus zwarte pixels in de selectie."""
    with fitz.open(path) as doc:
        page = doc[page_number]
        rect = fitz.Rect(area) & (page.rect * page.derotation_matrix)
        text = page.get_textbox(rect).strip()
        hidden = any(w.rect.intersects(rect) for w in page.widgets() or []) or any(a.rect.intersects(rect) for a in page.annots() or [])
        pix = page.get_pixmap(matrix=fitz.Matrix(2, 2), clip=rect * page.rotation_matrix, alpha=False)
        if pix.width < 3 or pix.height < 3:
            raise ValueError("Het controlegebied is te klein.")
        x0, x1 = pix.width // 4, max(pix.width // 4 + 1, pix.width * 3 // 4)
        y0, y1 = pix.height // 4, max(pix.height // 4 + 1, pix.height * 3 // 4)
        black = True
        for y in range(y0, y1):
            for x in range(x0, x1):
                offset = (y * pix.width + x) * pix.n
                if max(pix.samples[offset:offset+3]) > 40:
                    black = False
                    break
            if not black:
                break
    digest = hashlib.sha256(Path(path).read_bytes()).hexdigest()
    return {"verified": not text and black and not hidden, "page": page_number+1, "sha256": digest,
            "text_remaining": bool(text), "black_area": black, "overlapping_objects":bool(hidden)}


def ocr_page_quality(text):
    """Eenvoudige triage; OK betekent alleen dat er voldoende tekst is gevonden."""
    return "OK" if len(text.strip()) >= 20 else "CONTROLEREN"


def discover_pdfa_tools(search_roots=None):
    """Zoek bestaande lokale installaties; installeer of download niets."""
    roots = list(search_roots) if search_roots is not None else [
        Path(p) for p in (os.environ.get("ProgramFiles"), os.environ.get("ProgramFiles(x86)"),
                          os.environ.get("LOCALAPPDATA"), os.environ.get("SystemRoot")) if p]
    use_path = search_roots is None
    result = {"ghostscript": (shutil.which("gswin64c") or shutil.which("gs") or "") if use_path else "",
              "verapdf": (shutil.which("verapdf.bat") or shutil.which("verapdf") or "") if use_path else "",
              "icc_profile": ""}
    patterns = {"ghostscript": ("gs/gs*/bin/gswin64c.exe",),
                "verapdf": ("veraPDF*/bin/verapdf.bat", "veraPDF*/verapdf.bat", "verapdf*/verapdf.bat"),
                "icc_profile": ("System32/spool/drivers/color/sRGB Color Space Profile.icm", "color/sRGB.icc")}
    for root in roots:
        for key, globs in patterns.items():
            if result[key]:
                continue
            for pattern in globs:
                match = next((p for p in root.glob(pattern) if p.is_file()), None)
                if match:
                    result[key] = str(match)
                    break
    return result


def validate_pdfa_report(xml_text):
    try:
        root = ET.fromstring(xml_text)
        for element in root.iter():
            if element.tag.rsplit("}", 1)[-1] == "validationReport":
                return element.attrib.get("isCompliant", "").lower() == "true"
    except ET.ParseError:
        return False
    return False


def create_validated_pdfa(source, output, ghostscript, verapdf, icc_profile):
    """Maak PDF/A-2b; publiceer alleen een door veraPDF geslaagd bestand."""
    source, output = Path(source), Path(output)
    ghostscript, verapdf, icc_profile = map(Path, (ghostscript, verapdf, icc_profile))
    template = ghostscript.parent.parent / "lib" / "PDFA_def.ps"
    for required in (source, ghostscript, verapdf, icc_profile, template):
        if not required.is_file():
            raise FileNotFoundError(f"Benodigd bestand ontbreekt: {required}")
    with tempfile.TemporaryDirectory(prefix="abel-pdfa-") as td:
        definition = Path(td) / "PDFA_def.ps"
        candidate = Path(td) / "candidate.pdf"
        text = template.read_text(encoding="latin1")
        profile_ps = str(icc_profile.resolve()).replace("\\", "/").replace("(", "\\(").replace(")", "\\)")
        text, count = re.subn(r"/ICCProfile\s*\([^\n]*\)", lambda _: f"/ICCProfile ({profile_ps})", text, count=1)
        if count != 1:
            raise RuntimeError("Ghostscript PDF/A-definitie heeft een onbekend formaat.")
        definition.write_text(text, encoding="latin1")
        gs = subprocess.run([str(ghostscript), "-dPDFA=2", "-dPDFACompatibilityPolicy=2", "-dBATCH", "-dNOPAUSE",
                             "-sColorConversionStrategy=RGB", "-sDEVICE=pdfwrite", f"--permit-file-read={icc_profile}",
                             f"-sOutputFile={candidate}", str(definition), str(source)],
                            capture_output=True, text=True, timeout=300)
        if gs.returncode or not candidate.exists():
            raise RuntimeError("Ghostscript PDF/A-conversie mislukt: " + (gs.stderr or gs.stdout)[-1000:])
        validator = subprocess.run([str(verapdf), "-f", "2b", str(candidate)], capture_output=True, text=True, timeout=300)
        if validator.returncode or not validate_pdfa_report(validator.stdout):
            raise RuntimeError("PDF/A-2b-validatie mislukt; er is geen archiefbestand opgeslagen. " + validator.stdout[-1000:])
        with fitz.open(candidate) as check:
            with fitz.open(source) as original:
                if len(check) != len(original):
                    raise RuntimeError("PDF/A-uitvoer heeft een andere paginatelling.")
        if output.exists():
            raise FileExistsError(f"Archiefbestand bestaat al: {output}")
        shutil.copy2(candidate, output)
    return output
