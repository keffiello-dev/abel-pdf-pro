"""Metadata-only document quality audit. Coverage and confidence are not accuracy."""
import fitz
from ocr_engine import analyze_page
from ocr_correction import list_words

def audit_document(doc, progress=None, cancel=None):
    rows=[]
    for number,page in enumerate(doc):
        if cancel and cancel.is_set():return None
        analysis=analyze_page(page)
        words=page.get_text('words')
        area=max(1,page.cropbox.get_area())
        coverage=min(1,sum(fitz.Rect(w[:4]).get_area() for w in words)/area)
        warnings=[]
        if not words:warnings.append('missing_text')
        if coverage<.005:warnings.append('very_low_text_coverage')
        if analysis['needs_ocr']:warnings.append('suspected_scan_or_missing_layer')
        tracking_error=False
        try:tracked=list_words(page)
        except ValueError:
            tracked=[];tracking_error=True;warnings.append('invalid_ocr_tracking')
        low=sum(not w.get('corrected') and isinstance(w.get('confidence'),(float,int)) and w['confidence']<60 for w in tracked)
        corrected=sum(bool(w.get('corrected')) for w in tracked)
        if low:warnings.append('low_confidence_words')
        rows.append({'page':number+1,**analysis,'words':len(words),'text_coverage':round(coverage,5),
                     'tracked_words':len(tracked),'low_confidence_words':low,'corrected_words':corrected,
                     'confidence_available':bool(tracked) and not tracking_error,'warnings':warnings})
        if progress:progress(number+1,f'Pagina {number+1}/{len(doc)} gecontroleerd')
    return {'schema':1,'pages':rows,'page_count':len(rows),
            'missing_text_pages':[r['page'] for r in rows if 'missing_text' in r['warnings']],
            'suspected_scan_pages':[r['page'] for r in rows if r['needs_ocr']],
            'review_pages':[r['page'] for r in rows if r['warnings']],
            'low_confidence_words':sum(r['low_confidence_words'] for r in rows),
            'corrected_words':sum(r['corrected_words'] for r in rows),
            'recognition_accuracy':None,
            'limitation':'Geen gecontroleerde referentietekst: geen herkenningsnauwkeurigheid of WER gemeten. Lage tekstdekking kan ook een titel, foto of lege pagina zijn. Scores gelden alleen voor veilig gekoppelde ABEL OCR-woorden.'}

def audit_path(path, progress=None, cancel=None):
    with fitz.open(path) as doc:return audit_document(doc,progress,cancel)
