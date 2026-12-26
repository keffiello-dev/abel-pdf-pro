"""Bouwt de Store-uitgave uit het bestaande programma en de broncode. python build_pdf.py <exe> <bron> <uit> <base_library.zip>"""
import sys, marshal, ast, zipfile, importlib.util
from pathlib import Path
from PyInstaller.archive.readers import CArchiveReader
from PyInstaller.archive.writers import CArchiveWriter, ZlibArchiveWriter
import PyInstaller.archive.writers as W
assert sys.version_info[:2]==(3,12)
exe,src,out=map(Path,sys.argv[1:4]); out.mkdir(parents=True,exist_ok=True)
a=CArchiveReader(str(exe)); z=a.open_embedded_archive('PYZ.pyz')
codes={n:z.extract(n) for n,i in z.toc.items() if i[0]!=3}
def text(name):
    s=(src/f'{name}.py').read_text(encoding='utf-8')
    if name=='edition': assert s.count('\nSTORE = False')==1; s=s.replace('\nSTORE = False','\nSTORE = True')
    return s
NEW=['edition','full_save']; names=[f.stem for f in src.glob('*.py') if f.stem in z.toc]+NEW
for n in names: codes[n]=compile(text(n),n+'.py','exec')
r=W.replace_filename_in_code_object; W.replace_filename_in_code_object=lambda c,n:r(c,n.replace('/','\\'))
ent=[(n,None if i[0]==3 else '__init__.py' if i[0]==1 else 'm.py','PYMODULE') for n,i in z.toc.items()]+[(n,'m.py','PYMODULE') for n in NEW]
ZlibArchiveWriter(str(out/'PYZ.pyz'),ent,codes)
class Raw(CArchiveWriter):
    def _write_entry(self,fp,e): n,d,c,k=e; return self._write_blob(fp,d,n,k,compress=c)
def data(n):
    if n=='PYZ.pyz': return (out/'PYZ.pyz').read_bytes()
    if n=='app': return marshal.dumps(compile(text('app'),'app.py','exec'))
    return a.extract(n)
raw=[(n,data(n),i[3],i[4]) for n,i in a.toc.items()]+[(o,b'',False,'o') for o in a.options]
Raw(str(out/'p.pkg'),raw,'python312.dll')
(out/'ABEL PDF Pro.exe').write_bytes(exe.read_bytes()[:a._start_offset]+(out/'p.pkg').read_bytes())
# controle: teruglezen en imports
b=CArchiveReader(str(out/'ABEL PDF Pro.exe')); y=b.open_embedded_archive('PYZ.pyz')
assert set(b.toc)==set(a.toc) and set(y.toc)==set(z.toc)|set(NEW)
assert [i[4] for i in b.toc.values()]==[i[4] for i in a.toc.values()]
assert True in y.extract('edition').co_consts
have=set(y.toc)|set(sys.builtin_module_names)|{n[:-4].replace('/','.').removesuffix('.__init__') for n in zipfile.ZipFile(sys.argv[4]).namelist() if n.endswith('.pyc')}
miss=set()
for n in names:
    for x in ast.walk(ast.parse(text(n))):
        m=[k.name for k in x.names] if isinstance(x,ast.Import) else [x.module] if isinstance(x,ast.ImportFrom) and not x.level else []
        miss|={(n,k) for k in m if k not in have}
print('niet in PYZ (ingebouwde .pyd of optioneel):',sorted(miss)); print('gebouwd',(out/'ABEL PDF Pro.exe').stat().st_size)
# versiegegevens van het programmabestand bijwerken (zelfde lengte, rest blijft gelijk)
import struct
f=out/'ABEL PDF Pro.exe'; d=bytearray(f.read_bytes())
def sub(old,new):
    a_,b_=old.encode('utf-16le'),new.encode('utf-16le').ljust(len(old)*2,b'\0'); n=d.count(a_); assert n,old; d[:]=bytes(d).replace(a_,b_); return n
print('versie',sub('5.6.0.0','5.6.1.0'),sub('ABEL PDF Pro 5.6','ABEL PDF Pro'))
sig=struct.pack('<I',0xFEEF04BD); p=d.find(sig); assert p>0 and d.count(sig)==1
for o in (8,16):
    assert struct.unpack_from('<II',d,p+o)==((5<<16)|6,0); struct.pack_into('<II',d,p+o,(5<<16)|6,1<<16)
f.write_bytes(d)
CArchiveReader(str(f)).open_embedded_archive('PYZ.pyz').extract('full_save')
