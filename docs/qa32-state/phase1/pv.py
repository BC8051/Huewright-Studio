import sys,json,base64; t=sys.argv[1]; sys.path.insert(0,'/home/claude/work/'+t)
import os; os.environ['QT_QPA_PLATFORM']='offscreen'
from hashlib import sha256
from tone_relay.edit_state import decode_state
from tone_relay.imaging import load_photo
from tone_relay.preview import PreviewRenderer
from tone_relay.retouch import analyze, has_retouch
r=json.load(open('/home/claude/work/cmp/rec_p.json'))
for i in map(int,sys.argv[2:]):
    it=r[i]; p=load_photo(it['photo'],1560); s=decode_state(base64.b64decode(it['record']))
    by=analyze(p.image) if has_retouch(s.portrait,s.strokes) else None
    c=s.match,s.tone/100,s.chroma/100,s.skin/100,s.grade,s.match_guard
    print(t,i,sha256(PreviewRenderer(live=False,scopes=False,gpu=False).render(p.image,c,s.optics,s.portrait,s.strokes,by,s.film,frame_shape=p.size[::-1])[0].tobytes()).hexdigest()[:12],flush=True)
