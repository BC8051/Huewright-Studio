"""P3 benchmark: cross-scene single / multi-reference style estimation on the frozen manifests.

    python -m research.color_match_p3.bench3 p3dev  OUT.json [--config p3_config.json] [--methods ...]
    python -m research.color_match_p3.bench3 p3blind OUT.json --config research/color_match_p3/p3_config.json

Metrics (lower is better unless noted), all against the target rendered through the true look:
  de       mean CIEDE2000 over the image
  de_person  mean CIEDE2000 over fully covered person pixels (oracle coverage)
  ident    (higher is better) the output is closest to the true look among the 21-look bank
  vig      |corner/centre luma ratio(output) - ratio(truth)|
  excluded references for P3 (contaminated case: r5 ungraded, r6 other look)
"""
from __future__ import annotations

import argparse
from concurrent.futures import ProcessPoolExecutor
from dataclasses import replace
import json
import time
from pathlib import Path

import cv2
import numpy as np
from skimage.color import deltaE_ciede2000, rgb2lab

from tone_relay.color import apply_cube, as_float

from research.color_match_p1 import engine as G
from research.color_match_p1 import synth as S
from research.color_match_p1.masks import oracle_masks
from research.color_match_p2 import route as R

from . import data as D
from . import style as P

METHODS = ('none', 's22', 's22_75', 'p2', 'e1', 'p3', 'p3_tone', 'p3_noreject', 's22x', 's22x_vig', 'oracle')
WCT2_CASES = ('k1', 'k5')     # optional 'wct2' method: isolated worker, see wct2.py


class WCT2:
    """Client for the isolated WCT2 worker (research only; see LICENSES_P3.md)."""

    def __init__(self):
        import os, subprocess, tempfile
        env = os.environ
        self.dir = tempfile.mkdtemp(prefix='p3wct2-')
        self.proc = subprocess.Popen([env['WCT2_PYTHON'], '-I', env['WCT2_WORKER'], env['WCT2_SRC'], env['WCT2_WEIGHTS'], '1'],
                                     stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        self.n = 0

    def close(self):
        if self.proc.poll() is None:
            self.proc.stdin.close()
            self.proc.wait(timeout=60)
        import shutil
        shutil.rmtree(self.dir, ignore_errors=True)

    MAX_SIDE = 512    # worker memory: larger inputs run at 512 px and the output is resized back

    def __call__(self, target, refs):
        self.n += 1
        c = f'{self.dir}/c{self.n}.npy'
        fit = lambda x: x if max(x.shape[:2]) <= self.MAX_SIDE else cv2.resize(
            x, (round(x.shape[1] * self.MAX_SIDE / max(x.shape[:2])), round(x.shape[0] * self.MAX_SIDE / max(x.shape[:2]))),
            interpolation=cv2.INTER_AREA)
        np.save(c, fit(target))
        styles = []
        for i, r in enumerate(refs):
            styles.append(f'{self.dir}/s{self.n}_{i}.npy')
            np.save(styles[-1], fit(r))
        o = f'{self.dir}/o{self.n}.npy'
        self.proc.stdin.write(f'{c}|{",".join(styles)}|{o}\n')
        self.proc.stdin.flush()
        reply = self.proc.stdout.readline().strip()
        if reply != 'ok':
            raise RuntimeError(reply or 'worker exited')
        out = np.load(o)
        if out.shape != target.shape:
            out = np.clip(cv2.resize(out.astype(np.float32), target.shape[1::-1], interpolation=cv2.INTER_CUBIC),
                          0, 65535).astype(np.uint16)
        return out

HERE = Path(__file__).resolve().parent


def de(a, b):
    return deltaE_ciede2000(rgb2lab(a.astype(np.float64) / 65535), rgb2lab(b.astype(np.float64) / 65535))


def small(x, side=96):
    h, w = x.shape[:2]
    return cv2.resize(x, (side, max(8, round(side * h / w))), interpolation=cv2.INTER_AREA)


def ratio(x):
    y = as_float(small(x)) @ P.LUMA
    r = P.radius(y.shape)
    return float(y[r > .95].mean() / max(y[r < .25].mean(), 1e-4))


def u16(x):
    return np.rint(np.clip(x, 0, 1) * 65535).astype(np.uint16)


def cube_render(img, cube):
    return u16(apply_cube(as_float(img), cube))


def oracle_delta(look, prior, cfg):
    """'Infinitely many references' limit of the P3 look family: 24 ungraded p3dev images through
    the true look. An upper bound for the parametrisation, not a method."""
    imgs = []
    for spec in D.specs('p3dev')[:4]:
        imgs += [S.render(r).image for r in D.pool(spec)[:6]]
    return P.estimate([S.grade(i, look) for i in imgs], prior=prior, cfg=replace(cfg, shrink=0.))


def method(name, target, refs, masks, prior, cfg, oracle, wct2=None):
    info = {}
    if name == 'wct2':
        return wct2(target, refs), info
    if name == 'none':
        return target, info
    if name == 's22':
        return cube_render(target, G.scene22_cube(target, refs)), info
    if name == 's22_75':
        return cube_render(target, R.shrink_cube(G.scene22_cube(target, refs), .75)), info
    if name == 'p2':
        rec, m2 = R.recipe(target, refs, masks)
        info['route'] = rec.fit.get('status')
        return G.render(target, rec, m2, verify=False), info
    if name == 'e1':
        look, wb, ev = G.fit(target, refs)
        x = as_float(target)
        if wb.active():
            x = G.apply_wb(x, wb.gains)
        out = x if look.identity() else apply_cube(x, look.cube(33))
        info['rejected'] = ev['rejected']
        return u16(out), info
    if name in ('s22x', 's22x_vig'):
        # Scene 2.2 on the references P3 keeps (exclusion), optionally with P3's shared vignette
        est = P.estimate(refs, prior=prior, cfg=cfg if name == 's22x_vig' else replace(cfg, vignette=False))
        kept = [refs[i] for i in est.kept] or refs
        info.update(rejected=est.rejected, vignette=round(est.vignette, 3) if name == 's22x_vig' else 0.)
        base = [P.devignette(r, est.vignette) for r in kept]
        out = cube_render(target, G.scene22_cube(target, base))
        return (P.apply_vignette(out, est.vignette) if name == 's22x_vig' else out), info
    if name.startswith('p3'):
        c = cfg
        if name == 'p3_noreject':
            c = replace(cfg, reject=1e9)
        if name == 'p3_tone':
            c = replace(cfg, tone=True)
        est = P.estimate(refs, prior=prior, cfg=c)
        info.update(rejected=est.rejected, vignette=round(est.vignette, 3), n_eff=round(est.n_eff, 2))
        return P.render(target, est, prior), info
    if name == 'oracle':
        info['vignette'] = round(oracle.vignette, 3)
        return P.render(target, replace(oracle, delta=np.where(np.arange(len(oracle.delta)) < P.NQ, 0, oracle.delta)),
                        prior), info
    raise KeyError(name)


def scene_job(args):
    split, index, methods, cfg_dict = args
    cfg = P.P3Config(**cfg_dict)
    prior = P.load_prior()
    spec = D.specs(split)[index]
    target = S.render(spec)
    pool = [S.render(r) for r in D.pool(spec)]
    masks = oracle_masks(target)
    person = (target.coverage['face'] + target.coverage['body_skin'] + target.coverage['hair']
              + target.coverage['clothes']) > .99
    bank = {k: small(S.grade(target.image, k)) for k in D.BANK}
    wct2 = WCT2() if 'wct2' in methods else None
    rows = []
    for look in D.looks(split):
        gt = S.grade(target.image, look)
        refimgs = [S.grade(r.image, D.ref_look(i, look, split)) for i, r in enumerate(pool)]
        oracle = oracle_delta(look, prior, cfg) if 'oracle' in methods else None
        for case, idx in D.CASES:
            refs = [refimgs[i] for i in idx]
            for m in methods:
                if m == 'wct2' and case not in WCT2_CASES:
                    continue
                t = time.perf_counter()
                try:
                    out, info = method(m, target.image, refs, masks, prior, cfg, oracle, wct2)
                except Exception as error:      # recorded, never silently dropped
                    rows.append(dict(scene=spec.seed, look=look, case=case, method=m, error=repr(error)[:300]))
                    continue
                seconds = time.perf_counter() - t
                d = de(out, gt)
                so = small(out)
                dists = {k: float(np.abs(as_float(so) - as_float(v)).mean()) for k, v in bank.items()}
                rows.append(dict(scene=spec.seed, look=look, case=case, method=m, de=round(float(d.mean()), 4),
                                 de_person=round(float(d[person].mean()), 4) if person.any() else None,
                                 ident=min(dists, key=dists.get) == look,
                                 vig=round(abs(ratio(out) - ratio(gt)), 4), seconds=round(seconds, 3),
                                 refs=[int(i) for i in idx], **info))
    if wct2 is not None:
        wct2.close()
    return rows


def summarise(rows, methods):
    out = {}
    cases = [c for c, _ in D.CASES]
    for m in methods:
        out[m] = {}
        for c in cases:
            sel = [r for r in rows if r['method'] == m and r['case'] == c and 'error' not in r]
            errors = sum(1 for r in rows if r['method'] == m and r['case'] == c and 'error' in r)
            if not sel:
                continue
            item = dict(de=round(float(np.mean([r['de'] for r in sel])), 3),
                        de_p90=round(float(np.percentile([r['de'] for r in sel], 90)), 3),
                        de_person=round(float(np.mean([r['de_person'] for r in sel if r['de_person'] is not None])), 3),
                        ident=round(float(np.mean([r['ident'] for r in sel])), 3),
                        vig=round(float(np.mean([r['vig'] for r in sel])), 4), n=len(sel), errors=errors)
            vig_looks = [r for r in sel if r['look'] in D.VIGNETTED]
            if vig_looks:
                item['vig_on_vignetted_looks'] = round(float(np.mean([r['vig'] for r in vig_looks])), 4)
            if c == 'contaminated' and 'rejected' in sel[0]:
                # positions 3 and 4 in the contaminated reference list are r5 (ungraded) and r6 (other look)
                flagged = [set(r['rejected']) for r in sel]
                item['recall_contaminants'] = round(float(np.mean([len(f & {3, 4}) / 2 for f in flagged])), 3)
                item['false_exclusions'] = round(float(np.mean([len(f - {3, 4}) for f in flagged])), 3)
            out[m][c] = item
    return out


def run(split, methods, cfg, workers=2):
    D.check(split)
    jobs = [(split, i, methods, cfg) for i in range(len(D.specs(split)))]
    rows = []
    with ProcessPoolExecutor(workers) as pool:
        for part in pool.map(scene_job, jobs):
            rows += part
    return rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('split', choices=('p3dev', 'p3blind'))
    ap.add_argument('output', type=Path)
    ap.add_argument('--config', type=Path)
    ap.add_argument('--methods', nargs='*', default=list(METHODS))
    ap.add_argument('--set', nargs='*', default=[], help='key=value overrides of P3Config (dev only)')
    ap.add_argument('--workers', type=int, default=2)
    args = ap.parse_args()
    cfg = json.loads(args.config.read_text())['p3'] if args.config else {}
    if args.split == 'p3blind' and (not args.config or args.set):
        raise SystemExit('p3blind is evaluated once, with the frozen config only')
    for item in args.set:
        k, v = item.split('=')
        cfg[k] = type(getattr(P.P3Config(), k))(v) if not isinstance(getattr(P.P3Config(), k), bool) else v == 'True'
    t = time.time()
    rows = run(args.split, args.methods, cfg, args.workers)
    report = dict(split=args.split, config=cfg, prior=json.loads(P.PRIOR.read_text())['n'],
                  seconds=round(time.time() - t, 1), summary=summarise(rows, args.methods), rows=rows)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=1) + '\n')
    print(json.dumps(report['summary'], indent=1))


if __name__ == '__main__':
    main()
