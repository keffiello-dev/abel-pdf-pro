"""Resolve original PDF text styles with verified font glyph coverage."""
from pathlib import Path
import hashlib,os,fitz

def inspect_selection(page,rect):
    lines=[];styles=[]
    for block in page.get_text('rawdict')['blocks']:
        for line in block.get('lines',[]):
            parts=[]
            for span in line['spans']:
                chars=[c for c in span['chars'] if rect.contains(fitz.Point((c['bbox'][0]+c['bbox'][2])/2,(c['bbox'][1]+c['bbox'][3])/2))]
                if chars:parts.extend(chars);styles.append((span['font'],round(span['size'],3),span['color']))
            if parts:lines.append((line,parts))
    if not lines:raise ValueError('Geen bewerkbare tekst in de selectie.')
    if any(abs(line['dir'][1])>.01 or line['dir'][0]<.99 for line,_ in lines):raise ValueError('Gedraaide tekstregels worden nog niet ondersteund. Draaien van de hele pagina is wel mogelijk.')
    if len(set(styles))!=1:raise ValueError('De selectie bevat verschillende lettertypen, groottes of kleuren. Selecteer één tekststijl tegelijk.')
    font,size,color=styles[0]
    first=next((c for c in lines[0][1] if c['c'].strip()),lines[0][1][0])
    return dict(font=font,size=size,color=tuple(((color>>n)&255)/255 for n in (16,8,0)),origin=first['origin'],lines=len(lines))

def resolve_font(page,name,text):
    if any(ord(c)>0xffff or 127<=ord(c)<=159 or (ord(c)<32 and c not in '\n\t') for c in text):raise ValueError('Deze tekst bevat tekens die niet betrouwbaar kunnen worden geplaatst.')
    needed={ord(c) for c in text if not c.isspace()};candidates=[]
    for item in page.get_fonts():
        if item[3].split('+')[-1]==name.split('+')[-1]:
            try:
                buffer=page.parent.extract_font(item[0])[3]
                if buffer:candidates.append(buffer)
            except Exception:pass
    lower=name.lower();bold='bold' in lower;italic='italic' in lower or 'oblique' in lower
    suffix='bi' if bold and italic else 'bd' if bold else 'i' if italic else ''
    if any(s in lower for s in ('times','nimbusroman')):file='times'+suffix+'.ttf';builtin='tibi' if bold and italic else 'tibo' if bold else 'tiit' if italic else 'tiro'
    elif any(s in lower for s in ('courier','nimbusmono')):file='cour'+suffix+'.ttf';builtin='cobi' if bold and italic else 'cobo' if bold else 'coit' if italic else 'cour'
    elif any(s in lower for s in ('arial','helvetica','nimbussans')):file='arial'+suffix+'.ttf';builtin='hebi' if bold and italic else 'hebo' if bold else 'heit' if italic else 'helv'
    else:file=None;builtin=None
    if name in {'Times-Roman','Times-Bold','Times-Italic','Times-BoldItalic','Helvetica','Helvetica-Bold','Helvetica-Oblique','Helvetica-BoldOblique','Courier','Courier-Bold','Courier-Oblique','Courier-BoldOblique'} and builtin and all(c<=255 and fitz.Font(fontname=builtin).has_glyph(c) for c in needed):
        return fitz.Font(fontname=builtin),builtin,None
    fonts=Path(os.environ.get('WINDIR','C:/Windows'))/'Fonts'
    if file and (fonts/file).is_file():candidates.append((fonts/file).read_bytes())
    for buffer in candidates:
        try:
            font=fitz.Font(fontbuffer=buffer)
            if all(font.has_glyph(c) for c in needed):return font,'ABELStyle'+hashlib.sha256(buffer).hexdigest()[:12],buffer
        except Exception:pass
    if builtin and all(c<=255 and fitz.Font(fontname=builtin).has_glyph(c) for c in needed):return fitz.Font(fontname=builtin),builtin,None
    raise ValueError('Het oorspronkelijke lettertype kan de nieuwe tekst niet betrouwbaar weergeven. Kies andere tekst of een apart tekstvak.')

def attach_font(page,name,buffer):
    if buffer:page.insert_font(fontname=name,fontbuffer=buffer)
