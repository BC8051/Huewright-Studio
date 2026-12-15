"""Research-only, connected opaque accessories. Does not relabel disjoint objects."""
import argparse
import json
from pathlib import Path

import cv2
import numpy as np
import tifffile

from tone_relay.color import linear_to_srgb, srgb_to_linear, to_u16
from .baseline import digest
from .engine import render
from .geometry import plane, upsample
from .matte import extend
from .photos import write
from .optics import virtual


def attach(image,z,a,prior,saliency):
    """Construct a narrow trimap with geometric and topological evidence.

    The saliency prior restricts the search. Color-line projection estimates
    partial support. Never use the requested focus interval to change geometry.
    """
    z,a,p,s=map(plane,(z,a,prior,saliency))
    if any(m.shape!=image.shape[:2] for m in (z,a,p,s)):
        raise ValueError('Unregistered accessory data')
    k=np.ones((3,3),'B')
    n,labels,stats,_=cv2.connectedComponentsWithStats((s>.6).astype('B'))
    core=(p>.96)&(a>.95)&(s>.98)
    inside=cv2.erode(s,k)>.98
    stable=(cv2.dilate(z,k)-cv2.erode(z,k))<.08
    seeds=np.zeros(z.shape,bool)
    for i in np.flatnonzero(stats[1:,4]>=64)+1:
        comp=labels==i
        person=comp&core
        if person.sum()<max(32,stats[i,4]*.15):
            continue
        lo,hi=np.percentile(z[person],[5,95])
        # A very broad range may contain several people at different distances.
        if hi-lo>.33:
            continue
        seeds |= comp&inside&stable&(p<.02)&(a<.08)&(z>lo-.045)&(z<hi+.045)
    if not seeds.any():
        return z.copy(),a.copy(),seeds
    # Exclude bright unrelated background and isolated high saliency regions.
    near=cv2.dilate(seeds.astype('B'),np.ones((9,9),'B'))>0
    band=near&(s>.08)&(p<.02)&(a<.12)&~seeds
    fg,cf=extend(np.dstack([image,z]),seeds,7)
    bg,cb=extend(image,(s<.02)&(a<.02),7)
    axis=fg[...,:3]-bg
    contrast=(axis*axis).sum(-1)
    ratio=np.clip(((image-bg)*axis).sum(-1)/np.maximum(contrast,1.e-6),0,1)
    error=((image-bg-ratio[...,None]*axis)**2).mean(-1)
    use=band&(cf>.04)&(cb>.04)&(contrast>.008)&(error<.008)
    opacity=np.where(seeds,1.,np.where(use,np.maximum(ratio,a),a)).astype('f')
    # Only mixed boundary pixels may borrow a depth, never the measured interior.
    d=np.where(use&(opacity>a)&(z<fg[...,3]-.05),fg[...,3],z)
    return d,opacity,seeds


def restrict(old,proposal,changed,radius):
    """Bound the correction to pixels whose rays could encounter changed samples."""
    if not changed.any():
        return old
    distance=cv2.distanceTransform((~changed).astype('B'),cv2.DIST_C,3)
    return np.where((distance<=np.ceil(radius))[...,None],proposal,old)


def run(folder,destination,unbounded=False):
    cv2.setNumThreads(1)
    rec=json.loads((folder/'record.json').read_text())
    if not rec['portrait_alpha']:
        return
    data=np.load(folder/'analysis.npz')
    image,r1,old=[tifffile.imread(folder/(k+'.tif')) for k in ('input','r1','r2')]
    if any(digest(x)!=rec[k] for x,k in zip((image,r1,old),('input','r1','r2'))):
        raise ValueError('Frozen inputs changed')
    z,a=data['refined'],data['alpha_candidate']
    linear=srgb_to_linear(image.astype('f')/65535)
    subject=cv2.resize(data['birefnet'],z.shape[::-1])
    d,opacity,seeds=attach(linear,z,a,upsample(data['modnet'],z.shape,edge=False),subject)
    new=old
    if seeds.any():
        out=render(linear,d,rec['focus'],alpha=opacity,samples=rec['samples'],amount=rec['amount'])
        new=to_u16(linear_to_srgb(out))
        if not unbounded:
            radius=max(float(abs(virtual(x,rec['focus'],max(z.shape),rec['amount'])).max())
                       for x in (z,d))
            new=restrict(old,new,(d!=z)|(opacity!=a),radius)
    destination.mkdir(parents=True,exist_ok=False)
    write(destination,'candidate',new)
    np.savez_compressed(destination/'support.npz',seeds=seeds,depth=d,alpha=opacity)
    changed=(old!=new).any(-1)
    far=cv2.dilate(seeds.astype('B'),np.ones((49,49),'B'))==0
    row=dict(scene=rec['scene'],input=rec['input'],original_r2=rec['r2'],candidate=digest(new),
             seeds=int(seeds.sum()),different=int(changed.sum()),outside_24=int((changed&far).sum()))
    if rec['scene']=='white':
        from .accessory import WINDOWS
        h,w=z.shape
        for name,coords in WINDOWS.items():
            l,t,r,b=map(round,np.array(coords)*[w/384,h/512,w/384,h/512])
            roi=np.s_[t:b,l:r]
            row[name]=dict(xyxy=[l,t,r,b],seeds=int(seeds[roi].sum()),
                           changed=int(changed[roi].sum()))
            for title,target in [('r1',r1),('r2',old),('candidate',new)]:
                row[name][title+'_input_mae_u16']=float(abs(target[roi].astype('i')-image[roi]).mean())
    print(json.dumps(row,allow_nan=False),flush=True)


if __name__=='__main__':
    cli=argparse.ArgumentParser()
    cli.add_argument('source',type=Path)
    cli.add_argument('out',type=Path)
    cli.add_argument('--unbounded',action='store_true',help='Reproduce rejected diagnostic')
    args=cli.parse_args()
    for p in sorted(args.source.glob('*/record.json')):
        run(p.parent,args.out/p.parent.name,args.unbounded)
