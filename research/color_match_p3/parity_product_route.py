"""Parity: product tone_relay.same_scene.analyse vs research P1 match.fit (route-3, v3)."""
import json, sys, time
import numpy as np
# usage: python research/color_match_p3/parity_product_route.py PRODUCT_TREE SPLIT [LIMIT]
sys.path.insert(0, sys.argv.pop(1)); sys.path.insert(1, '.')
from tone_relay import same_scene as P
from research.color_match_p1 import match as M, pairsets as PS
split = sys.argv[1]; limit = int(sys.argv[2]) if len(sys.argv) > 2 else 10**9
mapping = {'same-scene-paired': 'same-scene-paired', 'identity': 'identity', 'cross-scene-scene22': 'cross-scene'}
rows = []; t = time.time()
for spec in PS.base_specs(split)[:limit]:
    for kind, look, ref in PS.pairs_for(spec, split):
        src, r = PS.materialise(spec, kind, look, ref)
        cube_r, ev = M.fit(src, [r])
        route = P.analyse(src, [r])
        same = mapping[ev['status']] == route.status
        diff = None
        if cube_r is not None and route.cube is not None:
            diff = float(np.abs(cube_r - route.cube).max())
        rows.append(dict(kind=kind, research=ev['status'], product=route.status, same=same, cube_maxdiff=diff))
print(json.dumps(dict(split=split, n=len(rows), status_agree=sum(r['same'] for r in rows),
                      max_cube_diff=max([r['cube_maxdiff'] for r in rows if r['cube_maxdiff'] is not None], default=None),
                      seconds=round(time.time()-t,1), mismatches=[r for r in rows if not r['same']]), indent=1))
