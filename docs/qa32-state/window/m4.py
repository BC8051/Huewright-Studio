import sys,traceback
sys.path.insert(0,'/home/claude/work/qa-window/benchmarks/integration32')
import walk, rig
o=rig.Rig.open
def op(self,browse=True):
    w=o(self,browse)
    w.groups.menu.destroyed.connect(lambda *_: (print('DESTROYED'), traceback.print_stack(file=sys.stdout)))
    return w
rig.Rig.open=op
sys.argv=['walk','1','57']; walk.main()
