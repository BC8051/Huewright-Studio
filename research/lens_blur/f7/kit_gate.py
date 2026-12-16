"""F7 render gate on the nine F3 kit photographs (GATES.md part 1, "渲染輸出").

Same inputs (manifest SHA-checked by the caller), same analysis, same
settings; only the convolution backend changes. R2 with circle, boost
(highlight energy and colour), cat-eye and pentagon, plus the F6 hybrid with
BiRefNet Lite alpha on the portraits.
"""
import argparse
from dataclasses import replace
import json
from pathlib import Path

import cv2
import numpy as np
import tifffile

from tone_relay import lens_convolve
from tone_relay.ai_masks import subject_probability
from tone_relay.lens_analysis import analyze
from tone_relay.lens_blur import LensBlur
from tone_relay.lens_multilayer import render_hybrid
from tone_relay.model_store import BIREFNET, DEPTH_FP32, SUBJECT, configure_store, store

FOCUS = {'white-1200': (.58109375, .73140625), 'glasses-512': (.60453125, 1.), 'elf-512': (.56546875, 1.),
         'ornament-512': (.40140625, .76265625), 'spectacles-512': (.72171875, 1.),
         'fence-512': (.08890624999999999, .17671875), 'X-T5-512': (.45609375, .54390625),
         'night-512': (.8, 1.), 'track-512': (0., .12203125000000001)}
PORTRAITS = ('white-1200', 'glasses-512', 'elf-512', 'ornament-512', 'spectacles-512')
VARIANTS = {'circle': {}, 'boost': dict(boost=.6), 'cat-eye': dict(cat_eye=.8), 'five': dict(shape='five')}


def compare(a, b):
    d = np.abs(a.astype(np.int32) - b.astype(np.int32))
    return dict(max_code=int(d.max()), mean_code=round(float(d.mean()), 5), within_1=round(float((d <= 1).mean()), 7))


def run(kit, models, output, backend):
    cv2.setNumThreads(1)
    configure_store(models)
    m = store()
    rows = []
    for name, (lo, hi) in FOCUS.items():
        im = tifffile.imread(kit / name / 'input.tif')
        base = LensBlur(enabled=True, amount=.65, mode='manual', low=lo, high=hi, boost=0., renderer=2,
                        depth_model=DEPTH_FP32.version, subject_model=SUBJECT.version)
        maps = analyze(im, base, cache={}, gpu=False)
        jobs = [(v, lambda s=replace(base, **kw): maps.render(im, s)) for v, kw in VARIANTS.items()]
        if name in PORTRAITS:
            alpha = subject_probability(im, gpu=False, strict=True,
                                        selection=(BIREFNET, m.location(BIREFNET) / BIREFNET.files[0].name))[0]
            jobs.append(('f6-hybrid', lambda: render_hybrid(im, maps.depth, alpha, maps.subject, base)))
        for variant, job in jobs:
            lens_convolve.set_backend('opencv')
            ref = job()
            lens_convolve.set_backend(backend, 1)
            out = job()
            rec = dict(scene=name, variant=variant, backend=backend, shape=list(im.shape),
                       changed_vs_input=round(float(np.abs(ref.astype(np.int32) - im.astype(np.int32)).mean()), 2),
                       **compare(out, ref), fallback=lens_convolve.status()['fallback'])
            rec['gate'] = rec['max_code'] <= 2 and rec['mean_code'] <= .02 and rec['within_1'] >= .9999
            rows.append(rec)
            print(json.dumps(rec), flush=True)
    output.mkdir(parents=True, exist_ok=True)
    (output / f'kit-gate-{backend}.json').write_text(json.dumps(rows, indent=1) + '\n')
    print('ALL PASS' if all(r['gate'] for r in rows) else 'FAILURES', sum(not r['gate'] for r in rows))


if __name__ == '__main__':
    p = argparse.ArgumentParser()
    p.add_argument('kit', type=Path)
    p.add_argument('models', type=Path)
    p.add_argument('output', type=Path)
    p.add_argument('--backend', default='exact')
    a = p.parse_args()
    run(a.kit, a.models, a.output, a.backend)
