"""Closed-form circular PSF for a spatially invariant surface only."""
from functools import lru_cache
from math import ceil

import numpy as np


@lru_cache(maxsize=32)
def circle(radius):
    """Area integrals of the centered disk over unit pixel squares."""
    if not 0<=radius<=1024:
        raise ValueError('Out-of-range circular footprint')
    if radius<=.5:
        result=np.ones((1,1),'f')
    else:
        r=radius
        n=ceil(r-.5)
        edges=np.arange(-n,n+2,dtype='d')-.5
        p=np.minimum(abs(edges),r)
        x,y=p[None,:],p[:,None]
        def primitive(t):
            return .5*(t*np.sqrt(np.maximum(r*r-t*t,0))+r*r*np.arcsin(np.clip(t/r,0,1)))
        cut=np.minimum(x,np.sqrt(np.maximum(r*r-y*y,0)))
        area=cut*y+primitive(x)-primitive(cut)
        area*=np.sign(edges[None,:])*np.sign(edges[:,None])
        kernel=np.maximum(0,np.diff(np.diff(area,axis=1),axis=0))
        kernel=(kernel+kernel.T+kernel[::-1,::-1]+kernel.T[::-1,::-1])*.25
        result=(kernel/kernel.sum()).astype('f')
    result.setflags(write=False)
    return result


def convolve(image,radius,*,tile=768,progress=None):
    """Overlap-save with globally registered halos. Temporary memory scales by tile."""
    if tile<1 or image.dtype!=np.float32 or image.ndim!=3:
        raise ValueError('Expected tiled linear FP32 input')
    kernel=circle(float(radius))
    pad=kernel.shape[0]//2
    if not pad:
        return image
    h,w=image.shape[:2]
    # Smooth FFT lengths reduce work on awkward camera resolutions.
    ny,nx=(32*ceil((min(d,tile)+2*pad)/32) for d in (h,w))
    spectrum=np.fft.rfft2(kernel,s=(ny,nx),axes=(0,1))
    output=np.empty_like(image)
    count=ceil(h/tile)*ceil(w/tile)
    done=0
    for y in range(0,h,tile):
        for x in range(0,w,tile):
            if progress:
                progress(done,count)
            bottom,right=min(h,y+tile),min(w,x+tile)
            patch=image[max(0,y-pad):bottom+pad,max(0,x-pad):right+pad]
            borders=((max(0,pad-y),max(0,bottom+pad-h)),
                     (max(0,pad-x),max(0,right+pad-w)),(0,0))
            if any(a or b for a,b in borders):
                patch=np.pad(patch,borders,mode='edge')
            for k in range(image.shape[2]):
                buffer=np.fft.rfft2(patch[...,k],s=(ny,nx),axes=(0,1))
                buffer*=spectrum
                filtered=np.fft.irfft2(buffer,s=(ny,nx),axes=(0,1))
                output[y:bottom,x:right,k]=filtered[2*pad:2*pad+bottom-y,2*pad:2*pad+right-x]
            done+=1
    if progress:
        progress(done,count)
    return output


def one_defocused(layers,radii,*,tile=768,progress=None):
    """Analytic reduction when all but ONE circular constant sheet are sharp.

    The product of two varying coverages cannot be reduced this way.
    Reject the unsupported case so the caller can select the full integrator.
    """
    if len(layers)!=len(radii) or any(np.ptp(r)>1.e-5 for r in radii):
        raise ValueError('Require constant sheets')
    moving=[i for i,r in enumerate(radii) if np.max(abs(r))>1.e-5]
    if len(moving)!=1:
        raise ValueError('Require exactly one blurred surface')
    k=moving[0]
    radius=abs(float(radii[k].flat[0]))
    result=None
    for i in reversed(range(len(layers))):
        s=layers[i]
        if result is None:
            if not np.all(s.alpha==1):
                raise ValueError('No complete background')
            result=convolve(s.rgb,radius,tile=tile,progress=progress) if k==i else s.rgb
        elif k==i:
            a=s.alpha[...,None]
            m=convolve(np.dstack([s.rgb*a,a]),radius,tile=tile,progress=progress)
            result=np.where(m[...,3:]<=2.e-6,result,m[...,:3]+(1-m[...,3:])*result)
        else:
            result=s.rgb*s.alpha[...,None]+(1-s.alpha[...,None])*result
    return result
