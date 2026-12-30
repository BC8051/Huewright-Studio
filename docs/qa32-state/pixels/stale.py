import sys; sys.path.insert(0,'/home/claude/work/qa-pixels')
from dataclasses import replace
import numpy as np
from tone_relay.imaging import load_photo
from tone_relay.raw_engine import LEGACY
from tone_relay.retouch import Retouch, analyze, render_retouch
P='/tmp/pix/photos/p1700.jpg'
base=analyze(load_photo(P,1560).image)
r=Retouch(smooth=.6,skin_even=.5,acne=.6,eye_veins=.6,eye_white=.4,redness=.4,face_form=.6,eye_shadow=.6)
for v in (0.,40.,80.,-60.):
    f=load_photo(P,1560,raw_options=replace(LEGACY,vignetting=v)).image
    a=render_retouch(f,r,(),analyze(load_photo(P,1560).image)).astype(int); b=render_retouch(f,r,(),analyze(f)).astype(int)
    d=np.abs(a-b)/257; print(v,'max %.1f mean %.3f share>1: %.4f'%(d.max(),d.mean(),(d.max(-1)>1).mean()),flush=True)
