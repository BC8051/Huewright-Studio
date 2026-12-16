"""F8 ablation ladder: one module added at a time, same scenes and scoring as F6/F7.

Focus: every step below clicks the covered pixel nearest the true focus
(focus_ablation.click_on_focus) and focuses one plane at the depth that step's
own depth map reports there (zero-width interval, like a lens). L0 repeats
the F5-F7 arena click (sheet centroid, +-.04 sharp plateau) for comparison;
focus_ablation.py showed the old click explained most true-depth error.

Ladder (render MAE in linear light against the independent ray oracle):
    L0  true depth   + R2, old arena click       -> F6/F7 stage-3 focus convention
    L1  true depth   + R1 (original renderer)
    L2  true depth   + R2 (F7 core)              -> renderer gain with perfect depth
    L2a true depth   + F6 hybrid, true alpha     -> layering with perfect inputs
    L3  AI depth     + R2                        -> cost of depth estimation
    L4  AI depth+TTA + R2                        -> F7 flip test-time augmentation
    L5  L4           + hybrid, BiRefNet alpha    -> occlusion-aware layering, raw matte
    L5g L4           + hybrid, F5 guided alpha   -> previous alpha refinement
    L6  L4           + hybrid, F8 refined alpha  -> F8 alpha module
    L6t L4           + hybrid, true alpha        -> upper bound of any matte work

Double-blur family (F8 prior-bokeh guard): every scene is first rendered by
the oracle at `prefactor` x the target blur (a photo that already has shallow
depth of field), then blurred to the full target with R2 and true depth:
    D0  no guard, D1 estimated guard (from the photo + true depth),
    D2  estimated guard + AI depth, Dt  true prior (upper bound),
and the guard is also run on every ordinary (sharp) scene to measure false
positives (G0 vs G1).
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
from tone_relay.lens_alpha_refine import refine as refine_alpha
from tone_relay.lens_blur import LensBlur, render_lens
from tone_relay.lens_depth_tiles import two_stage
from tone_relay.lens_multilayer import guided_alpha, render_hybrid
from tone_relay.lens_prior_blur import estimate as estimate_prior
from tone_relay.model_store import BIREFNET, DEPTH_FP32, MODNET, SUBJECT, configure_store, store
from ..charts import oracle
from ..f5.auto_eval import click
from ..f5.layer_eval import regions
from ..f6.arena import scene_list
from ..f6.arena2 import score
from ..f7.depth_arena import session_for
from .focus_ablation import click_on_focus


def scaled(scene, factor):
    """Same scene photographed with `factor` x the defocus (same focus plane)."""
    base = type(scene).scale.fget(scene)
    cls = type('Prefocus', (type(scene),), {'scale': property(lambda self: base * factor)})
    clone = cls.__new__(cls)
    clone.__dict__.update(scene.__dict__)
    return clone


def alpha_err(pred, truth):
    p = cv2.resize(np.asarray(pred, np.float32), truth.shape[::-1], interpolation=cv2.INTER_LINEAR)
    band = (truth > .01) & (truth < .99)
    band |= cv2.morphologyEx((truth > .5).astype(np.uint8), cv2.MORPH_GRADIENT, np.ones((5, 5), np.uint8)) > 0
    e = np.abs(p - truth)
    return dict(alpha_mae=float(e.mean()), alpha_band=float(e[band].mean()) if band.any() else None)


def run(models, output, only=None, prefactor=.5):
    output.mkdir(parents=True, exist_ok=False)
    cv2.setNumThreads(1)
    configure_store(models)
    fp32 = session_for(DEPTH_FP32)
    m = store()
    sel = {k: (k, m.location(k) / k.files[0].name) for k in (SUBJECT, BIREFNET)}
    rows, alpha_rows, prior_rows = [], [], []
    for group, scene in scene_list(large=False):
        if only and scene.name not in only:
            continue
        t0 = perf_counter()
        rgb, z, a, _ = scene.observed()
        im = to_u16(linear_to_srgb(np.clip(rgb, 0, None)))
        lin = srgb_to_linear(im.astype('f') / 65535)
        ref = srgb_to_linear(to_u16(linear_to_srgb(oracle(scene)[0])).astype('f') / 65535)
        reg = regions(scene) if len(scene.sheets) > 1 else {}
        subject = subject_probability(im, gpu=False, strict=True, selection=sel[SUBJECT])[0]
        biref = subject_probability(im, gpu=False, strict=True, selection=sel[BIREFNET])[0]
        h, w = z.shape
        sub = cv2.resize(subject, (w, h))
        ai = depth_map(im, gpu=False, model=DEPTH_FP32)[0]
        tta = two_stage(fp32, im, scale=1., roi=np.zeros((1, 1), bool)).depth
        guided = guided_alpha(im.astype(np.float32) / 65535, biref)
        refined = refine_alpha(im, biref)
        truth_a = a.astype(np.float32)
        for label, pred in (('birefnet', biref), ('f5-guided', guided), ('f8-refined', refined)):
            alpha_rows.append(dict(scene=scene.name, group=group, alpha=label, **alpha_err(pred, truth_a)))
        x0, y0 = click(scene)
        x, y = click_on_focus(scene)
        px, py = round(x * (w - 1)), round(y * (h - 1))
        rs = lambda d: cv2.resize(d, (w, h))

        def plane(depth, renderer=2):
            v = float(rs(depth)[py, px])
            return LensBlur(enabled=True, mode='manual', low=v, high=v, amount=1., boost=0., renderer=renderer,
                            alpha_model=MODNET.version, subject_model=SUBJECT.version, depth_model=DEPTH_FP32.version)
        old = LensBlur(enabled=True, mode='area', region=(x0, y0, x0, y0), amount=1., boost=0., renderer=2)
        ladder = {
            'L0': lambda: render_lens(im, z, old, subject=sub),
            'L1': lambda: render_lens(im, z, plane(z, 1), subject=sub),
            'L2': lambda: render_lens(im, z, plane(z), subject=sub),
            'L2a': lambda: render_hybrid(im, z, truth_a, subject, plane(z)),
            'L3': lambda: render_lens(im, rs(ai), plane(ai), subject=sub),
            'L4': lambda: render_lens(im, rs(tta), plane(tta), subject=sub),
            'L5': lambda: render_hybrid(im, tta, biref, subject, plane(tta)),
            'L5g': lambda: render_hybrid(im, tta, guided, subject, plane(tta)),
            'L6': lambda: render_hybrid(im, tta, refined, subject, plane(tta)),
            'L6t': lambda: render_hybrid(im, tta, truth_a, subject, plane(tta)),
        }
        for step, fn in ladder.items():
            out = fn()
            rows.append(dict(scene=scene.name, group=group, step=step, **score(scene, out, ref, lin, z, a, reg)))
        # Prior-bokeh family.
        pre = to_u16(linear_to_srgb(oracle(scaled(scene, prefactor))[0]))
        pre_lin = srgb_to_linear(pre.astype('f') / 65535)
        est = estimate_prior(pre, z)
        est_ai = estimate_prior(pre, rs(depth_map(pre, gpu=False, model=DEPTH_FP32)[0]))
        radius = max(h, w) * .023
        true_plane = (np.abs(z - scene.focus) * type(scene).scale.fget(scene) * prefactor).astype(np.float32)
        r2 = LensBlur(enabled=True, mode='manual', low=scene.focus, high=scene.focus, amount=1., boost=0., renderer=2)
        for label, fn in (('D0', lambda: render_lens(pre, z, r2, subject=sub)),
                          ('D1', lambda: render_lens(pre, z, r2, subject=sub, prior=est.plane(z))),
                          ('D2', lambda: render_lens(pre, z, r2, subject=sub, prior=est_ai.plane(z))),
                          ('Dt', lambda: render_lens(pre, z, r2, subject=sub, prior=true_plane)),
                          ('input', lambda: pre)):
            out = fn()
            prior_rows.append(dict(scene=scene.name, group=group, step=label, **score(scene, out, ref, pre_lin, z, a, reg)))
        sharp = estimate_prior(im, z)
        g1 = render_lens(im, z, r2, subject=sub, prior=sharp.plane(z))
        prior_rows.append(dict(scene=scene.name, group=group, step='G1', **score(scene, g1, ref, lin, z, a, reg)))
        prior_rows.append(dict(scene=scene.name, group=group, step='fit',
                               pre=dict(k=est.k, z0=est.z0, gain=est.gain, accepted=est.accepted, reason=est.reason,
                                        k_true=type(scene).scale.fget(scene) * prefactor, z0_true=scene.focus),
                               pre_ai=dict(k=est_ai.k, z0=est_ai.z0, accepted=est_ai.accepted, reason=est_ai.reason),
                               sharp=dict(k=sharp.k, z0=sharp.z0, gain=sharp.gain, accepted=sharp.accepted,
                                          reason=sharp.reason), radius=radius))
        print(scene.name, round(perf_counter() - t0, 1), 's',
              ' '.join(f"{r['step']}:{r['mae']:.5f}" for r in rows if r['scene'] == scene.name),
              '|', ' '.join(f"{r['step']}:{r['mae']:.5f}" for r in prior_rows if r['scene'] == scene.name and 'mae' in r),
              '| fit', est.accepted, round(est.k, 2), round(est.z0, 2), 'sharp', sharp.accepted, flush=True)
        (output / 'ablation.json').write_text(json.dumps(dict(ladder=rows, alpha=alpha_rows, prior=prior_rows,
                                                              prefactor=prefactor), indent=1) + '\n')


if __name__ == '__main__':
    p = argparse.ArgumentParser()
    p.add_argument('models', type=Path)
    p.add_argument('output', type=Path)
    p.add_argument('--only', nargs='*')
    p.add_argument('--prefactor', type=float, default=.5)
    a = p.parse_args()
    run(a.models, a.output, a.only, a.prefactor)
