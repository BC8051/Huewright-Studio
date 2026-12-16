"""Independent process per setting. Inclusive preview plus disjoint stage clocks."""
import argparse
from contextlib import ExitStack
from dataclasses import replace
import json
import platform
from pathlib import Path
from time import perf_counter
from unittest.mock import patch

import cv2
import numpy as np
import tifffile

from research.lens_blur.baseline import digest
from research.lens_blur.bench import rss
from tone_relay import lens_analysis as la, lens_layers
from tone_relay.imaging import Optics
from tone_relay.lens_blur import LensBlur
from tone_relay.model_store import BIREFNET, DEPTH_FP32, MODNET, SUBJECT, configure_store
from tone_relay.preview import PreviewRenderer
from tone_relay.retouch import Retouch


def measure(models, folder, mode, runs=7):
    cv2.setNumThreads(1)
    configure_store(models)
    rec = json.loads((folder/'record.json').read_text())
    image = tifffile.imread(folder/'input.tif')
    if rec['input'] != digest(image):
        raise ValueError('Invalid input')
    fine = mode in ('fine', 'planes')
    s = LensBlur(enabled=True, renderer=1 if mode == 'r1' else 2, mode='manual',
                 amount=.65, low=rec['focus'][0], high=rec['focus'][1], boost=0,
                 depth_model=DEPTH_FP32.version, subject_model=(BIREFNET if fine else SUBJECT).version,
                 alpha_model=MODNET.version)
    if mode == 'planes':
        front = round((s.low+s.high)*500)/1000
        s = replace(s, planes=(min(.1, front), min(.55, front), front), gradient=(.5,0.,.5,1.))
    report = dict(mode=mode, input=rec['input'], shape=image.shape, python=platform.python_version(),
                  machine=platform.machine(), system=platform.system(), rows=[])
    stages = ('depth', 'subject', 'matting', 'prepare', 'refine', 'pair', 'lens')
    clock = {}

    def timed(key, fn):
        def run(*args, **kwargs):
            t = perf_counter()
            result = fn(*args, **kwargs)
            clock[key] += (perf_counter()-t)*1000
            return result
        return run

    def frame(name, renderer, amount, cache=None):
        clock.update(dict.fromkeys(stages, 0.))
        t = perf_counter()
        result = renderer.render(image,(None,),Optics(lens=replace(s,amount=amount)),Retouch(),
                                 (),None,cached_ai=cache)
        total = (perf_counter()-t)*1000
        if name.startswith('cached') and any(clock[k] for k in ('depth','subject','matting','prepare')):
            raise RuntimeError('Unexpected analyzer re-entry')
        if not clock['lens']:
            raise RuntimeError('Renderer was bypassed')
        # Radius-map refinement and pair estimation are nested in render_lens.
        # Optical stage includes transfer functions and RGB16 encoding.
        clock['renderer'] = clock.pop('lens')-clock['refine']-clock['pair']
        row = dict(stage=name, amount=amount, total=total, output=digest(result[0]), **clock, **rss())
        if min(clock.values()) < 0 or sum(clock.values()) > total+.01:
            raise RuntimeError('Stage accounting overlap')
        report['rows'].append(row)
        return result[-1]

    with ExitStack() as stack:
        for module, func, key in ((la,'depth_map','depth'), (la,'portrait_alpha','matting'),
                (la,'subject_probability','subject'), (la,'prepare_lab','prepare'),
                (la,'render_lens','lens'), (lens_layers,'pair','pair')):
            stack.enter_context(patch.object(module,func,timed(key,getattr(module,func))))
        factory = la.edge_refiner
        stack.enter_context(patch.object(la,'edge_refiner',lambda *args, **kw: timed('refine', factory(*args, **kw))))
        settled = PreviewRenderer(scopes=False)
        live = PreviewRenderer(scopes=False,live=True)
        cache = frame('initial',settled,.65)
        report['providers'] = cache['_lens'].backends
        for i in range(runs):
            amount = (.61,.68,.62,.66,.63,.67,.65)[i%7]
            frame('cached_drag',live,amount,cache)
            cache = frame('cached_settled',settled,amount)
    if runs==7 and report['rows'][0]['output'] != report['rows'][-1]['output']:
        raise RuntimeError('Warm preview disagrees with the first settled frame')
    for group in ('cached_drag','cached_settled'):
        rows = [r for r in report['rows'] if r['stage']==group]
        report[group] = {k:np.percentile([row[k] for row in rows],[50,95]).tolist()
                         for k in ('total','renderer','refine','pair')}
    return report


if __name__ == '__main__':
    p = argparse.ArgumentParser()
    p.add_argument('models',type=Path)
    p.add_argument('folder',type=Path)
    p.add_argument('mode',choices=['r1','studio','fine','planes'])
    print(json.dumps(measure(**vars(p.parse_args())),allow_nan=False,indent=2))
