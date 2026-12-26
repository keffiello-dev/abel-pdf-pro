import json,tempfile,unittest,tracemalloc
from pathlib import Path
import fitz
from ocr_reports import Report
from pdf_workers import export_text

class StreamingTests(unittest.TestCase):
    def test_report_keeps_only_compact_index_and_reads_selected_page(self):
        with tempfile.TemporaryDirectory() as folder:
            pdf=Path(folder)/'scan.pdf';path=Path(str(pdf)+'.ocr-paginas.jsonl')
            with path.open('w',encoding='utf-8') as f:
                for i in range(10000):f.write(json.dumps({'page':i+1,'review':i%2==0,'uncertain_words':[{'text':'twijfel'*100,'rect':[1,2,3,4]}]*20})+'\n')
            report=Report(pdf);self.assertEqual(len(report.pages),10000);self.assertEqual(len(report.review_pages),5000)
            self.assertTrue(all('uncertain_words' not in row for row in report.pages))
            self.assertEqual(len(report.page(9999)['uncertain_words']),20)
    def test_legacy_report_compatible(self):
        with tempfile.TemporaryDirectory() as folder:
            pdf=Path(folder)/'scan.pdf';Path(str(pdf)+'.ocr-rapport.json').write_text(json.dumps({'pages':[{'page':1,'uncertain_words':[]}],'review_pages':[1]}))
            report=Report(pdf);self.assertEqual(report.page(1)['page'],1);self.assertEqual(report.review_pages,[1])
    def test_cancelled_text_does_not_replace_existing_output(self):
        with tempfile.TemporaryDirectory() as folder:
            p=Path(folder);d=fitz.open()
            for i in range(10):d.new_page().insert_text((40,40),f'Pagina {i+1}')
            d.save(p/'source.pdf');d.close();target=p/'out.txt';target.write_text('existing')
            class Cancel:
                calls=0
                def is_set(self):self.calls+=1;return self.calls>3
            self.assertFalse(export_text(p/'source.pdf',target,cancel=Cancel()))
            self.assertEqual(target.read_text(),'existing');self.assertEqual(list(p.glob('*.tmp')),[])
            self.assertTrue(export_text(p/'source.pdf',target,pages=[9,0]));text=target.read_text()
            self.assertTrue(text.startswith('--- Pagina 10 ---'));self.assertIn('--- Pagina 1 ---',text)

if __name__=='__main__':unittest.main()
