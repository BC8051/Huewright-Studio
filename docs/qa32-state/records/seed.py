import sys, shutil, sqlite3
from contextlib import closing
sys.path[:0]=['/home/claude/work/qa-records','/home/claude/work/qa-records/benchmarks/integration32']
import damaged as D
from damaged import *
from tempfile import TemporaryDirectory
want=set(map(int,sys.argv[1:]))
def go():
    with TemporaryDirectory() as folder:
        root=Path(folder).resolve(); whole=root/'whole'; whole.mkdir(); store=EditStore(whole/'c.sqlite3'); photos=[]
        states=[EditSettings(grade=Color(exposure=i/20-1)) for i in range(60)]
        for i,state in enumerate(states):
            path=root/f'{i}.jpg'; path.write_bytes(path.name.encode()*(9+i)); photos.append(path); now=file_signature(path)
            store.save_many([(path,now,5,state),(path_of(path,1),now,5,state)],marks=[(path,now,5,CatalogMark(i%5+1,'t',1)),(path_of(path,1),now,5,CatalogMark(5))])
            store.add_snapshot(path,now,f's{i}',state)
        album=store.add_album('A'); store.put_in_album(album.id,[(p,file_signature(p)) for p in photos]); copy=store.backup(); good=store.location.read_bytes()
        for index in want:
            rng, place = np.random.default_rng(index), root/'now'
            shutil.rmtree(place,ignore_errors=True); place.mkdir(); (place/'catalog-backups').mkdir(); shutil.copyfile(copy, place/'catalog-backups'/copy.name)
            data=bytearray(good); how=('page','bits','cut','head','empty','zeros')[rng.integers(6)]; assert how=='bits'
            n=rng.integers(1,200)
            for _ in range(n): data[rng.integers(100,len(data))]^=1<<int(rng.integers(8))
            f=place/'c.sqlite3'; f.write_bytes(data)
            for t in ('edits','photo_marks','photo_copies','photo_snapshots'):
                rows=list(EditStore._salvage(f,t)); print(index,int(n),t,'salvage',len(rows),len({r[0] for r in rows}),EditStore._whole(f,t), 'garbled', sum(edit_state._garbled(r[4]) for r in rows) if t=='edits' else '')
            a=EditStore(f); print('init',a.recovered,a.refilled); r=a.read_many(photos); print(len(r),a.recovered,a.refilled,len(a.unread),len(a.changed))
            with closing(sqlite3.connect(f)) as db:
                print(db.execute('pragma integrity_check').fetchall()[:3], [x for x, in db.execute('select path from edits') if Path(x) not in photos][:9])
from tone_relay import edit_state
go()
