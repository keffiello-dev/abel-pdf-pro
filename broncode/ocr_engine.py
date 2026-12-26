"""Layout-preserving OCR with disk checkpoints and cancellable Tesseract."""
import os,json,csv,io,math,time,hashlib,tempfile,subprocess
from pathlib import Path
import fitz
from PIL import Image,ImageOps,ImageFilter,ImageChops

class OCRCancelled(Exception): pass

def analyze_page(page):
    rotation=page.rotation;page.set_rotation(0)
    try:
        words=page.get_text('words');chars=len(page.get_text('text').strip())
        area=max(1,page.rect.get_area());images=page.get_image_info()
        coverage=min(1,sum((fitz.Rect(item['bbox']) & page.rect).get_area() for item in images)/area)
        missing_layer=False
        for image in images:
            rect=fitz.Rect(image['bbox']) & page.rect
            if rect.get_area()/area<.15:continue
            inside=[fitz.Rect(word[:4]) for word in words if rect.contains((fitz.Rect(word[:4]).tl+fitz.Rect(word[:4]).br)/2)]
            if not inside:missing_layer=True;continue
            # Look for raster ink that has no corresponding text boxes. A searchable
            # scan with text only at the top should not be flagged solely for whitespace.
            zoom=min(1,700/max(rect.width,rect.height))
            pix=page.get_pixmap(matrix=fitz.Matrix(zoom,zoom),clip=rect,alpha=False)
            image_pixels=Image.frombytes('RGB',(pix.width,pix.height),pix.samples).convert('L')
            binary=image_pixels.point(lambda value:0 if value<180 else 255)
            total=binary.histogram()[0]
            from PIL import ImageDraw
            mask=ImageDraw.Draw(binary)
            for word in inside:
                clipped=word & rect
                mask.rectangle(((clipped.x0-rect.x0)*zoom-2,(clipped.y0-rect.y0)*zoom-2,
                                (clipped.x1-rect.x0)*zoom+2,(clipped.y1-rect.y0)*zoom+2),fill=255)
            uncovered=binary.histogram()[0]
            if uncovered>max(50,total*.28):missing_layer=True
        needs=bool(images) and (chars<20 or missing_layer)
        return {'kind':('mixed' if chars>=20 else 'scan') if needs else ('text' if chars else 'blank'),
                'needs_ocr':needs,'characters':chars,'image_coverage':round(coverage,3)}
    finally:page.set_rotation(rotation)

def _run(executable,args,cancel,timeout=180):
    environment=os.environ.copy()
    tessdata=Path(executable).resolve().parent/'tessdata'
    if tessdata.is_dir():environment['TESSDATA_PREFIX']=str(tessdata)
    proc=subprocess.Popen([executable]+args,env=environment,stdout=subprocess.PIPE,stderr=subprocess.PIPE,
                          creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    start=time.monotonic()
    try:
        while True:
            if cancel and cancel.is_set():raise OCRCancelled()
            if time.monotonic()-start>timeout:raise RuntimeError('OCR duurt langer dan de ingestelde limiet.')
            try:
                stdout,stderr=proc.communicate(timeout=.15);break
            except subprocess.TimeoutExpired:pass
        if proc.returncode:raise RuntimeError(stderr.decode('utf-8','replace').strip()[-1500:])
        return stdout.decode('utf-8','replace')+stderr.decode('utf-8','replace')
    finally:
        if proc.poll() is None:proc.kill();proc.communicate()

def _deskew_angle(image):
    small=image.convert('L');small.thumbnail((700,900))
    binary=small.point(lambda p:0 if p<180 else 255)
    def score(a):
        candidate=binary.rotate(a,resample=Image.Resampling.NEAREST,fillcolor=255)
        values=[candidate.crop((0,y,candidate.width,y+1)).histogram()[0] for y in range(candidate.height)]
        return sum((b-a)**2 for a,b in zip(values,values[1:]))
    base=score(0);best=(base,0)
    for tick in range(-12,13):
        angle=tick/2
        value=score(angle)
        if value>best[0]:best=value,angle
    return best[1] if best[0]>base*1.12 else 0

def _rotate(image,angle,transforms):
    old=image.size
    rotated=image.rotate(angle,resample=Image.Resampling.BICUBIC,expand=True,fillcolor=255)
    transforms.append((old,rotated.size,angle))
    return rotated

def _inverse_point(x,y,transforms):
    for (ow,oh),(nw,nh),angle in reversed(transforms):
        a=math.radians(angle);dx=x-nw/2;dy=y-nh/2
        x=ow/2+math.cos(a)*dx-math.sin(a)*dy
        y=oh/2+math.sin(a)*dx+math.cos(a)*dy
    return x,y

def word_quality(words):
    average=sum(w['confidence'] for w in words)/max(1,len(words))
    low=[w for w in words if w['confidence']<60]
    uncertain=[]
    for word in low[:200]:
        points=word['points']
        uncertain.append({'text':word['text'],'confidence':round(word['confidence'],1),
                          'rect':[min(p.x for p in points),min(p.y for p in points),max(p.x for p in points),max(p.y for p in points)]})
    return {'words':len(words),'mean_confidence':round(average,1),'low_confidence_words':len(low),
            'review':not words or bool(low),'uncertain_words':uncertain,'uncertain_words_truncated':max(0,len(low)-200)}

def normalize_background(image):
    # Only the recognition copy is changed; the PDF image remains untouched.
    background=image.filter(ImageFilter.GaussianBlur(max(8,min(image.size)/45)))
    return ImageOps.autocontrast(ImageChops.subtract(image,background,offset=210)).filter(ImageFilter.MedianFilter(3))

def choose_retry(baseline,candidate):
    if not candidate:return False
    if not baseline:return True
    if len(candidate)<len(baseline)*.9:return False
    def score(words):
        quality=word_quality(words)
        return quality['mean_confidence']-15*quality['low_confidence_words']/max(1,len(words))
    return score(candidate)>score(baseline)+3

def recognize_page(page,executable,language='nld+eng',cancel=None,options=None):
    options=options or {};transforms=[]
    rotation=page.rotation;page.set_rotation(0)
    try:
        area=page.rect.get_area();dpi=max(120,min(400,int(options.get('dpi',300))))
        zoom=min(dpi/72,math.sqrt(16000000/max(1,area)))
        pix=page.get_pixmap(matrix=fitz.Matrix(zoom,zoom),alpha=False)
        original_size=(pix.width,pix.height)
        image=Image.frombytes('RGB',original_size,pix.samples).convert('L')
        if options.get('preprocess',True):image=ImageOps.autocontrast(image).filter(ImageFilter.UnsharpMask(radius=1,percent=70,threshold=3))
        with tempfile.TemporaryDirectory(prefix='abel-recognize-') as folder:
            png=Path(folder)/'page.png';image.save(png)
            if options.get('orient',True):
                import re
                try:
                    osd=_run(executable,[str(png),'stdout','-l','osd','--psm','0'],cancel,40)
                    angle=re.search(r'Rotate:\s*(\d+)',osd);confidence=re.search(r'Orientation confidence:\s*([\d.]+)',osd)
                    if angle and confidence and float(confidence.group(1))>=2.0 and int(angle.group(1)):
                        image=_rotate(image,-int(angle.group(1)),transforms)
                except OCRCancelled:raise
                except RuntimeError:pass # short pages often cannot support orientation detection
            skew=_deskew_angle(image) if options.get('deskew',True) else 0
            if skew:image=_rotate(image,skew,transforms)
            def attempt(recognition_image,psm):
                if cancel and cancel.is_set():raise OCRCancelled()
                recognition_image.save(png);output=Path(folder)/'recognized'
                _run(executable,[str(png),str(output),'-l',language,'--dpi',str(dpi),'--psm',str(psm),'tsv'],cancel,int(options.get('timeout',180)))
                with open(str(output)+'.tsv',encoding='utf-8') as f:rows=list(csv.DictReader(f,delimiter='\t',quoting=csv.QUOTE_NONE))
                words=[]
                for row in rows:
                    text=(row.get('text') or '').strip()
                    try:confidence=float(row['conf'])
                    except (ValueError,KeyError):continue
                    if not text or confidence<0:continue
                    x,y,w,h=[float(row[key]) for key in ['left','top','width','height']]
                    corners=[_inverse_point(a,b,transforms) for a,b in [(x,y),(x+w,y),(x+w,y+h),(x,y+h)]]
                    sx=page.rect.width/original_size[0];sy=page.rect.height/original_size[1]
                    words.append({'text':text,'confidence':confidence,'points':[fitz.Point(a*sx,b*sy) for a,b in corners]})
                return words
            words=attempt(image,3);attempts=1;method='automatisch'
            if options.get('enhance',True) and word_quality(words)['review']:
                from scan_filters import recognition_candidates
                for candidate_method,recognition_image in recognition_candidates(image):
                    for psm in [3,6]:
                        candidate=attempt(recognition_image,psm);attempts+=1
                        if choose_retry(words,candidate):words=candidate;method=candidate_method+' / '+str(psm)
                        if not word_quality(words)['review']:break
                    if not word_quality(words)['review']:break
        return words,{**word_quality(words),'deskew_degrees':skew,'orientation_degrees':sum(t[2] for t in transforms)-skew,
                      'recognition_attempts':attempts,'recognition_method':method}
    finally:page.set_rotation(rotation)

def column_order(words,page_width):
    # Split only a clear full-height gutter. Spanning headings disable this heuristic.
    if len(words)<8:return words
    if any(abs(p['points'][1].y-p['points'][0].y)>abs(p['points'][1].x-p['points'][0].x)*.18 for p in words):return words
    intervals=sorted((min(p.x for p in w['points']),max(p.x for p in w['points'])) for w in words)
    right=intervals[0][1];gaps=[]
    for left,end in intervals[1:]:
        if left-right>=max(24,page_width*.04):gaps.append((left-right,(left+right)/2))
        right=max(right,end)
    if not gaps:return words
    split=max(gaps)[1];left=[];right=[]
    for w in words:(left if sum(p.x for p in w['points'])/4<split else right).append(w)
    if min(len(left),len(right))<4:return words
    return left+right

def add_text_layer(page,words):
    rotation=page.rotation;page.set_rotation(0)
    try:
        existing=[fitz.Rect(w[:4]) for w in page.get_text('words')]
        from ocr_fonts import ensure_font
        inserted=0; fontname,font=ensure_font(page)
        from reading_order import order_words
        for item in order_words(words,page.rect.width):
            p0,p1,p2,p3=item['points'];center=(p0+p2)/2
            if any(rect.contains(center) for rect in existing):continue
            if not page.rect.contains(center):continue
            width=abs(p1-p0);height=abs(p3-p0)
            text=item['text'];fontwidth=font.text_length(text,fontsize=1)
            size=min(max(1,height*.9),width/max(.1,fontwidth))
            # Map the OCR baseline back into original page coordinates.
            baseline=p3-(p3-p0)*.12
            angle=-math.degrees(math.atan2(p1.y-p0.y,p1.x-p0.x))
            page.insert_text(baseline,text,fontsize=size,fontname=fontname,render_mode=3,morph=(baseline,fitz.Matrix(angle)))
            from ocr_correction import track_word
            track_word(page,item,page.get_contents()[-1])
            inserted+=1
        return inserted
    finally:page.set_rotation(rotation)

def _hash(source):
    h=hashlib.sha256()
    if isinstance(source,(bytes,bytearray)):h.update(source)
    else:
        with open(source,'rb') as f:
            for chunk in iter(lambda:f.read(1024*1024),b''):h.update(chunk)
    return h.hexdigest()

def _open(source):
    return fitz.open(stream=source,filetype='pdf') if isinstance(source,(bytes,bytearray)) else fitz.open(source)

def read_checkpoint(path):
    with fitz.open(path) as doc:
        kind,value=doc.xref_get_key(doc.pdf_catalog(),'ABELCheckpoint')
        if kind!='string':raise RuntimeError('OCR-voortgang ontbreekt of is beschadigd.')
        return json.loads(value)

def _make_searchable(source,output,executable,language='nld+eng',progress=None,cancel=None,options=None):
    options=options or {};output=os.path.abspath(output)
    if not isinstance(source,(bytes,bytearray)) and os.path.normcase(os.path.abspath(source))==os.path.normcase(output):
        raise ValueError('Kies een ander bestand; het origineel wordt niet overschreven.')
    signature={'source':_hash(source),'language':language,'options':options,'engine':6}
    checkpoint=output+'.abel-ocr.work.pdf'
    if os.path.exists(checkpoint):
        state=read_checkpoint(checkpoint)
        if state['signature']!=signature:raise RuntimeError('Bestaande OCR-voortgang hoort bij andere bron of instellingen. Kies een andere uitvoernaam.')
    else:
        with _open(source) as original:
            if original.needs_pass:raise RuntimeError('Open en ontgrendel deze beveiligde PDF eerst.')
            if original.xref_get_key(original.pdf_catalog(),'ABELCheckpoint')[0]!='null':raise RuntimeError('Bron bevat al een OCR-checkpoint; kies het originele document.')
            state={'signature':signature,'next':0,'pages':len(original)}
            original.xref_set_key(original.pdf_catalog(),'ABELCheckpoint',fitz.get_pdf_str(json.dumps(state)))
            original.save(checkpoint,garbage=2,deflate=True)
    journal=output+'.abel-ocr.progress.jsonl'
    records={};last=0
    # Retain detailed word boxes on disk. Only a compact page/review index lives
    # in memory, including when resuming a very large document.
    def remember_quality(record):
        records[record['page']]={'page':record['page'],'review':record.get('review',False)}
    with open(journal+'.tmp','w',encoding='utf-8') as clean:
        if os.path.exists(journal):
            with open(journal,encoding='utf-8') as stream:
                for line in stream:
                    try:record=json.loads(line);number=int(record['page'])
                    except (json.JSONDecodeError,KeyError,TypeError,ValueError):continue
                    if not last<number<=state['next']:continue
                    for missing in range(last+1,number):
                        placeholder={'page':missing,'review':True,'words':0,'quality_missing':True}
                        clean.write(json.dumps(placeholder)+'\n');remember_quality(placeholder)
                    clean.write(json.dumps(record,ensure_ascii=False)+'\n');remember_quality(record);last=number
        for number in range(last+1,state['next']+1):
            record=state.get('last_quality') if number==state['next'] else None
            if not record:record={'page':number,'review':True,'words':0,'quality_missing':True}
            clean.write(json.dumps(record,ensure_ascii=False)+'\n');remember_quality(record)
    os.replace(journal+'.tmp',journal)
    doc=fitz.open(checkpoint);tmp=None
    if doc.is_repaired:
        # Recover older/broken checkpoint xrefs before further incremental writes.
        state['recovered_pages']=list(range(1,state['next']+1))
        doc.xref_set_key(doc.pdf_catalog(),'ABELCheckpoint',fitz.get_pdf_str(json.dumps(state)))
        fd,repair=tempfile.mkstemp(suffix='.pdf',dir=os.path.dirname(output));os.close(fd)
        try:
            doc.save(repair,garbage=3,deflate=True);doc.close();os.replace(repair,checkpoint)
        finally:
            if os.path.exists(repair):os.remove(repair)
        doc=fitz.open(checkpoint)
        if doc.is_repaired:doc.close();raise RuntimeError('OCR-voortgang kon niet betrouwbaar worden hersteld.')
    try:
        for i in range(state['next'],len(doc)):
            if cancel and cancel.is_set():return None
            if progress:progress(i,f'Pagina {i+1}/{len(doc)} herkennen (hervatten mogelijk)...')
            page=doc[i];analysis=analyze_page(page)
            quality={'page':i+1,**analysis,'words':0,'review':False,'low_confidence_words':0,'uncertain_words':[]}
            if (analysis['needs_ocr'] or options.get('force',False)) and ('only_pages' not in options or i in options['only_pages']):
                words,details=recognize_page(page,executable,language,cancel,options)
                quality.update(details);quality['inserted_words']=add_text_layer(page,words)
            state['last_quality']=quality;state['next']=i+1
            doc.xref_set_key(doc.pdf_catalog(),'ABELCheckpoint',fitz.get_pdf_str(json.dumps(state)))
            doc.saveIncr()
            # MuPDF 1.28 can generate invalid xrefs when incrementally saving the
            # same open document repeatedly. Reopen the committed file each page.
            doc.close();doc=fitz.open(checkpoint)
            if doc.is_repaired:raise RuntimeError('Controle van opgeslagen OCR-voortgang mislukt; de vorige pagina blijft beschikbaar.')
            remember_quality(quality)
            with open(journal,'a',encoding='utf-8') as stream:
                stream.write(json.dumps(quality,ensure_ascii=False)+'\n');stream.flush()
            if progress:progress(i+1,f'Pagina {i+1}/{len(doc)} bewaard'+(' — herkenning controleren' if quality['review'] else ''))
        if cancel and cancel.is_set():return None
        doc.xref_set_key(doc.pdf_catalog(),'ABELCheckpoint','null')
        if options.get('queue_token'):
            receipt={'token':options['queue_token'],'source':signature['source'],'pages':len(doc)}
            doc.xref_set_key(doc.pdf_catalog(),'ABELQueueReceipt',fitz.get_pdf_str(json.dumps(receipt)))
        fd,tmp=tempfile.mkstemp(suffix='.pdf',dir=os.path.dirname(output));os.close(fd)
        doc.save(tmp,garbage=3,deflate=True)
        with fitz.open(tmp) as check:
            if len(check)!=state['pages']:raise RuntimeError('Paginacontrole van uitvoer mislukt.')
        if options.get('exclusive_output'):
            if os.name=='nt':os.rename(tmp,output)
            else:os.link(tmp,output);os.unlink(tmp)
        else:os.replace(tmp,output)
        tmp=None
        report=output+'.ocr-rapport.json'
        with open(report+'.tmp','w',encoding='utf-8') as f:
            f.write('{"language":'+json.dumps(language)+',"pages":[')
            first=True
            with open(journal,encoding='utf-8') as stream:
                for line in stream:
                    if not first:f.write(',')
                    f.write(line.strip());first=False
            f.write('],"review_pages":'+json.dumps(sorted(set([r['page'] for r in records.values() if r['review']]+state.get('recovered_pages',[])))))
            f.write(',"checkpoint_repaired":'+json.dumps(bool(state.get('recovered_pages')))+'}')
        os.replace(report+'.tmp',report)
        import shutil
        details=output+'.ocr-paginas.jsonl'
        shutil.copyfile(journal,details+'.tmp');os.replace(details+'.tmp',details)
        doc.close();doc=None;os.remove(checkpoint);os.remove(journal)
        return output
    except OCRCancelled:return None
    finally:
        if doc is not None:doc.close()
        if tmp and os.path.exists(tmp):os.remove(tmp)


def make_searchable(source,output,executable,language='nld+eng',progress=None,cancel=None,options=None):
    # OS file locks release automatically after crashes; a stale lock file never blocks resume.
    lockpath=os.path.abspath(output)+'.abel-ocr.lock'
    os.makedirs(os.path.dirname(lockpath),exist_ok=True)
    with open(lockpath,'a+b') as lock:
        lock.seek(0,2)
        if lock.tell()==0:lock.write(b'0');lock.flush()
        lock.seek(0)
        try:
            if os.name=='nt':
                import msvcrt
                msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
            else:
                import fcntl
                fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except OSError:raise RuntimeError('Deze uitvoernaam wordt al door een andere OCR-taak gebruikt.')
        try:return _make_searchable(source,output,executable,language,progress,cancel,options)
        finally:
            lock.seek(0)
            if os.name=='nt':msvcrt.locking(lock.fileno(),msvcrt.LK_UNLCK,1)
            else:fcntl.flock(lock,fcntl.LOCK_UN)
