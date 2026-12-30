exec(open('/tmp/qaw/m2.py').read().split("which=sys")[0])
import traceback
from PySide6.QtTest import QTest
from PySide6.QtCore import Qt, QObject
from PySide6.QtWidgets import QApplication, QMenu
via='mouse'; order=sys.argv[1].split(',')
r=R.Rig(mkdtemp(),styled=False); R.photos(r.folder); r.stand_in_photoshop(); w=r.open(); r.quiet()
w._show_single(); r.quiet()
for n in ('photoshop_action','collage_action','pair_action','copy_action'):
    getattr(w,n).destroyed.connect(lambda *_,n=n:(print('DESTROYED',n),traceback.print_stack(file=sys.stdout)))
want=[None]
def hands(front):
    if isinstance(front,QMenu):
        a=getattr(w,want[0]) if via!='actions' else next(x for x in front.actions() if x.text()==getattr(w,want[0]).text())
        if not a.isEnabled(): front.close(); return
        if via=='mouse': QTest.mouseClick(front,Qt.LeftButton,Qt.NoModifier,front.actionGeometry(a).center())
        else:
            front.setActiveAction(a); QTest.keyClick(front,Qt.Key.Key_Return)
        if front.isVisible(): front.close()
    else: r.put_away(front)
r.hands=hands
from tone_relay import photoshop
for i in range(12):
    want[0]=order[i%len(order)]
    if i==8: photoshop.find=lambda *a,**k: None
    w.list.setCurrentRow(i%5); r.quiet()
    v=w.list
    v.customContextMenuRequested.emit(v.visualRect(v.model().index(i%5,0)).center()); r.turn(.1); gc.collect(); r.quiet(); r.turn(.1)
    bad=[k for k,x in vars(w).items() if isinstance(x,QObject) and not isValid(x)]
    print(i,want[0],bad)
    if bad: break
import os; os._exit(0)
