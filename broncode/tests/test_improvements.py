import unittest,tempfile,io,threading
from pathlib import Path
import fitz
from PIL import Image,ImageDraw,ImageFont
from ocr_engine import analyze_page,make_searchable,read_checkpoint

EXE=str(Path(__file__).resolve().parents[1]/'ocr/tesseract.exe')
def fixture(pages=3,mixed=False,angle=0):
 image=Image.new('RGB',(1000,1200),'white');draw=ImageDraw.Draw(image);font=ImageFont.truetype('C:/Windows/Fonts/arial.ttf',36)
 for i,line in enumerate(['Dit is een Nederlands document.','De rekening is betaald in oktober.','English searchable document text.']):draw.text((60,120+70*i),line,font=font,fill='black')
 if angle:image=image.rotate(angle,expand=False,fillcolor='white')
 b=io.BytesIO();image.save(b,format='PNG');d=fitz.open()
 for i in range(pages):
  p=d.new_page(width=500,height=600);p.insert_image(p.rect,stream=b.getvalue())
  if mixed:p.insert_text((30,40),'A long existing digital title with sufficient characters for older skip logic')
 return d
class ImprovedOCR(unittest.TestCase):
 def test_mixed_page_detected(self):
  d=fixture(mixed=True);self.assertEqual(analyze_page(d[0])['kind'],'mixed');self.assertTrue(analyze_page(d[0])['needs_ocr']);d.close()
 def test_cancel_resume_and_visuals(self):
  with tempfile.TemporaryDirectory() as folder:
   src=Path(folder)/'source.pdf';out=Path(folder)/'output.pdf';d=fixture();d.save(src);pixels=d[0].get_pixmap().samples;d.close();cancel=threading.Event()
   def progress(i,msg):
    if i==2:cancel.set()
   self.assertIsNone(make_searchable(str(src),str(out),EXE,progress=progress,cancel=cancel))
   self.assertFalse(out.exists());self.assertEqual(read_checkpoint(str(out)+'.abel-ocr.work.pdf')['next'],2)
   make_searchable(str(src),str(out),EXE)
   with fitz.open(out) as result:
    self.assertEqual(len(result),3);self.assertTrue(all(p.search_for('Nederlands') for p in result));self.assertEqual(pixels,result[0].get_pixmap().samples)
   self.assertTrue(Path(str(out)+'.ocr-rapport.json').exists())
   import json
   self.assertFalse(json.loads(Path(str(out)+'.ocr-rapport.json').read_text())['checkpoint_repaired'])
 def test_skew_mixed_preserves_links_and_widgets(self):
  with tempfile.TemporaryDirectory() as folder:
   src=Path(folder)/'source.pdf';out=Path(folder)/'output.pdf';d=fixture(1,mixed=True,angle=3)
   d[0].insert_link({'kind':fitz.LINK_URI,'from':fitz.Rect(20,500,150,530),'uri':'https://example.com'})
   widget=fitz.Widget();widget.field_name='naam';widget.field_type=fitz.PDF_WIDGET_TYPE_TEXT;widget.rect=fitz.Rect(20,540,200,565);d[0].add_widget(widget)
   d.set_toc([[1,'Start',1]]);d.save(src);pixels=d[0].get_pixmap().samples;d.close()
   make_searchable(str(src),str(out),EXE)
   with fitz.open(out) as result:
    self.assertTrue(result[0].search_for('English'));self.assertEqual(len(result[0].get_links()),1);self.assertEqual(len(list(result[0].widgets())),1);self.assertEqual(result.get_toc()[0][1],'Start');self.assertEqual(pixels,result[0].get_pixmap().samples)
if __name__=='__main__':unittest.main()
