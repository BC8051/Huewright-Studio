"""P3 real-photo multi-reference set: freeze, then evaluate once with the frozen config.

    python -m research.color_match_p3.real3 freeze FIXTURES OUT_MANIFEST
    python -m research.color_match_p3.real3 run FIXTURES MANIFEST CONFIG OUT.json [--methods ...]

Targets (ungraded): COCO 872 (CC BY 2.0), v2.3.0 demo_source.jpg (NASA, public domain),
scikit-image astronaut (NASA, public domain).
Reference pool (never used as P0-P2 cross-scene references): the three CC0 RAW fixtures
(X-T5, a7R V, 70D, Legacy decode at 1560 px) and scikit-image coffee, chelsea and rocket.
Looks: the five P3 blind looks. Cases: k1 (one RAW scene), k3 (three RAW scenes), k6 (all six),
contaminated (three graded + one ungraded + one other look). The synthetic p3dev prior is used
unchanged (domain shift is part of the test).
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
from skimage import data as skdata

from tone_relay.imaging import load_photo
from tone_relay.raw_engine import LEGACY

from research.color_match_p1 import synth as S
from research.color_match_p1.masks import model_masks

from . import bench3 as B
from . import data as D
from . import style as P

ROOT = Path(__file__).resolve().parents[2]
SIDE = 1024
CASES = (('k1', (0,)), ('k3', (0, 1, 2)), ('k6', (0, 1, 2, 3, 4, 5)), ('contaminated', (0, 1, 2, 'ungraded', 'other')))


def _sk(name):
    return getattr(skdata, name)().astype(np.uint16) * 257


def _fit(image):
    from tone_relay.imaging import resize_photo
    return resize_photo(image, SIDE) if max(image.shape[:2]) > SIDE else image


def load(fixtures):
    targets = {'coco872': load_photo(Path(fixtures) / '000000000872.jpg', SIDE).image,
               'nasa_demo': load_photo(ROOT / 'tone_relay/assets/demo_source.jpg', SIDE).image,
               'astronaut': _sk('astronaut')}
    pool = {name: load_photo(Path(fixtures) / f, SIDE, raw_options=LEGACY).image
            for name, f in (('xt5', 'X-T5.RAF'), ('a7rv', 'a7RV-lossless-large.ARW'), ('eos70d', '70D-full.CR2'))}
    pool.update({k: _fit(_sk(k)) for k in ('coffee', 'chelsea', 'rocket')})
    return targets, pool


def freeze(fixtures, out):
    if Path(out).exists():
        raise SystemExit(f'{out} exists: a frozen manifest is never overwritten')
    targets, pool = load(fixtures)
    Path(out).write_text(json.dumps(dict(side=SIDE, looks=list(D.P3_BLIND_LOOKS), cases=[c for c, _ in CASES],
                                         targets={k: D.digest(v) for k, v in targets.items()},
                                         pool={k: D.digest(v) for k, v in pool.items()}), indent=1) + '\n')


def run(fixtures, manifest, cfg, methods):
    frozen = json.loads(Path(manifest).read_text())
    targets, pool = load(fixtures)
    if ({k: D.digest(v) for k, v in targets.items()} != frozen['targets']
            or {k: D.digest(v) for k, v in pool.items()} != frozen['pool']):
        raise RuntimeError('real inputs differ from the frozen manifest')
    prior = P.load_prior()
    config = P.P3Config(**cfg)
    names = list(pool)
    wct2 = B.WCT2() if 'wct2' in methods else None
    rows = []
    for tname, target in targets.items():
        masks, _ = model_masks(target)
        bank = {k: B.small(S.grade(target, k)) for k in D.BANK}
        for look in frozen['looks']:
            gt = S.grade(target, look)
            graded = {n: S.grade(pool[n], look) for n in names}
            other = D.other_look(look, 'p3blind')
            oracle = B.oracle_delta(look, prior, config) if 'oracle' in methods else None
            for case, idx in CASES:
                refs = [graded[names[i]] if isinstance(i, int) else
                        pool[names[3]] if i == 'ungraded' else S.grade(pool[names[4]], other) for i in idx]
                for m in methods:
                    if m == 'wct2' and case not in ('k1', 'k6'):
                        continue
                    try:
                        out, info = B.method(m, target, refs, masks, prior, config, oracle, wct2)
                    except Exception as error:      # recorded, never silently dropped
                        rows.append(dict(target=tname, look=look, case=case, method=m, error=repr(error)[:300]))
                        if m == 'wct2':
                            wct2.close()
                            wct2 = B.WCT2()
                        continue
                    d = B.de(out, gt)
                    so = B.small(out)
                    dists = {k: float(np.abs(so.astype(float) - v.astype(float)).mean()) for k, v in bank.items()}
                    rows.append(dict(target=tname, look=look, case=case, method=m, de=round(float(d.mean()), 4),
                                     ident=min(dists, key=dists.get) == look, vig=round(abs(B.ratio(out) - B.ratio(gt)), 4),
                                     **{k: v for k, v in info.items() if k in ('rejected', 'vignette', 'n_eff')}))
    if wct2 is not None:
        wct2.close()
    return rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('action', choices=('freeze', 'run'))
    ap.add_argument('fixtures')
    ap.add_argument('paths', nargs='+')
    ap.add_argument('--methods', nargs='*', default=[m for m in B.METHODS])
    a = ap.parse_args()
    if a.action == 'freeze':
        freeze(a.fixtures, a.paths[0])
        return
    manifest, config, out = a.paths
    cfg = json.loads(Path(config).read_text())['p3']
    rows = run(a.fixtures, manifest, cfg, a.methods)
    summary = {}
    for m in a.methods:
        summary[m] = {}
        for c, _ in CASES:
            sel = [r for r in rows if r['method'] == m and r['case'] == c and 'error' not in r]
            if sel:
                summary[m][c] = dict(de=round(float(np.mean([r['de'] for r in sel])), 3),
                                     ident=round(float(np.mean([r['ident'] for r in sel])), 3),
                                     vig=round(float(np.mean([r['vig'] for r in sel])), 4), n=len(sel),
                                     errors=sum(1 for r in rows if r['method'] == m and r['case'] == c and 'error' in r))
    Path(out).write_text(json.dumps(dict(config=cfg, summary=summary, rows=rows), indent=1) + '\n')
    print(json.dumps(summary, indent=1))


if __name__ == '__main__':
    main()
