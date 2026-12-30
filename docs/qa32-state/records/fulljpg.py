import sys,resource,signal,tempfile
from pathlib import Path
sys.path.insert(0,sys.argv[1])
import numpy as np
from PIL import Image
from tone_relay.color import Color, build_cube
from tone_relay.edit_state import EditSettings
from tone_relay.exports import Formats, export_photo
signal.signal(signal.SIGXFSZ, signal.SIG_IGN)
d=Path(tempfile.mkdtemp()); (d/'o').mkdir()
Image.fromarray(np.random.default_rng(1).integers(0,255,(400,600,3),np.uint8)).save(d/'a.png')
s=EditSettings(grade=Color(exposure=.2)); c=build_cube(None,.65,.85,.4,s.grade)
for f in ('jpeg','webp','tiff','png','psd','linear_dng','cube'):
    ok=export_photo(d/'a.png',d/'o',f,Formats(**{f:True}),c,state=s)[0].stat().st_size
    for share in (.99,.5,.03):
        resource.setrlimit(resource.RLIMIT_FSIZE,(int(ok*share),resource.RLIM_INFINITY))
        try:
            o=export_photo(d/'a.png',d/'o',f+str(share),Formats(**{f:True}),c,state=s)[0]
            print(f,ok,share,'REPORTED DONE, size',o.stat().st_size)
        except Exception as e: print(f,ok,share,'said',type(e).__name__,str(e)[:60])
        resource.setrlimit(resource.RLIMIT_FSIZE,(resource.RLIM_INFINITY,)*2)
