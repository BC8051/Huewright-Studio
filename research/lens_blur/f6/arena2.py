"""F6 arena stage 2 and 3: imperfect model inputs, shared by every renderer.

Stage 2 fixes the inputs (DA V2 FP32 depth, MODNet alpha, U2-Net-P subject,
one click on the subject) and swaps only the renderer. Every renderer gets
the same focus band: BokehMe and the Dr.Bokeh-style prototype receive the
signed CoC of the product's focus interval instead of a single plane.

Stage 3 fixes the renderer and swaps one input source at a time.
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
from tone_relay.lens_blur import LensBlur, focus_range, render_lens, signed_coc
from tone_relay.lens_confidence import automatic_depth
from tone_relay.lens_multilayer import build_layers, decompose, push_pull, render_auto, render_hybrid
from tone_relay.model_store import BIREFNET, DEPTH_FP32, DEPTH_Q4, MODNET, SUBJECT, configure_store, store
from tone_relay.portrait_matte import portrait_alpha
from ..baseline import digest
from ..charts import oracle
from ..compare import stats
from ..photos import write
from ..f5.auto_eval import click
from ..f5.layer_eval import regions
from .arena import BOKEHME, scene_list
from .renderers import BokehMe, bokehme_classical, layered


def inputs(im, root):
    m = store()
    sel = {k: (k, m.location(k) / k.files[0].name) for k in (SUBJECT, BIREFNET)}
    matte = m.location(MODNET) / MODNET.files[0].name
    return dict(fp32=depth_map(im, gpu=False, model=DEPTH_FP32)[0], q4=depth_map(im, gpu=False, model=DEPTH_Q4)[0],
                subject=subject_probability(im, gpu=False, strict=True, selection=sel[SUBJECT])[0],
                birefnet=subject_probability(im, gpu=False, strict=True, selection=sel[BIREFNET])[0],
                modnet=portrait_alpha(im, weight=matte)[0])


def layers_for(im, lin, depth, alpha, subject, settings):
    """Front->back (rgb, alpha, signed CoC units) from the F5 layer builder."""
    alphas, depths, interval, _ = build_layers(im, depth, alpha, subject, settings)
    colors = decompose(lin, alphas)
    out = []
    for i in range(len(alphas) - 1, -1, -1):
        a = np.ones_like(alphas[0]) if i == 0 else alphas[i]
        rgb = colors[i] if i == 0 else push_pull(colors[i] / np.maximum(a, 1e-3)[..., None], (a > .02).astype('f'))
        out.append((rgb, a, signed_coc(depths[i], interval)))
    return out


def renderers(im, lin, depth, alpha, subject, x, y, bm, amount=1.):
    h, w = im.shape[:2]
    scale = .023 * max(h, w) * amount
    s1 = LensBlur(enabled=True, mode='area', region=(x, y, x, y), amount=amount, boost=0.)
    s2 = replace(s1, renderer=2, alpha_model=MODNET.version, subject_model=SUBJECT.version,
                 depth_model=DEPTH_FP32.version)
    d = cv2.resize(depth, (w, h))
    interval = focus_range(d, s1, cv2.resize(subject, (w, h)))
    coc = signed_coc(d, interval)
    srgb = im.astype('f') / 65535
    maps = LensMaps(depth, subject, alpha, (), ())
    yield 'r1', lambda: render_lens(im, d, s1, subject=subject)
    yield 'r2', lambda: render_lens(im, d, replace(s1, renderer=2), subject=subject)
    yield 'f3', lambda: prepare_lab(im, maps, s2).render(im, s2)
    yield 'f5', lambda: render_auto(im, depth, alpha, subject, s2)[0]
    yield 'f6_hybrid', lambda: render_hybrid(im, depth, alpha, subject, s2)
    yield 'bokehme', lambda: to_u16(bm.render(srgb, coc, 0., scale)['pred'])
    yield 'bm_classical_linear', lambda: to_u16(linear_to_srgb(bokehme_classical(lin, coc * scale)[0]))
    yield 'drbokeh_style', lambda: to_u16(linear_to_srgb(np.maximum(
        layered(layers_for(im, lin, depth, alpha, subject, s2), scale), 0)))


def score(scene, out, ref, lin, z, a, reg):
    pred = srgb_to_linear(out.astype('f') / 65535)
    m = stats(pred, ref, lin, z, scene, a)
    delta = np.abs(pred - ref).mean(-1)
    return dict({k: m[k] for k in ('mae', 'psnr', 'ssim', 'edge', 'p99')},
                **{k: float(delta[v].mean()) for k, v in reg.items() if v.any()})


def run(models, output, stage=2, method=None):
    output.mkdir(parents=True, exist_ok=False)
    cv2.setNumThreads(1)
    configure_store(models)
    bm = BokehMe(BOKEHME)
    rows = []
    for group, scene in scene_list(large=False):
        rgb, z, a, _ = scene.observed()
        im = to_u16(linear_to_srgb(np.clip(rgb, 0, None)))
        lin = srgb_to_linear(im.astype('f') / 65535)
        ref = srgb_to_linear(to_u16(linear_to_srgb(oracle(scene)[0])).astype('f') / 65535)
        reg = regions(scene) if len(scene.sheets) > 1 else {}
        src = inputs(im, models)
        x, y = click(scene)
        folder = output / scene.name
        folder.mkdir()
        h, w = z.shape
        for key in ('fp32', 'modnet'):
            write(folder, key, to_u16(np.repeat(cv2.resize(src[key], (w, h))[..., None], 3, 2)))
        if stage == 2:
            combos = [('fp32+modnet+u2netp', src['fp32'], src['modnet'], src['subject'], None)]
        else:
            fixed = method
            auto = automatic_depth(im, src['fp32'], src['subject'])[0]
            combos = [('fp32+modnet+u2netp', src['fp32'], src['modnet'], src['subject'], fixed),
                      ('q4+modnet+u2netp', src['q4'], src['modnet'], src['subject'], fixed),
                      ('f5depth+modnet+u2netp', auto, src['modnet'], src['subject'], fixed),
                      ('fp32+birefnet_as_alpha+u2netp', src['fp32'], src['birefnet'], src['subject'], fixed),
                      ('fp32+modnet+birefnet', src['fp32'], src['modnet'], src['birefnet'], fixed),
                      ('truthdepth+modnet+u2netp', cv2.resize(z, src['fp32'].shape[::-1]), src['modnet'], src['subject'], fixed),
                      ('fp32+truthalpha+u2netp', src['fp32'], cv2.resize(a, src['modnet'].shape[::-1]), src['subject'], fixed)]
        for label, depth, alpha, subject, only in combos:
            for tag, fn in renderers(im, lin, depth, alpha, subject, x, y, bm):
                if only and tag != only:
                    continue
                t = perf_counter()
                out = fn()
                ms = (perf_counter() - t) * 1000
                rows.append(dict(stage=stage, group=group, scene=scene.name, method=tag, inputs=label,
                                 output=digest(out), ms=round(ms, 1), click=[x, y],
                                 **score(scene, out, ref, lin, z, a, reg)))
                write(folder, f'{tag}' if stage == 2 else f'{tag}-{label}', out)
                print(stage, scene.name, label, tag, round(rows[-1]['mae'], 6), flush=True)
    (output / f'arena-stage{stage}.json').write_text(json.dumps(rows, indent=1, allow_nan=False) + '\n')


if __name__ == '__main__':
    p = argparse.ArgumentParser()
    p.add_argument('models', type=Path)
    p.add_argument('output', type=Path)
    p.add_argument('--stage', type=int, default=2)
    p.add_argument('--method')
    a = p.parse_args()
    run(a.models, a.output, a.stage, a.method)
