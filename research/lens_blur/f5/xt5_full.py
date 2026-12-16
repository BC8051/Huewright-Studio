"""Full-resolution X-T5 (7752x5178) render for one method per process.

Input is the frozen LR TIFF pixel array (SHA f66653cd...). Analysis follows
the Studio analysis grid (1560 long side). Records wall time and peak RSS.
"""
import argparse
import json
from pathlib import Path
import resource
from time import perf_counter

import cv2
import numpy as np

from tone_relay.imaging import load_photo
from tone_relay.lens_analysis import analyze
from tone_relay.lens_blur import LensBlur
from tone_relay.lens_multilayer import render_auto
from tone_relay.model_store import DEPTH_FP32, SUBJECT, configure_store
from benchmarks.lens_blur_xt5 import INPUT, WINDOWS
from ..baseline import digest
from .photo_eval import write_tiff


def main(raw, models, output, method):
    cv2.setNumThreads(1)
    configure_store(models)
    output.mkdir(parents=True, exist_ok=True)
    t0 = perf_counter()
    im = load_photo(raw).image
    decode = perf_counter() - t0
    if digest(im) != INPUT:
        raise ValueError('X-T5 input differs from the LR kit')
    s = LensBlur(enabled=True, amount=.65, mode='manual', low=.45609375, high=.54390625, boost=0,
                 depth_model=DEPTH_FP32.version, subject_model=SUBJECT.version,
                 renderer=1 if method == 'r1' else 2)
    t = perf_counter()
    maps = analyze(im, s, cache={}, gpu=False)
    analysis = perf_counter() - t
    t = perf_counter()
    if method == 'f5':
        out, info = render_auto(im, maps.depth, np.zeros_like(maps.subject), maps.subject, s)
    else:
        out, info = maps.render(im, s), {}
    render = perf_counter() - t
    if out.shape != im.shape or out.dtype != np.uint16:
        raise ValueError('Bad output')
    write_tiff(output / f'xt5-{method}.tif', out)
    crops = {}
    for name, (x, y, u, v) in WINDOWS.items():
        roi = np.s_[y:v, x:u]
        crops[name] = dict(sha=digest(out[roi]), delta_rgb16=float(abs(out[roi].astype('i') - im[roi]).mean()))
        cv2.imwrite(str(output / f'xt5-{method}-{name}.png'), cv2.cvtColor(out[roi], cv2.COLOR_RGB2BGR))
        if method == 'r1':
            cv2.imwrite(str(output / f'xt5-input-{name}.png'), cv2.cvtColor(im[roi], cv2.COLOR_RGB2BGR))
    rec = dict(method=method, input=INPUT, output=digest(out), decode_s=round(decode, 2),
               analysis_s=round(analysis, 2), render_s=round(render, 2),
               peak_rss_mib=round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024, 1),
               info={k: (list(v) if isinstance(v, tuple) else v) for k, v in info.items()}, crops=crops)
    (output / f'xt5-{method}.json').write_text(json.dumps(rec, indent=1) + '\n')
    print(json.dumps(rec), flush=True)


if __name__ == '__main__':
    p = argparse.ArgumentParser()
    p.add_argument('raw', type=Path)
    p.add_argument('models', type=Path)
    p.add_argument('output', type=Path)
    p.add_argument('method', choices=('r1', 'f3', 'f5'))
    main(**vars(p.parse_args()))
