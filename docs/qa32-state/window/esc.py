exec(open('/tmp/qaw/m2.py').read().split("which=sys")[0])
from PySide6.QtTest import QTest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication
r=R.Rig(mkdtemp(),styled=False); R.photos(r.folder); w=r.open(); r.quiet()
w._show_single(); r.quiet()
for name,arm in (('brush',w._mask_brush),('gradient',lambda: w._new_mask('linear')),('wb',w._white_balance_tool),('lens',lambda: (w._change_page(6), w.lens_panel.choose('focus'))),('people',lambda:(w._change_page(2),w._pick_people(True)))):
    for view,go in (('beside',w.compare.enter),('eyes',w.eyes.toggle),('grid',lambda:w._set_gallery(True))):
      for focus in ('view','window'):
        w._show_single(); w._cancel_grade_tool(); w.lens_panel.choose(None); r.quiet()
        arm(); r.quiet(); go(); r.turn(.2)
        c=w.canvas
        st=lambda:(w.compare.on,w.eyes.single,w.gallery_open,c.brush,c.draw_light,c.pick_color,w.lens_panel.tool,w.person_row.pick.isChecked())
        a=st()
        n=0
        t=(QApplication.focusWidget() or w) if focus=='view' else w
        QTest.keyClick(t,Qt.Key.Key_Escape); r.turn(.05); b=st()
        print(name,view,focus,type(t).__name__,a,'->',b)
        w._pick_people(False)
import os; os._exit(0)
