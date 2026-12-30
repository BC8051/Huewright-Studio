import sys, os, shutil, sqlite3, traceback
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory
sys.path.insert(0,'/home/claude/work/qa-records'); sys.path.insert(0,'/home/claude/work/qa-records/tests')
import numpy as np
from tone_relay import card_import, client_proof
from tone_relay.card_journal import Journal
c=Counter(); ex={}
with TemporaryDirectory() as f:
    f=Path(f).resolve(); card=f/'card/DCIM'; card.mkdir(parents=True)
    for i in range(150): (card/f'DSCF{i:04}.JPG').write_bytes(os.urandom(500))
    t=f/'t'; t.mkdir()
    def go(j,target):
        with Journal(j) as jr: r=card_import.run(card_import.scan(f/'card'),card_import.Choice(f/'card',target),jr); return r,jr.lost
    r,_=go(f/'j.sqlite3',t); print(r.copied,(f/'j.sqlite3').stat().st_size, os.listdir(f))
    good=(f/'j.sqlite3').read_bytes()
    s=client_proof.Selections(f/'s.sqlite3')
    for k in range(5): s.add(f'CODE{k}','t',[client_proof.Item(i,card/f'DSCF{i:04}.JPG',0,500,1,'1.abc') for i in range(150)])
    sg=(f/'s.sqlite3').read_bytes(); print(len(sg))
    for seed in range(120):
        rng=np.random.default_rng(seed)
        for name,data in (('j',good),('s',sg)):
            d=bytearray(data); how=('page','bits','cut','head','text')[rng.integers(5)]
            if how=='page': at=int(rng.integers(0,len(d)//4096))*4096; d[at:at+4096]=rng.bytes(4096)
            elif how=='bits':
                for _ in range(rng.integers(1,30)): d[rng.integers(100,len(d))]^=1<<int(rng.integers(8))
            elif how=='cut': d=d[:rng.integers(1,len(d))]
            elif how=='head': d[:100]=rng.bytes(100)
            else: d=bytearray(b'hello')
            p=f/f'd{name}'; 
            for x in f.glob(f'd{name}*'): x.unlink()
            p.write_bytes(d)
            try:
                if name=='j':
                    before=set(os.listdir(t)); r,lost=go(p,t); new=set(os.listdir(t))-before; k=f'journal {how}: ok, lost={bool(lost)}, copied again {bool(new)}'
                    for n in new: (t/n).unlink()
                else:
                    q=client_proof.Selections(p); q.new_code(); q.add('NEW1','x',[]); n=sum(len(q.items(o.code)) for o in q.all()); k=f'selections {how}: ok, '+('all' if n==750 else 'some')
            except Exception as e:
                k=f'{name} {how}: {type(e).__name__} {str(e)[:50]}'; ex.setdefault(k,[(x.name,x.lineno) for x in traceback.extract_tb(e.__traceback__)][-4:])
            c[k]+=1
for k,n in sorted(c.items()): print(n,k,ex.get(k,''))
