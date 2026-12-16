"""Exercise the actual Studio renderer, separately from the slow ray reference."""
import argparse
from dataclasses import replace
import json
from pathlib import Path
from time import perf_counter

import cv2
import numpy as np
import tifffile

from tone_relay.color import linear_to_srgb, srgb_to_linear, to_u16
from tone_relay.lens_analysis import LensMaps, prepare_lab
from tone_relay.lens_blur import LensBlur, render_lens
from tone_relay.lens_surface import fit_surface
from tone_relay.model_store import BIREFNET, DEPTH_FP32, MODNET, SUBJECT
from .accessory import WINDOWS
from .baseline import digest
from .charts import charts, oracle
from .compare import stats
from .optical_checks import DRAGS
from .perspective import planes
from .photos import write


def chart_tests(depth, destination):
    destination.mkdir(exist_ok=False)
    for scene in (*charts(), *planes()):
        rgb, z, a, _ = scene.observed()
        im = to_u16(linear_to_srgb(rgb))
        target = oracle(scene)[0]
        f = scene.focus
        s = LensBlur(enabled=True, mode='manual', amount=1., low=f, high=f, boost=0)
        write(destination, scene.name+'-input', im)
        write(destination, scene.name+'-reference', to_u16(linear_to_srgb(target)))
        partial = ((a>0)&(a<1)).any()

        def split(_rgb, plane, frame, box):
            # Frozen visible-surface split used in the original R1 reference.
            if box != (0,0,*z.shape):
                raise ValueError('Expected a single chart tile')
            bg = cv2.dilate((a==0).astype('f')*(1-plane),np.ones((17,17),'B'))
            return plane, (a,plane,np.where(bg>0,1-bg,plane))

        for key in ['truth', 'fp32', 'q4'] + (['drag'] if scene.name in DRAGS else []):
            if key == 'truth':
                raw = z
            elif key == 'drag':
                raw = prepare_lab(im, LensMaps(z,z,None,(),()),
                    replace(s,renderer=2,gradient=DRAGS[scene.name])).depth
            else:
                with np.load(depth / f'{key}-{scene.name}.npz') as data:
                    raw = data['raw']
            for version in ([2] if key=='drag' else [1,2]):
                d, fit = (fit_surface(raw) if version==2 and key not in ('truth','drag') else (raw,False))
                d = cv2.resize(d, z.shape[::-1])
                out = render_lens(im, d, replace(s,renderer=version), refine=split if partial else None)
                pred = srgb_to_linear(out.astype('f')/65535)
                label = f'{scene.name}-{key}-v{version}'
                write(destination, label, out)
                yield dict(scene=scene.name, model=key, version=version, fitted=fit,
                           output=digest(out), **stats(pred,target,srgb_to_linear(im.astype('f')/65535),z,scene,a))


def photo_test(source, dest):
    rec = json.loads((source/'record.json').read_text())
    name = rec['scene']
    im = tifffile.imread(source/'input.tif')
    if digest(im) != rec['input']:
        raise ValueError('Input mismatch')
    h,w = im.shape[:2]
    dest.mkdir(exist_ok=False)
    lo, hi = rec['focus']
    settings = LensBlur(enabled=True, mode='manual', low=lo, high=hi, amount=rec['amount'],
                        boost=0., depth_model=DEPTH_FP32.version, subject_model=SUBJECT.version,
                        alpha_model=MODNET.version if rec['portrait_alpha'] else '')
    row = dict(scene=name, size=[h,w], focus=[lo,hi], input=rec['input'], versions={})
    with np.load(source/'analysis.npz') as arrays:
        depth, saliency, fine = arrays['fp32'], arrays['subject'], arrays['birefnet']
        alpha = arrays['modnet'] if rec['portrait_alpha'] else None
    versions = [('r1',settings,saliency), ('studio',replace(settings,renderer=2),saliency)]
    if alpha is not None:
        versions += [('fine', replace(settings,renderer=2,subject_model=BIREFNET.version), fine)]
    old = None
    for tag,s,seg in versions:
        maps = LensMaps(depth,seg,alpha,(),())
        t = perf_counter()
        m = prepare_lab(im, maps, s)
        t1 = perf_counter()
        out = m.render(im,s)
        t2 = perf_counter()
        live = m.render(im,s,live=True)
        data = dict(output=digest(out), prepare_ms=(t1-t)*1000, render_ms=(t2-t1)*1000,
                    warm_live_ms=(perf_counter()-t2)*1000,
                    live_delta_p99=float(np.percentile(abs(out.astype('i')-live),99)))
        if tag == 'r1':
            if data['output'] != rec['r1']:
                raise ValueError('R1 changed on '+name)
            old = out
        data['changed'] = int((out!=old).any(-1).sum())
        data['input_mae_u16'] = float(abs(out.astype('i')-im).mean())
        if name == 'white':
            for key, coords in WINDOWS.items():
                l,t,r,b = np.rint(np.array(coords)*[w/384,h/512,w/384,h/512]).astype(int)
                data[key] = float(abs(out[t:b,l:r].astype('i')-im[t:b,l:r]).mean())
        write(dest,tag,out)
        row['versions'][tag] = data
    return row


def run(depth, photos, large, extra, output):
    cv2.setNumThreads(1)
    output.mkdir(exist_ok=False,parents=True)
    real = []
    for parent in (photos,large,extra):
        for path in sorted(parent.glob('*/record.json')):
            rec = json.loads(path.read_text())
            dest = output/(rec['scene']+'-'+str(max(rec['shape'])))
            row = photo_test(path.parent,dest)
            real.append(row)
            print(row['scene'],flush=True)
    (output/'studio-photos.json').write_text(json.dumps(real,indent=2,allow_nan=False)+'\n')
    synthetic = list(chart_tests(depth,output/'charts'))
    (output/'studio-charts.json').write_text(json.dumps(synthetic,indent=2,allow_nan=False)+'\n')


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    for key in ('depth','photos','large','extra','output'):
        parser.add_argument(key,type=Path)
    run(**vars(parser.parse_args()))
