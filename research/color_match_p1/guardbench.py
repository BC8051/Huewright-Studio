"""Guard-only comparison: B vs P1 refinement variants on the SAME Scene 2.2 cube.

Variants differ only in how the person mask is refined (Refine.core):
  B            P0 prototype B (smoothstep union, RGB lock, no refinement)
  P1-M3        P1 M3 default refine (guided filter + feather), core=None
  P1-max       refinement may only add protection (core=0)
  P1-core{n}   input eroded by n/1000 of the short side kept as protected core
All P1 variants use every person region at 100 % and tone_pass 0 (full lock) so that the ideal composite (person original,
background graded) is the fair target for every method. Masks: oracle (perfect coverage)
and degraded (threshold, 3 px shift, blobs).
"""
from __future__ import annotations

import argparse
import json
import time
from dataclasses import replace

import numpy as np

from . import engine as G
from . import synth as S
from .bench import Geometry, cases_for, enc, lin, score
from .masks import Refine, degrade, oracle_masks

# Like-for-like with B: every person region at 100 % and tone_pass 0. (The 'person' preset keeps
# hair at 85 % and clothes at 80 %, which is a deliberate partial grade, not edge bleed.)
FULL_LOCK = tuple(G.Region(n, 1., 0.) for n in ('face', 'skin', 'hair', 'clothes'))
VARIANTS = {'P1-M3': None, 'P1-max': 0., 'P1-core2': .002, 'P1-core4': .004, 'P1-core8': .008}


def run(split, core_values=VARIANTS):
    specs = S.spec_grid(split)
    looks = S.DEV_LOOKS if split == 'dev' else S.HOLD_LOOKS
    rows = []
    for spec in specs:
        scene = S.render(spec)
        geo = Geometry(scene)
        masks = {'oracle': oracle_masks(scene)}
        masks['degraded'] = degrade(masks['oracle'], spec.seed)
        cases, others, _ = cases_for(spec, looks, split)
        rendered = {i: S.render(o).image for i, o in enumerate(others)}
        person_rgb, back_rgb = lin(scene.layers['person']), scene.layers['backdrop']
        for look, kind, ref_def in cases:
            if kind not in ('cross', 'consensus', 'conflict'):
                continue
            refs = [S.grade(rendered[i], lk) for i, lk in ref_def]
            target = S.grade(scene.image, look)
            ideal = enc(scene.alpha[..., None] * person_rgb + (1 - scene.alpha[..., None]) * lin(S.grade(back_rgb, look)))
            cube = G.scene22_cube(scene.image, refs)
            metrics = {}
            for mname, m in masks.items():
                metrics[f'B|{mname}'] = score(G.render_cube_guarded(scene.image, cube, G.p0_b_weight(m)), scene, geo, target, ideal)
                for vname, core in core_values.items():
                    rec = G.Recipe(G.sha(scene.image), cube=cube, regions=FULL_LOCK, refine=Refine(core=core))
                    metrics[f'{vname}|{mname}'] = score(G.render(scene.image, rec, m), scene, geo, target, ideal)
            rows.append(dict(scene=spec.name, look=look, kind=kind, metrics=metrics))
        print(spec.name, len(rows), flush=True)
    return rows


def summarise(rows):
    keys = rows[0]['metrics'].keys()
    out = {}
    for k in keys:
        ms = [r['metrics'][k] for r in rows]
        out[k] = dict(n=len(ms), edge=float(np.mean([m['edge']['median'] for m in ms])),
                      halo_out=float(np.mean([m['halo_out']['median'] for m in ms])),
                      bleed_in=float(np.mean([m['bleed_in']['median'] for m in ms])),
                      prot=float(np.mean([m['prot'] for m in ms])), bg=float(np.mean([m['bg']['median'] for m in ms])),
                      worst_edge_p95=float(max(m['edge']['p95'] for m in ms)),
                      worst_bleed_p95=float(max(m['bleed_in']['p95'] for m in ms)),
                      worst_halo_p95=float(max(m['halo_out']['p95'] for m in ms)))
    return out


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('split', choices=['dev', 'holdout'])
    p.add_argument('--out', required=True)
    p.add_argument('--variants', nargs='+')
    a = p.parse_args()
    vs = {k: VARIANTS[k] for k in a.variants} if a.variants else VARIANTS
    t = time.perf_counter()
    rows = run(a.split, vs)
    rep = dict(split=a.split, variants={k: v for k, v in vs.items()}, seconds=round(time.perf_counter() - t),
               summary=summarise(rows), cases=rows)
    with open(a.out, 'x') as f:
        json.dump(rep, f, indent=1)
        f.write('\n')
    for k, v in rep['summary'].items():
        print(f"{k:22s} edge {v['edge']:.2f} halo {v['halo_out']:.2f} bleed {v['bleed_in']:.2f} prot {v['prot']:.2f} bg {v['bg']:.2f} | worst edgeP95 {v['worst_edge_p95']:.2f} bleedP95 {v['worst_bleed_p95']:.2f} haloP95 {v['worst_halo_p95']:.2f}")


if __name__ == '__main__':
    main()
