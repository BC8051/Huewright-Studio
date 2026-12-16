"""Check both full-frame Studio paths on the frozen X-T5 sRGB16 Lightroom input."""
import argparse
from dataclasses import replace
from hashlib import file_digest
import json
from pathlib import Path
from time import perf_counter

import cv2
import numpy as np
import tifffile

from research.lens_blur.baseline import digest
from research.lens_blur.bench import rss
from tone_relay.lens_analysis import analyze
from tone_relay.lens_blur import LensBlur, render_lens
from tone_relay.model_store import DEPTH_FP32, SUBJECT, configure_store

INPUT = 'f66653cd336c69ea75cef23fbf839d405f3c5564b3e4f532b0f594bbc34a137e'
WINDOWS = {'crane': (80,724,928,1300), 'roof': (3500,1616,4348,2192),
           'focus': (3412,2296,4260,2872), 'grid': (4632,1776,5480,2352)}


def run(source, models, dest, wide=False):
    cv2.setNumThreads(1)
    configure_store(models)
    with source.open('rb') as f:
        sha = file_digest(f,'sha256').hexdigest()
    with tifffile.TiffFile(source) as f:
        im = f.asarray()
        profile = f.pages[0].tags[34675].value
    if im.shape!=(5178,7752,3) or digest(im)!=INPUT:
        raise ValueError('Incorrect X-T5 input')
    dest.mkdir(exist_ok=False)
    report = dict(source=sha, pixels=INPUT, shape=im.shape, crops=WINDOWS, versions={})
    s = LensBlur(enabled=True, amount=.65, mode='manual', low=.45609375, high=.54390625,
                 boost=0, depth_model=DEPTH_FP32.version, subject_model=SUBJECT.version)
    def progress(i,total):
        if i%10==0 or i==total:
            print(key, i,total,round(perf_counter()-start,2),flush=True)
    cases = [('r1',s)]
    if wide:
        cases.append(('wide',replace(s,renderer=2)))
    cases.append(('studio',replace(s,renderer=2)))
    for key,settings in cases:
        t = perf_counter()
        maps = analyze(im,settings,cache={},gpu=False)
        start = perf_counter()
        if key=='wide':
            out = render_lens(im,maps.depth,settings,subject=maps.subject,
                              refine=maps._refine,progress=progress,opaque_only=False)
        else:
            out = maps.render(im,settings,progress=progress)
        end = perf_counter()
        pixels = digest(out)
        if pixels==INPUT or digest(im)!=INPUT or im.shape!=out.shape or out.dtype!=np.uint16:
            raise ValueError('Input or rendering mismatch')
        entry = dict(versions=maps.versions, providers=maps.backends, analysis_s=start-t,
                     render_s=end-start, maps=[digest(maps.depth),digest(maps.subject)],
                     output=pixels, memory_kib=rss(), crops={})
        for name,(x,y,u,v) in WINDOWS.items():
            roi = np.s_[y:v,x:u]
            entry['crops'][name] = dict(sha=digest(out[roi]),
                delta_rgb16=float(abs(out[roi].astype('i')-im[roi]).mean()))
        filename = dest/(key+'.tif')
        tifffile.imwrite(filename,out,photometric='rgb',iccprofile=profile,metadata=None,
                         compression='deflate',predictor=True)
        del out
        with tifffile.TiffFile(filename) as f:
            if f.pages[0].tags[34675].value!=profile or digest(f.asarray())!=pixels:
                raise ValueError('TIFF mismatch')
        if wide and key=='studio':
            if report['versions']['wide']['maps']!=entry['maps']:
                raise RuntimeError('Depth or subject changed')
            before = tifffile.imread(dest/'wide.tif')
            after = tifffile.imread(filename)
            delta = np.maximum(before,after)-np.minimum(before,after)
            report['halo_comparison'] = dict(max=int(delta.max()),changed=int(delta.any(-1).sum()),
                                             mae=float(delta.mean()))
            del before,after,delta
        report['versions'][key] = entry
        (dest/'xt5.json').write_text(json.dumps(report,indent=2,allow_nan=False)+'\n')
    with source.open('rb') as f:
        if file_digest(f,'sha256').hexdigest()!=sha:
            raise ValueError('Source changed')
    print('Full-frame readback passed')


if __name__=='__main__':
    p = argparse.ArgumentParser()
    for k in ('source','models','dest'):
        p.add_argument(k,type=Path)
    p.add_argument('--wide',action='store_true',help='Also repeat the older conservative tile overlap')
    run(**vars(p.parse_args()))
