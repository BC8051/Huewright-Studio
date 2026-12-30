from test_moved_prints32 import *
import test_moved_prints32 as t
class B(t.Window):
    locals().update(dict.fromkeys(n for n in dir(t.Window) if n.startswith('test')))
    def go(self, along, rows):
        paths=[frame(self.photos/f'DSCF{n:04d}.tif', n, (40+n,60)) for n in range(4)]
        for n,p in enumerate(paths): os.utime(p, ns=(STAMP+n*10**9,)*2)
        w=self.open(self.window(beside=True)); self.edited=4; self.edit_all(w)
        a=w.catalog.add_album('A')
        if rows: w.catalog.put_in_album(a.id,[(s.path,s.signature) for s in w.photos[:2]]); w._prints_soon(paths, stored=False)
        self.settled(w); self.close(w)
        change_names({p: paths[(i+1)%4] for i,p in enumerate(paths)}, companions=along)
        said=[]
        self.enterContext(patch.object(self.desktop.MainWindow,'_ask_changed',lambda w,text: said.append('changed')))
        self.enterContext(patch.object(self.desktop.MainWindow,'_ask_sidecar',lambda w,shot: said.append('sidecar')))
        for k in range(2):
            w=self.open(self.window(beside=True))
            inside=[number_of(x.path) for x in w.catalog.album_photos(a.id)[0]]
            print('RESULT along',along,'rows',rows,'session',k,'WRONG',self.wrong(w),'asked',self.asked,'told',self.told,'said',said,'album',inside, flush=True)
            self.close(w)
    def test_1(self): self.go(False,False)
    def test_2(self): self.go(True,False)
    def test_3(self): self.go(False,True)
    def test_4(self): self.go(True,True)
