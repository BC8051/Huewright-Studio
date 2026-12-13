"""Public paired-stress benchmark plus optional private screenshot diagnostics. No baked masks in targets."""
from dataclasses import asdict
from pathlib import Path
from time import perf_counter
import argparse
import json
import os
import resource
import numpy as np
import cv2
from skimage.color import rgb2lab, deltaE_ciede2000

from scripts.fetch_raw_qa import FIXTURES, PEOPLE_FIXTURE
from tone_relay.imaging import load_photo, resize_photo
from tone_relay.color import as_float, apply_cube, to_u16, srgb_to_linear, linear_to_srgb
from .repeat import digest, file_hash
from .semantic import fit, render, masks, train, legacy_cube, Look, protection

# x0,y0,x1,y1. Interior boxes selected from original pixels without model output.
COCO = dict(face=(332,144,354,163), arm=(306,302,320,322), white=(247,249,294,285),
            cap=(326,111,350,126), trees=(30,55,165,168), grass=(420,400,581,493))
PRIVATE = dict(face=(352,92,380,114), wig=(295,90,320,143), fringe=(324,44,346,70),
               white=(383,324,426,358), leaves=(638,228,688,323), wall=(22,22,135,80))
FROZEN = 'b763932ae5ca4b850b5cf46d9b7f97cc91a88d4d627d574e35fb764368b69471'


def patch(a, box):
    x,y,u,v = box
    return a[y:v,x:u]


def de(x, y):
    return deltaE_ciede2000(rgb2lab(as_float(x).astype(np.float64)),rgb2lab(as_float(y).astype(np.float64)))


def summary(x):
    return dict(median=float(np.median(x)),p95=float(np.percentile(x,95)))


def score(original, output, boxes, background=None):
    # Only manually specified benchmark regions have paired targets.
    change = de(original, output)
    err = de(background,output) if background is not None else None
    localized = {}
    for key, box in boxes.items():
        use = err if background is not None and key in ('trees','grass') else change
        localized[key] = summary(patch(use,box))
    over = np.any(output==65535,-1)
    old = np.any(original==65535,-1)
    return dict(roi=localized, change_only=summary(change), new_white=float(np.mean(over & ~old)),
                output_pixel_sha=digest(output))


def independent_grade(image, style):
    # Independent linear RGB operator, intentionally different from the training family.
    if style == 'null':
        return image.copy()
    gains, ev, sat = {'cool': ([.76,1.,1.23],-.27,.76),
                      'warm': ([1.18,1.,.74],.12,.94)}[style]
    x = srgb_to_linear(as_float(image))
    l = x @ np.array([.2126,.7152,.0722],np.float32)
    x = (l[...,None]*(1-sat)+x*sat) * np.float32(2**ev)
    return to_u16(linear_to_srgb(x*np.asarray(gains,np.float32)))


def outputs(src,refs,weights,fields):
    baseline = to_u16(apply_cube(src,legacy_cube(src,refs,weights)))
    look, evidence = fit(src,refs,weights)
    global_only = render(src,look,fields,enabled=True,use_masks=False)
    candidate = render(src,look,fields,enabled=True)
    return dict(look=asdict(look),**evidence), dict(original=src,scene22=baseline,global_only=global_only,
                protected_preview=candidate,automatic=candidate if evidence['auto'] else src)


def private(path):
    screen = load_photo(path).image
    if screen.shape != (1176,1659,3):
        raise ValueError('Expected the original 1659×1176 illustration')
    src,ref = screen[216:756,838:1568],screen[305:760,56:798]
    fields = masks(src)
    meta, versions = outputs(src,[ref],[1],fields)
    result = dict(paired=False,rois=PRIVATE,fit=meta,metrics={k:score(src,v,PRIVATE) for k,v in versions.items()},
                  labels={k:{n:float(patch(a,box).mean()) for n,a in fields.items()} for k,box in PRIVATE.items()})
    return result, ref, versions


def validate_inputs(directory):
    for name,*_,sha in (*FIXTURES, PEOPLE_FIXTURE):
        if file_hash(directory/name)!=sha:
            raise ValueError('Unknown fixture')
    if file_hash(directory/'fixed.tif')!=FROZEN:
        raise ValueError('Wrong freeze. Inspect TIFF version, pixel digest and decoding environment.')


def frozen_trial(directory):
    src = load_photo(directory/'fixed.tif',960).image
    ref = load_photo(directory/PEOPLE_FIXTURE[0],640).image
    trials = []
    for _ in range(4):
        start = perf_counter()
        fields = masks(src)
        split = perf_counter()
        look, evidence = fit(src,[ref],[1])
        output = render(src,look,fields,enabled=True)
        stop = perf_counter()
        trials.append(dict(model_ms=1000*(split-start),total_ms=1000*(stop-start), input=digest(src),
                           segmentation=digest(fields['foreground']),look=asdict(look),auto=evidence['auto'],
                           grade=digest(output)))
    varying = [k for k in ('input','segmentation','look','grade') if any(t[k]!=trials[0][k] for t in trials)]
    return dict(frozen_tiff=FROZEN, omp=os.environ.get('OMP_NUM_THREADS'), trials=trials, varying=varying,
                warm_model_ms=summary([r['model_ms'] for r in trials[1:]]),
                warm_total_ms=summary([r['total_ms'] for r in trials[1:]]),
                model_digest=digest(np.concatenate([a.ravel() for a in train()])))


def paired(directory):
    t = load_photo(directory/PEOPLE_FIXTURE[0]).image
    fields = masks(t)
    originals = [load_photo(directory/'fixed.tif',640).image] + [
        load_photo(directory/f[0],640).image for f in FIXTURES[1:]]
    cases = []
    for style in ('cool','warm','null'):
        # The same independent grade on different scenes. Preserve original people.
        target = independent_grade(t,style)
        refs = [independent_grade(x,style) for x in originals]
        opposite = independent_grade(originals[2], 'cool' if style=='warm' else 'warm')
        for label,images in [('fuji',[refs[0]]),('sony',[refs[1]]),('canon',[refs[2]]),
                             ('consensus',refs),('outlier',[refs[0],refs[1],opposite])]:
            meta, versions = outputs(t,images,[1]*len(images),fields)
            metrics = {name:score(t,img,COCO,target) for name,img in versions.items()}
            cases.append(dict(style=style,refs=label,fit=meta,metrics=metrics))
    return dict(people_sha256=PEOPLE_FIXTURE[-1],roi=COCO,cases=cases)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('mode',choices=['frozen','paired','private'])
    p.add_argument('input',type=Path)
    p.add_argument('report',type=Path)
    args = p.parse_args()
    cv2.setNumThreads(2)
    if args.mode=='private':
        data=private(args.input)[0]
    else:
        validate_inputs(args.input)
        data = (paired if args.mode=='paired' else frozen_trial)(args.input)
        validate_inputs(args.input)
    data['process_peak_kib_linux']=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    with args.report.open('x') as f:
        json.dump(data,f,indent=2,allow_nan=False)
        f.write('\n')


if __name__=='__main__':
    main()
