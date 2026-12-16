"""P4 validation tuning (val split only; holdout is never read here).

    python -m research.color_match_p4.tune4 DATA OUT.json [--targets 60] [--side 256]

Grid (declared before the val run):
  paired   : paired_n0 in {0, 1, 3} x adapt_paired in {0, .5, 1} (all components) x n0 in {1, 4}
  unpaired : n0 in {1, 2, 4} x single_prior in {(0,0,0), dev consistency}
Images are evaluated at --side px long edge to keep the grid affordable on 2 CPUs.

Selection rule (also declared before the run), per mode:
  minimise mean CIEDE2000 over k in KS_TUNE, subject to
    (a) at k = 1 the mean ΔE00 is not above 'none' (a single reference must not make things worse),
    (b) at every k the object-intrinsic ΔE00 is not more than 0.10 above 'none'.
  If no configuration satisfies (a) and (b), the most conservative one is kept
  (largest paired_n0 / smallest confidence) and the mode is marked 'not_safe'.
"""
from __future__ import annotations

import argparse
from concurrent.futures import ProcessPoolExecutor
from dataclasses import asdict
import itertools
import json
import time
from pathlib import Path

import cv2
import numpy as np

from research.color_match_p1.masks import model_masks
from tone_relay.color import as_float, rgb_to_lab

from . import bench4 as B
from . import p4 as P
from .splits import EXPERTS, references

KS_TUNE = (1, 3, 5, 10, 20)
CONSISTENCY = json.loads((Path(P.__file__).with_name('prior_fivek_dev.json')).read_text()).get('consistency', {})
SINGLE = tuple(float(CONSISTENCY.get(c, 0.)) for c in P.COMPONENTS)


def grid():
    out = []
    for pn0, ad, n0 in itertools.product((0., 1., 3.), (0., .5, 1.), (1., 4.)):
        out.append(('p4p', P.Tuning(n0=n0, paired_n0=pn0, adapt_paired=(ad,) * 3)))
    for n0, sp in itertools.product((1., 2., 4.), ((0., 0., 0.), SINGLE)):
        out.append(('p4u', P.Tuning(n0=n0, single_prior=sp)))
    return out


def small(img, side):
    h, w = img.shape[:2]
    s = side / max(h, w)
    return cv2.resize(img, (round(w * s), round(h * s)), interpolation=cv2.INTER_AREA)


def job(args):
    data, tname, pool, side = args
    B.DATA = data
    prior = P.load_prior()
    full = B.load(tname, 'orig')
    masks, _ = model_masks(full)
    target = small(full, side)
    m = {k: small(v.astype(np.float32), side) for k, v in masks.items()}
    pm = {'skin': np.maximum(m['face'], m['skin']), 'clothes': m['clothes'], 'sky': m.get('sky', 0 * m['face'])}
    skin, sky = pm['skin'] > .5, pm['sky'] > .5
    lab_t = rgb_to_lab(as_float(target))
    objects = (pm['clothes'] > .5) | ((np.hypot(lab_t[..., 1], lab_t[..., 2]) > .08) & ~skin & ~sky)
    rows = []
    cfgs = grid()
    for expert in EXPERTS:
        truth = small(B.load(tname, expert), side)
        d0 = B.de(target, truth)
        rows.append(dict(target=tname, expert=expert, cfg=-1, k=0, de=float(d0.mean()),
                         obj=float(d0[objects].mean()) if objects.sum() > 50 else None))
        for k in KS_TUNE:
            names = references(tname, pool, k, salt=expert)
            for i, (mode, tuning) in enumerate(cfgs):
                style = B.p4_estimate(names, expert, mode == 'p4p', prior, tuning)
                out, _ = P.render(target, style, P.Controls(), pm, tuning)
                d = B.de(out, truth)
                rows.append(dict(target=tname, expert=expert, cfg=i, k=k, de=float(d.mean()),
                                 obj=float(d[objects].mean()) if objects.sum() > 50 else None))
    return rows


def select(rows):
    cfgs = grid()
    base = [r for r in rows if r['cfg'] == -1]
    none_de = float(np.mean([r['de'] for r in base]))
    none_obj = float(np.mean([r['obj'] for r in base if r['obj'] is not None]))
    table = []
    for i, (mode, tuning) in enumerate(cfgs):
        sel = [r for r in rows if r['cfg'] == i]
        by_k = {k: float(np.mean([r['de'] for r in sel if r['k'] == k])) for k in KS_TUNE}
        obj_k = {k: float(np.mean([r['obj'] for r in sel if r['k'] == k and r['obj'] is not None])) for k in KS_TUNE}
        ok = by_k[1] <= none_de and all(v <= none_obj + .10 for v in obj_k.values())
        table.append(dict(cfg=i, mode=mode, tuning=asdict(tuning), de_k=by_k, obj_k=obj_k,
                          mean=float(np.mean(list(by_k.values()))), safe=ok))
    chosen = {}
    for mode in ('p4p', 'p4u'):
        cand = [t for t in table if t['mode'] == mode]
        safe = [t for t in cand if t['safe']]
        if safe:
            chosen[mode] = dict(min(safe, key=lambda t: t['mean']), status='safe')
        else:
            cons = max(cand, key=lambda t: (t['tuning']['paired_n0'], t['tuning']['n0'], -sum(t['tuning']['single_prior'])))
            chosen[mode] = dict(cons, status='not_safe')
    return dict(none_de=none_de, none_obj=none_obj, table=table, chosen=chosen)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('data')
    ap.add_argument('output', type=Path)
    ap.add_argument('--targets', type=int, default=60)
    ap.add_argument('--side', type=int, default=256)
    a = ap.parse_args()
    from .splits import check
    manifest = check(a.data)
    pool = sorted(manifest['splits']['val'])
    targets = pool[:a.targets]
    t0 = time.time()
    rows = []
    with ProcessPoolExecutor(2) as ex:
        for part in ex.map(job, [(a.data, t, pool, a.side) for t in targets]):
            rows += part
    res = select(rows)
    report = dict(split='val', n_targets=len(targets), side=a.side, ks=KS_TUNE,
                  seconds=round(time.time() - t0, 1), **res, rows=rows)
    a.output.write_text(json.dumps(report, indent=1) + '\n')
    print('none', round(res['none_de'], 3), 'obj', round(res['none_obj'], 3))
    for t in sorted(res['table'], key=lambda t: (t['mode'], t['mean'])):
        print(t['mode'], t['cfg'], {k: round(v, 2) for k, v in t['de_k'].items()}, round(t['mean'], 3), t['safe'],
              {k: t['tuning'][k] for k in ('n0', 'paired_n0', 'adapt_paired', 'single_prior')})
    for m, c in res['chosen'].items():
        print('CHOSEN', m, c['status'], c['tuning'])


if __name__ == '__main__':
    main()
