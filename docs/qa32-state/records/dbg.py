import sys
sys.path[:0]=['/home/claude/work/qa-records','/home/claude/work/qa-records/benchmarks/integration32']
import wander, sqlite3
from collections import Counter
from tone_relay import photo_prints
seed,num=int(sys.argv[1]),int(sys.argv[2])
steps=0
orig=wander.World.check
def dump(self,session):
    db=sqlite3.connect(session.store.location)
    print('--- after',self.log[-1])
    prints={}
    for f in [*self.files(),*self.gone.values()]:
        prints[photo_prints.fingerprint(f,f.stat().st_size)]=wander.who(f)
    who=lambda t: prints.get(t,'?'+str(t)[-6:])
    here='-none-'
    for p in self.files():
        if wander.who(p)==num: here=p; print('  file at',p.relative_to(self.root))
    names={str(here)}|set(sys.argv[3:])
    for t in ('edits','photo_copies','photo_snapshots','album_photos','photo_prints','left_records','moved_photos'):
        cur=db.execute(f'select * from {t}'); cols=[c[0] for c in cur.description]
        for r in cur:
            r=dict(zip(cols,r)); r.pop('state',None)
            if 'print' in r: r['print']=who(r['print'])
            if r.get('print')==num or any(n in str(r['path']) for n in names): print('  ',t,{k:(str(v).split('photos/')[-1]) for k,v in r.items() if k not in('size','modified','marked','name','tag','rating','flag','added')})
def check(self,session):
    try: orig(self,session)
    finally: dump(self,session)
wander.World.check=check
print(wander.sequence(seed,Counter())[0])
