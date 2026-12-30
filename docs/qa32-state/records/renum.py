"""two ordinary photos (sizes and times of their own) change names; each was edited; and with a place in an album / a snapshot / what a rule gave"""
import sys
sys.path[:0]=['/home/claude/work/qa-records','/home/claude/work/qa-records/benchmarks/integration32']
import wander, os, shutil
from wander import *
from collections import Counter
for what in ('edits','album','snapshot','rule','album, one has nothing else','snapshot, one has nothing else'):
    with TemporaryDirectory() as f:
        w=World(Path(f).resolve(),0,Counter())
        for p in w.files(): p.unlink()
        a,b=(w.new(w.folders[0]/f'{n}.JPG') for n in 'ab')
        os.utime(b,ns=(STAMP+7*10**9,)*2)
        s=Session(w); s.open(w.folders[0])
        for v,p in ((.5,a),(.7,b)):
            t=w.truth[who(p)]
            if not (p==b and 'nothing' in what):
                s.shots[p][0]=v; s.save([p]); t.versions[0]=(v,CatalogMark())
            now=s.signatures[p]
            if 'album' in what: s.store.put_in_album(w.albums[p==b],[(p,now)]); t.albums.add((w.albums[p==b],0))
            if 'snapshot' in what: s.store.add_snapshot(p,now,p.name,state_of(v)); t.snapshots[0,p.name]=v
            if what=='rule': s.store.keep_given([s.store.give(p,now,Gift(state_of(v+1),('r',)))]); t.given=v+1
            s.store.make_prints({p:now})
        w.rename([(a,b),(b,a)])
        s=Session(w); s.open(w.folders[0])
        print(what, {p.name:(who(p),v[0]) for p,v in s.shots.items()}, end=' ')
        try: w.check(s); print('right')
        except AssertionError as e: print('WRONG',str(e)[:200])
