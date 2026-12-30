import sys,os; sys.path.insert(0,'/home/claude/work/v310')
from pathlib import Path; from tempfile import mkdtemp; from time import time_ns; import inspect
from tone_relay.edit_state import *; from tone_relay.edit_state import EditStore,EditSettings,file_signature
from tone_relay.color import Color
d=Path(mkdtemp()); (d/'one').mkdir()
def f(n,k,t): p=d/n; p.write_bytes(bytes([k])*230000); os.utime(p,ns=((1700000000+t)*10**9,)*2); return p
a,b=f('one/a.jpg',1,0),f('one/b.jpg',2,7); s=EditStore(d/'c.sqlite3'); S=lambda v: EditSettings(grade=Color(exposure=v))
for p,v in ((a,.6),(b,.3)): s.save_many([(p,file_signature(p),time_ns(),S(v))])
a.rename(d/'x'); b.rename(a); (d/'x').rename(d/'b.jpg'); there=d/'b.jpg'
print(inspect.signature(s.find_moved)); s=EditStore(d/'c.sqlite3'); s.read_many([a]); r=s.find_moved({a:file_signature(a)}); print(r)
s.note_moved({str(b):a}); s.save_many([(a,file_signature(a),time_ns(),S(.3))])
s=EditStore(d/'c.sqlite3'); s.read_many([there]); print('then', s.find_moved({there:file_signature(there)}))
