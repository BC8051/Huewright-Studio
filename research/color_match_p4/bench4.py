"""P4 benchmark on the frozen FiveK splits (real photographs, three retouchers).

    python -m research.color_match_p4.bench4 dev|val DATA OUT.json [--tuning JSON] [--targets N] [--methods ...]
    python -m research.color_match_p4.bench4 holdout DATA OUT.json --frozen research/color_match_p4/p4_frozen.json

Task: the target's ungraded original and k references retouched by the same expert (other scenes of
the same split) -> predict the expert's version of the target.
  unpaired methods see only the references' retouched versions;
  'p4p' (paired) also sees each reference's original (the user's earlier before/after edits);
  'same_scene' gets the target's own retouched version as reference (the same-photo path of
  PR #16, an upper-bound sanity check, reported separately).
Metrics: de (CIEDE2000 mean), de_skin, de_objects (clothes + saturated non-skin/non-sky pixels),
ident (output nearer to the true expert than to the other two experts' versions of the target),
clip (fraction of output pixels with a channel at 0 or 1), jump (95th pct of the spatial gradient of
the colour change a*b*, relative to the expert's), repeat (method applied again to its own output with
the same references; CIEDE2000 between the two outputs; k = 5 only).
"""
from __future__ import annotations

import argparse
from concurrent.futures import ProcessPoolExecutor
from dataclasses import replace
import json
import time
from functools import lru_cache
from pathlib import Path

import cv2
import numpy as np
from PIL import Image
from skimage.color import deltaE_ciede2000, rgb2lab

from tone_relay.color import apply_cube, as_float, build_cube, fit_match, rgb_to_lab
from tone_relay.scene_match import combine_scenes, sample_scene

from research.color_match_p1 import engine as G
from research.color_match_p1.masks import model_masks
from research.color_match_p2 import route as R2

from . import p4 as P
from .splits import EXPERTS, KS, references, split_of

METHODS = ('none', 's22', 's22_75', 'p2', 'p3', 'p4u', 'p4p', 'same_scene')
DATA = None

# P3 re-describes every reference for every target (24 bootstraps each). The result depends only on
# (pixels, seed), so cache it: identical outputs, ~10x faster P3 rows.
_describe = G.describe
_describe_cache = {}


def _cached_describe(image, *, tiles=6, boots=24, seed=0):
    from hashlib import sha1
    key = (sha1(np.ascontiguousarray(image).tobytes()).hexdigest(), tiles, boots, seed)
    if key not in _describe_cache:
        if len(_describe_cache) > 20000:
            _describe_cache.clear()
        _describe_cache[key] = _describe(image, tiles=tiles, boots=boots, seed=seed)
    return _describe_cache[key]


G.describe = _cached_describe


def load(name, suffix):
    return np.asarray(Image.open(Path(DATA) / 'img' / f'{name}_{suffix}.png')).astype(np.uint16) * 257


@lru_cache(maxsize=4096)
def scene_sample(name, suffix):
    return sample_scene(load(name, suffix))


@lru_cache(maxsize=4096)
def p4_stats(name, suffix):
    return P.stats(load(name, suffix))


@lru_cache(maxsize=2048)
def pair(name, expert):
    return P.pair_fit(load(name, 'orig'), load(name, expert))


def u16(x):
    return np.rint(np.clip(x, 0, 1) * 65535).astype(np.uint16)


def s22_cube(target, names, expert):
    group = combine_scenes(tuple(scene_sample(n, expert) for n in names), tuple([1.] * len(names)))
    return build_cube(fit_match(target, group, 'scene'), tone=1., chroma=1., protect=.4, size=33)


def p4_estimate(names, expert, paired, prior, tuning):
    st = [p4_stats(n, expert) for n in names]
    consensus = {k: np.nanmedian(P.stack(st, k), 0) for k in P.COMPONENTS}
    conf = P._confidence(st, prior, tuning, len(names), 'paired' if paired else 'unpaired')
    disp = P.merge_pairs([pair(n, expert) for n in names]) if paired else None
    return P.Style('paired' if paired else 'unpaired', len(names), disp, consensus, conf)


VARIANTS = {}   # name -> (base method, Tuning, Controls); filled from the frozen file


def run_method(m, target, tname, names, expert, masks, prior, tuning, controls):
    if m in VARIANTS:
        m, tuning, controls = VARIANTS[m]
    if m == 'none':
        return target
    if m in ('s22', 's22_75', 'p2'):
        cube = s22_cube(target, names, expert)
        if m != 's22':
            cube = R2.shrink_cube(cube, .75)
        if m != 'p2':
            return u16(apply_cube(as_float(target), cube))
        rec = G.Recipe(None, regions=tuple(G.Region(k, v, 1.) for k, v in R2.CONTENT.items()), mode='p2-content', cube=cube)
        return G.render(target, rec, R2.content_masks(masks, target), verify=False)
    if m == 'p3':
        from research.color_match_p3 import style as S3
        cfg = S3.P3Config(**json.loads((Path(S3.__file__).with_name('p3_config.json')).read_text())['p3'])
        est = S3.estimate([load(n, expert) for n in names], cfg=cfg)
        return S3.render(target, est)
    if m in ('p4u', 'p4p'):
        style = p4_estimate(names, expert, m == 'p4p', prior, tuning)
        pm = {'skin': np.maximum(masks['face'], masks['skin']), 'clothes': masks['clothes'], 'sky': masks.get('sky', 0 * masks['face'])}
        return P.render(target, style, controls, pm, tuning)[0]
    if m == 'same_scene':
        from research.color_match_p1 import match as M1
        cube, ev = M1.fit(target, [load(tname, expert)])
        return target if cube is None else u16(apply_cube(as_float(target), cube))
    raise KeyError(m)


def de(a, b):
    return deltaE_ciede2000(rgb2lab(a / 65535.), rgb2lab(b / 65535.))


def jump(src, out):
    lab_s, lab_o = rgb_to_lab(as_float(src)), rgb_to_lab(as_float(out))
    d = cv2.GaussianBlur((lab_o - lab_s)[..., 1:].astype(np.float32), (0, 0), 1.)
    g = np.hypot(*np.gradient(d[..., 0])) + np.hypot(*np.gradient(d[..., 1]))
    return float(np.percentile(g, 95))


def _tuning(d):
    return P.Tuning(**{k: tuple(v) if isinstance(v, list) else v for k, v in d.items()})


def target_job(args):
    global DATA
    DATA, split, tname, pool, methods, tuning_d, controls_d, variants = args
    prior = P.load_prior()
    tuning = _tuning(tuning_d)
    controls = P.Controls(**controls_d)
    for name, v in variants.items():
        VARIANTS[name] = (v['base'], _tuning(v.get('tuning', {})), P.Controls(**v.get('controls', {})))
    target = load(tname, 'orig')
    masks, _ = model_masks(target)
    skin = (np.maximum(masks['face'], masks['skin']) > .5)
    sky = masks.get('sky', np.zeros_like(masks['face'])) > .5
    lab_t = rgb_to_lab(as_float(target))
    objects = (masks['clothes'] > .5) | ((np.hypot(lab_t[..., 1], lab_t[..., 2]) > .08) & ~skin & ~sky)
    truths = {e: load(tname, e) for e in EXPERTS}
    rows = []
    for expert in EXPERTS:
        truth = truths[expert]
        j_truth = jump(target, truth)
        for k in KS:
            names = references(tname, pool, k, salt=expert)
            for m in methods:
                if m == 'same_scene' and k != 1:
                    continue
                t0 = time.perf_counter()
                try:
                    out = run_method(m, target, tname, names, expert, masks, prior, tuning, controls)
                except Exception as error:
                    rows.append(dict(target=tname, expert=expert, k=k, method=m, error=repr(error)[:200]))
                    continue
                sec = time.perf_counter() - t0
                d = de(out, truth)
                dists = {e: float(np.abs(out.astype(float) - truths[e].astype(float)).mean()) for e in EXPERTS}
                row = dict(target=tname, expert=expert, k=k, method=m, de=round(float(d.mean()), 4),
                           de_skin=round(float(d[skin].mean()), 4) if skin.sum() > 200 else None,
                           de_objects=round(float(d[objects].mean()), 4) if objects.sum() > 200 else None,
                           ident=min(dists, key=dists.get) == expert,
                           clip=round(float(((out == 0) | (out == 65535)).any(-1).mean()), 4),
                           jump=round(jump(target, out) / max(j_truth, 1e-4), 3), seconds=round(sec, 3))
                if k == 5 and m not in ('none', 'same_scene'):
                    again = run_method(m, out, tname, names, expert, masks, prior, tuning, controls)
                    row['repeat'] = round(float(de(again, out).mean()), 4)
                rows.append(row)
    return rows


def summarise(rows):
    out = {}
    for m in dict.fromkeys(r['method'] for r in rows):
        for k in KS:
            sel = [r for r in rows if r['method'] == m and r['k'] == k and 'error' not in r]
            if not sel:
                continue
            mean = lambda key: round(float(np.mean([r[key] for r in sel if r.get(key) is not None])), 4) \
                if any(r.get(key) is not None for r in sel) else None
            out.setdefault(m, {})[k] = dict(de=mean('de'), de_p90=round(float(np.percentile([r['de'] for r in sel], 90)), 3),
                                            de_skin=mean('de_skin'), de_objects=mean('de_objects'), ident=mean('ident'),
                                            clip=mean('clip'), jump=mean('jump'), repeat=mean('repeat'), n=len(sel),
                                            errors=sum(1 for r in rows if r['method'] == m and r['k'] == k and 'error' in r))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('split', choices=('dev', 'val', 'holdout'))
    ap.add_argument('data')
    ap.add_argument('output', type=Path)
    ap.add_argument('--tuning', default='{}')
    ap.add_argument('--controls', default='{}')
    ap.add_argument('--frozen', type=Path)
    ap.add_argument('--targets', type=int, default=0)
    ap.add_argument('--methods', nargs='*', default=list(METHODS))
    ap.add_argument('--workers', type=int, default=2)
    a = ap.parse_args()
    from .splits import check
    manifest = check(a.data)
    tuning, controls = json.loads(a.tuning), json.loads(a.controls)
    if a.split == 'holdout':
        if not a.frozen or a.tuning != '{}' or a.controls != '{}':
            raise SystemExit('holdout is scored once, with the frozen file only')
        if a.targets or a.output.exists():
            raise SystemExit('holdout uses every target and never overwrites an earlier score')
    variants = {}
    if a.frozen:
        frozen = json.loads(a.frozen.read_text())
        tuning, controls, variants = frozen['tuning'], frozen['controls'], frozen.get('variants', {})
        a.methods = list(frozen['methods'])
    pool = sorted(manifest['splits'][a.split])
    targets = pool if not a.targets else pool[:a.targets]
    t0 = time.time()
    rows = []
    jobs = [(a.data, a.split, t, pool, a.methods, tuning, controls, variants) for t in targets]
    with ProcessPoolExecutor(a.workers) as ex:
        for part in ex.map(target_job, jobs):
            rows += part
    report = dict(split=a.split, n_targets=len(targets), tuning=tuning, controls=controls, variants=variants,
                  frozen=str(a.frozen) if a.frozen else None,
                  seconds=round(time.time() - t0, 1), summary=summarise(rows), rows=rows)
    a.output.parent.mkdir(parents=True, exist_ok=True)
    a.output.write_text(json.dumps(report, indent=1) + '\n')
    for m, v in report['summary'].items():
        print(m.ljust(11), ' '.join(f"k{k}:{x['de']:.2f}/{x['ident']:.2f}" for k, x in v.items()))


if __name__ == '__main__':
    main()
