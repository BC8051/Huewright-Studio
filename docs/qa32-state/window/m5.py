import sys,gc
from PySide6.QtWidgets import *; from PySide6.QtGui import *; from PySide6.QtCore import *
import shiboken6
a=QApplication([]); w=QMainWindow()
def make():
    photos=w.menuBar().addMenu('x'); return photos.addAction('p',lambda: None), QAction('q',w)
def later():
    a.sendPostedEvents(None,QEvent.DeferredDelete); a.processEvents(); gc.collect()
for how in ('plain','actions','setActive','find','window','assoc'):
    p,q=make()
    v=QListWidget(w)
    def ctx():
        m=QMenu(v); m.addAction(p); m.addAction(q)
        if how=='actions': [x.text() for x in m.actions()]
        if how=='setActive': m.setActiveAction(p)
        if how=='find': v.findChildren(QAction); 
        if how=='assoc': p.associatedObjects()
        if how=='window':
            [x for x in w.findChildren(QObject)]
        m.deleteLater()
    for i in range(3): ctx(); later()
    print(how, shiboken6.isValid(p), shiboken6.isValid(q), w.menuBar().actions()[-1].menu() is not None)
