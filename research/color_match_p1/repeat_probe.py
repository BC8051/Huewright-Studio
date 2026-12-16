"""Repeat-matching probe: does feeding a match result back as the next source accumulate or invert?

Anti-pattern under test (what an editor would do if it re-fitted on its preview):
    img_{k+1} = apply(build_cube(fit_match(img_k, reference, mode)), img_k)
Contract under test (P1):
    every match = render(immutable original, recipe fitted from immutable original)

Measured for the three product fit modes (scene, distribution, aligned). Inversion is
flagged when the neutral axis of the *accumulated* transform stops being monotone in
lightness, or when any channel response along the grey axis decreases by more than 2 %.
"""
from __future__ import annotations

import argparse
import json

import cv2
import numpy as np
from skimage import data as skdata
from skimage.color import deltaE_ciede2000, rgb2lab

from tone_relay.color import apply_cube, as_float, build_cube, fit_match, rgb_to_lab, to_u16

from . import engine as G
from . import match as M
from . import synth as S


def grey_axis_report(cube_chain):
    axis = np.linspace(0, 1, 65, dtype=np.float32)
    grey = np.repeat(axis[:, None], 3, 1)
    for cube in cube_chain:
        grey = apply_cube(grey, cube)
    lum = rgb_to_lab(grey)[:, 0]
    worst_drop = float(np.min(np.diff(grey, axis=0)))
    return dict(monotone_lightness=bool(np.all(np.diff(lum) >= -1e-4)),
                min_channel_step=worst_drop, inverted=bool(worst_drop < -.02 or np.any(np.diff(lum) < -.01)),
                black=[round(float(v), 4) for v in grey[0]], white=[round(float(v), 4) for v in grey[-1]])


def de(a, b):
    return float(np.median(deltaE_ciede2000(rgb2lab(as_float(a).astype(np.float64)), rgb2lab(as_float(b).astype(np.float64)))))


def probe(source, reference, iterations=6):
    out = {}
    for mode in ('scene', 'distribution', 'aligned'):
        img, chain, steps = source.copy(), [], []
        try:
            first = None
            for k in range(iterations):
                cube = build_cube(fit_match(img, reference, mode), tone=1., chroma=1., protect=0., size=33)
                chain.append(cube)
                img = to_u16(apply_cube(img, cube))
                first = img if first is None else first
                steps.append(dict(iteration=k + 1, change_vs_original=de(img, source), change_vs_first=de(img, first),
                                  **grey_axis_report(chain)))
        except ValueError as exc:  # product refuses unsafe cross-scene tone ranges
            steps.append(dict(iteration=len(steps) + 1, refused=str(exc)))
        out[mode] = steps
    # P1 contract: every repeat starts from the original
    renders = [G.render(source, M.recipe(source, [reference], mode='full')) for _ in range(3)]
    out['p1_replay'] = dict(identical=all(np.array_equal(renders[0], r) for r in renders),
                            change_vs_original=de(renders[0], source))
    return out


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('report')
    a = p.parse_args()
    cv2.setNumThreads(1)
    nasa = skdata.astronaut().astype(np.uint16) * 257
    coffee = skdata.coffee().astype(np.uint16) * 257
    scene = S.render(S.spec_grid('dev')[1]).image
    other = S.render(S.reference_specs(S.spec_grid('dev')[1], 1, np.random.default_rng(5))[0]).image
    cases = {
        'nasa<-coffee_teal_orange': (nasa, S.grade(coffee, 'teal_orange')),
        'nasa<-coffee_cool_matte': (nasa, S.grade(coffee, 'cool_matte')),
        'synthetic<-other_vivid': (scene, S.grade(other, 'vivid')),
        'synthetic<-self_warm_fade': (scene, S.grade(scene, 'warm_fade')),
    }
    report = {k: probe(*v) for k, v in cases.items()}
    with open(a.report, 'x') as f:
        json.dump(report, f, indent=1)
        f.write('\n')
    for k, v in report.items():
        for mode in ('scene', 'distribution', 'aligned'):
            last = v[mode][-1]
            print(k, mode, {x: last.get(x) for x in ('iteration', 'change_vs_original', 'change_vs_first', 'inverted', 'refused')})
        print(k, 'p1', v['p1_replay'])


if __name__ == '__main__':
    main()
