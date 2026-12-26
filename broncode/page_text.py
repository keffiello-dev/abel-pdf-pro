"""Spatial text reconstruction for copying/search across later edit streams."""
import re,statistics,fitz
from reading_order import order_words

def _tokens(page,clip=None):
    tokens=[]
    for block in page.get_text('rawdict')['blocks']:
        for line in block.get('lines',[]):
            if abs(line['dir'][1])>.01 or line['dir'][0]<.99:return None
            for span in line['spans']:
                chars=[]
                def flush():
                    if not chars:return
                    r=fitz.Rect(chars[0]['bbox'])
                    for c in chars[1:]:r|=fitz.Rect(c['bbox'])
                    if clip is None or fitz.Rect(clip).contains(fitz.Point((r.x0+r.x1)/2,(r.y0+r.y1)/2)):
                        tokens.append(dict(text=''.join(c['c'] for c in chars),chars=list(chars),rect=r,baseline=chars[0]['origin'][1],size=span['size'],font=span['font'],color=span['color'],origin=chars[0]['origin'],points=[r.tl,r.tr,r.br,r.bl]))
                    chars.clear()
                for c in span['chars']:
                    if clip is not None and not fitz.Rect(clip).contains(fitz.Point((c['bbox'][0]+c['bbox'][2])/2,(c['bbox'][1]+c['bbox'][3])/2)):flush()
                    elif c['c'].isspace():flush()
                    else:chars.append(c)
                flush()
    return tokens

def _groups(page,clip=None):
    tokens=_tokens(page,clip)
    if tokens is None:return None
    rows=[]
    for token in sorted(tokens,key=lambda w:(w['baseline'],w['rect'].x0)):
        if not rows or abs(rows[-1][0]['baseline']-token['baseline'])>max(.75,min(rows[-1][0]['size'],token['size'])*.15):rows.append([])
        rows[-1].append(token)
    segments=[]
    for row in rows:
        row.sort(key=lambda w:w['rect'].x0);parts=[]
        for token in row:
            if parts and token['rect'].x0-parts[-1]['rect'].x1>max(18,min(token['size'],parts[-1]['size'])*2):
                segments.append(parts);parts=[]
            parts.append(token)
        if parts:segments.append(parts)
    ordered=[]
    for group in segments:
        rect=fitz.Rect(group[0]['rect'])
        for item in group[1:]:rect|=item['rect']
        ordered.append(dict(text=' '.join(w['text'] for w in group),points=[rect.tl,rect.tr,rect.br,rect.bl],group=group))
    width=(page.rect*page.derotation_matrix).width
    # Column heuristic needs several words. Use tokens for ordering, then follow
    # each segment only once, keeping individual rows together.
    token_order=order_words([w for group in segments for w in group],width)
    memberships={id(token):i for i,group in enumerate(segments) for token in group};seen=set();result=[]
    for token in token_order:
        index=memberships[id(token)]
        if index not in seen:seen.add(index);result.append(segments[index])
    return result

def _text_map(group):
    text='';ranges=[];previous=None
    for token in group:
        if previous is not None:
            gap=token['rect'].x0-previous['rect'].x1
            if gap>max(.3,min(token['size'],previous['size'])*.08):text+=' '
        for char in token['chars']:
            start=len(text);text+=char['c'];ranges.append((start,len(text),fitz.Rect(char['bbox'])))
        previous=token
    return text,ranges

def page_text(page,clip=None):
    groups=_groups(page,clip)
    if groups is None:return page.get_textbox(fitz.Rect(clip)) if clip is not None else page.get_text('text')
    return '\n'.join(_text_map(group)[0] for group in groups)+('\n' if groups else '')

def search_page(page,term,whole_word=False):
    query=' '.join(term.split()).casefold()
    if not query:return []
    groups=_groups(page)
    if groups is None:return [] if whole_word else page.search_for(term)
    chunks=[];last=None
    for group in groups:
        text,ranges=_text_map(group);box=fitz.Rect(group[0]['rect'])
        for token in group[1:]:box|=token['rect']
        continuation=last is not None and 0<group[0]['baseline']-last[0]<=max(group[0]['size'],last[2])*2.5 and min(box.x1,last[1].x1)>max(box.x0,last[1].x0)
        if continuation:
            old,old_ranges=chunks[-1];offset=len(old)+1;chunks[-1]=(old+' '+text,old_ranges+[(a+offset,b+offset,r) for a,b,r in ranges])
        else:chunks.append((text,ranges))
        last=(group[0]['baseline'],box,group[0]['size'])
    hits=[]
    for text,ranges in chunks:
        folded='';mapping=[]
        for index,c in enumerate(text):value=c.casefold();folded+=value;mapping.extend([index]*len(value))
        start=0
        while True:
            position=folded.find(query,start)
            if position<0:break
            end=position+len(query)
            if whole_word and ((position>0 and (folded[position-1].isalnum() or folded[position-1]=='_')) or (end<len(folded) and (folded[end].isalnum() or folded[end]=='_')) or (query[-1].isdigit() and re.match(r'\.\d',folded[end:]))):
                start=end;continue
            a=mapping[position];b=mapping[position+len(query)-1]+1;rect=None
            for left,right,box in ranges:
                if right>a and left<b:rect=fitz.Rect(box) if rect is None else rect|box
            if rect is not None:hits.append(rect)
            start=position+max(1,len(query))
    if not hits and ' ' not in query and not whole_word:return page.search_for(term)
    return hits
