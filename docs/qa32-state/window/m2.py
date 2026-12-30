import sys,gc; sys.path.insert(0,'/home/claude/work/qa-window')
from pathlib import Path
from tempfile import mkdtemp
sys.path.insert(0,'/home/claude/work/qa-window/benchmarks/integration32')
import rig as R
from shiboken6 import isValid
which=sys.argv[1]
r=R.Rig(mkdtemp(),styled=False); R.photos(r.folder); w=r.open(); r.quiet()
def go(m):
    for a in m.actions():
        if a.menu(): a.menu().aboutToShow.emit(); go(a.menu())
if which!='context':
    for a in w.menuBar().actions(): go(a.menu())
    gc.collect(); print('bar', isValid(w.groups.menu))
if which!='bar':
    r.hands=lambda f: f.close()
    v=w.gallery
    for i in range(6):
        v.customContextMenuRequested.emit(v.visualRect(v.model().index(i,0)).center()); r.turn(.05); gc.collect(); print('ctx', isValid(w.groups.menu), isValid(w.rating_menu))
import os; os._exit(0)
