import unittest,tempfile,threading
from pathlib import Path
import fitz

class ArchiveTests(unittest.TestCase):
    def test_incremental_search_and_cancel_keep_previous_document(self):
        from archive_index import index_files,search
        with tempfile.TemporaryDirectory() as folder:
            p=Path(folder);source=p/'source.pdf';db=p/'archive.sqlite';d=fitz.open()
            for text in ['Nederlandse rekening betaald','English archive document']:d.new_page().insert_text((40,40),text)
            d.save(source);d.close();result=index_files(db,[source]);self.assertEqual(result['indexed'],1)
            hits=search(db,'"rekening betaald"');self.assertEqual(hits[0]['page'],1)
            self.assertEqual(index_files(db,[source])['unchanged'],1)
            d=fitz.open();d.new_page().insert_text((40,40),'Changed');d.save(source);d.close()
            from archive_index import is_current
            self.assertFalse(is_current(hits[0]))
            event=threading.Event();event.set();index_files(db,[source],cancel=event)
            self.assertTrue(search(db,'rekening')[0]['stale'])
            index_files(db,[source]);self.assertFalse(search(db,'rekening'));self.assertEqual(search(db,'Changed')[0]['page'],1)
    def test_bad_and_protected_files_do_not_stop_index_and_sql_is_literal(self):
        from archive_index import index_files,search
        with tempfile.TemporaryDirectory() as folder:
            p=Path(folder);bad=p/'bad.pdf';bad.write_bytes(b'bad');good=p/'good.pdf';protected=p/'secure.pdf'
            d=fitz.open();d.new_page().insert_text((40,40),'Find me');d.save(good);d.save(protected,encryption=fitz.PDF_ENCRYPT_AES_256,user_pw='secret');d.close()
            result=index_files(p/'db.sqlite',[bad,protected,good]);self.assertEqual(len(result['errors']),2)
            self.assertEqual(len(search(p/'db.sqlite','Find')),1)
            self.assertEqual(search(p/'db.sqlite',"' OR 1=1 --"),[])

class QueueTests(unittest.TestCase):
    def test_crash_after_owned_pdf_publication_recovers_as_completed(self):
        import json
        from ocr_queue import Queue,run_queue
        from ocr_engine import make_searchable
        with tempfile.TemporaryDirectory() as folder:
            p=Path(folder);source=p/'source.pdf';d=fitz.open();d.new_page().insert_text((40,40),'Searchable existing document');d.save(source);d.close()
            q=Queue(p/'queue.sqlite');q.add([source],p/'output',{})
            job=q.claim();make_searchable(str(source),job['output'],'unused',options=json.loads(job['options']))
            q.recover();run_queue(q.path,'unused','nld+eng');self.assertEqual(q.jobs()[0]['state'],'completed')

    def test_persist_pause_retry_continue_and_destination_collision(self):
        from ocr_queue import Queue,run_queue
        with tempfile.TemporaryDirectory() as folder:
            p=Path(folder);a=p/'a.pdf';b=p/'b.pdf';a.write_bytes(b'a');b.write_bytes(b'b');out=p/'out';out.mkdir();(out/'a_OCR.pdf').write_bytes(b'keep')
            q=Queue(p/'queue.sqlite');q.add([a,b],out,{'dpi':300});jobs=q.jobs();self.assertNotEqual(jobs[0]['output'],str(out/'a_OCR.pdf'))
            seen=[]
            def runner(source,output,*args,**kwargs):
                seen.append(source)
                if Path(source).name=='a.pdf':raise ValueError('broken')
                Path(output).write_bytes(b'pdf');return output
            run_queue(q.path,'exe','nld+eng',runner=runner)
            jobs=q.jobs();self.assertEqual([r['state'] for r in jobs],['failed','completed']);self.assertEqual((out/'a_OCR.pdf').read_bytes(),b'keep')
            q.retry(jobs[0]['id']);self.assertEqual(q.jobs()[0]['state'],'queued')
            q.claim();q.recover();self.assertEqual(q.jobs()[0]['state'],'paused')
            q.retry(jobs[0]['id']);cancel=threading.Event();cancel.set();run_queue(q.path,'exe','nld+eng',cancel=cancel,runner=runner);self.assertEqual(q.jobs()[0]['state'],'queued')

if __name__=='__main__':unittest.main()
