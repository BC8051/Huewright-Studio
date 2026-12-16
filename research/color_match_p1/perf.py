"""CPU performance of the P1 path at realistic sizes (Linux evidence only).

Stages timed separately (median of warm repeats, first call reported as cold):
  masks   - portrait.onnx + skyseg.onnx inference and upsampling to full size
  fit     - P1 routing fit (registration + Scene 2.2 or paired fit) on the analysis size
  render  - guarded full-resolution render from the immutable original
  cube    - unguarded 33^3 tetrahedral cube application (the global-only path)
Peak RSS is per process. Apple Silicon / Windows / RTX 3080 were NOT measured here.
"""
from __future__ import annotations

import argparse
import json
import os
import platform
import resource
import time
from dataclasses import replace

import cv2
import numpy as np
from skimage import data as skdata

from . import engine as G
from . import match as M
from . import synth as S
from .masks import model_masks

SIZES = {'2MP': (1200, 1600), '12MP': (3000, 4000), '24MP': (4000, 6000), '40MP': (5184, 7752), '61MP': (6336, 9504)}


def timed(fn, repeats):
    out, times = None, []
    for _ in range(repeats):
        t = time.perf_counter()
        out = fn()
        times.append(time.perf_counter() - t)
    return out, dict(cold_s=round(times[0], 3), warm_median_s=round(float(np.median(times[1:])) if len(times) > 1 else times[0], 3))


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('report')
    p.add_argument('--sizes', nargs='+', default=list(SIZES))
    p.add_argument('--repeats', type=int, default=3)
    a = p.parse_args()
    cv2.setNumThreads(int(os.environ.get('OMP_NUM_THREADS', '1')))
    base = skdata.astronaut().astype(np.uint16) * 257
    refs = [S.grade(skdata.coffee().astype(np.uint16) * 257, 'teal_orange'),
            S.grade(skdata.rocket().astype(np.uint16) * 257, 'teal_orange')]
    rows = {}
    for name in a.sizes:
        h, w = SIZES[name]
        img = cv2.resize(base, (w, h), interpolation=cv2.INTER_CUBIC)
        masks, t_masks = timed(lambda: model_masks(img)[0], a.repeats)
        analysis = cv2.resize(img, (1600, round(1600 * h / w)), interpolation=cv2.INTER_AREA)
        (cube, ev), t_fit = timed(lambda: M.fit(analysis, refs), a.repeats)
        rec = G.Recipe(G.sha(img), cube=cube, regions=G.preset('person'))
        _, t_render = timed(lambda: G.render(img, rec, masks), a.repeats)
        _, t_cube = timed(lambda: G.render_cube_guarded(img, cube), a.repeats)
        from research.color_match_p2.route import recipe as p2_recipe
        r2, m2 = p2_recipe(analysis, refs, model_masks(analysis)[0], cross_policy='p2')
        from research.color_match_p2.route import content_masks
        rec2 = G.Recipe(G.sha(img), cube=r2.cube, regions=r2.regions)
        full_masks = content_masks(masks, img)
        _, t_p2 = timed(lambda: G.render(img, rec2, full_masks), a.repeats)
        same = S.grade(img[::4, ::4], 'warm_fade')
        _, t_paired = timed(lambda: M.fit(analysis, [same]), a.repeats)
        rows[name] = dict(shape=[h, w], masks=t_masks, fit_cross_scene=t_fit, fit_same_scene=t_paired,
                          render_guarded=t_render, cube_only=t_cube, render_p2_content=t_p2,
                          engine=G.ENGINE_VERSION, threads=G.THREADS,
                          peak_rss_mib=round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024, 1))
        print(name, json.dumps(rows[name]), flush=True)
    report = dict(platform=platform.platform(), processor=platform.processor(), python=platform.python_version(),
                  cpu_count=os.cpu_count(), omp=os.environ.get('OMP_NUM_THREADS'), repeats=a.repeats, rows=rows,
                  note='Linux x86-64 CPU only; shared 2-core VM; no GPU. Not evidence for Apple Silicon, Windows or CUDA.')
    with open(a.report, 'x') as f:
        json.dump(report, f, indent=1)
        f.write('\n')


if __name__ == '__main__':
    main()
