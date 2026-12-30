import sys,warnings; sys.path.insert(0,'/home/claude/work/qa-pixels/benchmarks/integration32'); sys.argv=['x']
import odd_photos as o, one_picture, numpy as np, cv2, traceback
from tempfile import TemporaryDirectory
from pathlib import Path
from PIL import Image
one_picture.stand_ins(); o.accelerator.set_enabled(False)
f=Path(TemporaryDirectory(delete=False).name); o.model_store.configure_store(f/'m'); cv2.imwrite(str(f/'sky.png'), one_picture.new_sky()[...,::-1]); sky=o.sky_store.add(f/'sky.png')
def hook(m,c,fn,l,file=None,line=None):
    print('WARN',m,Path(fn).name,l,'|',' < '.join(f'{Path(x.filename).name}:{x.lineno}' for x in traceback.extract_stack()[::-1] if 'tone_relay' in x.filename)[:330])
warnings.showwarning=hook; warnings.simplefilter('always')
rng=np.random.default_rng(5)
for h,w in ((1,9),(1,1),(6,9)):
    p=f/f'{w}x{h}.png'; Image.fromarray(rng.integers(0,255,(h,w,3),dtype=np.uint8)).save(p)
    ph=o.load_photo(p,1560)
    for n,s in o.features(sky,ph.image).items():
        if n in('all','face'): continue
        fr=o.load_photo(p,1560,raw_options=s.raw)
        r=o.PreviewRenderer(scopes=True,gpu=False); print(h,w,n)
        r.render(fr.image,(s.match,.8,.9,.3,s.grade,None,s.match_regions),o.scene_effects.facing(s.optics,s.geometry),s.portrait,s.strokes,None,s.film,frame_shape=fr.size[::-1])
