import sys, sqlite3; sys.path.insert(0,'/home/claude/work/qa-records/benchmarks/integration32')
from collections import Counter
import wander
SEED=int(sys.argv[1]); FROM=int(sys.argv[2]); KEY=sys.argv[3]
real=wander.Session.open
def dump(store):
    with sqlite3.connect(store.location) as db:
        for t in ('edits','photo_marks','photo_copies','photo_snapshots','album_photos','opened_photos','moved_photos','photo_prints','left_records'):
            cols=[r[1] for r in db.execute(f'pragma table_info({t})')]
            for r in db.execute(f'select * from {t}'):
                d=dict(zip(cols,r)); 
                if KEY in str(r) : print('   ',t,{k:(str(v)[-26:] if k in('path','became') else str(v)[-10:] if k!='state' else '') for k,v in d.items()})
def open_(self,folder):
    n=len(self.world.log)
    if n>=FROM:
        print('--- open',folder.name,'at',n); dump(self.store)
        f=self.store.find_moved
        def find(photos,back=(),others=()):
            print('asked', [p.name for p in photos if KEY in p.name], 'back',[p.name for p in back if KEY in p.name],'others',[p.name for p in others])
            r=f(photos,back=back,others=others)
            for p,x in r[0].items(): print('   found',p.name, 'old',x.old and str(x.old)[-25:], 'takes',x.takes,'there',x.there,'kept',x.kept,'copies',[c.number for c in x.copies], x.state and x.state.grade.exposure) if KEY in p.name else None
            return r
        self.store.find_moved=find
    return real(self,folder)
wander.Session.open=open_
e,log=wander.sequence(SEED,Counter()); print(e)
