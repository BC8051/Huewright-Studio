"""B ablation. Lock scene22 fitting. Only vary the spatial blend and normalization."""
from pathlib import Path
import argparse
import json

import cv2
import numpy as np
from tone_relay.color import apply_cube, as_float, to_u16
from tone_relay.imaging import load_photo
from tone_relay.portrait_segments import _read_net
from scripts.fetch_raw_qa import FIXTURES, PEOPLE_FIXTURE
from .semantic import masks, protection, legacy_cube
from .evaluate import validate_inputs, score, independent_grade, COCO
from .repeat import digest


def weights(image):
    standard = masks(image)  # also verifies asset prior to experimental alternate scaling
    rgb = cv2.resize(as_float(image),(256,256), interpolation=cv2.INTER_AREA)
    net = _read_net()
    net.setInput(np.ascontiguousarray(rgb[None]))
    logits = net.forward()[0]
    probs = np.exp(logits-logits.max(axis=2,keepdims=True))
    probs /= probs.sum(axis=2,keepdims=True)
    alt = cv2.resize(probs,image.shape[1::-1],interpolation=cv2.INTER_LINEAR)
    return dict(repository=protection(standard),
                card=protection(dict(hair=alt[...,1],skin=alt[...,2]+alt[...,3],
                                     wardrobe=alt[...,4]+alt[...,5])))


def blend(source, mapped, matte, amount=1.):
    if source.shape!=mapped.shape or matte.shape!=source.shape[:2] or not np.isfinite(matte).all():
        raise ValueError('Invalid mask or render shape')
    if not 0<=amount<=1 or matte.min()<0 or matte.max()>1:
        raise ValueError('Out-of-range blend')
    rgb = as_float(source)
    return to_u16(rgb + (as_float(mapped)-rgb)*(1-amount*matte[...,None]))


def ablation(src, refs, w):
    cube = legacy_cube(src,refs,[1.]*len(refs))
    mapped = apply_cube(src,cube)
    return dict(scene22=to_u16(mapped),**{k:blend(src,mapped,v) for k,v in w.items()})


def stats(cases):
    out = {}
    for section, subset in [('positive',cases[:10]),('identity',cases[10:])]:
        out[section] = {}
        for version in cases[0]['metrics']:
            out[section][version] = {}
            for name, regions in [('background',['trees','grass']),('person',['face','arm','white','cap'])]:
                metrics = [c['metrics'][version]['roi'][r] for c in subset for r in regions]
                out[section][version][name] = {
                    'mean_of_medians':float(np.mean([m['median'] for m in metrics])),
                    'worst_roi_p95':float(max(m['p95'] for m in metrics))}
    return out


def run(directory):
    validate_inputs(directory)
    t = load_photo(directory/PEOPLE_FIXTURE[0]).image
    fields = weights(t)
    originals = [load_photo(directory/'fixed.tif',640).image]+[
        load_photo(directory/f[0],640).image for f in FIXTURES[1:]]
    previous = json.loads((Path(__file__).resolve().parents[2]/
                           'benchmarks/results/raw-color-v3/paired.json').read_text())
    cases = []
    for prev in previous['cases']:
        style, label = prev['style'],prev['refs']
        target = independent_grade(t,style)
        refs = [independent_grade(x,style) for x in originals]
        opposite = independent_grade(originals[2],'cool' if style=='warm' else 'warm')
        images = dict(fuji=refs[:1],sony=refs[1:2],canon=refs[2:],consensus=refs,
                      outlier=[refs[0],refs[1],opposite])[label]
        versions = ablation(t,images,fields)
        if digest(versions['scene22']) != prev['metrics']['scene22']['output_pixel_sha']:
            raise ValueError('Paired baseline changed')
        metrics = {name:score(t,img,COCO,target) for name,img in versions.items()}
        cases.append(dict(style=style,refs=label,metrics=metrics))
    validate_inputs(directory)
    return dict(summary=stats(cases),cases=cases)


if __name__=='__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('fixtures',type=Path)
    p.add_argument('report',type=Path)
    args=p.parse_args()
    cv2.setNumThreads(2)
    data=run(args.fixtures)
    print(data['summary'])
    with args.report.open('x') as f:
        json.dump(data,f,indent=2,allow_nan=False)
        f.write('\n')
