"""Compact page index with details read on demand; legacy JSON remains supported."""
import json
from pathlib import Path

class Report:
    def __init__(self,pdf):
        self.path=Path(str(pdf)+'.ocr-paginas.jsonl');self.offsets={};self.pages=[];self.review_pages=[];self.legacy=None
        if self.path.exists():
            with self.path.open('rb') as f:
                while True:
                    offset=f.tell();line=f.readline()
                    if not line:break
                    row=json.loads(line);number=row['page'];self.offsets[number]=offset
                    compact={k:v for k,v in row.items() if k!='uncertain_words'}
                    self.pages.append(compact)
                    if row.get('review'):self.review_pages.append(number)
        else:
            self.legacy=json.loads(Path(str(pdf)+'.ocr-rapport.json').read_text(encoding='utf-8'))
            self.pages=self.legacy['pages'];self.review_pages=self.legacy.get('review_pages',[])
    def page(self,number):
        if self.legacy:return next(row for row in self.pages if row['page']==number)
        with self.path.open('rb') as f:
            f.seek(self.offsets[number]);return json.loads(f.readline())
    def __getitem__(self,key):return getattr(self,key)
    def get(self,key,default=None):return getattr(self,key,default)

def page_details(report,number):
    return report.page(number) if isinstance(report,Report) else next(r for r in report['pages'] if r['page']==number)
