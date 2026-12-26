"""Conservative column ordering with spanning headings and tabular-row guard."""
def bounds(word):
    p=word['points'];return min(v.x for v in p),min(v.y for v in p),max(v.x for v in p),max(v.y for v in p)

def order_words(words,page_width):
    if len(words)<8:return words
    if any(abs(w['points'][1].y-w['points'][0].y)>abs(w['points'][1].x-w['points'][0].x)*.18 for w in words):return words
    # Identify dominant left/right regions using word centres, excluding wide heads.
    narrow=[w for w in words if bounds(w)[2]-bounds(w)[0]<page_width*.45]
    if len(narrow)<8:return words
    intervals=sorted((bounds(w)[0],bounds(w)[2]) for w in narrow);edge=intervals[0][1];gaps=[]
    for left,right in intervals[1:]:
        if left-edge>=max(24,page_width*.04):gaps.append((left-edge,(left+edge)/2))
        edge=max(edge,right)
    if not gaps:return band_order(words,page_width)
    split=max(gaps)[1];spanning=[w for w in words if bounds(w)[0]<split<bounds(w)[2]]
    left=[w for w in words if bounds(w)[2]<=split];right=[w for w in words if bounds(w)[0]>=split]
    if min(len(left),len(right))<4:return words
    # Preserve row-major numeric tables rather than confusing them with columns.
    numeric=sum(any(c.isdigit() for c in w['text']) and not any(c.isalpha() for c in w['text']) for w in narrow)
    if numeric>len(narrow)*.35:return words
    if not spanning:return left+right
    # Only split at headings/footers outside the column body; interior spanning
    # lines require a more sophisticated layout model and retain original order.
    body_top=min(bounds(w)[1] for w in left+right);body_bottom=max(bounds(w)[3] for w in left+right)
    if any(bounds(w)[1]<body_bottom and bounds(w)[3]>body_top for w in spanning):return words
    before=[w for w in spanning if bounds(w)[3]<=body_top];after=[w for w in spanning if bounds(w)[1]>=body_bottom]
    return before+left+right+after

def band_order(words,page_width):
    import statistics
    numeric=sum(any(c.isdigit() for c in w['text']) and not any(c.isalpha() for c in w['text']) for w in words)
    if numeric>len(words)*.35:return words
    tolerance=statistics.median(bounds(w)[3]-bounds(w)[1] for w in words)*.6
    lines=[]
    for w in sorted(words,key=lambda w:(bounds(w)[1],bounds(w)[0])):
        if not lines or abs(bounds(w)[1]-bounds(lines[-1][0])[1])>tolerance:lines.append([])
        lines[-1].append(w)
    for line in lines:line.sort(key=lambda w:bounds(w)[0])
    line_gaps=[]
    for line in lines:
        intervals=sorted((bounds(w)[0],bounds(w)[2]) for w in line);edge=intervals[0][1];found=[]
        for left,right in intervals[1:]:
            if left-edge>=max(24,page_width*.08):found.append((edge,left))
            edge=max(edge,right)
        line_gaps.append(found)
    choices=[(a+b)/2 for gaps in line_gaps for a,b in gaps]
    if not choices:return words
    split=max(choices,key=lambda x:sum(any(a<x<b for a,b in gaps) for gaps in line_gaps))
    body=[i for i,gaps in enumerate(line_gaps) if any(a<split<b for a,b in gaps)]
    if len(body)<3:return words
    first,last=min(body),max(body)
    if any(i not in body for i in range(first,last+1)):return words
    left=[];right=[]
    for line in lines[first:last+1]:
        for w in line:(left if (bounds(w)[0]+bounds(w)[2])/2<split else right).append(w)
    if min(len(left),len(right))<4:return words
    return [w for line in lines[:first] for w in line]+left+right+[w for line in lines[last+1:] for w in line]
