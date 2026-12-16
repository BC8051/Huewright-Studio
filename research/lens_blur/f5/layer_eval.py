"""F5-B/C. Compare compositors on analytic layered scenes against the ray oracle.

Geometry inputs here are the analytic sheet coverages and depths ('oracle
geometry'): this isolates the optical compositing from matting and depth
errors. Automatic-input rows are produced separately by photo_eval.
"""
import argparse
import json
from pathlib import Path
from time import perf_counter

import cv2
import numpy as np

from tone_relay.color import linear_to_srgb, srgb_to_linear, to_u16
from tone_relay.lens_blur import LensBlur, render_lens
from tone_relay.lens_multilayer import gather, render_layers
from ..baseline import digest
from ..charts import oracle
from ..compare import stats
from ..photos import write
from .layerscenes import scenes


def regions(scene):
    sheets = scene.sheets
    front = sheets[-1].alpha
    subject = next((s.alpha for s in sheets[1:] if abs(float(s.z.mean()) - scene.focus) < 1e-3), front)
    ring = (cv2.dilate((subject > .02).astype('B'), np.ones((9, 9), 'B')) > 0) & (subject <= .02)
    for s in sheets[1:]:
        if s.alpha is not subject:
            ring &= s.alpha <= .02
    inside = cv2.erode((subject >= .999).astype('B'), np.ones((5, 5), 'B')) > 0
    out = dict(halo=ring, subject_interior=inside)
    for k, s in enumerate(sheets[1:], 1):
        if s.alpha is not subject:
            out[f'layer{k}'] = s.alpha > .5
    return out


def run(output):
    output.mkdir(parents=True, exist_ok=False)
    cv2.setNumThreads(1)
    rows = []
    for scene in scenes():
        rgb, z, a, _ = scene.observed()
        im = to_u16(linear_to_srgb(np.clip(rgb, 0, None)))
        lin = srgb_to_linear(im.astype('f') / 65535)
        # HDR-preserving input for the linear compositors; the sRGB16 input
        # clips highlights exactly as an exported TIFF would.
        target = oracle(scene)[0]
        f = scene.focus
        base = LensBlur(enabled=True, mode='manual', amount=1., low=f, high=f, boost=0.)
        radius = .023 * max(z.shape)
        alphas = [s.alpha for s in scene.sheets]
        radii = [(s.z - f) * radius for s in scene.sheets]
        near = scene.sheets[-1]

        def split(_rgb, plane, frame, box):
            bg = cv2.dilate((near.alpha == 0).astype('f') * (1 - plane), np.ones((17, 17), 'B'))
            return plane, (near.alpha, plane, np.where(bg > 0, 1 - bg, plane))

        def two_layer(_rgb, plane, frame, box):
            rear = scene.sheets[-2].z if len(scene.sheets) > 2 else scene.sheets[0].z
            return plane, (near.alpha, near.z, np.where(near.alpha >= .999, rear, plane * 0 + rear))

        methods = {
            'r1': lambda: render_lens(im, z, base),
            'r2_single': lambda: render_lens(im, z, base.__class__(**{**base.__dict__, 'renderer': 2})),
            'f3_split': lambda: render_lens(im, z, base.__class__(**{**base.__dict__, 'renderer': 2}), refine=split),
            'gather': lambda: to_u16(linear_to_srgb(gather(lin, (z - f) * radius, base, z.shape, (0, 0)))),
            'f5_layers': lambda: to_u16(linear_to_srgb(render_layers(lin, alphas, radii, base))),
        }
        reg = regions(scene)
        write(output, scene.name + '-input', im)
        write(output, scene.name + '-reference', to_u16(linear_to_srgb(target)))
        for tag, fn in methods.items():
            t = perf_counter()
            out = fn()
            ms = (perf_counter() - t) * 1000
            pred = srgb_to_linear(out.astype('f') / 65535)
            ref = srgb_to_linear(to_u16(linear_to_srgb(target)).astype('f') / 65535)
            m = stats(pred, ref, lin, z, scene, a)
            delta = np.abs(pred - ref).mean(-1)
            extra = {k: float(delta[v].mean()) for k, v in reg.items() if v.any()}
            write(output, f'{scene.name}-{tag}', out)
            rows.append(dict(scene=scene.name, method=tag, output=digest(out), ms=round(ms, 1),
                             geometry='oracle', **{k: m[k] for k in ('mae', 'edge', 'spill', 'occluder', 'partial', 'p99', 'focus_max')}, **extra))
            print(scene.name, tag, round(m['mae'], 6), {k: round(v, 5) for k, v in extra.items()}, flush=True)
    (output / 'layers.json').write_text(json.dumps(rows, indent=1, allow_nan=False) + '\n')


if __name__ == '__main__':
    p = argparse.ArgumentParser()
    p.add_argument('output', type=Path)
    run(**vars(p.parse_args()))
