import sys,tempfile,hashlib
from pathlib import Path
sys.path.insert(0,sys.argv[1])
import numpy as np
from PIL import Image
from tone_relay.color import Color, build_cube
from tone_relay.edit_state import EditSettings
from tone_relay.exports import Formats, export_photo
from tone_relay.output_finish import EncodingOptions
import re
def strip(b): i=b.index(b'acsp'); return b[:i-12]+b[i:]
d=Path(tempfile.mkdtemp()); (d/'o').mkdir()
for size in ((400,600),(2400,3600)):
    y=np.linspace(0,200,size[0])[:,None,None]+np.random.default_rng(1).normal(0,12,(*size,3))
    Image.fromarray(np.clip(y,0,255).astype(np.uint8)).save(d/'a.png')
    s=EditSettings(grade=Color(exposure=.2)); c=build_cube(None,.65,.85,.4,s.grade)
    for q in (70,85,95,99,100):
        o=export_photo(d/'a.png',d/'o',f'{size[0]}-{q}',Formats(jpeg=True,encoding=EncodingOptions(jpeg_quality=q)),c,state=s)[0]
        print(size,q,o.stat().st_size,hashlib.sha256(np.asarray(Image.open(o)).tobytes()).hexdigest()[:16], hashlib.sha256(strip(o.read_bytes())).hexdigest()[:16])
