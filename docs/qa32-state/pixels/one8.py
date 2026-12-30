import sys,faulthandler; sys.path.insert(0,'/home/claude/work/qa-pixels/benchmarks/integration32')
faulthandler.enable(); faulthandler.dump_traceback_later(170,repeat=True)
import logging; logging.basicConfig(level=logging.INFO,format='%(asctime)s %(name)s %(message)s')
import in_window as I, one_picture as O, numpy as np
real=np.random.default_rng
np.random.default_rng=lambda s=None: real([4,8]) if s==[4,0] else real(s)
old=O.settings_for
def sf(*a):
    r=old(*a); print('STATE',r[0],r[1].raw,r[1].geometry,flush=True); return r
O.settings_for=sf
I.main(1,4,'/home/claude/work/newcams/Z50II-lossless.NEF')
