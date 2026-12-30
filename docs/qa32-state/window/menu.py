import sys
sys.path.insert(0,'/home/claude/work/qa-window/benchmarks/integration32')
import rig as R
from PySide6.QtWidgets import *
from PySide6.QtGui import *
a=R.app()
m=QMenu()
s=m.addMenu('sub')
for i,t in enumerate(('one','two','three','four')):
    x=m.addAction(t); x.setShortcut(QKeySequence('Ctrl+%d'%i)); x.setEnabled(i%2==0); x.setCheckable(i>1); x.setChecked(i>1)
m.adjustSize(); m.grab().save('/tmp/qaw/menu.png')
