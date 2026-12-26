"""Durable serial OCR queue with explicit recovery and collision-free outputs."""
import sqlite3,json,os,time,uuid
from contextlib import contextmanager
from pathlib import Path

class Queue:
    def __init__(self,path):
        self.path=str(path);Path(path).parent.mkdir(parents=True,exist_ok=True)
        with self.connect() as db:db.execute('CREATE TABLE IF NOT EXISTS jobs(id INTEGER PRIMARY KEY,source TEXT,output TEXT UNIQUE,options TEXT,state TEXT,error TEXT,updated REAL)')
    @contextmanager
    def connect(self):
        db=sqlite3.connect(self.path,timeout=30);db.row_factory=sqlite3.Row
        try:
            with db:yield db
        finally:db.close()
    def jobs(self):
        with self.connect() as db:return [dict(row) for row in db.execute('SELECT * FROM jobs ORDER BY id')]
    def add(self,paths,folder,options):
        folder=Path(folder).resolve();folder.mkdir(parents=True,exist_ok=True)
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            for value in paths:
                source=Path(value).resolve()
                if not source.is_file():raise ValueError('Bronbestand ontbreekt: '+str(source))
                serial=1
                while True:
                    out=folder/(source.stem+'_OCR'+('' if serial==1 else '_'+str(serial))+'.pdf')
                    occupied=out.exists() or Path(str(out)+'.abel-ocr.work.pdf').exists() or db.execute('SELECT 1 FROM jobs WHERE output=?',(str(out),)).fetchone()
                    if not occupied and out!=source:break
                    serial+=1
                job_options={**options,'queue_token':uuid.uuid4().hex}
                db.execute('INSERT INTO jobs(source,output,options,state,error,updated) VALUES(?,?,?,"queued","",?)',(str(source),str(out),json.dumps(job_options),time.time()))
    def update(self,job_id,state,error=''):
        with self.connect() as db:db.execute('UPDATE jobs SET state=?,error=?,updated=? WHERE id=?',(state,error,time.time(),job_id))
    def retry(self,job_id):
        with self.connect() as db:db.execute('UPDATE jobs SET state="queued",error="" WHERE id=? AND state IN ("failed","paused")',(job_id,))
    def recover(self):
        from file_locks import exclusive
        with exclusive(self.path+'.lock'):self._recover()
    def _recover(self):
        with self.connect() as db:db.execute('UPDATE jobs SET state="paused",error="Onderbroken; kies Hervatten." WHERE state="running"')
    def claim(self):
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE');row=db.execute('SELECT * FROM jobs WHERE state="queued" ORDER BY id LIMIT 1').fetchone()
            if row:db.execute('UPDATE jobs SET state="running",updated=? WHERE id=?',(time.time(),row['id']))
            return dict(row) if row else None

def run_queue(database,executable,language,progress=None,cancel=None,runner=None):
    from file_locks import exclusive
    queue=Queue(database)
    with exclusive(queue.path+'.lock'):
        queue._recover()
        with queue.connect() as db:db.execute('UPDATE jobs SET state="queued" WHERE state="paused"')
        return _run_queue(queue,executable,language,progress,cancel,runner)

def _run_queue(queue,executable,language,progress,cancel,runner):
    from pdf_workers import run_ocr_job
    runner=runner or run_ocr_job;done=0
    while not (cancel and cancel.is_set()):
        job=queue.claim()
        if not job:break
        try:
            options=json.loads(job['options']);job_language=options.pop('queue_language',language);options['exclusive_output']=True
            if Path(job['output']).exists():
                from pdf_workers import run_document_job
                valid=run_document_job('receipt',{'output':job['output'],'source':job['source'],'token':options.get('queue_token')},None,cancel)
                if valid:
                    queue.update(job['id'],'completed','Na onderbreking hersteld; controleer het OCR-resultaat.');done+=1;continue
                raise ValueError('Uitvoer bestaat al; bestand is niet overschreven.')
            def page_progress(i,text):
                if progress:progress(done,f'{Path(job["source"]).name} — {text}')
            result=runner(job['source'],job['output'],executable,job_language,page_progress,cancel,options)
            queue.update(job['id'],'completed' if result else 'paused')
            if not result:break
        except Exception as error:queue.update(job['id'],'failed',str(error))
        done+=1
        if progress:progress(done,f'{done} wachtrijbestanden verwerkt')
    return {'processed':done,'jobs':queue.jobs()}
