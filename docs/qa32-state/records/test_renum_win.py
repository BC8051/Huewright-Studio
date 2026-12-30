import sys, os
from pathlib import Path
import test_moved_prints32 as t
from test_moved_prints32 import *
from tone_relay.open_rules import Rule
class W(t.Window):
    locals().update(dict.fromkeys(n for n in dir(t.Window) if n.startswith('test')))
    def go(self, what, beside=False):
        paths=[frame(self.photos/f'DSCF{n:04d}.tif', n, (40+n,60)) for n in range(6)]
        for n,p in enumerate(paths): os.utime(p, ns=(STAMP+n*10**9,)*2)
        w=self.window(beside=beside)
        if what=='rule': w.catalog.save_rules([(None, Rule('r', denoise=20))]); w.rule_rows=None
        self.open(w)
        if what=='rule':
            for shot in list(w.photos):
                w._set_gallery(False); w.list.setCurrentRow(w.photos.index(shot)); self.settled(w)
            print('given',len(w.catalog.given))
        self.edit_all(w); self.edited=6
        if what=='album':
            a=w.catalog.add_album('A'); w.catalog.put_in_album(a.id,[(s.path,s.signature) for s in w.photos[:3]])
        if what=='snapshot':
            for s in w.photos: w.catalog.add_snapshot(s.path,s.signature,str(number_of(s.path)),exposure(.5))
        w._prints_soon([s.path for s in w.photos], stored=False)
        self.settled(w); self.close(w)
        change_names({p: paths[(i+1)%6] for i,p in enumerate(paths)})
        w=self.open(self.window(beside=beside))
        wrong=self.wrong(w)
        inside=[number_of(x.path) for x in w.catalog.album_photos(w.catalog.albums()[0].id)[0]] if what=='album' else ''
        snaps={number_of(s.path):[x.name for x in w.catalog.snapshots(s.path)] for s in w.photos} if what=='snapshot' else ''
        print(what,'beside',beside,'WRONG:',wrong,'asked',self.asked,'told',self.told,inside,snaps)
        self.close(w)
    def test_plain(self): self.go('')
    def test_album(self): self.go('album')
    def test_snapshot(self): self.go('snapshot')
    def test_rule(self): self.go('rule')
    def test_plain_b(self): self.go('',True)
    def test_album_b(self): self.go('album',True)
