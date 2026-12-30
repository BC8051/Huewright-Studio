import sys; sys.path.insert(0,sys.argv[1])
import numpy as np
from hashlib import sha1
from tone_relay.retouch import Retouch, Stroke, render_retouch
rng=np.random.default_rng(5); 
for shape in ((1,9,3),(9,1,3),(2,9,3),(3,9,3),(1,1,3),(6,9,3)):
    im=rng.integers(0,65535,shape,dtype=np.uint16)
    for n,s in dict(heal1=(1,(Stroke('heal',((.5,.5),),.1,.9),)),heal2=(2,(Stroke('heal',((.5,.5),),.1,.9),)),liq=(2,(Stroke('liquify',((.3,.3),(.6,.6)),.2,.4),)),clone=(2,(Stroke('clone',((.3,.3),),.2,.4,(.7,.7)),))).items():
        try: r=sha1(np.ascontiguousarray(render_retouch(im,Retouch(method=s[0]),s[1],None)).tobytes()).hexdigest()[:8]
        except Exception as e: r=repr(e)[:80]
        print(shape,n,r)
