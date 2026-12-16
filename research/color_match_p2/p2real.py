"""P2 real-photograph cross-scene evaluation (NASA public domain, COCO 872 CC BY 2.0).

References: scikit-image coffee (CC0), chelsea (CC0), rocket (NASA PD), each graded with a known
look, so the target (same look on the subject) is exact. Person intrinsic and background style
are scored on P0's manually chosen interior boxes, never on model masks. Model masks
(portrait.onnx + skyseg.onnx) feed the methods only.
"""
from __future__ import annotations

import argparse
import json
from hashlib import sha256
from pathlib import Path

import numpy as np
from skimage import data as skdata
from skimage.color import deltaE_ciede2000, rgb2lab

from research.color_match_p1 import synth as S
from research.color_match_p1.masks import model_masks
from research.color_match_p1.realeval import (COCO_BG, COCO_BOXES, COCO_PERSON, NASA_BG, NASA_BOXES,
                                              NASA_PERSON, subjects)

from . import bench2  # noqa: F401  registers the P2 blind looks
from . import methods as MM

LOOKS = ('teal_orange', 'warm_fade', 'golden_hour', 'moody_desat', 'kodak_warm', 'cyan_shadow')


def de(a, b):
    return deltaE_ciede2000(rgb2lab(a.astype(np.float64) / 65535), rgb2lab(b.astype(np.float64) / 65535))


def box(a, b):
    x0, y0, x1, y1 = b
    return a[y0:y1, x0:x1]


def score(src, out, target, boxes, person, bg):
    dt, do = de(out, target), de(out, src)
    clip_new = (np.any(out >= 65535, -1) & ~np.any(src >= 65535, -1)) | (np.all(out <= 64, -1) & ~np.all(src <= 64, -1))
    return dict(all=float(np.median(dt)), change=float(np.median(do)),
                person_intrinsic=float(np.mean([np.median(box(do, boxes[k])) for k in person])),
                person_style=float(np.mean([np.median(box(dt, boxes[k])) for k in person])),
                bg_style=float(np.mean([np.median(box(dt, boxes[k])) for k in bg])),
                new_clip_pct=float(clip_new.mean() * 100))


def run(names, images_out=None):
    others = {n: getattr(skdata, n)().astype(np.uint16) * 257 for n in ('coffee', 'chelsea', 'rocket')}
    omasks = {n: model_masks(v)[0] for n, v in others.items()}
    rows, keep = [], {}
    for name, (src, boxes, *_r) in subjects().items():
        person, bg = (NASA_PERSON, NASA_BG) if name == 'nasa' else (COCO_PERSON, COCO_BG)
        masks, prov = model_masks(src)
        cases = []
        for look in LOOKS:
            g = {k: S.grade(v, look) for k, v in others.items()}
            cases += [(look, 'cross', ['coffee'], [g['coffee']]), (look, 'consensus', list(g), list(g.values()))]
        cases += [('identity', 'id_cross', ['coffee'], [others['coffee']]), ('identity', 'id_multi', list(others), list(others.values()))]
        for look, kind, rnames, refs in cases:
            target = S.grade(src, look)
            outs, info = MM.run_all(src, refs, masks, [omasks[n] for n in rnames], names=names)
            rows.append(dict(subject=name, look=look, kind=kind, info={k: v for k, v in info.items() if k != 'cc_mkl'},
                             metrics={k: score(src, v, target, boxes, person, bg) for k, v in outs.items()},
                             sha={k: sha256(v.tobytes()).hexdigest()[:16] for k, v in outs.items()}))
            if images_out is not None and kind in ('cross', 'consensus', 'id_cross') and look in ('golden_hour', 'teal_orange', 'identity'):
                keep[f'{name}|{look}|{kind}'] = {**outs, 'target': target}
        print(name, len(rows), flush=True)
    if images_out is not None:
        np.savez_compressed(images_out, **{f'{k}|{m}': v for k, d in keep.items() for m, v in d.items()})
    return rows


def summary(rows):
    out = {}
    for kind in sorted(set(r['kind'] for r in rows)):
        sub = [r for r in rows if r['kind'] == kind]
        out[kind] = {m: {k: float(np.mean([r['metrics'][m][k] for r in sub])) for k in sub[0]['metrics'][m]}
                     for m in sub[0]['metrics']}
        for m in out[kind]:
            out[kind][m]['n'] = len(sub)
    return out


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('out', type=Path)
    p.add_argument('--images', type=Path)
    a = p.parse_args()
    rows = run(MM.BLIND, a.images)
    rep = dict(note='real photos, P0 interior boxes; P2 candidate frozen before this run', summary=summary(rows), cases=rows)
    with a.out.open('x') as f:
        json.dump(rep, f, indent=1)
        f.write('\n')
    for kind, ms in rep['summary'].items():
        print('==', kind)
        for m, v in ms.items():
            print(f"  {m:14s} all {v['all']:.2f} bg {v['bg_style']:.2f} person intr {v['person_intrinsic']:.2f} style {v['person_style']:.2f} chg {v['change']:.2f} clip {v['new_clip_pct']:.2f}")
