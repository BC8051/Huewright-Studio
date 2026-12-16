"""Lens render latency at the editor's real sizes: drag 520 px (live), still 1560 px.

Planes are the recorded model outputs (no inference); 9 Amount values per
size; p50/p95 of the lens render call only (excludes colour pipeline and Qt).
"""
import argparse
from dataclasses import replace
import json
from pathlib import Path
from time import perf_counter

import cv2
import numpy as np
import tifffile

from tone_relay.lens_analysis import LensMaps, prepare_lab
from tone_relay.lens_blur import LensBlur
from tone_relay.model_store import MODNET, SUBJECT, DEPTH_FP32


def main(folder, output):
    cv2.setNumThreads(1)
    rec = []
    for name, src, planes, focus in (('white-1200', '../kits/f3/white-1200/input.tif', '../out/kit/white-1200/analysis.npz', (.58109375, .73140625)),
                                     ('X-T5-full', None, None, (.45609375, .54390625))):
        if src:
            full = tifffile.imread(src)
            a = np.load(planes)
            depth, sub, alpha = a['fp32'], a['subject'], a['modnet']
        else:
            full = np.load('../out/xt5.npy')
            a = np.load('../out/xt5-planes.npz')
            depth, sub, alpha = a['depth'], a['subject'], np.zeros_like(a['subject'])
        for side, live in ((520, True), (1560, False)):
            f = min(1., side / max(full.shape[:2]))
            im = cv2.resize(full, (round(full.shape[1] * f), round(full.shape[0] * f)), interpolation=cv2.INTER_AREA)
            for method in ('r1', 'f3', 'f5'):
                s = LensBlur(enabled=True, mode='manual', low=focus[0], high=focus[1], amount=.65, boost=0.,
                             renderer=1 if method == 'r1' else 2, layers=method == 'f5',
                             depth_model=DEPTH_FP32.version, subject_model=SUBJECT.version,
                             alpha_model=MODNET.version if alpha.any() else '')
                maps = prepare_lab(im, LensMaps(depth, sub, alpha if alpha.any() else None, (), ()), s)
                times = []
                for amount in np.linspace(.3, .9, 9):
                    v = replace(s, amount=float(amount))
                    t = perf_counter()
                    maps.render(im, v, live=live)
                    times.append((perf_counter() - t) * 1000)
                rec.append(dict(scene=name, side=side, shape=list(im.shape), live=live, method=method,
                                p50_ms=round(float(np.percentile(times, 50)), 1),
                                p95_ms=round(float(np.percentile(times, 95)), 1)))
                print(rec[-1], flush=True)
    output.mkdir(parents=True, exist_ok=True)
    (output / 'ui-latency.json').write_text(json.dumps(rec, indent=1) + '\n')


if __name__ == '__main__':
    p = argparse.ArgumentParser()
    p.add_argument('folder', type=Path)
    p.add_argument('output', type=Path)
    main(**vars(p.parse_args()))
