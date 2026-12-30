import sys; T=sys.argv[1]; sys.path[:0]=[T,'/home/claude/work/qa-pixels/tests','/home/claude/work/qa-pixels/benchmarks/integration32']
import numpy as np, cv2, tifffile
from pathlib import Path
from dataclasses import replace, fields
from synthetic_raw301 import mosaic, write_raw, jpeg_of
P=Path('/tmp/pix/photos/person.arw')
if not P.exists():
    s=cv2.imread(T+'/tone_relay/assets/demo_source.jpg')[...,::-1]; s=cv2.resize(s,(3600,3600),interpolation=cv2.INTER_CUBIC)[:3000]
    lin=np.clip(((s/255.+.055)/1.055)**2.4*.8,0,1).astype(np.float32); write_raw(P,model='ILCE-7M4',sensor=mosaic(lin),jpeg=jpeg_of(cv2.resize(lin,(1200,1040))))
from tone_relay.imaging import load_photo
from tone_relay.color_gpu import accelerator; accelerator.set_enabled(False)
from tone_relay.color import Color, build_cube
from tone_relay.edit_state import EditSettings
from tone_relay.exports import Formats, export_photo
from tone_relay.preview import PreviewRenderer
from tone_relay.retouch import Retouch, analyze
ph=load_photo(P,1560); nat=load_photo(P).image; print(ph.size,ph.image.shape,len(analyze(ph.image).faces)); cv2.imwrite('/tmp/pix/praw.jpg',(ph.image[...,::-1]>>8).astype(np.uint8))
have={f.name for f in fields(Retouch)}
for n,v in (('smooth',dict(smooth=.6)),('acne',dict(acne=.8)),('redeye',dict(redeye=.8)),('eye_veins',dict(eye_veins=.8)),('backdrop',dict(backdrop=.8)),('face_form',dict(face_form=.8)),('eye_liner',dict(eye_liner=.8,eye_shadow=.6,eye_lashes=.8)),('iris',dict(iris_tint=.7)),('people',dict(people=(((.5,.27),(('smooth',.7),('eye_liner',.8))),)))):
    if set(v)-have: continue
    r=replace(Retouch(),**v); s=EditSettings(portrait=r); an=analyze(ph.image); out=[]
    PreviewRenderer(scopes=False,gpu=False).render(ph.image,(None,.65,.85,.4,s.grade,None),s.optics,r,(),an,s.film,frame_shape=ph.size[::-1])
    for k,m in ((an,dict(developed=lambda:nat,light_frame=ph.image)),(None,{})):
        f,=export_photo(P,'/tmp/pix','pr'+str(np.random.randint(1e9)),Formats(tiff=True),build_cube(None,.65,.85,.4,s.grade),s.optics,r,(),k,state=s,**m); out.append(tifffile.imread(f)); Path(f).unlink()
    d=np.abs(out[0].astype(int)-out[1]).max(-1)/257; print(T[-9:],n,'opened against never opened: max %.1f mean %.5f share>1 %.5f'%(d.max(),d.mean(),(d>1).mean()),flush=True)
