"""Transactional local full-text page index. Original PDFs are never modified."""
import sqlite3,os,json
from page_text import page_text
from pathlib import Path
TEXT_VERSION=2

def connect(path):
    db=sqlite3.connect(str(path),timeout=30);db.row_factory=sqlite3.Row
    db.execute('CREATE TABLE IF NOT EXISTS documents(path TEXT PRIMARY KEY, stamp TEXT, pages INTEGER, scans INTEGER)')
    db.execute('CREATE VIRTUAL TABLE IF NOT EXISTS texts USING fts5(path UNINDEXED,page UNINDEXED,text,tokenize="unicode61 remove_diacritics 2")')
    db.execute('CREATE TABLE IF NOT EXISTS text_versions(path TEXT PRIMARY KEY, version INTEGER)')
    return db

def fingerprint(path):
    s=Path(path).stat();return json.dumps([s.st_size,s.st_mtime_ns])

def index_files(database,paths,progress=None,cancel=None):
    import fitz
    from ocr_correction import KEY
    result={'indexed':0,'unchanged':0,'errors':[],'cancelled':False,'scans':0}
    db=connect(database)
    try:
        for ordinal,value in enumerate(paths):
            if cancel and cancel.is_set():result['cancelled']=True;break
            path=str(Path(value).resolve())
            try:
                stamp=fingerprint(path);old=db.execute('SELECT stamp FROM documents WHERE path=?',(path,)).fetchone()
                version=db.execute('SELECT version FROM text_versions WHERE path=?',(path,)).fetchone()
                if old and old['stamp']==stamp and version and version['version']==TEXT_VERSION:result['unchanged']+=1;continue
                with fitz.open(path) as doc:
                    if doc.needs_pass:raise ValueError('Beveiligd bestand: ontgrendel eerst een kopie.')
                    if not doc.is_pdf or not len(doc):raise ValueError('Geen leesbare PDF.')
                    db.execute('BEGIN IMMEDIATE');db.execute('DELETE FROM texts WHERE path=?',(path,));scans=0
                    for i,page in enumerate(doc):
                        if cancel and cancel.is_set():
                            db.rollback();result['cancelled']=True;return result
                        tracked=any(doc.xref_get_key(x,KEY)[0]!='null' for x in page.get_contents())
                        text=page_text(page)
                        if not text.strip() and page.get_image_info():scans+=1
                        db.execute('INSERT INTO texts(path,page,text) VALUES(?,?,?)',(path,i+1,text))
                        if progress:progress(ordinal,f'{Path(path).name}: pagina {i+1}/{len(doc)}')
                    if fingerprint(path)!=stamp:raise ValueError('Bestand is tijdens indexeren gewijzigd; opnieuw proberen.')
                    db.execute('INSERT OR REPLACE INTO documents VALUES(?,?,?,?)',(path,stamp,len(doc),scans))
                    db.execute('INSERT OR REPLACE INTO text_versions VALUES(?,?)',(path,TEXT_VERSION));db.commit()
                    result['indexed']+=1;result['scans']+=scans
            except Exception as error:
                db.rollback();result['errors'].append({'path':path,'error':str(error)})
            finally:
                if progress:progress(ordinal+1,f'{ordinal+1}/{len(paths)} bestanden gecontroleerd')
    finally:db.close()
    return result

def search(database,query,limit=200):
    # User text is a literal phrase, never SQL or user-defined FTS operators.
    query=query.strip().strip('"')
    if not query:return []
    phrase='"'+query.replace('"','""')+'"';db=connect(database)
    try:
        rows=db.execute('SELECT t.path,t.page,snippet(texts,2,"[", "]","…",20) AS excerpt,d.stamp,v.version AS text_version FROM texts t JOIN documents d ON d.path=t.path LEFT JOIN text_versions v ON v.path=t.path WHERE texts MATCH ? ORDER BY rank LIMIT ?',(phrase,max(1,min(1000,int(limit))))).fetchall()
        results=[]
        for row in rows:
            item=dict(row)
            try:item['stale']=fingerprint(item['path'])!=item['stamp'] or item['text_version']!=TEXT_VERSION
            except OSError:item['stale']=True
            results.append(item)
        return results
    except sqlite3.OperationalError as error:
        if 'fts5: syntax error' in str(error):return []
        raise
    finally:db.close()

def is_current(hit):
    try:return fingerprint(hit['path'])==hit['stamp'] and hit.get('text_version')==TEXT_VERSION
    except OSError:return False
