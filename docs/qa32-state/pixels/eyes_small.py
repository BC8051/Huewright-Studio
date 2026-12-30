import sys; sys.path.insert(0,sys.argv[1])
import numpy as np
from PIL import Image
from tone_relay import eyes
for s in range(6):
    rng=np.random.default_rng(s)
    import cv2
    p='/tmp/pix/e.png'; Image.fromarray(cv2.resize(rng.integers(0,255,(9,9,3),dtype=np.uint8),(31,17))).save(p)
    try: f=eyes.find(p); print(s, None if f is None else (f.source, len(f.faces)))
    except Exception as e: print(s,repr(e))
