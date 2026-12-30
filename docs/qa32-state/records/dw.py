import sys, sqlite3
sys.path[:0]=['/home/claude/work/qa-records/benchmarks/integration32']
import wander_window as W, unittest
from collections import Counter
from pathlib import Path
from tone_relay import edit_state, moved_photos
seed=int(sys.argv[1])
F=edit_state.EditStore.find_moved
def find(self,photos,**k):
    r=F(self,photos,**k)
    n=lambda d:sorted(str(p)[-20:] for p in d or ())
    print('  FIND photos',n(photos),'back',n(k.get('back')),'brought',k.get('brought') and {str(p)[-14:]:v for p,v in k['brought'].items()},'others',n(k.get('others')),'unsure',r[1])
    for p,x in r[0].items(): print('    ',str(p)[-20:],W.who(p),'<-',str(x.old)[-20:],'takes',x.takes[-6:],'there',x.there,'kept',str(x.kept)[-6:],'state',x.state and round(x.state.grade.exposure,2),x.mark and x.mark.rating,'c',len(x.copies),'s',[s[2] for s in x.snapshots],'al',len(x.albums))
    return r
edit_state.EditStore.find_moved=find
A=moved_photos.MovedPhotos._apply_moved
def apply(self,found,*a,**k):
    print('  APPLY',{str(p)[-14:]:len(x.snapshots) for p,x in found.items()}); return A(self,found,*a,**k)
moved_photos.MovedPhotos._apply_moved=apply
say=W.Walk.say
def say_(self,*w):
    say(self,*w); print('LOG',self.log[-1],flush=True)
W.Walk.say=say_
ch=W.Walk.check
def dump(self,w,pat):
    with sqlite3.connect(w.catalog.location) as db:
        for t in ('edits','photo_copies','photo_snapshots','album_photos','moved_photos','photo_prints','left_records'):
            cols=[r[1] for r in db.execute(f'pragma table_info({t})')]
            for r in db.execute(f'select * from {t}'):
                d=dict(zip(cols,r))
                if pat in str(r): print('   ',t,{k:(str(v)[-20:] if k in('path','became') else str(v)[-10:] if k!='state' else '') for k,v in d.items()})
def check(self,w):
    try: ch(self,w)
    except AssertionError:
        if len(sys.argv)>2: dump(self,w,sys.argv[2])
        raise
W.Walk.check=check
t=W.Walk(); t.seed=seed; t.count=Counter(); W.Walk.setUpClass(); r=unittest.TestResult(); t.run(r)
print([x[1][-700:] for x in r.failures+r.errors] or 'right')
