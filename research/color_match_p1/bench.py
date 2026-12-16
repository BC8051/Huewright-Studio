"""P1 acceptance benchmark: dev vs frozen holdout, synthetic spectral scenes with exact truth.

Compares, on identical immutable originals and references:
  none      - no edit
  s22       - Scene 2.2 global cube (tone=1, chroma=1, skin protect .4), the incumbent
  B         - P0 prototype B: Scene 2.2 cube + smoothstep(.16,.78) person union, RGB lock 100 %
  P1g       - Scene 2.2 cube + P1 guard (person mode, OKLab, tone pass, refined edges): guard only
  P1        - P1 routed fit (identity / same-scene paired / cross-scene Scene 2.2) + P1 guard
  P1full    - P1 routed fit, no guard (full-style intent)
  E1        - descriptor-shrinkage estimator (experimental), no guard
  P1lock    - P1 guard with tone_pass 0 (full lock, OKLab, refined): like-for-like with B
  *_deg     - the same with degraded (model-like) masks; P1noref_deg disables edge refinement
  P1s{25,50,75} - P1 at 25/50/75 % protection strength (adjustability curve)

Two intents are scored separately:
  protect intent: background should match the known graded target; person should keep the original.
  full intent:    the whole frame should match the known graded target.
Zero change in protected pixels only proves locking, so every table reports the background /
full-style error and the cost when the user actually wanted the person graded (prot_vs_target).
"""
from __future__ import annotations

import argparse
import json
import os
import platform
import resource
import time
from dataclasses import replace
from hashlib import sha256
from pathlib import Path

import cv2
import numpy as np
from skimage.color import deltaE_ciede2000, rgb2lab

from . import engine as G
from . import match as M
from . import synth as S
from .masks import Refine, degrade, oracle_masks

ROOT = Path(__file__).resolve().parents[2]
RESULTS = ROOT / 'benchmarks/results/color-match-p1'


def de(a, b):
    return deltaE_ciede2000(rgb2lab(a.astype(np.float64) / 65535), rgb2lab(b.astype(np.float64) / 65535))


def lin(u16):
    x = u16.astype(np.float32) / 65535
    return np.where(x <= .04045, x / 12.92, ((x + .055) / 1.055) ** 2.4)


def enc(linear):
    y = np.clip(linear, 0, 1)
    s = np.where(y <= .0031308, 12.92 * y, 1.055 * y ** (1 / 2.4) - .055)
    return np.rint(np.clip(s, 0, 1) * 65535).astype(np.uint16)


def crop_variant(image, seed):
    """Same scene, different framing and size (a re-crop of the original capture)."""
    rng = np.random.default_rng(seed)
    h, w = image.shape[:2]
    t, b = int(h * rng.uniform(.02, .12)), int(h * rng.uniform(.02, .10))
    l, r = int(w * rng.uniform(.02, .14)), int(w * rng.uniform(.02, .14))
    c = image[t:h - b, l:w - r]
    s = rng.uniform(.6, 1.3)
    return cv2.resize(c, (int(c.shape[1] * s), int(c.shape[0] * s)), interpolation=cv2.INTER_AREA)


class Geometry:
    def __init__(self, scene):
        a = scene.alpha
        self.alpha = a
        person = (a > .5).astype(np.uint8)
        outside = cv2.distanceTransform(1 - person, cv2.DIST_L2, 3)
        inside = cv2.distanceTransform(person, cv2.DIST_L2, 3)
        c = scene.coverage
        self.bg = (c['background'] + c['sky']) > .99
        self.cls = {k: c[k] > .99 for k in S.PERSON}
        self.band = ((a > .02) & (a < .98)) | ((outside <= 1.5) & (person == 0)) | ((inside <= 1.5) & (person == 1))
        self.ring_out = (a < .02) & (outside > 1) & (outside <= 8)
        self.ring_in = (a > .98) & (inside > 1) & (inside <= 6)


def summ(x):
    x = x[np.isfinite(x)]
    return dict(median=float(np.median(x)), p95=float(np.percentile(x, 95))) if x.size else dict(median=None, p95=None)


def score(out, scene, geo, target, ideal):
    d_t, d_o = de(out, target), de(out, scene.image)
    prot = {k: summ(d_o[m]) for k, m in geo.cls.items() if m.sum() > 30}
    prot_t = {k: summ(d_t[m]) for k, m in geo.cls.items() if m.sum() > 30}
    d_i = de(out, ideal)
    return dict(
        bg=summ(d_t[geo.bg]), all=summ(d_t), change=summ(d_o),
        prot=float(np.mean([v['median'] for v in prot.values()])),
        prot_worst_p95=float(max(v['p95'] for v in prot.values())),
        prot_vs_target=float(np.mean([v['median'] for v in prot_t.values()])),
        prot_by_class={k: v['median'] for k, v in prot.items()},
        edge=summ(d_i[geo.band]), halo_out=summ(d_t[geo.ring_out]), bleed_in=summ(d_o[geo.ring_in]),
        sha=sha256(out.tobytes()).hexdigest()[:16])


def cases_for(spec, looks, split):
    rng = np.random.default_rng(spec.seed + (0 if split == 'dev' else 1))
    others = S.reference_specs(spec, 3, rng)
    alt_cam = {'nikon': 'sigma', 'sigma': 'gauss', 'gauss': 'nikon'}[spec.camera]
    xcam = replace(S.reference_specs(spec, 1, np.random.default_rng(spec.seed + 99))[0], camera=alt_cam)
    out = []
    for look in looks:
        out += [(look, 'same', [('crop', look)]), (look, 'cross', [(0, look)]), (look, 'xcam', [('xcam', look)]),
                (look, 'consensus', [(0, look), (1, look), (2, look)]),
                (look, 'conflict', [(0, look), (1, look), (2, S.OPPOSITE[look])])]
    out += [('identity', 'id_cross', [(0, 'identity')]), ('identity', 'id_same', [('crop', 'identity')]),
            ('identity', 'id_multi', [(0, 'identity'), (1, 'identity'), (2, 'identity')])]
    return out, others, xcam


def run_scene(spec, split, looks, keep_images=None):
    scene = S.render(spec)
    geo = Geometry(scene)
    masks = oracle_masks(scene)
    dmasks = degrade(masks, spec.seed)
    cases, others, xcam = cases_for(spec, looks, split)
    rendered = {i: S.render(o).image for i, o in enumerate(others)}
    rendered['xcam'] = S.render(xcam).image
    rendered['crop'] = crop_variant(scene.image, spec.seed)
    person_rgb, back_rgb = lin(scene.layers['person']), scene.layers['backdrop']
    rows = []
    for look, kind, ref_def in cases:
        target = S.grade(scene.image, look)
        refs = [S.grade(rendered[i], lk) for i, lk in ref_def]
        ideal = enc(scene.alpha[..., None] * person_rgb + (1 - scene.alpha[..., None]) * lin(S.grade(back_rgb, look)))
        t0 = time.perf_counter()
        s22 = G.scene22_cube(scene.image, refs)
        t_s22 = time.perf_counter() - t0
        t0 = time.perf_counter()
        rec = M.recipe(scene.image, refs, mode='person')
        t_p1 = time.perf_counter() - t0
        outs = {}
        outs['none'] = scene.image
        outs['s22'] = G.render_cube_guarded(scene.image, s22)
        outs['B'] = G.render_cube_guarded(scene.image, s22, G.p0_b_weight(masks))
        outs['B_deg'] = G.render_cube_guarded(scene.image, s22, G.p0_b_weight(dmasks))
        g_rec = G.Recipe(G.sha(scene.image), cube=s22, regions=G.preset('person'))
        outs['P1g'] = G.render(scene.image, g_rec, masks)
        t0 = time.perf_counter()
        outs['P1'] = G.render(scene.image, rec, masks)
        t_render = time.perf_counter() - t0
        outs['P1_deg'] = G.render(scene.image, rec, dmasks)
        outs['P1full'] = G.render(scene.image, replace(rec, regions=()), masks)
        lock = replace(rec, regions=G.preset('person', tone_pass=0.))
        outs['P1lock'] = G.render(scene.image, lock, masks)
        outs['P1lock_deg'] = G.render(scene.image, lock, dmasks)
        outs['P1noref_deg'] = G.render(scene.image, replace(rec, refine=Refine(0., 1e-3, 0., 0.)), dmasks)
        for s in (.25, .5, .75):
            regs = tuple(replace(r, strength=r.strength * s) for r in rec.regions)
            outs[f'P1s{int(s * 100)}'] = G.render(scene.image, replace(rec, regions=regs), masks)
        lk, wb, ev = G.fit(scene.image, refs)
        outs['E1'] = G.render(scene.image, G.Recipe(None, lk, wb), masks)
        # replay contract: the stored recipe JSON re-renders the identical pixels
        replay = G.render(scene.image, G.Recipe.from_json(rec.to_json()), masks)
        row = dict(scene=spec.name, look=look, kind=kind, n_refs=len(refs),
                   route=rec.fit['status'], reasons=rec.fit['reasons'],
                   ref_kinds=[r['kind'] for r in rec.fit['references']],
                   e1_status=ev['status'], e1_abstain=ev['abstain'],
                   replay_exact=bool(np.array_equal(replay, outs['P1'])),
                   seconds=dict(s22_fit=t_s22, p1_fit=t_p1, p1_render=t_render),
                   metrics={k: score(v, scene, geo, target, ideal) for k, v in outs.items()})
        rows.append(row)
        if keep_images is not None and kind in ('same', 'cross', 'conflict', 'id_cross') and look in looks[:2] + ('identity',):
            keep_images.append(dict(scene=spec.name, look=look, kind=kind, target=target, alpha=scene.alpha,
                                    **{k: outs[k] for k in ('none', 's22', 'B', 'P1', 'P1full', 'P1s50', 'B_deg', 'P1_deg')}))
    return rows, scene


def aggregate(rows, methods):
    def mean(vals):
        vals = [v for v in vals if v is not None]
        return float(np.mean(vals)) if vals else None
    out = {}
    for kind in sorted(set(r['kind'] for r in rows)):
        sub = [r for r in rows if r['kind'] == kind]
        out[kind] = {}
        for m in methods:
            ms = [r['metrics'][m] for r in sub]
            out[kind][m] = dict(
                n=len(ms),
                bg=mean([x['bg']['median'] for x in ms]),
                all=mean([x['all']['median'] for x in ms]),
                change=mean([x['change']['median'] for x in ms]),
                prot=mean([x['prot'] for x in ms]),
                prot_vs_target=mean([x['prot_vs_target'] for x in ms]),
                edge=mean([x['edge']['median'] for x in ms]),
                halo_out=mean([x['halo_out']['median'] for x in ms]),
                bleed_in=mean([x['bleed_in']['median'] for x in ms]),
                worst_bg=float(max(x['bg']['median'] for x in ms)),
                worst_all=float(max(x['all']['median'] for x in ms)),
                worst_change=float(max(x['change']['median'] for x in ms)),
                worst_prot_p95=float(max(x['prot_worst_p95'] for x in ms)),
                worst_edge_p95=float(max(x['edge']['p95'] for x in ms)))
    return out


def manifest(split):
    specs = S.spec_grid(split)
    looks = S.DEV_LOOKS if split == 'dev' else S.HOLD_LOOKS
    return dict(split=split, looks=list(looks), scenes=[dict(name=s.name, sha256=S.render(s).digest) for s in specs])


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('split', choices=['dev', 'holdout'])
    p.add_argument('--out', type=Path, required=True)
    p.add_argument('--images', type=Path, help='optional npz cache of selected outputs for the visual report')
    p.add_argument('--limit', type=int)
    a = p.parse_args()
    cv2.setNumThreads(1)
    frozen = json.loads((Path(__file__).with_name(f'manifest_{a.split}.json')).read_text())
    specs = S.spec_grid(a.split)[:a.limit]
    looks = tuple(frozen['looks'])
    rows, keep, start = [], [] if a.images else None, time.perf_counter()
    for spec, pin in zip(specs, frozen['scenes']):
        rows_s, scene = run_scene(spec, a.split, looks, keep)
        if scene.digest != pin['sha256'] or spec.name != pin['name']:
            raise SystemExit(f'Frozen {a.split} scene changed: {spec.name}')
        rows += rows_s
        print(spec.name, len(rows), f'{time.perf_counter() - start:.0f}s', flush=True)
    methods = list(rows[0]['metrics'])
    report = dict(split=a.split, engine=G.ENGINE_VERSION, route=M.VERSION, looks=list(looks),
                  platform=platform.platform(), python=platform.python_version(), cpu_count=os.cpu_count(),
                  omp=os.environ.get('OMP_NUM_THREADS'), seconds=time.perf_counter() - start,
                  peak_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
                  replay_exact=all(r['replay_exact'] for r in rows),
                  summary=aggregate(rows, methods), cases=rows)
    with a.out.open('x') as f:
        json.dump(report, f, indent=1, allow_nan=False)
        f.write('\n')
    if a.images:
        np.savez_compressed(a.images, **{f'{i}_{k}': v for i, d in enumerate(keep) for k, v in d.items()
                                         if isinstance(v, np.ndarray)},
                            meta=json.dumps([{k: v for k, v in d.items() if not isinstance(v, np.ndarray)} for d in keep]))


if __name__ == '__main__':
    main()
