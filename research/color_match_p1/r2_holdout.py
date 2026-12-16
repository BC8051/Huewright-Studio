"""Round 2 single holdout evaluation of the frozen routing (pairing v3) on the P1 holdout scenes.

Runs only the cases whose routing can change (same, xcam, cross, id_same) and compares route
and P1 metrics with the P1 M3 holdout receipt for the same cases. Run once after the freeze.
"""
from __future__ import annotations

import argparse
import json
from dataclasses import replace
from pathlib import Path

import numpy as np

from . import engine as G
from . import match as M
from . import synth as S
from .bench import Geometry, cases_for, crop_variant, enc, lin, score
from .masks import oracle_masks

RES = Path(__file__).resolve().parents[2] / 'benchmarks/results/color-match-p1'
KINDS = ('same', 'xcam', 'cross', 'id_same')


def run():
    old = json.loads((RES / 'holdout.json').read_text())
    prev = {(c['scene'], c['look'], c['kind']): c for c in old['cases']}
    rows = []
    for spec in S.spec_grid('holdout'):
        scene = S.render(spec)
        geo = Geometry(scene)
        masks = oracle_masks(scene)
        cases, others, xcam = cases_for(spec, S.HOLD_LOOKS, 'holdout')
        rendered = {i: S.render(o).image for i, o in enumerate(others)}
        rendered['xcam'] = S.render(xcam).image
        rendered['crop'] = crop_variant(scene.image, spec.seed)
        person_rgb, back_rgb = lin(scene.layers['person']), scene.layers['backdrop']
        for look, kind, ref_def in cases:
            if kind not in KINDS:
                continue
            refs = [S.grade(rendered[i], lk) for i, lk in ref_def]
            target = S.grade(scene.image, look)
            ideal = enc(scene.alpha[..., None] * person_rgb + (1 - scene.alpha[..., None]) * lin(S.grade(back_rgb, look)))
            rec = M.recipe(scene.image, refs, mode='person')
            outs = {'P1': G.render(scene.image, rec, masks), 'P1full': G.render(scene.image, replace(rec, regions=()), masks)}
            p = prev[(spec.name, look, kind)]
            r0 = p['ref_kinds'][0] if p['ref_kinds'] else None
            ref = rec.fit['references'][0]
            rows.append(dict(scene=spec.name, look=look, kind=kind, route=rec.fit['status'], route_m3=p['route'],
                             noise=ref.get('noise'), texture=ref.get('texture'), note=ref.get('pairing_note'),
                             metrics={k: score(v, scene, geo, target, ideal) for k, v in outs.items()},
                             metrics_m3={k: p['metrics'][k] for k in ('P1', 'P1full')}))
        print(spec.name, len(rows), flush=True)
    return rows


def summary(rows):
    out = {}
    for kind in KINDS:
        sub = [r for r in rows if r['kind'] == kind]
        f = lambda m, key, met: float(np.mean([r[key][m][met]['median'] if isinstance(r[key][m][met], dict) else r[key][m][met] for r in sub]))
        out[kind] = dict(n=len(sub),
                         routes_r2={x: sum(r['route'] == x for r in sub) for x in sorted(set(r['route'] for r in sub))},
                         routes_m3={x: sum(r['route_m3'] == x for r in sub) for x in sorted(set(r['route_m3'] for r in sub))},
                         P1_bg=(f('P1', 'metrics_m3', 'bg'), f('P1', 'metrics', 'bg')),
                         P1full_all=(f('P1full', 'metrics_m3', 'all'), f('P1full', 'metrics', 'all')),
                         P1_prot=(f('P1', 'metrics_m3', 'prot'), f('P1', 'metrics', 'prot')),
                         P1_bleed=(f('P1', 'metrics_m3', 'bleed_in'), f('P1', 'metrics', 'bleed_in')))
    return out


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('out', type=Path)
    a = p.parse_args()
    rows = run()
    rep = dict(note='(M3, round 2) pairs per metric; route counts before/after', summary=summary(rows), cases=rows)
    with a.out.open('x') as f:
        json.dump(rep, f, indent=1)
        f.write('\n')
    print(json.dumps(rep['summary'], indent=1))
