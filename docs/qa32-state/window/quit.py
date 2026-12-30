"""does the event loop end when the window closes while the window of a batch is about to show?"""
import sys, os
from pathlib import Path
from tempfile import mkdtemp
from time import monotonic
sys.path.insert(0,'/home/claude/work/qa-window/benchmarks/integration32')
import rig as rigs
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication, QMessageBox
top=Path(mkdtemp(prefix='quit-')).resolve(); rig=rigs.Rig(top, styled=False); rigs.photos(rig.folder, ())
app=QApplication.instance(); app.setQuitOnLastWindowClosed(True)
for delay in (0, 150, 400):
    w=rig.open(); rig.quiet(60)
    def choose(*rows):
        w.list.setCurrentRow(rows[0], rigs.desktop.QItemSelectionModel.SelectionFlag.ClearAndSelect)
        for r in rows[1:]: w.photos[r].entry.setSelected(True)
        rig.quiet(60)
    choose(0); w._set_even(True); w._copy_photo_settings(); choose(1,2,3,4,5,6); w._paste_photo_settings()
    def shut():
        w._stop_export_to_close=lambda: (w._stop_exports(), True)[1]
        w.close()
    t=monotonic(); QTimer.singleShot(delay, shut); QTimer.singleShot(20000, lambda: (print('NOT ENDED'), app.exit(3)))
    code=app.exec()
    print(delay,'loop ended',code,round(monotonic()-t,1),'s closed',w.closed,'visible',[x.metaObject().className() for x in app.topLevelWidgets() if x.isVisible()], flush=True)
    rig.turn(.5)
    print('  after:',[x.metaObject().className() for x in app.topLevelWidgets() if x.isVisible()], flush=True)
    for x in app.topLevelWidgets():
        if x.isVisible(): x.hide()
    w.deleteLater(); rig.turn(.1)
os._exit(0)
