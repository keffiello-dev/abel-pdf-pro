"""Reproducible synthetic NL/EN OCR benchmark. No Acrobat results are invented."""
import csv,json,time,re,random,io,sys
from pathlib import Path
import fitz
from PIL import Image,ImageDraw,ImageFont,ImageFilter,ImageOps,ImageChops
from ocr_engine import make_searchable

TEXT=['Een oude rekening uit het archief.','De betaling bedraagt 125,50 euro.','Controleer namen, bedragen en data.',
      'The document contains English text.','Invoice number 120 was paid in May.','Please verify all dates and totals.']

def distance(a,b):
    row=list(range(len(b)+1))
    for i,x in enumerate(a,1):
        new=[i]
        for j,y in enumerate(b,1):new.append(min(new[-1]+1,row[j]+1,row[j-1]+(x!=y)))
        row=new
    return row[-1]

def metrics(expected,actual):
    norm=lambda s:' '.join(s.casefold().split())
    e,a=norm(expected),norm(actual);ew,aw=e.split(),a.split()
    return round(100*distance(ew,aw)/max(1,len(ew)),3),round(100*distance(e,a)/max(1,len(e)),3)

def run(folder,executable):
    folder=Path(folder);folder.mkdir(parents=True,exist_ok=True);doc=fitz.open();variants=['schoon','vaag','scheef','ruis','gedraaid','twee_kolommen','kop_kolommen','doorschijn','zwaar_vervaagd']
    font=ImageFont.truetype('C:/Windows/Fonts/arial.ttf',36)
    for variant in variants:
        image=Image.new('RGB',(1600,1800),'white');draw=ImageDraw.Draw(image)
        for i,text in enumerate(TEXT):
            columns=variant in {'twee_kolommen','kop_kolommen'}
            x=80 if not columns or i<3 else 820;y=150+(i if not columns else i%3)*100
            draw.text((x,y),text,font=font,fill=(180,180,180) if variant=='vaag' else 'black')
        if variant=='scheef':image=image.rotate(2.2,resample=Image.Resampling.BICUBIC,fillcolor='white')
        if variant=='ruis':
            rng=random.Random(53);draw=ImageDraw.Draw(image)
            for _ in range(18000):draw.point((rng.randrange(1600),rng.randrange(1800)),fill=(rng.randrange(140,255),)*3)
            image=image.filter(ImageFilter.GaussianBlur(.55))
        if variant=='gedraaid':image=image.rotate(90,expand=True)
        if variant=='kop_kolommen':draw.text((80,40),'Archief documenten Nederlands en English 2026',font=font,fill='black')
        if variant=='doorschijn':image=ImageChops.darker(image,Image.blend(Image.new('RGB',image.size,'white'),ImageOps.mirror(image),.20))
        if variant=='zwaar_vervaagd':image=image.resize((480,540),Image.Resampling.BILINEAR).resize((1600,1800),Image.Resampling.BILINEAR).filter(ImageFilter.GaussianBlur(1.4))
        stream=io.BytesIO();image.save(stream,format='PNG');p=doc.new_page(width=image.width/3,height=image.height/3);p.insert_image(p.rect,stream=stream.getvalue())
    source=folder/'benchmark_scans.pdf';doc.save(source,deflate=True);doc.close()
    timings={};started=time.monotonic();last=started
    def progress(i,text):
        nonlocal last
        if i<=len(variants) and i not in timings and i>0:
            now=time.monotonic();timings[i]=round(now-last,3);last=now
    out=folder/'benchmark_ABEL.pdf';make_searchable(str(source),str(out),str(executable),'nld+eng',progress)
    rows=[]
    with fitz.open(out) as result:
        for i,variant in enumerate(variants):
            actual=result[i].get_text('text',sort=False);expected=('Archief documenten Nederlands en English 2026\n' if variant=='kop_kolommen' else '')+'\n'.join(TEXT)
            (folder/f'{variant}_verwacht.txt').write_text(expected,encoding='utf-8');(folder/f'{variant}_ABEL.txt').write_text(actual,encoding='utf-8')
            wer,cer=metrics(expected,actual)
            rows.append({'variant':variant,'woordenfout_procent_ABEL':wer,'tekenfout_procent_ABEL':cer,'seconden_ABEL':timings[i+1],
                         'woordenfout_procent_Acrobat':'','tekenfout_procent_Acrobat':'','seconden_Acrobat':'','Acrobat_versie':''})
    with (folder/'OCR_vergelijking.csv').open('w',encoding='utf-8-sig',newline='') as f:
        writer=csv.DictWriter(f,fieldnames=rows[0].keys(),delimiter=';');writer.writeheader();writer.writerows(rows)
    (folder/'LEESMIJ_benchmark.txt').write_text('Synthetische benchmark ABEL 5.6, Nederlands + Engels. Geen Adobe-OCR-test uitgevoerd.\n'
        'Woordenfout = (vervangingen + weglatingen + toevoegingen) / aantal verwachte woorden.\n'
        'Hoofdletters en witruimte worden genormaliseerd; interpunctie blijft meetellen. Leesvolgorde telt mee.\n'
        'Tijden omvatten OCR, verwerking en tussentijds opslaan, niet het openen van de gebruikersinterface.\n'
        'Dezelfde benchmark_scans.pdf moet met Acrobat worden verwerkt; meet op dezelfde computer en noteer versie/instellingen.\n'
        'Een echte vergelijking vereist daarnaast een vaste set historische documenten met handmatig gecontroleerde referentietekst.\n'
        'Deze kleine kunstmatige set bewijst geen algemene OCR-kwaliteit of voorsprong op Adobe.\n',encoding='utf-8')
    print(json.dumps(rows,ensure_ascii=False),flush=True)

def compare_external(folder,pdf,version):
    folder=Path(folder)
    with (folder/'OCR_vergelijking.csv').open(encoding='utf-8-sig',newline='') as f:rows=list(csv.DictReader(f,delimiter=';'))
    with fitz.open(pdf) as doc:
        if len(doc)!=len(rows):raise ValueError('Aantal pagina’s wijkt af van de benchmark.')
        for i,row in enumerate(rows):
            expected=(folder/(row['variant']+'_verwacht.txt')).read_text(encoding='utf-8');actual=doc[i].get_text('text')
            if not actual.strip():raise ValueError('Een pagina mist herkende tekst; voer eerst OCR uit in het andere programma.')
            wer,cer=metrics(expected,actual);row.update(woordenfout_procent_Acrobat=wer,tekenfout_procent_Acrobat=cer,Acrobat_versie=version)
            (folder/(row['variant']+'_Acrobat.txt')).write_text(actual,encoding='utf-8')
    out=folder/'OCR_vergelijking_met_Acrobat.csv'
    with out.open('w',encoding='utf-8-sig',newline='') as f:
        writer=csv.DictWriter(f,fieldnames=rows[0].keys(),delimiter=';');writer.writeheader();writer.writerows(rows)
    return out

if __name__=='__main__':
    if sys.argv[1]=='--compare':print(compare_external(sys.argv[2],sys.argv[3],sys.argv[4]))
    else:run(sys.argv[1],sys.argv[2])
