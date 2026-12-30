import sys; t=sys.argv[1]; sys.path[:0]=[t,'/home/claude/work/qa-pixels/benchmarks/integration32','/home/claude/work/qa-pixels/benchmarks/portrait_cosplay']
import json,base64,numpy as np,cv2
import old_edits as O; O.depth()
from tone_relay.color_gpu import accelerator; accelerator.set_enabled(False)
from tone_relay.edit_state import decode_state
from tone_relay.imaging import load_photo
from tone_relay.preview import PreviewRenderer
from tone_relay.retouch import analyze, analyze_pose
from pathlib import Path
r=json.load(open('/tmp/pix/r1.json'))
for i in map(int,sys.argv[2:]):
    p=Path(r[i]['photo']); s=decode_state(base64.b64decode(r[i]['record']),path=p); ph=load_photo(p,1560,raw_options=s.raw,negative=s.negative)
    a=analyze(ph.image) if s.portrait.in_use else None
    if a is not None and s.portrait.needs_pose: a=analyze_pose(ph.image,a)
    c=(s.match,s.tone/100,s.chroma/100,s.skin/100,s.grade,s.match_guard,s.match_regions)
    px=PreviewRenderer(scopes=False,gpu=False).render(ph.image,c,s.optics,s.portrait,s.strokes,a,s.film,frame_shape=ph.size[::-1],lens_path=p)[0]
    np.save(f'/tmp/pix/pv_{t.split("/")[-1]}_{i}.npy',px); print(t[-9:],i,O.digest(px),flush=True)
