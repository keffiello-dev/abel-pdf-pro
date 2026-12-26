"""Continuous asynchronous PDF canvas with bounded cache and full scan analysis."""
import os,tempfile,bisect,math,io,time
from pathlib import Path
from collections import OrderedDict
import fitz
from PIL import Image,ImageTk
from ocr_engine import analyze_page,make_searchable
from pdf_workers import RenderService

def page_layout(doc,zoom,width):
    result=[];y=20
    for p in doc:
        w,h=p.rect.width*zoom,p.rect.height*zoom;result.append((max(30,(width-w)/2),y,w,h));y+=h+24
    return result

def scan_candidate(page):return analyze_page(page)['needs_ocr']

def install_viewer(cls):
    original_init=cls.__init__;original_click=cls._canvas_click;original_cleanup=cls.cleanup;original_drag=cls._canvas_drag
    def init(self,*args,**kwargs):
        original_init(self,*args,**kwargs)
        self._layout=[];self._photos={};self._layout_key=None;self._scroll_job=None;self._closed=False
        self._generation=0;self._pending=set();self._cache=OrderedDict();self._cache_bytes=0;self._worker_error=False
        self._source_revision=None;self._snapshots=[];self._service=RenderService();self._scan_counts={};self._scan_next=0;self._thumb_buttons={}
        self._poll_job=self.app.after(25,self._poll_worker)
        self.canvas.configure(yscrollcommand=self._scroll_changed,yscrollincrement=16)
        self.canvas.bind('<Button-1>',self._canvas_click)
        self.thumb_canvas.bind('<MouseWheel>',lambda e:self.thumb_canvas.yview_scroll(-int(e.delta/120)*3,'units'))
    def source(self):
        if self._source_revision!=self.revision:
            fd,path=tempfile.mkstemp(prefix='abel-view-doc-',suffix='.pdf');os.close(fd)
            try:
                if self.revision==0 and not self.modified and not self.doc.needs_pass:self._service.prepare_copy(path,self.path)
                else:self.doc.save(path,garbage=0,deflate=False,no_new_id=True)
            except Exception:
                os.remove(path);raise
            self._service.retire(self._snapshots)
            self._source_revision=self.revision;self._source=path;self._snapshots=[path]
            self._scan_counts={};self._scan_next=0
        return self._source
    def scan_next(self):
        if self._scan_next<len(self.doc) and not self._closed:
            end=min(len(self.doc),self._scan_next+8)
            self._service.submit('analyze',self._worker_source(),list(range(self._scan_next,end)),self._generation)
            self._scan_next=end
    def poll(self):
        if self._closed:return
        import queue
        try:
            # Limit UI work per tick so image decoding cannot monopolize Tk.
            until=time.monotonic()+.035
            while time.monotonic()<until:
                response=self._service.results.get_nowait()
                if response['generation']!=self._generation:continue
                if response.get('error'):
                    self.app.status.set('PDF-verwerking: '+response['error']);self._worker_error=True
                    self._pending.clear()
                if response.get('op')=='analyze':
                    for item in response.get('results',[]):self._scan_counts[item['page']]=item
                    if self._scan_next<len(self.doc):self._scan_more()
                    else:
                        count=sum(a['needs_ocr'] for a in self._scan_counts.values())
                        if count:self.app.status.set(f'{count} scan/gemengde pagina’s gevonden in {len(self.doc)} pagina’s. Gebruik PDF doorzoekbaar maken.')
                elif response.get('op')=='thumbnail':
                    for item in response.get('results',[]):
                        i=item['page']
                        if i in self._thumb_buttons:
                            with Image.open(io.BytesIO(item['png'])) as image:photo=ImageTk.PhotoImage(image)
                            self.thumb_photos[i]=photo;self._thumb_buttons[i].configure(image=photo,compound='top')
                else:
                    for item in response.get('results',[]):
                        i=item['page'];self._pending.discard(i)
                        with Image.open(io.BytesIO(item['png'])) as image:photo=ImageTk.PhotoImage(image)
                        size=item['width']*item['height']*4
                        self._cache[i]=(photo,size);self._cache_bytes+=size
                    self._paint_visible()
        except queue.Empty:pass
        self._poll_job=self.app.after(25,self._poll_worker)
    def changed(self,a,b):
        self.vbar.set(a,b)
        if not self._closed and self._scroll_job is None:self._scroll_job=self.app.after(10,self._paint_visible)
    def paint(self):
        self._scroll_job=None
        if not self._layout or self._closed or self.doc.is_closed:return
        top=self.canvas.canvasy(0);bottom=top+self.canvas.winfo_height();starts=[p[1] for p in self._layout]
        first=max(0,bisect.bisect_right(starts,top)-1);last=min(len(starts),bisect.bisect_right(starts,bottom)+1)
        visible=set(range(first,last));prefetch=set(range(max(0,first-1),min(len(starts),last+1)))
        for i in list(self._photos):
            if i not in visible:self.canvas.delete(f'page{i}');del self._photos[i]
        missing=[]
        for i in sorted(prefetch,key=lambda n:(n not in visible,abs(n-first))):
            if i in self._cache:
                self._cache.move_to_end(i)
                if i in visible and i not in self._photos:
                    photo,size=self._cache[i];x,y,w,h=self._layout[i]
                    self.canvas.delete(f'page{i}');self.canvas.create_image(x,y,image=photo,anchor='nw',tags=f'page{i}');self._photos[i]=photo
            elif i not in self._pending and not self._worker_error:
                if i in visible:
                    x,y,w,h=self._layout[i];self.canvas.delete(f'page{i}')
                    self.canvas.create_rectangle(x,y,x+w,y+h,fill='#ffffff',outline='#ccd0d4',tags=f'page{i}')
                    self.canvas.create_text(x+20,y+25,text=f'Pagina {i+1} laden…',anchor='nw',fill='#555555',tags=f'page{i}')
                missing.append(i);self._pending.add(i)
        for i in missing:self._service.submit('render',self._worker_source(),[i],self._generation,self.render_zoom)
        # Cached PhotoImages are managed under a 64 MiB budget; visible images stay alive.
        for i in list(self._cache):
            if (self._cache_bytes>64*1024*1024 or len(self._cache)>10) and i not in visible:
                _,size=self._cache.pop(i);self._cache_bytes-=size
        self.canvas.delete('hits')
        self.canvas.delete('ocr-review')
        for no,words in getattr(self,'_ocr_review',{}).items():
            if no in visible:
                x,y,w,h=self._layout[no];z=self.render_zoom
                for word in words:
                    r=fitz.Rect(word['rect'])*self.doc[no].rotation_matrix
                    self.canvas.create_rectangle(x+r.x0*z,y+r.y0*z,x+r.x1*z,y+r.y1*z,outline='#d66a00',width=2,dash=(3,2),tags='ocr-review')
        for no,r in self.search_hits:
            if no in visible:
                x,y,w,h=self._layout[no];r=fitz.Rect(r)*self.doc[no].rotation_matrix;z=self.render_zoom
                self.canvas.create_rectangle(x+r.x0*z,y+r.y0*z,x+r.x1*z,y+r.y1*z,outline='#ff9900',width=3,tags='hits')
        current=len(starts)-1 if self.canvas.yview()[1]>=.9999 else max(0,bisect.bisect_right(starts,top+40)-1)
        if self.selection_start is None and not self.ink_points and self.page_index!=current:self.page_index=current;self.app.refresh_status()
        self._render_target=self.page_index;self.render_x,self.render_y=self._layout[self.page_index][:2]
    def render(self,highlights=None):
        self._render_after_id=None
        if self._closed or self.doc.is_closed or not len(self.doc):return
        z=self.effective_zoom();target=self.page_index
        geometry=(len(self.doc),self.revision)
        if geometry!=getattr(self,'_geometry_key',None):
            self._dimensions=[(p.rect.width,p.rect.height) for p in self.doc];self._geometry_key=geometry
        z=min(z,math.sqrt(6000000/max(w*h for w,h in self._dimensions)))
        width=max(self.canvas.winfo_width(),max(w*z for w,h in self._dimensions)+60)
        key=(geometry,round(z,5),width)
        if key!=self._layout_key:
            self._generation+=1;self._service.generation=self._generation;self._pending.clear();self._cache.clear();self._cache_bytes=0
            self.canvas.delete('all');self._photos={};self._layout=page_layout(self.doc,z,width);self._layout_key=key;self.render_zoom=z
            self.canvas.configure(scrollregion=(0,0,width,self._layout[-1][1]+self._layout[-1][3]+24))
            self._worker_source();self._scan_next=0;self._scan_more();self.refresh_thumbnails()
        if target!=getattr(self,'_render_target',None) or highlights:
            y=self._layout[target][1]
            if highlights:
                r=fitz.Rect(highlights[0])*self.doc[target].rotation_matrix;y+=max(0,r.y0*z-80)
            total=self._layout[-1][1]+self._layout[-1][3]+24;self.canvas.yview_moveto(max(0,(y-20)/total))
        self._render_target=target;self._paint_visible()
    def goto(self,n):
        if 0<=n<len(self.doc):self.page_index=n;self._render_target=None;self.render();self.app.refresh_status()
    def wheel(self,e):
        if e.state&4:
            self.zoom=max(.25,min(5,self.effective_zoom()*(1.1 if e.delta>0 else 1/1.1)));self.fit_mode='custom';self._render_target=None;self.render()
        else:self.canvas.yview_scroll(-max(1,abs(round(e.delta/120)))*(1 if e.delta>0 else -1)*3,'units')
        return 'break'
    def click(self,event):
        cy=self.canvas.canvasy(event.y);cx=self.canvas.canvasx(event.x)
        for i,(x,y,w,h) in enumerate(self._layout):
            if y<=cy<=y+h and x<=cx<=x+w:
                self.canvas.focus_set()
                self.page_index=i;self.render_x=x;self.render_y=y;self.app.refresh_status();original_click(self,event);return
    def event_to_page(self,event):
        cx=self.canvas.canvasx(event.x);cy=self.canvas.canvasy(event.y)
        point=fitz.Point((cx-self.render_x)/self.render_zoom,(cy-self.render_y)/self.render_zoom)*self.doc[self.page_index].derotation_matrix
        return cx,cy,point.x,point.y
    def drag(self,event):
        original_drag(self,event)
        if self.selection_rect and self.selection_canvas_id:
            self.canvas.delete(self.selection_canvas_id);r=self.selection_rect*self.doc[self.page_index].rotation_matrix;z=self.render_zoom
            self.selection_canvas_id=self.canvas.create_rectangle(self.render_x+r.x0*z,self.render_y+r.y0*z,self.render_x+r.x1*z,self.render_y+r.y1*z,outline='#1473e6',width=2,dash=(4,2))
    def thumbnails(self):
        if self._closed or self.doc.is_closed:return
        import tkinter as tk
        from tkinter import ttk
        for widget in self.thumb_inner.winfo_children():widget.destroy()
        self._thumb_buttons={};self.thumb_photos={}
        limit=min(len(self.doc),self.thumb_limit)
        for i in range(limit):
            button=tk.Button(self.thumb_inner,text=f'Pagina {i+1}',command=lambda n=i:self.goto(n),bg='#f7f7f7')
            button.page_index=i;button.bind('<ButtonPress-1>',lambda e,n=i:self._thumb_drag_start(n));button.bind('<ButtonRelease-1>',self._thumb_drag_end)
            button.pack(fill='x',padx=5,pady=4);self._thumb_buttons[i]=button
        if limit<len(self.doc):
            ttk.Label(self.thumb_inner,text=f'{limit} van {len(self.doc)} miniaturen').pack()
            ttk.Button(self.thumb_inner,text='Meer miniaturen laden',command=self.load_more_thumbnails).pack(fill='x',padx=8,pady=8)
        source=self._worker_source()
        for start in range(0,limit,4):self._service.submit('thumbnail',source,list(range(start,min(start+4,limit))),self._generation,.13)
    def cleanup(self):
        self._closed=True;self._service.close()
        for task in [self._poll_job,self._scroll_job,getattr(self,"_thumb_after_id",None)]:
            if task:
                try:self.app.after_cancel(task)
                except Exception:pass
        original_cleanup(self)
        # Files can be held by the worker until its shutdown; retry in its watcher thread.
        paths=list(self._snapshots)
        import threading
        def remove():
            self._service.thread.join(timeout=3)
            for path in paths:
                try:os.remove(path)
                except OSError:pass
        threading.Thread(target=remove,daemon=True).start()
    cls.__init__=init;cls._worker_source=source;cls._scan_more=scan_next;cls._poll_worker=poll
    cls._scroll_changed=changed;cls._paint_visible=paint;cls.render=render;cls.goto=goto;cls._wheel=wheel
    cls.refresh_thumbnails=thumbnails;cls._canvas_click=click;cls._event_to_page=event_to_page;cls._canvas_drag=drag;cls.cleanup=cleanup
