"""Editable invisible OCR streams. No duplicate text or references survive redaction."""
import json,re,uuid,hashlib,math
import fitz

KEY='ABEL_OCR_WORD'

def track_word(page,word,stream):
    record={'schema':1,'id':uuid.uuid4().hex,'confidence':word['confidence'],
        'points':[[p.x,p.y] for p in word['points']], 'cropbox':list(page.cropbox),
        'mediabox':list(page.mediabox),'stream_sha256':hashlib.sha256(page.parent.xref_stream(stream)).hexdigest(),'corrected':False}
    page.parent.xref_set_key(stream,KEY,fitz.get_pdf_str(json.dumps(record)))
    return record['id']

def list_words(page):
    doc=page.parent;result=[];contents=page.get_contents();clone=None
    try:
        for index,stream in enumerate(contents):
            kind,value=doc.xref_get_key(stream,KEY)
            if kind=='null':continue
            try:
                if kind!='string':raise ValueError()
                record=json.loads(value)
                if record['schema']!=1 or len(record['points'])!=4:raise ValueError()
                if not all(len(p)==2 and all(math.isfinite(float(v)) for v in p) for p in record['points']):raise ValueError()
                if list(page.mediabox)!=record['mediabox']:raise ValueError()
                dx=record['cropbox'][0]-page.cropbox.x0;dy=record['cropbox'][1]-page.cropbox.y0
                points=[[p[0]+dx,p[1]+dy] for p in record['points']]
            except (ValueError,KeyError,TypeError,json.JSONDecodeError):
                raise ValueError('OCR-woordgegevens zijn beschadigd of de pagina-afmetingen zijn gewijzigd.')
            if clone is None:
                clone=fitz.open();clone.insert_pdf(doc,from_page=page.number,to_page=page.number,links=False,annots=False,widgets=False)
                copied=clone[0].get_contents()
                if len(copied)!=len(contents):raise ValueError('OCR-tekststromen konden niet veilig worden gelezen.')
            clone[0].set_contents(copied[index])
            text=clone[0].get_text('text').strip()
            result.append({**record,'points':points,'cropbox':list(page.cropbox),'text':text,'stream_xref':stream})
    finally:
        if clone:clone.close()
    return result

def correct_word(page,word_id,text,validate_only=False,_item=None):
    text=text.strip()
    if not text or len(text)>120 or '\n' in text or '\r' in text:raise ValueError('Vul een woord of korte tekst in, maximaal 120 tekens.')
    font=fitz.Font('helv')
    if any(not font.has_glyph(ord(char)) for char in text):raise ValueError('Deze correctie bevat tekens die niet door de OCR-letterlaag worden ondersteund.')
    item=_item or next((w for w in list_words(page) if w['id']==word_id),None)
    if item is None:raise ValueError('Dit woord heeft geen veilige ABEL OCR-koppeling. Maak eerst een nieuwe doorzoekbare PDF met versie 5.3.')
    doc=page.parent;stream=item['stream_xref'];contents=page.get_contents();original=doc.xref_stream(stream)
    if hashlib.sha256(original).hexdigest()!=item['stream_sha256'] or not re.search(rb'\b3\s+Tr\b',original):
        raise ValueError('De tekstlaag is door een ander programma gewijzigd. Maak opnieuw een doorzoekbare PDF voordat je dit woord corrigeert.')
    p0,p1,p2,p3=[fitz.Point(*p) for p in item['points']];width=abs(p1-p0);height=abs(p3-p0)
    if width<=0 or height<=0:raise ValueError('Dit OCR-woord heeft geen geldige positie.')
    size=min(max(1,height*.9),width/max(.1,font.text_length(text,fontsize=1)))
    if validate_only:return word_id
    baseline=p3-(p3-p0)*.12;angle=-math.degrees(math.atan2(p1.y-p0.y,p1.x-p0.x))
    rotation=page.rotation;original_record=doc.xref_get_key(stream,KEY)[1];page.set_rotation(0)
    try:
        from ocr_fonts import ensure_font
        fontname,font=ensure_font(page)
        page.insert_text(baseline,text,fontsize=size,fontname=fontname,render_mode=3,morph=(baseline,fitz.Matrix(angle)))
        added=page.get_contents()[-1]
        if added in contents:raise ValueError('Er kon geen afzonderlijke correctie worden gemaakt.')
        replacement=doc.xref_stream(added);doc.update_stream(stream,replacement)
        doc.xref_set_key(page.xref,'Contents','['+' '.join(f'{x} 0 R' for x in contents)+']')
        record={k:v for k,v in item.items() if k not in {'text','stream_xref'}}
        record.update(corrected=True,confidence=None,stream_sha256=hashlib.sha256(replacement).hexdigest())
        doc.xref_set_key(stream,KEY,fitz.get_pdf_str(json.dumps(record)))
    except Exception:
        doc.update_stream(stream,original);doc.xref_set_key(stream,KEY,fitz.get_pdf_str(original_record))
        doc.xref_set_key(page.xref,'Contents','['+' '.join(f'{x} 0 R' for x in contents)+']');raise
    finally:page.set_rotation(rotation)
    return word_id

def rect_for_word(word):
    points=word['points']
    return [min(p[0] for p in points),min(p[1] for p in points),max(p[0] for p in points),max(p[1] for p in points)]

def correct_repeated(doc,old,new):
    import tempfile
    from pathlib import Path
    targets=[]
    for page in doc:
        for item in list_words(page):
            if item['text']==old:
                correct_word(page,item['id'],new,validate_only=True,_item=item)
                targets.append((page.number,item))
    if not targets:raise ValueError('Geen veilig gekoppelde OCR-woorden gevonden met deze tekst.')
    with tempfile.TemporaryDirectory(prefix='abel-word-rollback-') as folder:
        snapshots=[];contents={}
        try:
            for index,(number,item) in enumerate(targets):
                page=doc[number];xref=item['stream_xref'];path=Path(folder)/str(index)
                path.write_bytes(doc.xref_stream(xref));metadata=doc.xref_get_key(xref,KEY)[1]
                contents.setdefault(number,page.get_contents());snapshots.append((xref,path,metadata))
                correct_word(page,item['id'],new,_item=item)
        except Exception:
            for xref,path,metadata in snapshots:
                doc.update_stream(xref,path.read_bytes());doc.xref_set_key(xref,KEY,fitz.get_pdf_str(metadata))
            for number,refs in contents.items():doc.xref_set_key(doc[number].xref,'Contents','['+' '.join(f'{x} 0 R' for x in refs)+']')
            raise
    return len(targets)
