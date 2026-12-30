import sys
sys.path[:0]=['/home/claude/work/qa-records','/home/claude/work/qa-records/benchmarks/integration32']
import numpy as np, collections
import random_edits as r
from tone_relay.edit_state import *
import time
bad=collections.Counter(); ex={}
states=[]
t=time.time()
for seed in range(150):
    s=r.settings(np.random.default_rng(seed)); states.append(s)
    b=encode_state(s); d=decode_state(b)
    for w,a,c in r.differ(r.flat(s),r.flat(d)):
        import re
        k=re.sub(r'\[\d+\]','[]',w); bad[k]+=1; ex.setdefault(k,(seed,a,c))
print(time.time()-t, 'untouched', r.untouched(states))
for k,n in bad.most_common(): print(n,k,ex[k])
