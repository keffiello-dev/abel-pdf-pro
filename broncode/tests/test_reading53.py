import unittest
import fitz
from ocr_engine import column_order,add_text_layer
from ocr_benchmark import metrics

def word(text,x,y):
    return {'text':text,'confidence':98,'points':[fitz.Point(x,y),fitz.Point(x+40,y),fitz.Point(x+40,y+18),fitz.Point(x,y+18)]}

class ReadingTests(unittest.TestCase):
    def test_clear_columns_are_read_column_by_column(self):
        words=[]
        for i in range(4):words.extend([word('left'+str(i),30,50+i*30),word('right'+str(i),300,50+i*30)])
        self.assertEqual([w['text'] for w in column_order(words,500)],[f'left{i}' for i in range(4)]+[f'right{i}' for i in range(4)])
        d=fitz.open();p=d.new_page(width=500,height=600);add_text_layer(p,words)
        text=p.get_text().split();self.assertEqual(text,[f'left{i}' for i in range(4)]+[f'right{i}' for i in range(4)]);d.close()
    def test_spanning_header_keeps_original_order(self):
        words=[word(str(i),30 if i%2 else 300,50+i*30) for i in range(8)]
        heading=word('heading',20,20);heading['points'][1].x=450;heading['points'][2].x=450
        words.insert(0,heading);self.assertEqual(column_order(words,500),words)
    def test_error_metric_counts_substitution_deletion_and_insertion(self):
        self.assertEqual(metrics('one two three','one four three')[0],33.333)
        self.assertEqual(metrics('one two','one')[0],50)
        self.assertEqual(metrics('one two','one two three')[0],50)
        self.assertEqual(metrics('One  two','one\ntwo'),(0,0))

if __name__=='__main__':unittest.main()
