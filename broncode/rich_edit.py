"""Conservative word-aligned replacement of mixed-style selections."""
import fitz
from page_text import _groups,page_text
from text_style import resolve_font,attach_font
from edit_safety import ensure_text_redaction_safe

def replace_mixed(doc,number,rect,replacement):
    page=doc[number];groups=_groups(page,rect);words=replacement.split()
    if groups is None or not groups:raise ValueError('Deze tekstrichting wordt nog niet ondersteund.')
    tokens=[token for group in groups for token in group]
    if len(tokens)!=len(page_text(page,rect).split()):raise ValueError('Een woord bevat meerdere stijlen. Selecteer de stijlfragmenten afzonderlijk.')
    if len(words)!=len(tokens):raise ValueError('Bij gemengde tekststijlen moet het aantal woorden gelijk blijven. Bewerk de verschillende stijlfragmenten afzonderlijk voor langere alinea’s.')
    prepared=[]
    for token,new in zip(tokens,words):
        font,name,buffer=resolve_font(page,token['font'],new);size=None
        for scale in (1,.95,.90,.85,.80):
            if font.text_length(new,fontsize=token['size']*scale)<=token['rect'].width+.1:size=token['size']*scale;break
        if size is None:raise ValueError('Een nieuw woord past niet op zijn oorspronkelijke positie. Kies kortere tekst of bewerk één stijlfragment.')
        prepared.append((token,new,name,buffer,size))
    ensure_text_redaction_safe(page,[v[0]['rect'] for v in prepared],rect)
    for token,_,_,_,_ in prepared:page.add_redact_annot(token['rect'],fill=(1,1,1))
    page.apply_redactions(images=0,graphics=0)
    for token,new,name,buffer,size in prepared:
        attach_font(page,name,buffer);rgb=tuple(((token['color']>>n)&255)/255 for n in (16,8,0))
        page.insert_text(token['origin'],new,fontname=name,fontsize=size,color=rgb)
    return min(v[-1] for v in prepared)
