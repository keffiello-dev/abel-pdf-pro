"""Refuse a text edit if its redaction would erase unselected glyphs."""
import fitz

def ensure_text_redaction_safe(page,rectangles,selection):
    selection=fitz.Rect(selection);rectangles=[fitz.Rect(r) for r in rectangles]
    for block in page.get_text('rawdict')['blocks']:
        for line in block.get('lines',[]):
            for span in line['spans']:
                for char in span['chars']:
                    if char['c'].isspace():continue
                    bounds=fitz.Rect(char['bbox']);center=(bounds.tl+bounds.br)/2
                    if not selection.contains(center) and any(r.intersects(bounds) for r in rectangles):
                        raise ValueError('De selectie overlapt tekst op een andere regel. Kies een ruimere selectie met die regel of een kleiner afzonderlijk tekstfragment.')
