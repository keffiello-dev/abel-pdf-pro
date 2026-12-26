"""Unicode OCR font with verified resource reuse in arbitrary input PDFs."""
import hashlib,uuid
import fitz

def ensure_font(page):
    font=fitz.Font('helv');data=font.buffer;name='ABELocr'+hashlib.sha256(data).hexdigest()[:16]
    resources={row[4]:row[0] for row in page.get_fonts(full=True)}
    if name in resources:
        try:
            if page.parent.extract_font(resources[name])[3]==data:return name,font
        except Exception:pass
        name='ABELocr'+uuid.uuid4().hex
    page.insert_font(fontname=name,fontbuffer=data)
    return name,font
