"""R2 alone against the full F6 hybrid pipeline at full size (exact native backend).

    python -m research.lens_blur.f8.hybrid_perf WORK MODELS OUT.jsonl --pipeline r2|hybrid --size 40|61 [--backend exact]

WORK is the F7 backend_arena work folder (frozen X-T5 decode + analysis
planes). 40 = the native 7752 x 5178 photo; 61 = a 9504 x 6336 Lanczos
upscale of it (a stress sample, not a native 61 MP capture). One process per
configuration so the peak RSS belongs to it. BiRefNet Lite runs once on the
frame and is not part of the timed render.
"""
import argparse
import json
from pathlib import Path
import resource
from time import perf_counter

import cv2
import numpy as np

from tone_relay import lens_convolve
from tone_relay.ai_masks import subject_probability
from tone_relay.lens_analysis import LensMaps, prepare_lab
from tone_relay.lens_multilayer import render_hybrid
from tone_relay.model_store import BIREFNET, MODNET, configure_store, store
from ..f7.backend_arena import image_for, settings


def main():
    p = argparse.ArgumentParser()
    p.add_argument('work', type=Path)
    p.add_argument('models', type=Path)
    p.add_argument('out', type=Path)
    p.add_argument('--pipeline', choices=('r2', 'hybrid'), required=True)
    p.add_argument('--size', type=int, choices=(40, 61), required=True)
    p.add_argument('--backend', default='exact')
    p.add_argument('--threads', type=int, default=2)
    a = p.parse_args()
    cv2.setNumThreads(a.threads)
    lens_convolve.set_backend(a.backend, a.threads)
    configure_store(a.models)
    im = image_for(a.work, 0 if a.size == 40 else 61)
    planes = np.load(a.work / 'xt5-planes.npz')
    s = settings()
    t = perf_counter()
    if a.pipeline == 'r2':
        maps = prepare_lab(im, LensMaps(planes['depth'], planes['subject'], None, (), ()), s)
        prep = perf_counter() - t
        t = perf_counter()
        out = maps.render(im, s)
    else:
        m = store()
        alpha = subject_probability(im, gpu=False, strict=True,
                                    selection=(BIREFNET, m.location(BIREFNET) / BIREFNET.files[0].name))[0]
        prep = perf_counter() - t
        t = perf_counter()
        from dataclasses import replace
        out = render_hybrid(im, planes['depth'], alpha, planes['subject'], replace(s, alpha_model=MODNET.version))
    render = perf_counter() - t
    rec = dict(pipeline=a.pipeline, size=a.size, sample='native 40 MP photo' if a.size == 40 else '61 MP Lanczos upscale',
               shape=list(im.shape), backend=a.backend, threads=a.threads, prepare_s=round(prep, 2),
               render_s=round(render, 2), peak_rss_mib=round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024),
               changed=bool(np.any(out != im)), status=lens_convolve.status()['fallback'])
    with open(a.out, 'a') as f:
        f.write(json.dumps(rec) + '\n')
    print(json.dumps(rec), flush=True)


if __name__ == '__main__':
    main()
