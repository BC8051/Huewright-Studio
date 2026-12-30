import sys,gc; sys.path.insert(0,'/home/claude/work/qa-window')
from PySide6.QtWidgets import *; from PySide6.QtGui import *
import shiboken6
a=QApplication([]); w=QMainWindow()
class G: pass
g=G(); g.menu=QMenu('x',w); g.act=QAction('y',g.menu); g.menu.addAction(g.act)
v=w.menuBar().addMenu('v'); v.addMenu(g.menu)
def look(m):
    for x in m.actions():
        if x.menu(): x.menu().aboutToShow.emit(); look(x.menu())
for i in range(3):
    for x in w.menuBar().actions(): look(x.menu())
    gc.collect(); print(shiboken6.isValid(g.act), shiboken6.isValid(g.menu))
def ctx():
    c=QMenu(w); c.addAction(g.menu.menuAction())
    for x in c.actions():
        if x.menu(): x.menu().actions()
for i in range(3): ctx(); gc.collect(); print('ctx',shiboken6.isValid(g.act), shiboken6.isValid(g.menu))
