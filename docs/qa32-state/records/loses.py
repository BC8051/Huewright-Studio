import sys, json, subprocess, re
from base64 import b64decode,b64encode
from collections import Counter
sys.path[:0]=['/home/claude/work/qa-records','/home/claude/work/qa-records/benchmarks/integration32']
import numpy as np, random_edits as r
from tone_relay.edit_state import *
E='''
import json,sys
from base64 import b64decode,b64encode
from dataclasses import replace
from tone_relay.edit_state import decode_state,encode_state
out=[]
for line in sys.stdin:
    notes={}
    try:
        s=decode_state(b64decode(line),notes); out.append([b64encode(encode_state(replace(s,grade=replace(s.grade,exposure=.11)))).decode(),{k:v for k,v in notes.items()}])
    except Exception as e: out.append([None,repr(e)])
print(json.dumps(out))
'''
states=[r.settings(np.random.default_rng(70000+i)) for i in range(400)]
rec=[encode_state(s,path='/x/a.jpg') for s in states]
for v in ('v310','v301'):
    p=subprocess.run([sys.executable,'-c',E],cwd='/home/claude/work/'+v,input='\n'.join(b64encode(x).decode() for x in rec),capture_output=True,text=True,env={'PYTHONPATH':'/home/claude/work/'+v,'PATH':''})
    print(v,p.stderr[-300:])
    lost=Counter(); ex={}; unread=0; silent=0; ways=Counter()
    for s,(b,notes) in zip(states,json.loads(p.stdout.splitlines()[-1])):
        if b is None: unread+=1; print(notes); continue
        d=decode_state(b64decode(b)); keys=set()
        for w,x,y in r.differ(r.flat(decode_state(encode_state(s))),r.flat(d)):
            w=re.sub(r'[\[#].*','',w)
            if w in('.grade.exposure',): continue
            keys.add(w); ex.setdefault(w,(x,y))
        for k in keys: lost[k]+=1
        if keys and not notes: silent+=1; ways.update(keys)
        ways2=notes
    print(v,'unread',unread,'changed without a word (no notes)',silent,dict(ways))
    for k,n in lost.most_common(): print('  ',n,k,ex[k])
