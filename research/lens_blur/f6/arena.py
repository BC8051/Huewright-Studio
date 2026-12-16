"""F6 Renderer Arena. One module changes at a time.

stage 1: true depth + true coverage per sheet; renderers only.
stage 2: the same model outputs for every renderer (DA V2 FP32 depth,
         MODNet alpha, U2-Net-P subject, one click on the subject).
stage 3: the best renderer; depth and matte sources vary one at a time.

All scenes are analytic with an independent ray reference (charts.oracle).
Hidden background is never given to any renderer: layered methods fill it
from visible samples with the same push-pull.
"""
import argparse
from dataclasses import replace
import json
from pathlib import Path
from time import perf_counter

import cv2
import numpy as np

from tone_relay.color import linear_to_srgb, srgb_to_linear, to_u16
from tone_relay.lens_blur import LensBlur, render_lens
from tone_relay.lens_multilayer import decompose, render_layers, push_pull
from ..baseline import digest
from ..charts import Chart, charts, oracle
from ..compare import stats
from ..perspective import planes
from ..photos import write
from ..f5.devscenes import scenes as dev_scenes
from ..f5.layerscenes import scenes as family_scenes
from ..f5.layer_eval import regions
from .renderers import BokehMe, bokehme_classical, layered

BOKEHME = Path('/home/claude/thirdparty/BokehMe/checkpoints')


class Scaled(Chart):
    """Same geometry, larger blur: CoC radius per unit depth multiplied."""
    def __init__(self, base, factor):
        super().__init__(base.name + f'-x{factor:g}', base.focus, base.sheets)
        self.factor = factor

    @property
    def scale(self):
        return .023 * max(self.sheets[0].z.shape) * self.factor


def scene_list(large=True):
    out = [('f4', s) for s in charts()] + [('perspective', s) for s in planes()]
    out += [('dev', s) for s in dev_scenes()] + [('family', s) for s in family_scenes()]
    if large:
        out += [('large', Scaled(s, 3)) for s in family_scenes()]
        out += [('large', Scaled(s, 3)) for s in planes()]
    return out


def sheet_layers(scene, lin):
    """Front->back (rgb, alpha, d) from true coverages and the observed image."""
    alphas = [s.alpha for s in scene.sheets]
    colors = decompose(lin, alphas)                  # premultiplied, far->near
    out = []
    for i in range(len(alphas) - 1, -1, -1):
        a = np.ones_like(alphas[0]) if i == 0 else np.clip(alphas[i], 0, 1)
        straight = colors[i] / np.maximum(a, 1e-3)[..., None] if i else colors[i]
        if i:   # colour outside the coverage is unused but must be finite
            straight = push_pull(straight, (a > .02).astype('f'))
        out.append((straight, a, scene.sheets[i].z - scene.focus))
    return out


def stage1_methods(scene, im, lin, bm):
    rgb, z, a, _ = scene.observed()
    f, scale = scene.focus, scene.scale
    amount = scale / (.023 * max(z.shape))
    base = LensBlur(enabled=True, mode='manual', amount=amount, low=f, high=f, boost=0.)
    near = scene.sheets[-1]

    def split(_rgb, plane, frame, box):
        bg = cv2.dilate((near.alpha == 0).astype('f') * (1 - plane), np.ones((17, 17), 'B'))
        return plane, (near.alpha, plane, np.where(bg > 0, 1 - bg, plane))

    srgb = im.astype('f') / 65535
    radii = [(s.z - f) * scale for s in scene.sheets]
    alphas = [s.alpha for s in scene.sheets]
    yield 'r1', lambda: render_lens(im, z, base)
    yield 'r2', lambda: render_lens(im, z, replace(base, renderer=2))
    if ((a > 0) & (a < 1)).any() or len(scene.sheets) > 1:
        yield 'f3', lambda: render_lens(im, z, replace(base, renderer=2), refine=split)
    yield 'f5', lambda: to_u16(linear_to_srgb(render_layers(lin, alphas, radii, replace(base, renderer=2))))
    yield 'bm_classical', lambda: to_u16(bokehme_classical(srgb ** 4, (z - f) * scale)[0] ** .25)
    yield 'bm_classical_linear', lambda: to_u16(linear_to_srgb(bokehme_classical(lin, (z - f) * scale)[0]))
    yield 'bokehme', lambda: to_u16(bm.render(srgb, z, f, scale)['pred'])
    yield 'drbokeh_style', lambda: to_u16(linear_to_srgb(np.maximum(layered(sheet_layers(scene, lin), scale), 0)))


def run(output, stages=(1,), only=None, large=True):
    output.mkdir(parents=True, exist_ok=False)
    cv2.setNumThreads(1)
    bm = BokehMe(BOKEHME)
    rows = []
    for group, scene in scene_list(large):
        if only and not any(scene.name.startswith(o) for o in only):
            continue
        rgb, z, a, _ = scene.observed()
        im = to_u16(linear_to_srgb(np.clip(rgb, 0, None)))
        lin = srgb_to_linear(im.astype('f') / 65535)
        t = perf_counter()
        truth = oracle(scene)[0]
        ref = srgb_to_linear(to_u16(linear_to_srgb(truth)).astype('f') / 65535)
        oracle_s = perf_counter() - t
        reg = regions(scene) if len(scene.sheets) > 1 else {}
        folder = output / scene.name
        folder.mkdir()
        write(folder, 'input', im)
        write(folder, 'reference', to_u16(linear_to_srgb(truth)))
        write(folder, 'depth', to_u16(np.repeat(z[..., None], 3, 2)))
        write(folder, 'alpha', to_u16(np.repeat(np.clip(a, 0, 1)[..., None], 3, 2)))
        coc = (z - scene.focus) * scene.scale
        cm = np.clip(coc / max(1e-6, float(np.abs(coc).max())), -1, 1)
        write(folder, 'coc', to_u16(np.dstack([np.clip(cm, 0, 1), 1 - np.abs(cm), np.clip(-cm, 0, 1)])))
        for tag, fn in stage1_methods(scene, im, lin, bm):
            t = perf_counter()
            out = fn()
            ms = (perf_counter() - t) * 1000
            pred = srgb_to_linear(out.astype('f') / 65535)
            m = stats(pred, ref, lin, z, scene, a)
            delta = np.abs(pred - ref).mean(-1)
            extra = {k: float(delta[v].mean()) for k, v in reg.items() if v.any()}
            write(folder, tag, out)
            rows.append(dict(stage=1, group=group, scene=scene.name, method=tag, inputs='truth depth + truth alpha',
                             output=digest(out), ms=round(ms, 1), max_radius=float(np.abs(coc).max()),
                             **{k: m[k] for k in ('mae', 'psnr', 'ssim', 'edge', 'spill', 'occluder', 'partial', 'p99')},
                             **extra))
            print(scene.name, tag, round(m['mae'], 6), round(ms), flush=True)
    (output / 'arena-stage1.json').write_text(json.dumps(rows, indent=1, allow_nan=False) + '\n')
    return rows


if __name__ == '__main__':
    p = argparse.ArgumentParser()
    p.add_argument('output', type=Path)
    p.add_argument('--only', nargs='*')
    p.add_argument('--no-large', action='store_true')
    a = p.parse_args()
    run(a.output, only=a.only, large=not a.no_large)
