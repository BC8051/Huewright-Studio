"""F5 automatic inputs on analytic scenes: DA V2 depth + MODNet + U2-Net-P.

Focus is a single click on the subject centre (what a user does), applied to
every method's own depth. All methods share the same model outputs.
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
from tone_relay.lens_analysis import LensMaps, prepare_lab
from tone_relay.lens_blur import LensBlur, render_lens
from tone_relay.lens_multilayer import render_auto
from tone_relay.model_store import DEPTH_FP32, MODNET, SUBJECT, configure_store, store
from tone_relay.portrait_matte import portrait_alpha
from ..baseline import digest
from ..charts import charts, oracle
from ..compare import stats
from ..photos import write
from .layer_eval import regions
from .layerscenes import scenes

PORTRAIT_CHARTS = ('white-antler', 'backlit-strands', 'transparent-frame', 'overlap', 'near-rail')


def click(scene):
    sheet = min(scene.sheets, key=lambda s: abs(float(s.z.mean()) - scene.focus))
    ys, xs = np.nonzero(sheet.alpha > .99)
    h, w = sheet.alpha.shape
    if not len(xs):
        return .5, .5
    i = np.argmin((xs - xs.mean()) ** 2 + (ys - ys.mean()) ** 2)   # a covered pixel near the centroid
    return float(xs[i] / (w - 1)), float(ys[i] / (h - 1))


def models(root):
    configure_store(root)
    m = store()
    return ((SUBJECT, m.location(SUBJECT) / SUBJECT.files[0].name),
            m.location(MODNET) / MODNET.files[0].name)


def methods(im, depth, sal, alpha, x, y, amount=1.):
    s1 = LensBlur(enabled=True, mode='area', region=(x, y, x, y), amount=amount, boost=0.)
    s2 = replace(s1, renderer=2, alpha_model=MODNET.version, subject_model=SUBJECT.version,
                 depth_model=DEPTH_FP32.version)
    maps = LensMaps(depth, sal, alpha, (), ())
    yield 'r1', lambda: render_lens(im, cv2.resize(depth, im.shape[1::-1]), s1, subject=sal)
    yield 'f3_studio', lambda: prepare_lab(im, maps, s2).render(im, s2)
    yield 'f5_auto', lambda: render_auto(im, depth, alpha, sal, s2)[0]


def run(model_root, output):
    output.mkdir(parents=True, exist_ok=False)
    cv2.setNumThreads(1)
    subject, matte = models(model_root)
    rows = []
    for scene in (*scenes(), *(c for c in charts() if c.name in PORTRAIT_CHARTS)):
        rgb, z, a, _ = scene.observed()
        im = to_u16(linear_to_srgb(np.clip(rgb, 0, None)))
        lin = srgb_to_linear(im.astype('f') / 65535)
        ref = srgb_to_linear(to_u16(linear_to_srgb(oracle(scene)[0])).astype('f') / 65535)
        depth = depth_map(im, gpu=False, model=DEPTH_FP32)[0]
        sal = subject_probability(im, gpu=False, strict=True, selection=subject)[0]
        alpha = portrait_alpha(im, weight=matte)[0]
        x, y = click(scene)
        reg = regions(scene)
        for tag, fn in methods(im, depth, sal, alpha, x, y):
            t = perf_counter()
            out = fn()
            ms = (perf_counter() - t) * 1000
            pred = srgb_to_linear(out.astype('f') / 65535)
            m = stats(pred, ref, lin, z, scene, a)
            delta = np.abs(pred - ref).mean(-1)
            extra = {k: float(delta[v].mean()) for k, v in reg.items() if v.any()}
            write(output, f'{scene.name}-{tag}', out)
            rows.append(dict(scene=scene.name, method=tag, geometry='automatic', click=[x, y],
                             output=digest(out), ms=round(ms, 1),
                             **{k: m[k] for k in ('mae', 'edge', 'spill', 'occluder', 'partial', 'p99')}, **extra))
            print(scene.name, tag, round(m['mae'], 6), {k: round(v, 5) for k, v in extra.items()}, flush=True)
        write(output, scene.name + '-alpha', to_u16(np.repeat(cv2.resize(alpha, z.shape[::-1])[..., None], 3, 2)))
    (output / 'auto.json').write_text(json.dumps(rows, indent=1, allow_nan=False) + '\n')


if __name__ == '__main__':
    p = argparse.ArgumentParser()
    p.add_argument('model_root', type=Path)
    p.add_argument('output', type=Path)
    run(**vars(p.parse_args()))
