"""Explicit matching-bookmark and chapter-reference update plans."""
import re,fitz
from page_text import page_text,search_page
from selected_edit import replace_selected_text

def prepare_links(doc,headings,bookmarks=False,references=False,contents=False):
    mapping={v['old']:v['new'] for v in headings};result={'bookmarks':[],'references':[],'contents':[],'toc':doc.get_toc(simple=False)}
    if bookmarks:
        for index,entry in enumerate(result['toc']):
            match=re.match(r'^(\d+)\.\s+(.+)',entry[1])
            if not match:continue
            old=int(match[1]);title=match[2].strip().casefold()
            matching=[v for v in headings if v['old']==old and v['page']+1==entry[2] and v['title'].split('.',1)[1].strip().casefold().startswith(title)]
            if matching and mapping[old]!=old:result['bookmarks'].append((index,str(mapping[old])+'. '+match[2]))
    if references:
        seen=set()
        for page in doc:
            text=page_text(page)
            for match in re.finditer(r'\b(hoofdstuk|paragraaf)\s+(\d+)(?!\d|\.\d)',text,re.I):
                old=int(match[2]);new=mapping.get(old,old)
                if new==old:continue
                phrase=match[0];replacement=match[1]+' '+str(new)
                for rect in search_page(page,phrase,whole_word=True):
                    if rect.height>40:continue
                    key=(page.number,tuple(round(x,2) for x in rect),phrase)
                    if key in seen:continue
                    seen.add(key);result['references'].append(dict(page=page.number,rect=tuple(rect),old=phrase,new=replacement))
    if contents:
        seen=set()
        for page in doc:
            for line in page_text(page).splitlines():
                caption=re.sub(r'\s+\.{2,}\s*\d+\s*$','',line).strip()
                matching=[v for v in headings if v['title'].strip()==caption and v['old']!=v['new']]
                if not matching:continue
                item=matching[0];prefix=str(item['old'])+'.'
                for area in search_page(page,caption):
                    for rect in search_page(page,prefix,whole_word=True):
                        if not area.intersects(rect) or abs(rect.x0-area.x0)>.5:continue
                        if any(v['page']==page.number and fitz.Rect(v['rect']).intersects(rect) for v in headings):continue
                        key=(page.number,tuple(round(x,2) for x in rect))
                        if key in seen:continue
                        seen.add(key);result['contents'].append(dict(page=page.number,rect=tuple(rect),old=prefix,new=str(item['new'])+'.'))
    return result

def apply_links(doc,links):
    for item in links['references']+links.get('contents',[]):
        current=' '.join(page_text(doc[item['page']],item['rect']).split())
        if current.casefold()!=item['old'].casefold():raise ValueError('Een tekstverwijzing is gewijzigd. Maak een nieuw overzicht.')
    for item in links['references']+links.get('contents',[]):replace_selected_text(doc,item['page'],item['rect'],item['new'])
    if links['bookmarks']:
        toc=[list(v) for v in links['toc']]
        for index,title in links['bookmarks']:toc[index][1]=title
        doc.set_toc(toc)
    return len(links['bookmarks']),len(links['references']),len(links.get('contents',[]))
