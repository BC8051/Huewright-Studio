"""F7 Depth Intelligence arena: fixed renderers, one depth source changed at a time.

Same 25 synthetic scenes, focus click, alpha and scoring as F6 stage 3
(arena2.py). Renderers are fixed to R2 and the F6 hybrid (BiRefNet Lite as
alpha), so any change is attributable to depth. Depth sources:

    fp32        DA V2 Small FP32, product path (baseline)
    q4          DA V2 Small Q4, product path
    flip        stage 1 with horizontal-flip test-time augmentation
    ts2         two-stage, 2x tiles over the whole frame
    ts2-roi     two-stage, 2x tiles only near depth / matte edges
    ts3         two-stage, 3x tiles over the whole frame
    truth       true depth (upper bound, not an automatic result)

Depth is also scored directly against truth after an affine fit: MAE, edge
band MAE, ordinal pair accuracy, and how well 1 - confidence ranks the error.
"""
import argparse
from dataclasses import replace
import json
from pathlib import Path
from time import perf_counter

import cv2
import numpy as np

from tone_relay.ai_masks import subject_probability
from tone_relay.color import linear_to_srgb, srgb_to_linear, to_u16
from tone_relay.depth import depth_map
from tone_relay.lens_blur import LensBlur, render_lens
from tone_relay.lens_depth_tiles import edge_roi, two_stage
from tone_relay.lens_multilayer import render_hybrid
from tone_relay.model_store import BIREFNET, DEPTH_FP32, DEPTH_Q4, MODNET, SUBJECT, configure_store, store
from ..baseline import digest
from ..charts import oracle
from ..f5.auto_eval import click
from ..f5.layer_eval import regions
from ..f6.arena import scene_list
from ..f6.arena2 import score


def session_for(model):
    import onnxruntime as ort
    path = store().location(model) / model.files[0].name
    opts = ort.SessionOptions()
    opts.intra_op_num_threads = 1
    return ort.InferenceSession(str(path), opts, providers=['CPUExecutionProvider'])


def depth_metrics(pred, truth, conf=None, rng=None):
    z = truth.astype(np.float64)
    p = cv2.resize(pred, z.shape[::-1], interpolation=cv2.INTER_LINEAR).astype(np.float64)
    A = np.stack([p.ravel(), np.ones(p.size)], 1)
    a, b = np.linalg.lstsq(A, z.ravel(), rcond=None)[0]
    err = np.abs(a * p + b - z)
    band = cv2.dilate(truth, np.ones((15, 15), 'B')) - cv2.erode(truth, np.ones((15, 15), 'B')) > .12
    rng = rng or np.random.default_rng(0)
    i, j = rng.integers(0, z.size, (2, 20000))
    zi, zj, pi, pj = z.ravel()[i], z.ravel()[j], p.ravel()[i], p.ravel()[j]
    sel = np.abs(zi - zj) > .05
    out = dict(depth_mae=float(err.mean()), depth_edge=float(err[band].mean()) if band.any() else None,
               ordinal=float((np.sign(zi - zj) == np.sign(pi - pj))[sel].mean()) if sel.any() else None,
               slope=float(a))
    if conf is not None:
        c = cv2.resize(conf, z.shape[::-1]).ravel()
        e = err.ravel()
        if np.std(c) > 1e-6 and np.std(e) > 1e-9:
            rc, re = np.argsort(np.argsort(-c)), np.argsort(np.argsort(e))
            out['conf_spearman'] = float(np.corrcoef(rc, re)[0, 1])   # > 0: low confidence where error is high
        worst = c <= np.percentile(c, 10)
        out['err_low_conf_10pct'] = float(e[worst].mean())
        out['err_rest'] = float(e[~worst].mean()) if (~worst).any() else None
    return out


def run(models, output, only=None):
    output.mkdir(parents=True, exist_ok=False)
    cv2.setNumThreads(1)
    configure_store(models)
    fp32, q4 = session_for(DEPTH_FP32), session_for(DEPTH_Q4)
    m = store()
    sel = {k: (k, m.location(k) / k.files[0].name) for k in (SUBJECT, BIREFNET)}
    rows = []
    for group, scene in scene_list(large=False):
        if only and scene.name not in only:
            continue
        rgb, z, a, _ = scene.observed()
        im = to_u16(linear_to_srgb(np.clip(rgb, 0, None)))
        lin = srgb_to_linear(im.astype('f') / 65535)
        ref = srgb_to_linear(to_u16(linear_to_srgb(oracle(scene)[0])).astype('f') / 65535)
        reg = regions(scene) if len(scene.sheets) > 1 else {}
        subject = subject_probability(im, gpu=False, strict=True, selection=sel[SUBJECT])[0]
        biref = subject_probability(im, gpu=False, strict=True, selection=sel[BIREFNET])[0]
        x, y = click(scene)
        h, w = z.shape
        base = depth_map(im, gpu=False, model=DEPTH_FP32)[0]
        sources = {}
        t = perf_counter(); sources['fp32'] = (base, None, perf_counter() - t, 0)
        t = perf_counter(); sources['q4'] = (depth_map(im, gpu=False, model=DEPTH_Q4)[0], None, perf_counter() - t, 0)
        for key, kw in (('flip', dict(scale=1., roi=np.zeros((1, 1), bool))),
                        ('ts2', dict(scale=2.)),
                        ('ts2-roi', dict(scale=2., roi=edge_roi(base, subject, biref))),
                        ('ts3', dict(scale=3.))):
            t = perf_counter()
            r = two_stage(fp32, im, **kw)
            sources[key] = (r.depth, r.confidence, perf_counter() - t, r.tiles)
        sources['truth'] = (z.astype(np.float32), None, 0., 0)
        s1 = LensBlur(enabled=True, mode='area', region=(x, y, x, y), amount=1., boost=0.)
        s2 = replace(s1, renderer=2, alpha_model=MODNET.version, subject_model=SUBJECT.version,
                     depth_model=DEPTH_FP32.version)
        sub = cv2.resize(subject, (w, h))
        for label, (depth, conf, secs, tiles) in sources.items():
            dm = depth_metrics(depth, z, conf)
            d = cv2.resize(depth, (w, h))
            for tag, fn in (('r2', lambda: render_lens(im, d, replace(s1, renderer=2), subject=sub)),
                            ('f6_hybrid', lambda: render_hybrid(im, depth, biref, subject, s2))):
                out = fn()
                rows.append(dict(group=group, scene=scene.name, depth=label, method=tag, depth_s=round(secs, 3),
                                 tiles=tiles, output=digest(out), **dm, **score(scene, out, ref, lin, z, a, reg)))
                print(scene.name, label, tag, round(rows[-1]['mae'], 6), round(dm['depth_mae'], 5), flush=True)
    (output / 'depth-arena.json').write_text(json.dumps(rows, indent=1, allow_nan=False) + '\n')


if __name__ == '__main__':
    p = argparse.ArgumentParser()
    p.add_argument('models', type=Path)
    p.add_argument('output', type=Path)
    p.add_argument('--only', nargs='*')
    a = p.parse_args()
    run(a.models, a.output, a.only)
