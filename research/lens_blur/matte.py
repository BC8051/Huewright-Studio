"""Finite-support radiance estimates and trimap refinement for a single object."""
import numpy as np

from .geometry import box, plane, upsample


def extend(values, known, radius):
    """Closest supported box estimate. No recursive extrapolation.

    Return a placeholder with zero confidence outside the search radius.
    Confidence is a support heuristic, never an inpainting probability.
    """
    if radius<1:
        raise ValueError('Positive radius required')
    if known.shape!=values.shape[:2]:
        raise ValueError('Unregistered evidence')
    valid=known.astype(bool)
    conf=valid.astype('f')
    result=values.copy()
    if valid.all() or not valid.any():
        return result,conf
    stack=np.dstack([values, np.ones_like(conf)])*valid[...,None]
    for r in sorted({1, min(3,radius), min(7,radius), min(15,radius),radius}):
        data=box(stack,r)
        support=data[...,-1]
        fill=(conf==0)&(support>1.e-6)
        if not fill.any():
            continue
        estimate=data[fill,:-1]/support[fill,None]
        result[fill]=estimate if result.ndim==3 else estimate[:,0]
        conf[fill]=np.sqrt(support[fill])/(1+r*.1)
    return result,conf


def separate(linear, alpha, radius=24):
    """Fit straight F and B under the exact observation I = aF+(1-a)B.

    Evidence from nearby pure pixels constrains the uncertain radiance.
    Preserve signed FP32 HDR. No gamut projection or division by tiny alpha.
    """
    a=plane(alpha)
    if linear.shape!=(*a.shape,3) or not np.isfinite(linear).all():
        raise ValueError('Expected finite registered RGB')
    def statistics(mask):
        moments,support=extend(np.dstack([linear,linear**2]),mask,radius)
        mean=moments[...,:3].copy()
        variance=np.maximum(moments[...,3:]-mean**2,0).mean(-1,keepdims=True)
        return mean,support,variance
    f,cf,var_f=statistics(a>=.995)
    b,cb,var_b=statistics(a<=.005)
    x=a[...,None]
    y=1-x
    # Less supported estimates absorb more of the residual. With no observations
    # both sides start at the measured color. The denominator is bounded below.
    vf=(var_f+.0002)/(.003+cf[...,None])**2
    vb=(var_b+.0002)/(.003+cb[...,None])**2
    residual=(linear-x*f-y*b)/(x*x*vf+y*y*vb)
    f+=x*vf*residual
    b+=y*vb*residual
    # If the observed channel has no signed values, reject estimates that
    # require negative light. Transfer the balance to the other contributor.
    nonnegative=linear.min(axis=(0,1))>=0
    mixed=(x>0)&(y>0)
    negative_f=mixed&nonnegative&(f<0)
    negative_b=mixed&nonnegative&(b<0)
    np.divide(linear,y,out=b,where=negative_f)
    np.divide(linear,x,out=f,where=negative_b)
    f[negative_f]=0
    b[negative_b]=0
    f[a==1]=linear[a==1]
    b[a==0]=linear[a==0]
    return f,b,cf,cb


def trimap_refine(linear, prior, trimap, radius=16):
    """Refine a registered opacity prior only inside a user/estimator trimap.

    Trimap codes 0/1/2 are background/unknown/foreground. A saliency map
    alone is insufficient. Color-line projection needs two supports and contrast.
    """
    if trimap.shape!=linear.shape[:2] or not np.isin(trimap,[0,1,2]).all():
        raise ValueError('Invalid trimap')
    a=upsample(prior,trimap.shape,edge=False)
    f,cf=extend(linear,trimap==2,radius)
    b,cb=extend(linear,trimap==0,radius)
    axis=f-b
    contrast=np.sum(axis*axis,axis=-1)
    t=np.clip(((linear-b)*axis).sum(-1)/np.maximum(contrast,1.e-7),0,1)
    err=((linear-b-axis*t[...,None])**2).sum(-1)
    weight=np.clip(4*np.minimum(cf,cb),0,1)*(contrast/(contrast+.01))*np.exp(-err/.012)
    a+=weight*(t-a)
    a[trimap==0]=0
    a[trimap==2]=1
    return np.clip(a,0,1).astype('f'),weight.astype('f')
