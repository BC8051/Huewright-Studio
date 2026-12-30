# file (exported by merged tree) reduced, against the previews without geometry/crop
import sys; sys.path[:0]=['/home/claude/work/qa-pixels','/home/claude/work/qa-pixels/benchmarks/integration32','/home/claude/work/qa-pixels/benchmarks/portrait_cosplay']
import json,base64,numpy as np,cv2
from dataclasses import replace
import old_edits as O; O.depth()
import one_picture as P
from tone_relay.color_gpu import accelerator; accelerator.set_enabled(False)
from tone_relay.edit_state import decode_state
from tone_relay.geometry import Geometry
from tone_relay.exports import *
from pathlib import Path
r=json.load(open('/tmp/pix/r1.json'))
for i in map(int,sys.argv[1:]):
    p=Path(r[i]['photo']); s=decode_state(base64.b64decode(r[i]['record']),path=p); s=replace(s,geometry=Geometry(),crop=(0.,0.,1.,1.)); t=[]
    cube,_=P.as_edited(P.batch_photo(p,s))
    export_targets(p,(Target(None,'',Formats(tiff=True),take=lambda x:t.append(x.copy())),),cube,s.optics,s.portrait,s.strokes,None,state=s)
    for k in ('v310','fix311','qa-pixels'):
        a=np.load(f'/tmp/pix/pv_{k}_{i}.npy'); f=cv2.resize(t[0],a.shape[1::-1],interpolation=cv2.INTER_AREA)
        print(i,k,'preview against the file: mean %.3f of 255'%(np.abs(a.astype(float)-f).mean()/257),flush=True)
