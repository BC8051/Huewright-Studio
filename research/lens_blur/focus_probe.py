"""Freeze the two networks and match an actual focus location, at unchanged strength."""
import argparse
import json
from pathlib import Path

import cv2
import numpy as np
import tifffile

from tone_relay.color import linear_to_srgb, srgb_to_linear, to_u16
from tone_relay.lens_blur import LensBlur, render_lens
from .baseline import digest
from .charts import charts
from .compare import stats
from .engine import render
from .optics import virtual


def contour(d):
    win=np.ones((3,3),'B')
    return cv2.dilate(d,win)-cv2.erode(d,win)>.12


def boundary(z,truth):
    """Unmatched depth edges with a two-pixel Chebyshev localization tolerance."""
    a,b=contour(z),contour(truth)
    def miss(source,dest):
        if not source.any():
            return None
        near=cv2.dilate(dest.astype('B'),np.ones((5,5),'B'))>0
        return float((~near)[source].mean())
    return dict(extra=miss(a,b),missing=miss(b,a),pixels=int(a.sum()))


def run(folder):
    records=json.loads((folder/'results.json').read_text())
    cv2.setNumThreads(1)
    for scene in charts():
        name=scene.name
        original=tifffile.imread(folder/f'{name}.tif')
        with np.load(folder/f'{name}-truth.npz') as ref:
            z,alpha,gt=ref['depth'],ref['alpha'],ref['truth']
        linear=srgb_to_linear(original.astype('f')/65535)
        for model in ('fp32','q4'):
            # Both renderers see the same unsmoothed prediction in this intervention.
            rec=next(x for x in records if x['case']==name and x['variant']==model and x['renderer']==1)
            with np.load(folder/f'{name}-{model}-r1.npz') as data:
                d=data['depth']
                assert digest(original)==rec['input'] and digest(data['raw_depth'])==rec['depth']
            info=dict(scene=name,model=model,depth=digest(d),boundary=boundary(d,z))
            if name in ('incline','floor'):
                # Choose the click from the analytical focus line before inspecting predictions.
                # Use precisely the same spatial patch in R1 and R2.
                h,w=z.shape
                y=(h-1)//2
                if name=='floor':
                    x=w//2
                    y=int(np.argmin(abs(z[:,x]-scene.focus)))
                else:
                    x=int(np.argmin(abs(z[y]-scene.focus)))
                clicked=float(np.median(d[y-2:y+3,x-2:x+3]))
                info.update(xy=[x,y],truth_focus=scene.focus,clicked=clicked,
                            corr=float(np.corrcoef(z.ravel(),d.ravel())[0,1]),trials=[])
                for f in [scene.focus,clicked]:
                    coc=virtual(d,(f,f),w,1.)
                    target=virtual(z,(scene.focus,scene.focus),w,1.)
                    for renderer,samples in ((1,None),(2,512),(2,1536)):
                        if renderer==1:
                            s=LensBlur(enabled=True,mode='manual',low=f,high=f,amount=1,boost=0)
                            out=render_lens(original,d,s)
                        else:
                            result=render(linear,d,(f,f),amount=1,samples=samples)
                            out=to_u16(linear_to_srgb(result))
                        pred=srgb_to_linear(out.astype('f')/65535)
                        row=dict(renderer=renderer,focus=f,samples=samples,output=digest(out),
                                 mean_radius=float(abs(coc).mean()),
                                 signed_mae_px=float(abs(coc-target).mean()),
                                 radius_mae_px=float(abs(abs(coc)-abs(target)).mean()),
                                 **stats(pred,gt,linear,z,scene,alpha))
                        info['trials'].append(row)
            print(json.dumps(info,allow_nan=False),flush=True)


if __name__=='__main__':
    cli=argparse.ArgumentParser()
    cli.add_argument('folder',type=Path)
    run(**vars(cli.parse_args()))
