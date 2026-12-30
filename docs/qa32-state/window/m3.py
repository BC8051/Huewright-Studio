exec(open('/tmp/qaw/m2.py').read().split("which=sys")[0])
from shiboken6 import isValid
r=R.Rig(mkdtemp(),styled=False); R.photos(r.folder); w=r.open(); r.quiet()
steps=sys.argv[1]
def go(m):
    for a in m.actions():
        if a.menu(): a.menu().aboutToShow.emit(); go(a.menu())
r.hands=lambda f: f.close()
def ctx(v):
    v.customContextMenuRequested.emit(v.visualRect(v.model().index(1,0)).center()); r.turn(.05)
for s in steps:
    if s=='b':
        for a in w.menuBar().actions(): go(a.menu())
    if s=='g': gc.collect()
    if s=='s': w.key_actions['detail'].trigger(); r.quiet()
    if s=='c': ctx(w.list)
    if s=='C': ctx(w.gallery)
    if s=='l': w._select_language('zh-Hans')
    if s=='e': w._select_language('en')
    print(s, isValid(w.groups.menu), isValid(w.rating_menu))
import os; os._exit(0)
