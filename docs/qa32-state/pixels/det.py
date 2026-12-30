import sys,json; sys.path.insert(0,'/home/claude/work/qa-pixels/benchmarks/integration32'); out=sys.argv[1]; sizes=[tuple(map(int,a.split('x'))) for a in sys.argv[2:]]; sys.argv=['x']
import odd_photos as o, one_picture, numpy as np, cv2, warnings, traceback
from hashlib import sha1
from tempfile import TemporaryDirectory
from pathlib import Path
from PIL import Image
one_picture.stand_ins(); o.accelerator.set_enabled(False)
f=Path(TemporaryDirectory(delete=False).name); o.model_store.configure_store(f/'m'); cv2.imwrite(str(f/'sky.png'), one_picture.new_sky()[...,::-1]); sky=o.sky_store.add(f/'sky.png')
def hook(m,c,fn,l,file=None,line=None):
    print('WARN',m,Path(fn).name,l,'|',' < '.join(f'{Path(x.filename).name}:{x.lineno}' for x in traceback.extract_stack()[::-1] if 'tone_relay' in x.filename)[:300],flush=True)
warnings.showwarning=hook; warnings.simplefilter('always')
rng=np.random.default_rng(5); done={}
for w,h in sizes:
    p=f/f'{w}x{h}.png'; Image.fromarray(cv2.resize(rng.integers(0,255,(min(h,40),min(w,40),3),dtype=np.uint8),(w,h)).reshape(h,w,3)).save(p)
    ph=o.load_photo(p,1560)
    for n,s in o.features(sky,ph.image).items():
        fr=o.load_photo(p,1560,raw_options=s.raw); an=o.analyze(fr.image) if s.portrait.in_use else None
        r=o.PreviewRenderer(scopes=True,gpu=False)
        px=r.render(fr.image,(s.match,.8,.9,.3,s.grade,None,s.match_regions),o.scene_effects.facing(s.optics,s.geometry),s.portrait,s.strokes,an,s.film,frame_shape=fr.size[::-1])
        t=[]; b=one_picture.batch_photo(p,s); cube,_=o.as_edited(b)
        c,=o.export_targets(p,(o.Target(None,'',o.Formats(tiff=True),take=lambda i:t.append(i.copy())),),cube,s.optics,s.portrait,s.strokes,None,state=s)
        d=lambda a:sha1(np.ascontiguousarray(a).tobytes()).hexdigest()[:10]
        done[f'{w}x{h} {n}']=[d(px[0]),d(t[0]) if t else repr(c.error)]
json.dump(done,open(out,'w'))
