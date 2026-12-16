"""Where the full-size time goes: cProfile of R1, R2/F3 and F5 on the X-T5 input.

Uses the frozen LR TIFF pixels (SHA f66653cd...) resized to --side (long
edge). Analysis (models) is separated from rendering. Reports cumulative
time for the functions that matter, so optimisation targets are measured,
not guessed.
"""
import argparse
import cProfile
import json
from pathlib import Path
import pstats
from time import perf_counter

import cv2
import numpy as np

from tone_relay.imaging import load_photo
from tone_relay.lens_analysis import analyze
from tone_relay.lens_blur import LensBlur
from tone_relay.model_store import DEPTH_FP32, SUBJECT, configure_store
from benchmarks.lens_blur_xt5 import INPUT
from ..baseline import digest

KEYS = ('render_lens', 'composite', '_filter_layer', '_integrate', 'filter2D', 'resize', 'refine', 'refine_coverage',
        'layered', 'pair', 'render_auto', 'build_layers', 'render_layers', 'scatter', 'scatter_ordered', 'peel',
        'push_pull', 'decompose', 'guided', 'sample_plane', 'linear_to_srgb', 'srgb_to_linear', 'to_u16',
        'automatic_depth', 'assess', '_radiance', 'boxFilter', 'remap', 'dilate', 'distanceTransform')


def main(raw, models, side, method, output):
    cv2.setNumThreads(1)
    configure_store(models)
    im = load_photo(raw).image
    if digest(im) != INPUT:
        raise ValueError('Not the frozen X-T5 input')
    if side < max(im.shape[:2]):
        f = side / max(im.shape[:2])
        im = cv2.resize(im, (round(im.shape[1] * f), round(im.shape[0] * f)), interpolation=cv2.INTER_AREA)
    s = LensBlur(enabled=True, amount=.65, mode='manual', low=.45609375, high=.54390625, boost=0,
                 depth_model=DEPTH_FP32.version, subject_model=SUBJECT.version,
                 renderer=1 if method == 'r1' else 2, layers=method == 'f5')
    t = perf_counter()
    maps = analyze(im, s, cache={}, gpu=False)
    analysis = perf_counter() - t
    prof = cProfile.Profile()
    t = perf_counter()
    prof.enable()
    maps.render(im, s)
    prof.disable()
    total = perf_counter() - t
    st = pstats.Stats(prof)
    rows = {}
    for (file, line, name), (cc, nc, tt, ct, callers) in st.stats.items():
        if name in KEYS or name.strip('<>').split(' ')[-1].split('.')[-1] in KEYS:
            key = f'{Path(file).name}:{name}'
            rows[key] = dict(calls=nc, self_s=round(tt, 2), cumulative_s=round(ct, 2))
    rec = dict(method=method, shape=list(im.shape), analysis_s=round(analysis, 2), render_s=round(total, 2),
               functions=dict(sorted(rows.items(), key=lambda kv: -kv[1]['cumulative_s'])))
    output.mkdir(parents=True, exist_ok=True)
    (output / f'profile-{method}-{side}.json').write_text(json.dumps(rec, indent=1) + '\n')
    print(json.dumps({k: rec[k] for k in ('method', 'shape', 'analysis_s', 'render_s')}))
    for k, v in list(rec['functions'].items())[:14]:
        print(f'  {k:40s} cum {v["cumulative_s"]:8.2f}  self {v["self_s"]:8.2f}  calls {v["calls"]}')


if __name__ == '__main__':
    p = argparse.ArgumentParser()
    p.add_argument('raw', type=Path)
    p.add_argument('models', type=Path)
    p.add_argument('side', type=int)
    p.add_argument('method', choices=('r1', 'f3', 'f5'))
    p.add_argument('output', type=Path)
    main(**vars(p.parse_args()))
