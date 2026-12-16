"""Real-photograph evaluation with model masks (portrait.onnx + skyseg.onnx), CPU.

Subjects (all public, none committed as images):
  * NASA Eileen Collins (scikit-image astronaut, public domain) - the real subject.
  * demo_reference.jpg from the v2.3.0 source package: the same NASA photo regraded by the
    project. This is a real same-scene pair with a true per-pixel target.
  * COCO 872 (CC BY 2.0) when the pinned fixture is available (P0 target).
References: coffee (CC0), chelsea (CC0), rocket (NASA PD), each with a known look.
Protected-area metrics use P0's manually chosen interior boxes, not the model's own masks.
"""
from __future__ import annotations

import argparse
import json
from dataclasses import replace
from pathlib import Path

import numpy as np
from skimage import data as skdata
from skimage.color import deltaE_ciede2000, rgb2lab

from tone_relay.imaging import load_photo

from . import engine as G
from . import match as M
from . import synth as S
from .masks import model_masks

ROOT = Path(__file__).resolve().parents[2]
NASA_BOXES = dict(face=(193, 110, 211, 128), hair=(206, 37, 254, 65), suit=(66, 302, 112, 393),
                  cloud=(311, 35, 359, 156), flag=(4, 26, 32, 172), tower=(393, 125, 426, 213))
NASA_PERSON = ('face', 'hair', 'suit')
NASA_BG = ('cloud', 'flag', 'tower')
COCO_BOXES = dict(face=(332, 144, 354, 163), arm=(306, 302, 320, 322), white=(247, 249, 294, 285),
                  cap=(326, 111, 350, 126), trees=(30, 55, 165, 168), grass=(420, 400, 581, 493))
COCO_PERSON = ('face', 'arm', 'white', 'cap')
COCO_BG = ('trees', 'grass')
CROPS = dict(nasa=[(150, 20, 310, 180), (40, 260, 200, 420)], coco=[(290, 80, 450, 240)])


def de(a, b):
    return deltaE_ciede2000(rgb2lab(a.astype(np.float64) / 65535), rgb2lab(b.astype(np.float64) / 65535))


def box(a, b):
    x0, y0, x1, y1 = b
    return a[y0:y1, x0:x1]


def methods(src, refs, masks):
    s22 = G.scene22_cube(src, refs)
    rec = M.recipe(src, refs, mode='person')
    out = dict(none=src, s22=G.render_cube_guarded(src, s22), B=G.render_cube_guarded(src, s22, G.p0_b_weight(masks)),
               P1=G.render(src, rec, masks), P1full=G.render(src, replace(rec, regions=()), masks),
               P1lock=G.render(src, replace(rec, regions=G.preset('person', 0.)), masks))
    for s in (.5,):
        out['P1s50'] = G.render(src, replace(rec, regions=tuple(replace(r, strength=r.strength * s) for r in rec.regions)), masks)
    return out, rec


def score(src, out, target, boxes, person, bg):
    dt, do = de(out, target), de(out, src)
    return dict(person_change=float(np.mean([np.median(box(do, boxes[k])) for k in person])),
                person_vs_target=float(np.mean([np.median(box(dt, boxes[k])) for k in person])),
                bg_vs_target=float(np.mean([np.median(box(dt, boxes[k])) for k in bg])),
                all_vs_target=float(np.median(dt)), change=float(np.median(do)),
                worst_box_p95=float(max(np.percentile(box(dt if k in bg else do, boxes[k]), 95) for k in boxes)))


def subjects():
    out = {'nasa': (skdata.astronaut().astype(np.uint16) * 257, NASA_BOXES, NASA_PERSON, NASA_BG)}
    coco = ROOT.parent / 'fixtures' / '000000000872.jpg'
    if coco.is_file():
        from scripts.fetch_raw_qa import PEOPLE_FIXTURE
        from research.raw_color_v3.repeat import file_hash
        if file_hash(coco) == PEOPLE_FIXTURE[-1]:
            out['coco'] = (load_photo(coco).image, COCO_BOXES, COCO_PERSON, COCO_BG)
    return out


def run(images_out=None):
    others = {n: getattr(skdata, n)().astype(np.uint16) * 257 for n in ('coffee', 'chelsea', 'rocket')}
    report, keep = dict(cases=[], skipped=[]), {}
    subs = subjects()
    if 'coco' not in subs:
        report['skipped'].append('COCO 872 fixture not staged (huggingface CDN not reachable at run time)')
    for name, (src, boxes, person, bg) in subs.items():
        masks, prov = model_masks(src)
        report.setdefault('provenance', prov)
        cases = []
        for look in ('teal_orange', 'warm_fade', 'bleach_bypass', 'cross_process'):
            graded = {k: S.grade(v, look) for k, v in others.items()}
            cases += [(look, 'cross', [graded['coffee']]), (look, 'consensus', list(graded.values())),
                      (look, 'conflict', [graded['coffee'], graded['rocket'], S.grade(others['chelsea'], S.OPPOSITE[look])]),
                      (look, 'same', [S.grade(src[20:-30, 25:-15], look)])]
        cases += [('identity', 'id_cross', [others['coffee']]), ('identity', 'id_multi', list(others.values())),
                  ('identity', 'id_same', [src[10:-10, 10:-10]])]
        if name == 'nasa':
            demo = load_photo(ROOT / 'tone_relay/assets/demo_reference.jpg').image
            cases.append(('demo_reference', 'same_real', [demo]))
        for look, kind, refs in cases:
            target = demo if look == 'demo_reference' else S.grade(src, look)
            outs, rec = methods(src, refs, masks)
            row = dict(subject=name, look=look, kind=kind, route=rec.fit['status'], reasons=rec.fit['reasons'],
                       metrics={k: score(src, v, target, boxes, person, bg) for k, v in outs.items()})
            report['cases'].append(row)
            if kind in ('cross', 'same', 'same_real', 'id_cross') and look in ('teal_orange', 'identity', 'demo_reference'):
                for i, c in enumerate(CROPS[name]):
                    keep[f'{name}|{look}|{kind}|{i}'] = {k: box(v, c) for k, v in {**outs, 'target': target}.items()}
    if images_out:
        np.savez_compressed(images_out, **{f'{k}|{m}': v for k, d in keep.items() for m, v in d.items()})
    return report


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('report', type=Path)
    p.add_argument('--images', type=Path)
    a = p.parse_args()
    r = run(a.images)
    with a.report.open('x') as f:
        json.dump(r, f, indent=1, allow_nan=False)
        f.write('\n')
    for c in r['cases']:
        m = c['metrics']
        print(c['subject'], c['look'], c['kind'], c['route'],
              ' | '.join(f"{k} bg{v['bg_vs_target']:.2f} p{v['person_change']:.2f} all{v['all_vs_target']:.2f}" for k, v in m.items() if k in ('none', 's22', 'B', 'P1', 'P1full')))
