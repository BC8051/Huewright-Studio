import sys,gc
from PySide6.QtWidgets import *; from PySide6.QtGui import *; from PySide6.QtCore import *; from PySide6.QtTest import QTest
import shiboken6
a=QApplication([]); w=QMainWindow(); w.show()
class M(QMainWindow):
    def slot(self): pass
w=M(); w.show()
def later():
    a.sendPostedEvents(None,QEvent.DeferredDelete); a.processEvents(); gc.collect()
for how in ('exec','click','click-noexec','dialog'):
    photos=w.menuBar().addMenu(how); p=photos.addAction('p',w.slot); q=QAction('q',w); q.triggered.connect(w.slot); photos.addAction(q); r=photos.addAction('r'); r.triggered.connect(w.slot)
    del photos
    res=[]
    def ctx(which):
        m=QMenu(w); [m.addAction(x) for x in (p,q,r)]
        def act():
            f=a.activePopupWidget()
            if how=='exec': f.close()
            else: QTest.mouseClick(f,Qt.LeftButton,Qt.NoModifier,f.actionGeometry(which).center())
        QTimer.singleShot(20,act); m.exec(QPoint(5,5)); m.deleteLater()
    for x in (p,q,r):
        ctx(x); later(); res.append([shiboken6.isValid(y) for y in (p,q,r)])
        if not all(res[-1]): break
    print(how,res)
print('--- in the permanent menu after it')
photos=w.menuBar().addMenu('z'); n=[]
p=photos.addAction('p',lambda: n.append(1)); sub=photos.addMenu('s'); s=sub.addAction('s1',lambda: n.append(2))
for i in range(2):
    m=QMenu(w); m.addAction(p); m.addAction(sub.menuAction())
    def act():
        f=a.activePopupWidget(); QTest.mouseClick(f,Qt.LeftButton,Qt.NoModifier,f.actionGeometry(f.actions()[0]).center())
    QTimer.singleShot(20,act); m.exec(QPoint(5,5)); m.deleteLater(); later()
    print(len(photos.actions()), n, shiboken6.isValid(p), shiboken6.isValid(s))
    if not shiboken6.isValid(p): p=photos.actions()[0]
m=QMenu(w); m.addAction(sub.menuAction())
def act():
    f=a.activePopupWidget(); QTest.mouseClick(f,Qt.LeftButton,Qt.NoModifier,f.actionGeometry(sub.menuAction()).center()); a.processEvents()
    QTimer.singleShot(400,act2)
def act2():
    f=a.activePopupWidget(); print('sub open', f is sub); QTest.mouseClick(sub,Qt.LeftButton,Qt.NoModifier,sub.actionGeometry(s).center())
QTimer.singleShot(20,act); m.exec(QPoint(5,5)); m.deleteLater(); later()
print(n, shiboken6.isValid(sub), shiboken6.isValid(s), len(photos.actions()), len(sub.actions()))
s2=sub.actions()[0]; s2.trigger(); print(n)
