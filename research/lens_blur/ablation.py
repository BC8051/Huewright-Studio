"""Freeze existing predictions and cross both refinement states with both renderers."""
import argparse
import json
from pathlib import Path

import cv2
import numpy as np
import tifffile

from tone_relay.lens_blur import LensBlur, render_lens
from tone_relay.color import srgb_to_linear, linear_to_srgb, to_u16

from .baseline import digest
from .charts import charts
from .compare import stats, order
from .engine import render


def run(folder):
    cv2.setNumThreads(1)
    records=json.loads((folder/'results.json').read_text())
    for scene in charts():
        name=scene.name
        original=tifffile.imread(folder/f'{name}.tif')
        ref=np.load(folder/f'{name}-truth.npz')
        z,a,gt=ref['depth'],ref['alpha'],ref['truth']
        linear=srgb_to_linear(original.astype('f')/65535)
        s=LensBlur(enabled=True,mode='manual',low=scene.focus,high=scene.focus,amount=1,boost=0)
        for model in ('fp32','q4'):
            for geometry,renderer in ((1,2),(2,1)):
                data=np.load(folder/f'{name}-{model}-r{geometry}.npz')
                rec=next(x for x in records if x['case']==name and x['variant']==model and
                         x['renderer']==geometry)
                d=data['depth']
                assert digest(data['raw_depth'])==rec['depth'] and digest(original)==rec['input']
                assert digest(gt)==rec['truth']
                def split(_rgb,plane,frame,box):
                    assert box==(0,0,*z.shape)
                    bg=cv2.dilate((a==0).astype('f')*(1-plane),np.ones((17,17),'B'))
                    return plane,(a,plane,np.where(bg>0,1-bg,plane))
                partial=np.any((a>0)&(a<1))
                if renderer==1:
                    out=render_lens(original,d,s,refine=split if partial else None)
                else:
                    p=render(linear,d,(scene.focus,scene.focus),amount=1,alpha=a if partial else None)
                    out=to_u16(linear_to_srgb(p))
                pred=srgb_to_linear(out.astype('f')/65535)
                row=dict(case=name,variant=model,geometry=geometry,renderer=renderer,
                         input=rec['input'],prediction=rec['depth'],geometry_sha256=digest(d),
                         output=digest(out),depth_order=order(d,z),**stats(pred,gt,linear,z,scene,a))
                print(json.dumps(row,allow_nan=False),flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('folder',type=Path)
    run(**vars(parser.parse_args()))
