import sys; sys.path.insert(0,sys.argv[1])
from tone_relay.imaging import load_photo
import numpy as np
d=open('/home/claude/work/fixtures/cat.hif','rb').read(); a=load_photo('/home/claude/work/fixtures/cat.hif').image
print(a.shape,len(d))
for f in (.2,.3,.4,.5,.6,.8,.99):
    open('/tmp/pix/c.hif','wb').write(d[:int(len(d)*f)])
    try: b=load_photo('/tmp/pix/c.hif').image; print(f,b.shape, 'same' if b.shape==a.shape and np.array_equal(a,b) else np.abs(a.astype(int)-b).max(-1).astype(bool).mean() if a.shape==b.shape else '')
    except Exception as e: print(f,str(e)[:100])
