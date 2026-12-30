import sys; sys.path.insert(0,sys.argv[1])
from tone_relay.imaging import load_photo, open_raw
import numpy as np, cv2, time
src='/home/claude/work/newcams/'+sys.argv[2]; d=open(src,'rb').read(); a=load_photo(src,1000).image; e=src[src.rindex('.'):]
for f in (.1,.6,.9):
    p='/tmp/pix/c'+e; open(p,'wb').write(d[:int(len(d)*f)]); t=time.time()
    try:
        b=load_photo(p,1000).image; print(sys.argv[1][-5:],e,f,'opened, differs by more than 5 of 255 on',round(float((np.abs(a.astype(int)-b).max(-1)>1285).mean()),3) if a.shape==b.shape else b.shape,round(time.time()-t,1)); cv2.imwrite(f'/tmp/pix/c_{f}{e}.jpg',b[...,::-1]>>8)
    except Exception as x: print(sys.argv[1][-5:],e,f,str(x)[:110])
