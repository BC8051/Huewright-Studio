import sys, unittest, time
sys.path[:0]=[sys.argv[1]+'/tests', sys.argv[1]]
import test_eye_view31 as t
C=t.Single; old=C.assertLess
def less(self,a,b,msg=None):
    print('N',a,flush=True)
C.assertLess=less
k=C.key; took=[]
def key(self,s):
    a=time.perf_counter(); c=time.thread_time(); r=k(self,s); took.append((time.perf_counter()-a,time.thread_time()-c)); return r
C.key=key
name='test_flipping_fast_opens_no_photo_and_resting_opens_one'
for i in range(5):
    took.clear()
    r=unittest.TextTestRunner(verbosity=0,stream=open('/dev/null','w')).run(unittest.TestSuite([C(name)]))
    print(*[e[1][-600:] for e in r.failures+r.errors],flush=True)
    print('ok' if r.wasSuccessful() else 'BAD', 'keys wall %.2f cpu %.3f'%(sum(a for a,_ in took),sum(b for _,b in took)),flush=True)
