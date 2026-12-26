import unittest, tempfile, json, sys, zipfile
from pathlib import Path
import fitz

_parent=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(_parent/('setup56' if (_parent/'setup56').exists() else 'installatiebroncode')))
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))

class Release52(unittest.TestCase):
    def test_high_mean_still_flags_uncertain_words(self):
        from ocr_engine import word_quality
        words=[{'text':'zeker','confidence':98,'points':[fitz.Point(1,1),fitz.Point(20,1),fitz.Point(20,10),fitz.Point(1,10)]} for _ in range(9)]
        words.append({'text':'twijfel','confidence':12,'points':[fitz.Point(30,1),fitz.Point(50,1),fitz.Point(50,10),fitz.Point(30,10)]})
        quality=word_quality(words)
        self.assertTrue(quality['review']);self.assertEqual(quality['low_confidence_words'],1)
        self.assertEqual(quality['uncertain_words'][0]['text'],'twijfel')
        json.dumps(quality)

    def test_history_is_on_disk_bounded_and_cleans(self):
        from pdf_history import DiskHistory
        with tempfile.TemporaryDirectory() as folder:
            store=DiskHistory(folder,max_entries=2,max_bytes=200000)
            d=fitz.open();d.new_page().insert_text((50,50),'origineel')
            paths=[store.snapshot(d) for _ in range(3)]
            stack=[(p,0) for p in paths];store.trim(stack,[])
            self.assertEqual(len(stack),2);self.assertFalse(Path(paths[0]).exists())
            self.assertTrue(all(isinstance(p,Path) and p.exists() for p,_ in stack))
            store.close();self.assertFalse(store.folder.exists());d.close()

    def test_installer_does_not_publish_shortcuts_before_runtime_check(self):
        from install_helpers import install,PRODUCT
        import hashlib
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);payload=root/'payload.zip';data=b'not an executable'
            with zipfile.ZipFile(payload,'w') as z:
                z.writestr('ABEL PDF Pro.exe',data)
                z.writestr('PAYLOAD.json',json.dumps({'product':PRODUCT,'files':{'ABEL PDF Pro.exe':hashlib.sha256(data).hexdigest()}}))
            with self.assertRaisesRegex(RuntimeError,'startcontrole'):install(payload,root/'installed',shortcuts=False,verify_runtime=True)
            self.assertFalse((root/'installed').exists())

    def test_friendly_errors_retain_action(self):
        from job_feedback import friendly_error,progress_label
        self.assertIn('andere map',friendly_error(PermissionError('denied')))
        self.assertIn('3/10',progress_label(3,10,20))

    def test_retry_does_not_trade_coverage_for_confidence(self):
        from ocr_engine import choose_retry
        words=[{'confidence':60,'points':[fitz.Point(0,0)]*4,'text':'word'}]*10
        sparse=[{'confidence':99,'points':[fitz.Point(0,0)]*4,'text':'word'}]*2
        self.assertFalse(choose_retry(words,sparse))

    def test_marker_write_failure_keeps_existing_installation(self):
        from install_helpers import install,PRODUCT,MARKER
        from unittest.mock import patch
        import hashlib
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);payload=root/'payload.zip';data=b'original'
            with zipfile.ZipFile(payload,'w') as z:
                z.writestr('ABEL PDF Pro.exe',data)
                z.writestr('PAYLOAD.json',json.dumps({'product':PRODUCT,'files':{'ABEL PDF Pro.exe':hashlib.sha256(data).hexdigest()}}))
            target=root/'installed';install(payload,target,shortcuts=False,verify_runtime=False)
            original=Path.write_text
            def fail_marker(path,*args,**kwargs):
                if path.name==MARKER:raise OSError(28,'disk full')
                return original(path,*args,**kwargs)
            with patch.object(Path,'write_text',fail_marker):
                with self.assertRaises(OSError):install(payload,target,shortcuts=False,verify_runtime=False)
            self.assertEqual((target/'ABEL PDF Pro.exe').read_bytes(),data)
            self.assertTrue((target/MARKER).exists())

    def test_upgrade_does_not_overwrite_new_payload_with_user_file(self):
        from install_helpers import install,PRODUCT,MARKER
        import hashlib
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);target=root/'installed';target.mkdir()
            (target/'NEW-module.py').write_text('user content')
            (target/MARKER).write_text(json.dumps({'product':'ABEL PDF Pro 5.1','files':{},'shortcuts':[]}))
            payload=root/'payload.zip';data=b'verified module'
            with zipfile.ZipFile(payload,'w') as z:
                z.writestr('new-module.py',data)
                z.writestr('PAYLOAD.json',json.dumps({'product':PRODUCT,'files':{'new-module.py':hashlib.sha256(data).hexdigest()}}))
            with self.assertRaisesRegex(ValueError,'eigen bestand'):install(payload,target,shortcuts=False,verify_runtime=False)
            self.assertEqual((target/'NEW-module.py').read_text(),'user content')

    def test_final_runtime_failure_restores_old_installation(self):
        from install_helpers import install,PRODUCT,MARKER
        from unittest.mock import patch
        import hashlib
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);target=root/'installed';target.mkdir()
            (target/'ABEL PDF Pro.exe').write_bytes(b'old')
            (target/MARKER).write_text(json.dumps({'product':'ABEL PDF Pro 5.1','files':{'ABEL PDF Pro.exe':'old-hash'},'shortcuts':[]}))
            data=b'new';payload=root/'payload.zip'
            with zipfile.ZipFile(payload,'w') as z:
                z.writestr('ABEL PDF Pro.exe',data)
                z.writestr('PAYLOAD.json',json.dumps({'product':PRODUCT,'files':{'ABEL PDF Pro.exe':hashlib.sha256(data).hexdigest()}}))
            with patch('install_helpers.verify_executable',side_effect=[None,RuntimeError('startcontrole')]):
                with self.assertRaisesRegex(RuntimeError,'startcontrole'):install(payload,target,shortcuts=False)
            self.assertEqual((target/'ABEL PDF Pro.exe').read_bytes(),b'old')

    def test_resume_missing_journal_is_marked_for_review(self):
        from ocr_engine import make_searchable
        import threading
        with tempfile.TemporaryDirectory() as folder:
            src=Path(folder)/'src.pdf';out=Path(folder)/'out.pdf';doc=fitz.open()
            for i in range(3):doc.new_page().insert_text((50,50),'Bestaande digitale tekst zonder OCR.')
            doc.save(src);doc.close();cancel=threading.Event()
            def progress(i,text):
                if i==2:cancel.set()
            self.assertIsNone(make_searchable(str(src),str(out),'unused',progress=progress,cancel=cancel))
            Path(str(out)+'.abel-ocr.progress.jsonl').write_text('broken journal\n')
            make_searchable(str(src),str(out),'unused')
            report=json.loads(Path(str(out)+'.ocr-rapport.json').read_text())
            self.assertEqual([p['page'] for p in report['pages']],[1,2,3])
            self.assertIn(1,report['review_pages']);self.assertTrue(report['pages'][0]['quality_missing'])

if __name__=='__main__':unittest.main()
