import sys; sys.path.insert(0,'/home/claude/work/qa-pixels')
from pathlib import Path
from dataclasses import replace
import numpy as np
from tone_relay import lens_sources, lens_move, capture_info, copy_settings
from tone_relay.edit_state import EditSettings
from tone_relay.raw_engine import LEGACY
R=Path('/home/claude/work/newcams'); X=Path('/home/claude/work/fixtures')
fs=[X/'X-T5.RAF',R/'X-T30III.RAF',R/'X-E5-lossy.RAF',R/'R6III-CRAW.CR3',R/'Z50II-lossless.NEF']
for a in fs[:1]+fs[3:]:
    key=lens_sources.for_choice(a)[1]; src=EditSettings(raw=replace(LEGACY,lens_profile=key))
    for b in fs:
        if a==b: continue
        t=EditSettings(); got=copy_settings.chosen(src,t,copy_settings.DEFAULT)['raw']
        bend=lens_move.between(b,LEGACY,got,(1560,1040))
        d=0 if bend is None else max(np.hypot(*(np.subtract(bend.point(p),p)*(1560,1040))) for p in ((0,0),(0,.5),(.5,0),(.25,.25)))
        print(a.name,key,'->',b.name,capture_info.cached(b).lens,'| moved', round(float(d),1),'px of 1560; info',lens_sources.look(b,lens_sources.Asked.of(got))[1].title)
