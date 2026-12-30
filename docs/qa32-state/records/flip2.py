import sys, sqlite3, tempfile
from pathlib import Path
from contextlib import closing
sys.path.insert(0, sys.argv[1])
from tone_relay.edit_state import *
with tempfile.TemporaryDirectory() as d:
    d=Path(d).resolve(); s=EditStore(d/'c.sqlite3'); ps=[]
    for n in range(400):
        p=d/f'IMG_{n:04}.jpg'; p.write_bytes(str(n).encode()*50); ps.append(p)
    now={p:file_signature(p) for p in ps}
    s.save_many([(p,now[p],5,EditSettings(grade=Color(exposure=.5))) for p in ps])
    raw=s.location.read_bytes()
    for which in range(2):
        i=-1
        for _ in range(which+1): i=raw.find(b'IMG_0200',i+1)
        t=d/f't{which}.sqlite3'; t.write_bytes(raw[:i]+b'IOG'+raw[i+3:])
        st=EditStore(t); r=st.read_many(ps)
        with closing(sqlite3.connect(t)) as db:
            print(which,len(r),st.recovered, st.backup(), db.execute('pragma quick_check').fetchall()[:2], db.execute('pragma integrity_check').fetchall()[:2])
