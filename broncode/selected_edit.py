"""Replace one selection while retaining its original uniform text style."""
import fitz
from text_style import inspect_selection,resolve_font,attach_font
from edit_safety import ensure_text_redaction_safe

def replace_selected_text(doc,page_number,selection,replacement):
    page=doc[page_number];bounds=page.rect*page.derotation_matrix;rect=fitz.Rect(selection)&bounds
    if rect.is_empty or rect.width<2 or rect.height<2:raise ValueError('Selecteer eerst een tekstfragment met de muis.')
    if not page.get_textbox(rect).strip():raise ValueError('Deze selectie bevat geen bewerkbare PDF-tekst. Gebruik OCR bij een scan.')
    if not replacement.strip():
        ensure_text_redaction_safe(page,[rect],rect)
        page.add_redact_annot(rect,fill=(1,1,1));page.apply_redactions(images=0,graphics=0);return None
    try:style=inspect_selection(page,rect)
    except ValueError as error:
        if 'verschillende lettertypen' not in str(error):raise
        from rich_edit import replace_mixed
        return replace_mixed(doc,page_number,rect,replacement)
    font,name,buffer=resolve_font(page,style['font'],replacement)
    single=style['lines']==1 and '\n' not in replacement
    box=fitz.Rect(rect.x0,rect.y0-1,rect.x1+1,rect.y1+3)&bounds
    minimum=min(style['size'],max(6,style['size']*.70))
    sizes=[style['size']]+[style['size']*(1-n*.05) for n in range(1,7) if style['size']*(1-n*.05)>=minimum-.001]
    size=None
    for candidate in sizes:
        if single:
            if font.text_length(replacement,fontsize=candidate)<=rect.x1-style['origin'][0]+.1:size=candidate;break
        else:
            probe=fitz.open()
            try:
                p=probe.new_page(width=bounds.width,height=bounds.height);attach_font(p,name,buffer)
                if p.insert_textbox(box,replacement,fontsize=candidate,fontname=name,color=style['color'])>=0:size=candidate;break
            finally:probe.close()
    if size is None:raise ValueError('De nieuwe tekst past niet in de selectie. Kies kortere tekst of gebruik een tekstvak.')
    ensure_text_redaction_safe(page,[rect],rect)
    page.add_redact_annot(rect,fill=(1,1,1));page.apply_redactions(images=0,graphics=0)
    attach_font(page,name,buffer)
    if single:page.insert_text(style['origin'],replacement,fontsize=size,fontname=name,color=style['color'])
    elif page.insert_textbox(box,replacement,fontsize=size,fontname=name,color=style['color'])<0:raise RuntimeError('De nieuwe tekst kon niet worden geplaatst.')
    return size
