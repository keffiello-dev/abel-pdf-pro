"""File based subprocess protocol; no PyMuPDF object is shared across threads."""
import os,sys,json,time,tempfile,threading,queue,subprocess,shutil,uuid
from pathlib import Path

_active_ocr = {}
_active_lock = threading.Lock()

def stop_ocr_workers():
    with _active_lock: workers=list(_active_ocr.items())
    for proc,folder in workers:
        try:(folder/"cancel").touch(exist_ok=True)
        except OSError:pass
    for proc,folder in workers:
        try:proc.wait(timeout=3)
        except subprocess.TimeoutExpired:
            if os.name=="nt":
                subprocess.run(["taskkill","/PID",str(proc.pid),"/T","/F"],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
            else:proc.kill()
    return

import atexit
atexit.register(stop_ocr_workers)

def atomic_json(path,value):
    path=Path(path);tmp=path.with_suffix(path.suffix+'.tmp')
    tmp.write_text(json.dumps(value,ensure_ascii=False),encoding='utf-8');os.replace(tmp,path)

def worker_command(mode,folder):
    if getattr(sys,'frozen',False):return [sys.executable,'--abel-worker',mode,str(folder)]
    return [sys.executable,str(Path(__file__).with_name('worker_entry.py')),mode,str(folder)]

def spawn(mode,folder):
    return subprocess.Popen(worker_command(mode,folder),stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,
                            creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))

class FileCancel:
    def __init__(self,path):self.path=Path(path)
    def is_set(self):return self.path.exists()

def export_text(source,target,pages=None,cancel=None):
    import fitz
    target=Path(target);temporary=target.with_name(target.name+'.'+uuid.uuid4().hex+'.tmp')
    try:
        with fitz.open(source) as doc,temporary.open('w',encoding='utf-8') as stream:
            for ordinal,i in enumerate(pages if pages is not None else range(len(doc))):
                if cancel and cancel.is_set():return False
                if ordinal:stream.write('\n\n')
                from ocr_correction import KEY
                page=doc[i];tracked=any(doc.xref_get_key(x,KEY)[0]!='null' for x in page.get_contents())
                from page_text import page_text
                stream.write(f'--- Pagina {i+1} ---\n');stream.write(page_text(page))
            if cancel and cancel.is_set():return False
        os.replace(temporary,target);return True
    finally:
        if temporary.exists():temporary.unlink()

def worker_main(mode,folder):
    import fitz
    from ocr_engine import analyze_page,make_searchable
    folder=Path(folder)
    if mode=='receipt':
        from ocr_engine import _hash
        request=json.loads((folder/'job.json').read_text(encoding='utf-8'));valid=False
        try:
            with fitz.open(request['output']) as doc:
                kind,record=doc.xref_get_key(doc.pdf_catalog(),'ABELQueueReceipt')
                if kind=='string' and request.get('token'):
                    value=json.loads(record)
                    valid=value.get('token')==request['token'] and value.get('pages')==len(doc) and value.get('source')==_hash(request['source'])
        except Exception:pass
        atomic_json(folder/'result.json',{'result':valid});return
    if mode=='export':
        request=json.loads((folder/'job.json').read_text(encoding='utf-8'))
        try:
            ok=export_text(request['source'],request['target'],request.get('pages'),FileCancel(folder/'cancel'))
            atomic_json(folder/'result.json',{'result':request['target'] if ok else None})
        except Exception as error:atomic_json(folder/'result.json',{'error':str(error)})
        return
    if mode=='archive':
        from archive_index import index_files
        request=json.loads((folder/'job.json').read_text(encoding='utf-8'))
        try:
            with open(folder/'progress.jsonl','a',encoding='utf-8') as stream:
                def progress(i,text):stream.write(json.dumps([i,text],ensure_ascii=False)+'\n');stream.flush()
                result=index_files(request['database'],request['paths'],progress,FileCancel(folder/'cancel'))
            atomic_json(folder/'result.json',{'result':result})
        except Exception as error:atomic_json(folder/'result.json',{'error':str(error)})
        return
    if mode=='ocr':
        request=json.loads((folder/'job.json').read_text(encoding='utf-8'))
        try:
            with open(folder/'progress.jsonl','a',encoding='utf-8') as stream:
                def progress(i,text):stream.write(json.dumps([i,text],ensure_ascii=False)+'\n');stream.flush()
                result=make_searchable(request['source'],request['output'],request['executable'],request['language'],progress,FileCancel(folder/'cancel'),request['options'])
            if result and request.get('text_output'):
                if not export_text(result,request['text_output'],request.get('text_pages'),FileCancel(folder/'cancel')):result=None
            atomic_json(folder/'result.json',{'result':result})
        except Exception as error:
            import traceback
            atomic_json(folder/'result.json',{'error':str(error),'traceback':traceback.format_exc()})
        return
    doc=None;source=None
    try:
        while not (folder/'stop').exists():
            path=folder/'request.json'
            if not path.exists():time.sleep(.02);continue
            request=json.loads(path.read_text(encoding='utf-8'));path.unlink()
            results=[]
            try:
                if request['source']!=source:
                    if doc:doc.close()
                    doc=fitz.open(request['source']);source=request['source']
                for i in request['pages']:
                    if (folder/'stop').exists():return
                    page=doc[i]
                    if request['op']=='analyze':results.append({'page':i,**analyze_page(page)})
                    else:
                        pix=page.get_pixmap(matrix=fitz.Matrix(request['zoom'],request['zoom']),alpha=False)
                        name=f"{request['id']}-{i}.png";pix.save(folder/name)
                        results.append({'page':i,'file':name,'width':pix.width,'height':pix.height})
                response={'id':request['id'],'generation':request['generation'],'op':request['op'],'results':results}
            except Exception as error:response={'id':request['id'],'generation':request['generation'],'op':request['op'],'error':str(error),'results':results}
            atomic_json(folder/'response.json',response)
            while (folder/'response.json').exists() and not (folder/'stop').exists():time.sleep(.02)
    finally:
        if doc:doc.close()

class RenderService:
    def __init__(self):
        self.folder=Path(tempfile.mkdtemp(prefix='abel-view-'))
        self.results=queue.Queue();self.requests=queue.PriorityQueue();self.closed=threading.Event();self.sequence=0
        self.generation=0;self.process=None;self.source_copies={};self.retired=set();self.retired_lock=threading.Lock()
        self.thread=threading.Thread(target=self._run,name='ABEL-Render-IPC',daemon=True);self.thread.start()
    def submit(self,op,source,pages,generation,zoom=1):
        if self.closed.is_set():return
        self.sequence+=1
        request={'id':self.sequence,'op':op,'source':source,'pages':pages,'generation':generation,'zoom':zoom}
        self.requests.put((0 if op=='render' else 5 if op=='thumbnail' else 10,self.sequence,request))
    def prepare_copy(self,destination,source):
        self.source_copies[destination]=source
    def retire(self,paths):
        with self.retired_lock:self.retired.update(paths)
    def _clean_retired(self):
        with self.retired_lock:
            for path in list(self.retired):
                try:os.remove(path);self.retired.discard(path);self.source_copies.pop(path,None)
                except FileNotFoundError:self.retired.discard(path)
                except OSError:pass
    def _run(self):
        try:
            self.process=spawn('render',self.folder)
            while not self.closed.is_set():
                try:_,_,request=self.requests.get(timeout=.1)
                except queue.Empty:continue
                if request['generation']!=self.generation:continue
                if request['source'] in self.source_copies:
                    shutil.copyfile(self.source_copies.pop(request['source']),request['source'])
                atomic_json(self.folder/'request.json',request)
                start=time.monotonic()
                while not self.closed.is_set():
                    if request['generation']!=self.generation:
                        # A new zoom/revision should never wait behind obsolete rasterization.
                        if self.process.poll() is None:self.process.terminate();self.process.wait()
                        for stale in [self.folder/'request.json',self.folder/'response.json']+list(self.folder.glob('*.png')):stale.unlink(missing_ok=True)
                        self.process=spawn('render',self.folder);self._clean_retired();break
                    path=self.folder/'response.json' 
                    if path.exists():
                        response=json.loads(path.read_text(encoding='utf-8'));path.unlink()
                        for item in response.get('results',[]):
                            if 'file' in item:
                                png=self.folder/item.pop('file');item['png']=png.read_bytes();png.unlink()
                        self.results.put(response);self._clean_retired();break
                    if self.process.poll() is not None:raise RuntimeError('De PDF-renderer is onverwacht gestopt.')
                    if time.monotonic()-start>120:raise RuntimeError('Deze pagina reageert niet binnen twee minuten.')
                    time.sleep(.02)
        except Exception as error:
            if not self.closed.is_set():self.results.put({'error':str(error),'fatal':True,'generation':self.generation,'results':[]})
        finally:
            if self.process and self.process.poll() is None:self.process.terminate();self.process.wait()
            shutil.rmtree(self.folder,ignore_errors=True);self._clean_retired()
    def close(self):
        self.closed.set()
        if self.process and self.process.poll() is None:self.process.terminate()

def run_ocr_job(source,output,executable,language,progress,cancel,options=None,text_output=None,text_pages=None):
    return run_document_job('ocr',{'source':str(source),'output':str(output),'executable':executable,'language':language,'options':options or {},'text_output':text_output,'text_pages':text_pages},progress,cancel)

def run_archive_job(database,paths,progress=None,cancel=None):
    return run_document_job('archive',{'database':str(database),'paths':[str(p) for p in paths]},progress,cancel)

def run_document_job(mode,request,progress,cancel):
    with tempfile.TemporaryDirectory(prefix='abel-ocr-ipc-') as folder:
        folder=Path(folder)
        atomic_json(folder/'job.json',request)
        proc=spawn(mode,folder);offset=0
        with _active_lock:_active_ocr[proc]=folder
        try:
            while True:
                if cancel and cancel.is_set():(folder/'cancel').touch(exist_ok=True)
                log=folder/'progress.jsonl'
                if log.exists():
                    with open(log,encoding='utf-8') as f:
                        f.seek(offset)
                        while True:
                            pos=f.tell();line=f.readline()
                            if not line or not line.endswith('\n'):offset=pos;break
                            i,text=json.loads(line)
                            if progress:progress(i,text)
                            offset=f.tell()
                result=folder/'result.json'
                if result.exists():
                    value=json.loads(result.read_text(encoding='utf-8'))
                    if 'error' in value:raise RuntimeError(value['error'])
                    return value['result']
                if proc.poll() is not None:raise RuntimeError('OCR-proces is onverwacht gestopt; voortgang blijft bewaard.')
                time.sleep(.08)
        finally:
            if proc.poll() is None:proc.terminate()
            proc.wait()
            with _active_lock:_active_ocr.pop(proc,None)

