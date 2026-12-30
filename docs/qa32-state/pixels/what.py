import sys; sys.path.insert(0,'/home/claude/work/v310')
import json,base64
from tone_relay.edit_state import decode_state
from tone_relay.relight2 import active, needs_depth, needs_subject
r=json.load(open(sys.argv[1]))
for i in map(int,sys.argv[2:]):
    s=decode_state(base64.b64decode(r[i]['record'])); o=s.optics
    print(i,r[i]['about'],'denoise',o.denoise,'rays',o.rays.active,'masks',[(m.kind,[p.kind for p in m.parts]) for m in o.masks],'lamps',o.light_model,[(l.kind,l.scope,l.use_depth) for l in o.studio_lights],'diff',o.diffusion_amount,'lens',o.lens.active,'guard',s.match_guard is not None,'regions',s.match_regions,'shafts',o.light_shafts.amount,'method',s.portrait.method)
