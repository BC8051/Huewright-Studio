"""P2 cross-scene benchmark: style accuracy vs scene-intrinsic colour, per material.

Splits (none overlaps P1 dev/holdout or the round-2 pairing/anchor sets):
  p2dev   seeds 80000+, P1 development looks          -> method development
  p2blind seeds 90000+, four looks never used before  -> frozen manifest, evaluated once

Every case is cross-scene (different person, clothes, background, often camera/illuminant).
Ground truth is exact: target = known look applied to the source. Two intents are scored:
  style    : whole frame and each material vs the graded target
  intrinsic: protected materials vs the ORIGINAL (how far their own colour was pushed)
Materials: skin, sky, vegetation (foliage), clothes, neutral (wall), dark (source L < .25),
saturated (coloured props), plus clipping (newly clipped / crushed pixels) and identity drift.
"""
from __future__ import annotations

import argparse
import json
import time
from hashlib import sha256
from pathlib import Path

import numpy as np
from skimage.color import deltaE_ciede2000, rgb2lab

from research.color_match_p1 import engine as G
from research.color_match_p1 import synth as S
from research.color_match_p1.masks import oracle_masks

from . import methods as MM

HERE = Path(__file__).resolve().parent
P2_BLIND_LOOKS = ('golden_hour', 'moody_desat', 'kodak_warm', 'cyan_shadow')


def _blind_looks():
    L, curve, sat, split = S.LOOKS, S._curve, S._sat, S._split
    L.setdefault('golden_hour', lambda x: split(curve(x, [(0, .02), (.5, .53), (1, .98)]), (.01, .0, -.02), (.07, .035, -.05)))
    L.setdefault('moody_desat', lambda x: sat(curve(x, [(0, .04), (.3, .22), (.7, .66), (1, .92)]), .62) * np.array([.97, 1., 1.03], np.float32))
    L.setdefault('kodak_warm', lambda x: sat(curve(x, [(0, 0), (.25, .2), (.75, .82), (1, 1)]), 1.15) * np.array([1.06, 1.01, .9], np.float32))
    L.setdefault('cyan_shadow', lambda x: split(x, (-.04, .02, .035), (.0, .0, .0), pivot=.4))


_blind_looks()


def specs(split):
    rng = np.random.default_rng({'p2dev': 81, 'p2blind': 91}[split])
    n, s0 = {'p2dev': (10, 80000), 'p2blind': (12, 90000)}[split]
    out = []
    for i in range(n):
        out.append(S.SceneSpec(s0 + i, float(rng.choice([0., .4, .8, 1.2, 1.55])), str(rng.choice(list(S.WIGS))),
                               str(rng.choice(['black', 'white', 'red', 'navy', 'grey', 'green', 'yellow'])),
                               str(rng.choice(['outdoor', 'indoor', 'backlit', 'mixed'])),
                               str(rng.choice(['nikon', 'sigma', 'gauss'])), str(rng.choice(['D50', 'D65', 'D75', 'A', 'K3200'])),
                               float(rng.choice([0, 0, 25, -25]))))
    return out


def refs_for(spec):
    rng = np.random.default_rng(spec.seed * 3 + 1)
    out = []
    for i in range(3):
        out.append(S.SceneSpec(spec.seed * 13 + 101 + i, float(rng.choice([0., .6, 1.3])), str(rng.choice(list(S.WIGS))),
                               str(rng.choice(['black', 'white', 'red', 'green', 'navy'])),
                               str(rng.choice(['outdoor', 'indoor', 'backlit'])),
                               spec.camera if i < 2 else str(rng.choice([c for c in ('nikon', 'sigma', 'gauss') if c != spec.camera])),
                               str(rng.choice(['D50', 'D65', 'K3200', 'A'])), 0., spec.size))
    return out


def cases(split):
    looks = S.DEV_LOOKS if split == 'p2dev' else P2_BLIND_LOOKS
    out = []
    for look in looks:
        out += [(look, 'cross', [(0, look)]), (look, 'xcam', [(2, look)]), (look, 'consensus', [(0, look), (1, look), (2, look)])]
    out += [('identity', 'id_cross', [(0, 'identity')]), ('identity', 'id_multi', [(0, 'identity'), (1, 'identity'), (2, 'identity')])]
    return out


def manifest(split):
    rows = []
    for spec in specs(split):
        sc = S.render(spec)
        rows.append(dict(scene=spec.name, sha=sc.digest, refs=[S.render(r).digest for r in refs_for(spec)]))
    return dict(split=split, looks=list(S.DEV_LOOKS if split == 'p2dev' else P2_BLIND_LOOKS), scenes=rows)


# ------------------------------------------------------------------ metrics
def de(a, b):
    return deltaE_ciede2000(rgb2lab(a.astype(np.float64) / 65535), rgb2lab(b.astype(np.float64) / 65535))


def materials(scene):
    c = scene.coverage
    src_l = rgb2lab(scene.image.astype(np.float64) / 65535)[..., 0]
    bgpure = (c['background'] + c['sky']) > .99
    m = dict(skin=(c['face'] + c['body_skin']) > .99, sky=c['sky'] > .99, clothes=c['clothes'] > .99,
             vegetation=bgpure & (scene.region == 1) & (c['sky'] < .01),
             neutral=bgpure & (scene.region == 0) & (c['sky'] < .01),
             saturated=bgpure & (scene.region >= 3),
             dark=src_l < 25, background=bgpure)
    return {k: v for k, v in m.items() if v.sum() >= 40}


def score(out, src, target, mats):
    dt, do = de(out, target), de(out, src)
    r = dict(all=float(np.median(dt)), change=float(np.median(do)))
    for k, m in mats.items():
        r[f'{k}_style'] = float(np.median(dt[m]))
        r[f'{k}_intrinsic'] = float(np.median(do[m]))
    clip_new = (np.any(out >= 65535, -1) & ~np.any(src >= 65535, -1)) | (np.all(out <= 64, -1) & ~np.all(src <= 64, -1))
    r['new_clip_pct'] = float(clip_new.mean() * 100)
    return r


def run(split, method_names=None, out=None):
    frozen = json.loads((HERE / f'manifest_{split}.json').read_text())
    rows = []
    t0 = time.perf_counter()
    for spec, pin in zip(specs(split), frozen['scenes']):
        sc = S.render(spec)
        if sc.digest != pin['sha']:
            raise SystemExit(f'{split} scene changed: {spec.name}')
        masks = oracle_masks(sc)
        mats = materials(sc)
        ref_scenes = [S.render(r) for r in refs_for(spec)]
        if [r.digest for r in ref_scenes] != pin['refs']:
            raise SystemExit(f'{split} references changed: {spec.name}')
        for look, kind, ref_def in cases(split):
            refs = [S.grade(ref_scenes[i].image, lk) for i, lk in ref_def]
            ref_masks = [oracle_masks(ref_scenes[i]) for i, _ in ref_def]
            target = S.grade(sc.image, look)
            outs, info = MM.run_all(sc.image, refs, masks, ref_masks, names=method_names)
            rows.append(dict(scene=spec.name, look=look, kind=kind, info=info,
                             metrics={k: score(v, sc.image, target, mats) for k, v in outs.items()},
                             sha={k: sha256(v.tobytes()).hexdigest()[:16] for k, v in outs.items()}))
        print(spec.name, len(rows), f'{time.perf_counter() - t0:.0f}s', flush=True)
    return rows


def aggregate(rows):
    out = {}
    methods = list(rows[0]['metrics'])
    for kind in sorted(set(r['kind'] for r in rows)):
        sub = [r for r in rows if r['kind'] == kind]
        out[kind] = {}
        for m in methods:
            keys = sorted(set().union(*(r['metrics'][m].keys() for r in sub)))
            out[kind][m] = {k: float(np.mean([r['metrics'][m][k] for r in sub if k in r['metrics'][m]])) for k in keys}
            out[kind][m]['worst_all'] = float(max(r['metrics'][m]['all'] for r in sub))
            out[kind][m]['n'] = len(sub)
    return out


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('split', choices=['p2dev', 'p2blind'])
    p.add_argument('--freeze', action='store_true')
    p.add_argument('--out', type=Path)
    p.add_argument('--methods', nargs='+')
    a = p.parse_args()
    if a.freeze:
        path = HERE / f'manifest_{a.split}.json'
        if path.exists():
            raise SystemExit('manifest exists')
        path.write_text(json.dumps(manifest(a.split), indent=1) + '\n')
        print('frozen', path)
        return
    rows = run(a.split, a.methods)
    rep = dict(split=a.split, methods=MM.DESCRIPTIONS, summary=aggregate(rows), cases=rows)
    if a.out:
        with a.out.open('x') as f:
            json.dump(rep, f, indent=1)
            f.write('\n')
    for kind, ms in rep['summary'].items():
        print('==', kind)
        for m, v in ms.items():
            extra = ' '.join(f"{k.split('_')[0]}:{v[k]:.2f}/{v.get(k.replace('style', 'intrinsic'), float('nan')):.2f}"
                             for k in sorted(v) if k.endswith('_style') and not k.startswith('background'))
            print(f"  {m:14s} all {v['all']:.2f} bg {v.get('background_style', float('nan')):.2f} chg {v['change']:.2f} clip {v['new_clip_pct']:.3f} | {extra}")


if __name__ == '__main__':
    main()
