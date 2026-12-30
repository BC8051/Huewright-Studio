"""flip.py TREE : one letter of a path/tag damaged in the file"""
import sys, sqlite3, tempfile, traceback
from pathlib import Path
from contextlib import closing
sys.path.insert(0, sys.argv[1])
from tone_relay.edit_state import *
from tone_relay import edit_state; print(edit_state.__file__)
for what,(a,b) in {'letter of a path':(b'/b.jpg',b'/x.jpg'),'path no text':(b'/b.jpg',b'/\xd4.jpg'),'path begins wrong':(b'/b.jpg', b'/\xa0\xffjpg'),'tag no text':(b'tagb',b'ta\xffb')}.items():
  for which in ('all','first','second','third','fourth'):
    with tempfile.TemporaryDirectory() as d:
        d=Path(d).resolve(); s=EditStore(d/'c.sqlite3'); ps=[]
        for n in 'abc':
            p=d/f'{n}.jpg'; p.write_bytes(n.encode()*50); ps.append(p); now=file_signature(p)
            s.save_many([(p,now,5,EditSettings(grade=Color(exposure=.5)))],marks=[(p,now,5,CatalogMark(3,'tag'+n))])
        with closing(sqlite3.connect(s.location)) as db: size=len(db.execute('select state from edits').fetchone()[0])
        raw=s.location.read_bytes()
        assert len(a)==len(b) and a in raw
        if which=='all': raw=raw.replace(a,b)
        else:
            i=-1
            for _ in range(('first','second','third','fourth').index(which)+1): i=raw.find(a,i+1)
            if i<0: continue
            raw=raw[:i]+b+raw[i+len(a):]
        s.location.write_bytes(raw)
        try:
            t=EditStore(s.location); r=t.read_many(ps); m=t.read_marks(ps)
            print(what,which,'->',len(r),len(m),t.recovered)
        except Exception as e:
            print(what,which,'->',type(e).__name__,e, [f.lineno for f in traceback.extract_tb(e.__traceback__)][-3:])
