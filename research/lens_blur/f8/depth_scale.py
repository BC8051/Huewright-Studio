"""F8: is the AI-depth error local shape or only global scale/offset?

True-focus R2 renders with: true depth; raw AI depth (as the product uses it);
AI depth with the best global affine map onto true depth (what a perfect
Amount + focus choice could reach); and raw AI depth with the best Amount
from a 1-D search (what a user can do with the slider alone).
"""
import json
import sys
from pathlib import Path

import cv2
import numpy as np

from tone_relay.color import linear_to_srgb, srgb_to_linear, to_u16
from tone_relay.depth import depth_map
from tone_relay.lens_blur import LensBlur, render_lens
from tone_relay.model_store import DEPTH_FP32, configure_store
from ..charts import oracle
from ..f5.layer_eval import regions
from ..f6.arena import scene_list
from ..f6.arena2 import score
from .focus_ablation import click_on_focus


def main(models, out):
    cv2.setNumThreads(1)
    configure_store(models)
    rows = []
    for group, scene in scene_list(large=False):
        rgb, z, a, _ = scene.observed()
        im = to_u16(linear_to_srgb(np.clip(rgb, 0, None)))
        lin = srgb_to_linear(im.astype('f') / 65535)
        ref = srgb_to_linear(to_u16(linear_to_srgb(oracle(scene)[0])).astype('f') / 65535)
        reg = regions(scene) if len(scene.sheets) > 1 else {}
        h, w = z.shape
        x, y = click_on_focus(scene)
        px, py = round(x * (w - 1)), round(y * (h - 1))
        ai = cv2.resize(depth_map(im, gpu=False, model=DEPTH_FP32)[0], (w, h))
        A = np.stack([ai.ravel(), np.ones(ai.size)], 1)
        k, c = np.linalg.lstsq(A, z.ravel().astype(np.float64), rcond=None)[0]
        aligned = np.clip(k * ai + c, 0, 1).astype(np.float32)

        def go(depth, amount=1.):
            v = float(depth[py, px])
            s = LensBlur(enabled=True, mode='manual', low=v, high=v, amount=amount, renderer=2)
            return score(scene, render_lens(im, depth, s), ref, lin, z, a, reg)['mae']
        res = dict(scene=scene.name, group=group, truth=go(z), ai=go(ai), aligned=go(aligned), slope=float(k))
        grid = [.25, .35, .5, .7, 1., 1.4, 2., 2.8]
        tries = {g: go(ai, g) for g in grid}
        best = min(tries, key=tries.get)
        res.update(ai_best_amount=tries[best], best_amount=best)
        rows.append(res)
        print(json.dumps({k: (round(v, 5) if isinstance(v, float) else v) for k, v in res.items()}), flush=True)
    Path(out).write_text(json.dumps(rows, indent=1) + '\n')
    for key in ('truth', 'ai', 'ai_best_amount', 'aligned'):
        print(key, round(float(np.mean([r[key] for r in rows])), 5))


if __name__ == '__main__':
    main(sys.argv[1], sys.argv[2])
