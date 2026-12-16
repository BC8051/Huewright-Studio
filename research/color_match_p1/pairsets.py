"""Independent same-scene pairing sets (P1 round 2).

pairdev (seeds 30000+) is used to choose the v2 pairing thresholds.
pairval (seeds 50000+) is frozen (manifest committed) before it is evaluated, never tuned on.
Neither overlaps the P1 dev (100+) or holdout (9000+) scenes or their references.

Per base scene:
  positive  - re-crop / re-size of the same photograph, graded with a known look
  identity  - ungraded re-crop (must pair and be identity)
  costume   - a different scene with the SAME wig, clothes and setting, other camera/illuminant
              (the P1 holdout false-pairing failure mode)
  burst     - a different scene with the same wig, clothes, setting, camera and illuminant
              (consecutive shots of the same subject: different framing, pixels do not correspond)
  unrelated - a random other scene
Real photographs (NASA public domain, COCO 872 CC BY 2.0, scikit-image CC0/PD) add a small
positive/negative set; NASA's demo_reference is a real same-photo regrade.
"""
from __future__ import annotations

import argparse
import json
import time
from dataclasses import replace
from hashlib import sha256
from pathlib import Path

import numpy as np
from skimage import data as skdata

from . import synth as S
from .bench import crop_variant
from .pairing import register

ROOT = Path(__file__).resolve().parents[2]
CAMS = ('nikon', 'sigma', 'gauss')
KEYS = ('D50', 'D65', 'D75', 'A', 'K3200')
SETTINGS = ('outdoor', 'indoor', 'backlit', 'mixed')


def base_specs(split):
    rng = np.random.default_rng({'pairdev': 31, 'pairval': 51}[split])
    n, seed0 = {'pairdev': (12, 30000), 'pairval': (16, 50000)}[split]
    out = []
    for i in range(n):
        out.append(S.SceneSpec(seed0 + i, float(rng.choice([0., .4, .8, 1.2, 1.55])), str(rng.choice(list(S.WIGS))),
                               str(rng.choice(['black', 'white', 'red', 'navy', 'grey', 'magenta'])),
                               str(rng.choice(SETTINGS)), str(rng.choice(CAMS)), str(rng.choice(KEYS)),
                               float(rng.choice([0, 0, 25, -25]))))
    return out


def pairs_for(spec, split):
    rng = np.random.default_rng(spec.seed * 7 + 3)
    looks = S.DEV_LOOKS if split == 'pairdev' else S.HOLD_LOOKS
    out = [('positive', look, ('crop', spec.seed)) for look in looks]
    out.append(('identity', 'identity', ('crop', spec.seed)))
    for k in range(2):
        other_cam = str(rng.choice([c for c in CAMS if c != spec.camera]))
        other_key = str(rng.choice([c for c in KEYS if c != spec.key]))
        out.append(('costume', str(rng.choice(looks)),
                    ('spec', replace(spec, seed=spec.seed + 1000 + k, camera=other_cam, key=other_key))))
        out.append(('burst', str(rng.choice(looks)), ('spec', replace(spec, seed=spec.seed + 2000 + k))))
    other = S.reference_specs(spec, 1, rng)[0]
    out.append(('unrelated', str(rng.choice(looks)), ('spec', other)))
    return out


def materialise(spec, kind, look, ref):
    src = S.render(spec).image
    if ref[0] == 'crop':
        r = crop_variant(src, ref[1])
    else:
        r = S.render(ref[1]).image
    return src, S.grade(r, look)


def real_pairs():
    from tone_relay.imaging import load_photo
    from scripts.fetch_raw_qa import PEOPLE_FIXTURE
    nasa = skdata.astronaut().astype(np.uint16) * 257
    out = []
    imgs = {'nasa': nasa}
    coco = ROOT.parent / 'fixtures' / PEOPLE_FIXTURE[0]
    if coco.is_file():
        imgs['coco'] = load_photo(coco).image
    others = {n: getattr(skdata, n)().astype(np.uint16) * 257 for n in ('coffee', 'chelsea', 'rocket')}
    for name, img in imgs.items():
        crop = img[18:-24, 22:-14]
        for look in S.DEV_LOOKS + S.HOLD_LOOKS:
            out.append((f'{name}', 'positive', look, img, S.grade(crop, look)))
        out.append((name, 'identity', 'identity', img, crop))
        for oname, o in others.items():
            out.append((f'{name}<-{oname}', 'unrelated', 'teal_orange', img, S.grade(o, 'teal_orange')))
    out.append(('nasa<-demo_reference', 'positive', 'demo_reference', nasa,
                load_photo(ROOT / 'tone_relay/assets/demo_reference.jpg').image))
    if 'coco' in imgs:
        out.append(('nasa<-coco', 'unrelated', 'warm_fade', nasa, S.grade(imgs['coco'], 'warm_fade')))
        out.append(('coco<-nasa', 'unrelated', 'warm_fade', imgs['coco'], S.grade(nasa, 'warm_fade')))
    return out


def manifest(split):
    rows = []
    for spec in base_specs(split):
        for kind, look, ref in pairs_for(spec, split):
            src, r = materialise(spec, kind, look, ref)
            rows.append(dict(base=spec.name, kind=kind, look=look,
                             source_sha=sha256(src.tobytes()).hexdigest()[:16], ref_sha=sha256(r.tobytes()).hexdigest()[:16]))
    return dict(split=split, pairs=rows)


def collect(split, rules=('v1', 'v2', 'v3')):
    rows = []
    items = []
    if split == 'real':
        for name, kind, look, src, ref in real_pairs():
            items.append((name, kind, look, src, ref))
    else:
        frozen = json.loads(Path(__file__).with_name(f'manifest_{split}.json').read_text())
        i = 0
        for spec in base_specs(split):
            for kind, look, ref in pairs_for(spec, split):
                src, r = materialise(spec, kind, look, ref)
                pin = frozen['pairs'][i]
                i += 1
                if (pin['base'], pin['kind'], pin['look'], pin['source_sha'], pin['ref_sha']) != (
                        spec.name, kind, look, sha256(src.tobytes()).hexdigest()[:16], sha256(r.tobytes()).hexdigest()[:16]):
                    raise SystemExit(f'{split} manifest changed at {i}')
                items.append((spec.name, kind, look, src, r))
    from .match import MatchConfig, fit
    for name, kind, look, src, r in items:
        row = dict(base=name, kind=kind, look=look)
        for rule in rules:
            p = register(src, r, rule=rule)
            cube, ev = fit(src, [r], cfg=MatchConfig(pairing_rule=rule))
            ref = ev['references'][0]
            row[rule] = dict(route=ev['status'], ecc=round(p.score, 4), texture=round(p.texture, 4),
                             tiles_ok=p.tiles_ok, tile_median=p.tile_median, tiles_n=p.tiles_n, noise=p.noise,
                             residual=ref.get('paired_residual'), note=ref.get('pairing_note'))
        rows.append(row)
    return rows


def summarise(rows, rules=('v1', 'v2', 'v3')):
    out = {}
    for rule in rules:
        s = {}
        for kind in ('positive', 'identity', 'costume', 'burst', 'unrelated'):
            sub = [r for r in rows if r['kind'] == kind]
            if not sub:
                continue
            routes = [r[rule]['route'] for r in sub]
            if kind == 'positive':
                s[kind] = dict(n=len(sub), paired=sum(x == 'same-scene-paired' for x in routes),
                               missed=sum(x != 'same-scene-paired' for x in routes))
            elif kind == 'identity':
                s[kind] = dict(n=len(sub), identity=sum(x == 'identity' for x in routes),
                               not_identity=sum(x != 'identity' for x in routes))
            else:
                s[kind] = dict(n=len(sub), false_pair=sum(x in ('same-scene-paired', 'identity') for x in routes))
        out[rule] = s
    return out


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('split', choices=['pairdev', 'pairval', 'real'])
    p.add_argument('--freeze', action='store_true', help='write manifest_<split>.json and stop')
    p.add_argument('--out', type=Path)
    a = p.parse_args()
    if a.freeze:
        path = Path(__file__).with_name(f'manifest_{a.split}.json')
        if path.exists():
            raise SystemExit('manifest exists')
        path.write_text(json.dumps(manifest(a.split), indent=1) + '\n')
        print('frozen', path)
        return
    t = time.perf_counter()
    rows = collect(a.split)
    report = dict(split=a.split, rules={'v1': 'P1 M3 (global texture >= .5)',
                                        'v2': 'global texture + tile-wise agreement (see pairing.py)',
                                        'v3': 'texture >= .40 + sensor-noise fingerprint >= .15 (round 2 frozen)'},
                  summary=summarise(rows), seconds=round(time.perf_counter() - t, 1), pairs=rows)
    print(json.dumps(report['summary'], indent=1))
    if a.out:
        with a.out.open('x') as f:
            json.dump(report, f, indent=1)
            f.write('\n')


if __name__ == '__main__':
    main()
