"""Replay a registered development crop without re-running any network."""
import argparse
import json
from pathlib import Path

import cv2
import numpy as np
import tifffile

from tone_relay.color import srgb_to_linear, linear_to_srgb, to_u16
from .baseline import digest
from .engine import render
from .geometry import other_surface, upsample
from .photos import write

# Coordinates are [left, top, right, bottom) on the fixed 512-long-side proxy.
# Manually inspected, specific to this development input. Not a hold-out score.
WINDOWS={'staff':(248,194,262,222),'background':(18,200,68,240),
         'face':(176,179,194,195),'antler':(198,158,220,174)}
WHITE='f03beeda0e999fb7316934f4bf576295bd81652221d6f6466c43d3b749705c7e'


def compare(folder, destination):
    cv2.setNumThreads(1)
    rec=json.loads((folder/'record.json').read_text())
    data=np.load(folder/'analysis.npz')
    image,r1,old=[tifffile.imread(folder/(k+'.tif')) for k in ('input','r1','r2')]
    if any(digest(x)!=rec[k] for x,k in zip((image,r1,old),('input','r1','r2'))):
        raise ValueError('Unmatched input or rendering')
    z,a=data['refined'],data['alpha_candidate']
    if not rec['portrait_alpha']:
        return
    subject=cv2.resize(data['birefnet'],z.shape[::-1])
    keep=other_surface(z,data['confidence'],subject,a,upsample(data['modnet'],z.shape,edge=False))
    linear=srgb_to_linear(image.astype('f')/65535)
    detail={}
    out=render(linear,z,rec['focus'],alpha=a,samples=rec['samples'],amount=rec['amount'],
               visible_surface=keep,debug=detail)
    new=to_u16(linear_to_srgb(out))
    if not keep.any():
        np.testing.assert_array_equal(old,new)
    destination.mkdir(parents=True,exist_ok=False)
    write(destination,'candidate',new)
    np.savez_compressed(destination/'support.npz',support=keep,
                        rear=detail['layer_depth'][-1],visibility=detail['visibility'])
    changed=(old!=new).any(-1)
    far=cv2.dilate(keep.astype('B'),np.ones((35,35),'B'))==0
    result=dict(scene=rec['scene'],input=rec['input'],original_r2=rec['r2'],candidate=digest(new),
                anchors=int(keep.sum()),different=int(changed.sum()),
                changed_outside_17px=int((changed&far).sum()))
    if rec['input']==WHITE:
        for tag,(x,y,r,b) in WINDOWS.items():
            box=np.s_[y:b,x:r]
            result[tag]=dict(xyxy=[x,y,r,b],anchors=int(keep[box].sum()),
                             changed=int(changed[box].sum()))
            for key,target in (('r1',r1),('r2',old),('candidate',new)):
                delta=abs(target[box].astype('i')-image[box])
                result[tag][key+'_input_mae_u16']=float(delta.mean())
            result[tag]['candidate_old_mae_u16']=float(abs(new[box].astype('i')-old[box]).mean())
        crop=np.s_[88:280,84:276]
        write(destination,'review',np.hstack([x[crop] for x in (image,r1,old,new)]))
    return result


if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('photos',type=Path)
    p.add_argument('output',type=Path)
    args=p.parse_args()
    for f in sorted(args.photos.glob('*/record.json')):
        result=compare(f.parent,args.output/f.parent.name)
        if result:
            print(json.dumps(result,allow_nan=False),flush=True)
