"""F5-E CPU latency on one photo, one method per process.

cold: first analyze() in a fresh process (model load + inference + prepare)
drag: live preview after each Amount change on cached maps (p50/p95)
still: full-quality render on cached maps after release (p50/p95)
cancel: time from a cancel request (raised in the progress callback at the
second tile) to control returning to the caller.
"""
import argparse
from dataclasses import replace
import json
from pathlib import Path
import resource
from time import perf_counter

import cv2
import numpy as np

from tone_relay.imaging import load_photo
from tone_relay.lens_analysis import analyze
from tone_relay.lens_blur import LensBlur
from tone_relay.model_store import DEPTH_FP32, MODNET, SUBJECT, configure_store


class Cancelled(Exception):
    pass


def main(photo, side, models, method, output):
    cv2.setNumThreads(1)
    configure_store(models)
    im = load_photo(photo, side).image
    s = LensBlur(enabled=True, amount=.65, mode='subject', boost=0., depth_model=DEPTH_FP32.version,
                 subject_model=SUBJECT.version, alpha_model=MODNET.version if method != 'r1' else '',
                 renderer=1 if method == 'r1' else 2, layers=method == 'f5')
    t = perf_counter()
    maps = analyze(im, s, cache={}, gpu=False)
    cold = perf_counter() - t
    t = perf_counter()
    maps.render(im, s)
    first = perf_counter() - t
    drag, still = [], []
    for amount in (.3, .4, .5, .6, .7, .8, .9):
        v = replace(s, amount=amount)
        t = perf_counter()
        maps.render(im, v, live=True)
        drag.append(perf_counter() - t)
        t = perf_counter()
        maps.render(im, v)
        still.append(perf_counter() - t)
    state = {}

    def progress(i, total):
        if i == 1:
            state['asked'] = perf_counter()
            raise Cancelled()
    try:
        maps.render(im, s, progress=progress, tile=128) if method != 'f5' else \
            __import__('tone_relay.lens_multilayer', fromlist=['x']).render_auto(
                im, maps.depth, maps.alpha, maps.subject, s, progress=progress, tile=128)
        cancel = None
    except Cancelled:
        cancel = perf_counter() - state['asked']
    ms = lambda v: round(1000 * v, 1)
    rec = dict(photo=Path(photo).name, shape=list(im.shape), method=method, cold_ms=ms(cold),
               first_render_ms=ms(first),
               drag_p50_ms=ms(np.percentile(drag, 50)), drag_p95_ms=ms(np.percentile(drag, 95)),
               still_p50_ms=ms(np.percentile(still, 50)), still_p95_ms=ms(np.percentile(still, 95)),
               cancel_ms=None if cancel is None else ms(cancel),
               peak_rss_mib=round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024, 1),
               providers=list(maps.backends), threads='OMP=1, cv2=1')
    output.mkdir(parents=True, exist_ok=True)
    (output / f'{Path(photo).stem}-{side}-{method}.json').write_text(json.dumps(rec, indent=1) + '\n')
    print(json.dumps(rec), flush=True)


if __name__ == '__main__':
    p = argparse.ArgumentParser()
    p.add_argument('photo', type=Path)
    p.add_argument('side', type=int)
    p.add_argument('models', type=Path)
    p.add_argument('method', choices=('r1', 'f3', 'f5'))
    p.add_argument('output', type=Path)
    main(**vars(p.parse_args()))
