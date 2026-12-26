"""Conservative numbered-heading discovery and prevalidated renumbering."""
from collections import Counter
import re,fitz
from text_style import resolve_font,attach_font
from edit_safety import ensure_text_redaction_safe
from page_text import _groups,_text_map

def discover_headings(doc,start=1):
    if not isinstance(start,int) or not 1<=start<=9999:raise ValueError('Kies een beginnummer van 1 tot en met 9999.')
    sizes=Counter();raw=[]
    for page in doc:
        blocks=page.get_text('rawdict')['blocks']
        for b in blocks:
            for line in b.get('lines',[]):
                for span in line['spans']:sizes[round(span['size'],1)]+=len(span['chars'])
        groups=_groups(page)
        if groups is None:raw.append(blocks)
        else:
            raw.append([dict(lines=[dict(dir=(1,0),spans=group,spatial_text=_text_map(group)[0]) for group in groups])])
    threshold=max(14,sizes.most_common(1)[0][0]*1.3) if sizes else 14
    plan=[];last=None;mapping={}
    for i,blocks in enumerate(raw):
        for b in blocks:
            for line in b.get('lines',[]):
                chars=[c for span in line['spans'] for c in span['chars']];text=line.get('spatial_text',''.join(c['c'] for c in chars))
                match=re.match(r'^(\d+)\.\s',text)
                if not match or not line['spans'] or line['spans'][0]['size']<threshold:continue
                if abs(line['dir'][1])>.01 or line['dir'][0]<.99:raise ValueError('Een genummerde kop heeft een niet-ondersteunde tekstrichting.')
                old=int(match[1])
                if last is not None and old<last:raise ValueError('De kopnummering loopt terug. Controleer de hoofdstukken; automatisch hernummeren is hier niet betrouwbaar.')
                if old not in mapping:mapping[old]=start+len(mapping)
                new=mapping[old];last=old;digits=chars[:len(match[1])+1];rect=fitz.Rect(digits[0]['bbox'])
                prefix_styles=[];remaining=len(digits)
                for s in line['spans']:
                    if remaining<=0:break
                    prefix_styles.append((s['font'],s['size'],s['color']));remaining-=len(s['chars'])
                if len(set(prefix_styles))!=1:raise ValueError('Een kopnummer heeft verschillende tekststijlen. Pas dit nummer afzonderlijk aan.')
                for c in digits[1:]:rect|=fitz.Rect(c['bbox'])
                rect.x0+=.05;rect.x1-=.05;span=line['spans'][0]
                plan.append(dict(page=i,old=old,new=new,rect=tuple(rect),origin=digits[0]['origin'],font=span['font'],size=span['size'],color=span['color'],title=text.strip()))
    return plan

def renumber_headings(doc,plan):
    prepared=[]
    for item in plan:
        page=doc[item['page']];rect=fitz.Rect(item['rect']);old=page.get_textbox(fitz.Rect(rect.x0-1,rect.y0-1,rect.x1+1,rect.y1+1)).strip()
        if old!=str(item['old'])+'.':raise ValueError('Een kop is gewijzigd sinds het overzicht. Maak een nieuw overzicht.')
        text=str(item['new'])+'.';font,name,buffer=resolve_font(page,item['font'],text)
        if font.text_length(text,fontsize=item['size'])>rect.width+1:raise ValueError('Het nieuwe nummer past niet zonder omliggende tekst te raken. Kies een kleiner beginnummer.')
        ensure_text_redaction_safe(page,[rect],rect)
        prepared.append((item,name,buffer))
    pages={item['page'] for item,_,_ in prepared}
    for number in sorted(pages):
        page=doc[number];items=[v for v in prepared if v[0]['page']==number]
        for item,_,_ in items:page.add_redact_annot(item['rect'],fill=(1,1,1))
        page.apply_redactions(images=0,graphics=0)
        for item,name,buffer in items:
            attach_font(page,name,buffer);rgb=tuple(((item['color']>>n)&255)/255 for n in (16,8,0))
            page.insert_text(item['origin'],str(item['new'])+'.',fontsize=item['size'],fontname=name,color=rgb)
    return len(prepared)
