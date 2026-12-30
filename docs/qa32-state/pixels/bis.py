import sys; sys.path.insert(0,'/tmp/pix/tree2/benchmarks/integration32')
import numpy as np, cv2
from dataclasses import replace, fields
from pathlib import Path
from tempfile import TemporaryDirectory
import one_picture as O
from one_picture import *
O.stand_ins(); accelerator.set_enabled(False)
f=Path(TemporaryDirectory(delete=False).name); model_store.configure_store(f/'m'); cv2.imwrite(str(f/'sky.png'),new_sky()[...,::-1])
person=load_photo(O.ROOT/'tone_relay/assets/demo_source.jpg').image
pics={'sky':sky_store.add(f/'sky.png'),'other':np.ascontiguousarray(person[...,[2,0,1]])}
path=Path('/tmp/pix/photos/p1700.jpg'); plain=load_photo(path,SIDE)
about,state=settings_for(path,plain,analyze(plain.image),np.random.default_rng([1,45]),pics); state=stored(state,path); print(about,state.portrait,state.raw.vignetting)
def test(name,s):
    ph=load_photo(path,SIDE,raw_options=s.raw); an=analyze(ph.image); nat=load_photo(path,raw_options=s.raw).image
    c,_=as_edited(batch_photo(path,s)); col=(s.match,.65,.85,.4,s.grade,None,s.match_regions)
    PreviewRenderer(scopes=False).render(ph.image,(s.match,s.tone/100,s.chroma/100,s.skin/100,s.grade,None,s.match_regions),s.optics,s.portrait,s.strokes,an,s.film,frame_shape=ph.size[::-1])
    r=[]
    for k,m in ((an,dict(developed=lambda:nat,light_frame=ph.image)),(None,{})):
        t=[]; o,=export_targets(path,(Target(None,'',Formats(tiff=True),take=lambda i:t.append(i.copy())),),c,s.optics,s.portrait,s.strokes,k,state=s,**m); r.append(t[0])
    d=np.abs(r[0].astype(int)-r[1]).max(-1); y,x=np.nonzero(d); print(name,'max',d.max()/257,'n',len(y),(x.min(),x.max(),y.min(),y.max()) if len(y) else '',flush=True)
s0=replace(state,geometry=Geometry(),optics=Optics(),crop=(0.,0.,1.,1.)); test('no optics',s0)
p=s0.portrait
test('no vignetting',replace(s0,raw=LEGACY))
test('nobody single',replace(s0,portrait=replace(p,people=(),shape=Reshape())))
for n in ('smooth','eye_veins','lips'): test('only '+n,replace(s0,portrait=replace(Retouch(),**{n:getattr(p,n)})))
test('people only',replace(s0,portrait=replace(Retouch(),people=p.people)))
test('shape people only',replace(s0,portrait=replace(Retouch(),shape=p.shape)))
