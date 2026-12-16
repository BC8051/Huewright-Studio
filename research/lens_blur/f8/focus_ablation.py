"""F8: how much of the 'true depth' error is focus selection, not rendering?

True depth, R2, same oracle and scoring. Only the focus changes:
    old-click   F5-F7 arena click (sheet centroid), area mode, +-.04 padding
    on-focus    click on the covered pixel nearest the true focus depth, area mode
    plane       same pixel, zero-width interval (single focus plane, like a lens)
    true        manual interval [focus, focus] (upper bound)
"""
import json
import sys
from pathlib import Path

import cv2
import numpy as np

from tone_relay.color import linear_to_srgb, srgb_to_linear, to_u16
from tone_relay.lens_blur import LensBlur, focus_range, render_lens
from ..charts import oracle
from ..f5.auto_eval import click
from ..f5.layer_eval import regions
from ..f6.arena import scene_list
from ..f6.arena2 import score


def click_on_focus(scene):
    """A covered pixel whose true depth is nearest the focus plane, nearest the centroid among ties."""
    z = scene.observed()[1]
    covered = np.ones_like(z, bool)
    for s in scene.sheets[1:]:
        covered &= s.alpha < .01
    covered |= scene.sheets[-1].alpha > .99
    err = np.abs(z - scene.focus) + np.where(covered, 0, 1)
    ys, xs = np.nonzero(err <= err.min() + 2e-3)
    i = np.argmin((xs - xs.mean()) ** 2 + (ys - ys.mean()) ** 2)
    h, w = z.shape
    return float(xs[i] / (w - 1)), float(ys[i] / (h - 1))


def main(out):
    cv2.setNumThreads(1)
    rows = []
    for group, scene in scene_list(large=False):
        rgb, z, a, _ = scene.observed()
        im = to_u16(linear_to_srgb(np.clip(rgb, 0, None)))
        lin = srgb_to_linear(im.astype('f') / 65535)
        ref = srgb_to_linear(to_u16(linear_to_srgb(oracle(scene)[0])).astype('f') / 65535)
        reg = regions(scene) if len(scene.sheets) > 1 else {}
        x0, y0 = click(scene)
        x1, y1 = click_on_focus(scene)
        h, w = z.shape
        zc = float(z[round(y1 * (h - 1)), round(x1 * (w - 1))])
        variants = {
            'old-click': LensBlur(enabled=True, mode='area', region=(x0, y0, x0, y0), amount=1., renderer=2),
            'on-focus': LensBlur(enabled=True, mode='area', region=(x1, y1, x1, y1), amount=1., renderer=2),
            'plane': LensBlur(enabled=True, mode='manual', low=zc, high=zc, amount=1., renderer=2),
            'true': LensBlur(enabled=True, mode='manual', low=scene.focus, high=scene.focus, amount=1., renderer=2),
        }
        for label, s in variants.items():
            lo, hi = focus_range(z, s)
            out_img = render_lens(im, z, s)
            rows.append(dict(scene=scene.name, group=group, focus=label, interval=[lo, hi], true_focus=scene.focus,
                             **score(scene, out_img, ref, lin, z, a, reg)))
        print(scene.name, ' '.join(f"{r['focus']}:{r['mae']:.5f}" for r in rows if r['scene'] == scene.name), flush=True)
    Path(out).write_text(json.dumps(rows, indent=1) + '\n')


if __name__ == '__main__':
    main(sys.argv[1])
