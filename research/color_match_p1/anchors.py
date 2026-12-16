"""Cross-scene 'reference is ungraded' detection with semantic anchors (skin, sky).

Idea: a creative look moves every pixel, including materials whose colour is predictable
without the scene: skin and clear sky. If the reference's skin / sky colours sit inside the
spread of UNGRADED images, the reference probably carries no grade and P1 should keep the
original; if they sit outside, the reference is graded (or the scene is unusual).

Prior: fitted only on development data (P1 dev scenes, their references and pairdev bases,
ungraded, oracle masks). Evaluation: anchorval scenes (seeds 70000+, never used before) with
oracle masks, and real photographs (NASA, COCO 872) with model masks. A synthetic prior on
real photos is a domain shift; results are reported separately and not pooled.

Decision per reference: 'ungraded' if every available anchor is within K robust sigmas,
'graded' if any anchor exceeds it, 'unknown' if no anchor has enough pixels.
Errors: a graded reference called 'ungraded' loses the intended style (miss);
an ungraded reference called 'graded' lets content drift through (false alarm).
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np

from tone_relay.color import as_float, rgb_to_lab

from . import synth as S
from .masks import oracle_masks

PRIOR = Path(__file__).with_name('anchor_prior.json')
K = 2.5   # chosen on development data only (best balanced accuracy among 2, 2.5, 3, 3.5, 4)
MIN_PIXELS = 300


def anchor_features(image, masks):
    """Median OKLab of skin and sky; features are hue angle, chroma and chroma/lightness."""
    lab = rgb_to_lab(as_float(image)).reshape(-1, 3)
    out = {}
    skin = (masks['face'] + masks['skin']).reshape(-1) > .9
    sky = masks['sky'].reshape(-1) > .9
    for name, sel in (('skin', skin), ('sky', sky)):
        if sel.sum() < MIN_PIXELS:
            continue
        l, a, b = np.median(lab[sel], axis=0)
        c = float(np.hypot(a, b))
        out[name] = dict(hue=float(np.degrees(np.arctan2(b, a))), chroma=c, c_over_l=c / max(float(l), 1e-3), light=float(l))
    return out


FEATURES = {'skin': ('hue', 'c_over_l'), 'sky': ('hue', 'chroma')}


def _dev_ungraded():
    from .pairsets import base_specs
    specs = list(S.spec_grid('dev')) + base_specs('pairdev')
    rng = np.random.default_rng(11)
    for spec in list(specs):
        specs += S.reference_specs(spec, 2, rng)
    return specs


def fit_prior():
    feats = {'skin': [], 'sky': []}
    for spec in _dev_ungraded():
        sc = S.render(spec)
        f = anchor_features(sc.image, oracle_masks(sc))
        for k in f:
            feats[k].append([f[k][x] for x in FEATURES[k]])
    prior = {}
    for k, rows in feats.items():
        a = np.array(rows)
        med = np.median(a, 0)
        sig = 1.4826 * np.median(np.abs(a - med), 0)
        prior[k] = dict(features=FEATURES[k], median=med.tolist(), sigma=np.maximum(sig, [1.5, .004]).tolist(), n=len(rows))
    return prior


def decide(features, prior, k=K):
    zs = {}
    for name, f in features.items():
        p = prior[name]
        v = np.array([f[x] for x in p['features']])
        d = v - np.array(p['median'])
        if p['features'][0] == 'hue':
            d[0] = (d[0] + 180) % 360 - 180
        zs[name] = float(np.max(np.abs(d) / np.array(p['sigma'])))
    if not zs:
        return 'unknown', zs
    return ('graded' if max(zs.values()) > k else 'ungraded'), zs


def anchorval_specs():
    rng = np.random.default_rng(71)
    out = []
    for i in range(24):
        out.append(S.SceneSpec(70000 + i, float(rng.choice([0., .4, .8, 1.2, 1.55])), str(rng.choice(list(S.WIGS))),
                               str(rng.choice(['black', 'white', 'red', 'navy', 'grey'])),
                               str(rng.choice(['outdoor', 'indoor', 'backlit', 'mixed'])),
                               str(rng.choice(['nikon', 'sigma', 'gauss'])), str(rng.choice(['D50', 'D65', 'D75', 'A', 'K3200'])),
                               float(rng.choice([0, 0, 25, -25]))))
    return out


def evaluate(prior):
    looks = ('identity',) + S.DEV_LOOKS + S.HOLD_LOOKS
    rows = []
    for spec in anchorval_specs():
        sc = S.render(spec)
        m = oracle_masks(sc)
        for look in looks:
            f = anchor_features(S.grade(sc.image, look), m)
            d, z = decide(f, prior)
            rows.append(dict(set='anchorval', scene=spec.name, look=look, truth='ungraded' if look == 'identity' else 'graded',
                             decision=d, z=z, anchors=sorted(f)))
    # real photos: model masks, synthetic prior (domain shift)
    from .realeval import subjects
    from .masks import model_masks
    for name, (src, *_rest) in subjects().items():
        m, _ = model_masks(src)
        for look in looks:
            f = anchor_features(S.grade(src, look), m)
            d, z = decide(f, prior)
            rows.append(dict(set='real', scene=name, look=look, truth='ungraded' if look == 'identity' else 'graded',
                             decision=d, z=z, anchors=sorted(f)))
    from skimage import data as skdata
    for name in ('coffee', 'chelsea', 'rocket'):
        img = getattr(skdata, name)().astype(np.uint16) * 257
        m, _ = model_masks(img)
        for look in ('identity', 'teal_orange'):
            f = anchor_features(S.grade(img, look), m)
            d, z = decide(f, prior)
            rows.append(dict(set='real-noperson', scene=name, look=look, truth='ungraded' if look == 'identity' else 'graded',
                             decision=d, z=z, anchors=sorted(f)))
    return rows


def confusion(rows):
    out = {}
    for s in sorted(set(r['set'] for r in rows)):
        sub = [r for r in rows if r['set'] == s]
        c = {}
        for truth in ('ungraded', 'graded'):
            t = [r for r in sub if r['truth'] == truth]
            c[truth] = {d: sum(r['decision'] == d for r in t) for d in ('ungraded', 'graded', 'unknown')}
            c[truth]['n'] = len(t)
        per_look = {}
        for look in sorted(set(r['look'] for r in sub)):
            t = [r for r in sub if r['look'] == look]
            per_look[look] = {d: sum(r['decision'] == d for r in t) for d in ('ungraded', 'graded', 'unknown')}
        c['per_look'] = per_look
        out[s] = c
    return out


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--fit-prior', action='store_true')
    p.add_argument('--out', type=Path)
    a = p.parse_args()
    if a.fit_prior:
        prior = fit_prior()
        PRIOR.write_text(json.dumps(prior, indent=1) + '\n')
        print(json.dumps(prior, indent=1))
        return
    prior = json.loads(PRIOR.read_text())
    rows = evaluate(prior)
    report = dict(k=K, min_pixels=MIN_PIXELS, prior=prior, confusion=confusion(rows), rows=rows)
    print(json.dumps(report['confusion'], indent=1))
    if a.out:
        with a.out.open('x') as f:
            json.dump(report, f, indent=1)
            f.write('\n')


if __name__ == '__main__':
    main()
