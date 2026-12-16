"""Parity: product content_guard + render_color vs research P2 route.recipe + engine.render."""
import json, sys, time
import numpy as np
# usage: python research/color_match_p3/parity_product_guard.py PRODUCT_TREE COCO872.jpg
PRODUCT = sys.argv.pop(1)
sys.path.insert(0, PRODUCT); sys.path.insert(1, '.')
from tone_relay.imaging import load_photo, render_color
from tone_relay.color import build_cube, fit_match, as_float
from tone_relay.scene_match import combine_scenes, sample_scene
from tone_relay import content_guard as C
from research.color_match_p1 import engine as G, masks as MK
from research.color_match_p2 import route as R
from skimage import data as sk
def u16(x): return (np.asarray(x).astype(np.uint16) * 257)
srcs = {'coco872': load_photo(sys.argv[1], 1560).image, 'demo': load_photo(PRODUCT + '/tone_relay/assets/demo_source.jpg', 1560).image,
        'astronaut': u16(sk.astronaut())}
refs = {'coffee': u16(sk.coffee()), 'chelsea': u16(sk.chelsea()), 'rocket': u16(sk.rocket())}
rows = []
for sn, src in srcs.items():
    masks, prov = MK.model_masks(src)
    for rn, ref in refs.items():
        t = time.time()
        rec, m2 = R.recipe(src, [ref], masks)
        assert rec.fit['status'].startswith('cross'), rec.fit['status']
        out_r = G.render(src, rec, m2)
        t1 = time.time()
        cube = build_cube(fit_match(src, combine_scenes((sample_scene(ref),), (1.,)), 'scene'), 1., 1., .4, size=33)
        base = build_cube(None, 1., 1., .4, size=33)
        out_p = render_color(src, cube, use_gpu=False, guard=C.plan(src, C.ContentGuard(), base))
        t2 = time.time()
        d = np.abs(out_r.astype(int) - out_p.astype(int))
        rows.append(dict(source=sn, reference=rn, max_code=int(d.max()), mean_code=round(float(d.mean()), 3),
                         p99_code=float(np.percentile(d, 99)), research_s=round(t1-t, 2), product_s=round(t2-t1, 2)))
        print(rows[-1], flush=True)
print(json.dumps(rows))
