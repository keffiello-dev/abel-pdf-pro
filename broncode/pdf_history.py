"""Disk-backed, bounded PDF history. Never materialize a whole PDF as bytes."""
import tempfile,uuid,shutil
from pathlib import Path

class DiskHistory:
    def __init__(self,parent=None,max_entries=20,max_bytes=512*1024*1024):
        self.folder=Path(tempfile.mkdtemp(prefix='abel-history-',dir=parent))
        self.max_entries=max_entries;self.max_bytes=max_bytes;self.active=None

    def snapshot(self,doc):
        path=self.folder/(uuid.uuid4().hex+'.pdf')
        try:
            doc.save(path,garbage=0,deflate=False,no_new_id=True)
            return path
        except Exception:
            path.unlink(missing_ok=True);raise

    def discard(self,entries):
        for path,_ in entries:
            if path!=self.active:path.unlink(missing_ok=True)
        entries.clear()

    def trim(self,undo,redo):
        # Preserve the newest recovery point even if one PDF exceeds the soft budget.
        while len(undo)+len(redo)>1:
            total=sum(p.stat().st_size for p,_ in undo+redo)
            if len(undo)+len(redo)<=self.max_entries and total<=self.max_bytes:break
            stack=undo if len(undo)>1 else redo
            if not stack:break
            path,_=stack.pop(0)
            if path!=self.active:path.unlink(missing_ok=True)

    def close(self):
        shutil.rmtree(self.folder,ignore_errors=True)
