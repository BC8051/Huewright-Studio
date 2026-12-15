"""Registered relative inverse depth. Larger is closer. Never derive geometry from RGB alone."""
import numpy as np


def plane(a, *, bounded=True):
    z = np.asarray(a, dtype=np.float32)
    if z.ndim != 2 or not z.size or not np.isfinite(z).all():
        raise ValueError('Expected a finite 2D plane')
    if bounded and (z.min()<0 or z.max()>1):
        raise ValueError('Expected [0,1]')
    return z


def box(x, r):
    """Replicated boundary, accumulator precision independent of image area."""
    if not r:
        return x
    for axis in (0,1):
        pad = [(0,0)]*x.ndim
        pad[axis] = (r+1,r)
        sums = np.cumsum(np.pad(x,pad,mode='edge'),axis=axis,dtype=np.float64)
        k = 2*r+1
        x = ((sums.swapaxes(0,axis)[k:] - sums.swapaxes(0,axis)[:-k]) / k).swapaxes(0,axis)
    return x.astype('f')


def upsample(source, shape, *, edge=True):
    """Pixel centers, bilinear on planes, reject interpolation across depth jumps."""
    z = plane(source)
    if z.shape==tuple(shape):
        return z.copy()
    def axis(n, m):
        p = np.clip((np.arange(m,dtype='f')+.5)*(n/m)-.5,0,n-1)
        lower = p.astype(int)
        return lower,np.minimum(lower+1,n-1),p-lower.astype('f'),np.rint(p).astype(int)
    yi,yj,yf,yn = axis(z.shape[0],shape[0])
    xi,xj,xf,xn = axis(z.shape[1],shape[1])
    seed = z[np.ix_(yn,xn)]
    value, norm = np.zeros_like(seed),np.zeros_like(seed)
    for y,wy in ((yi,1-yf),(yj,yf)):
        for x,wx in ((xi,1-xf),(xj,xf)):
            sample = z[np.ix_(y,x)]
            w = wy[:,None]*wx
            if edge:
                # Preserve low-curvature regions. Discontinuities require depth evidence.
                w *= 1/(1+(abs(sample-seed)/.085)**6)
            value += sample*w
            norm += w
    return np.clip(value/norm,0,1)


def align(local, global_z, valid=None):
    """Robust positive affine calibration on registered overlap only."""
    x,y = plane(local,bounded=False),plane(global_z)
    if x.shape!=y.shape:
        raise ValueError('Unregistered map')
    good = np.ones(x.shape,bool) if valid is None else np.asarray(valid,bool)
    if good.shape!=x.shape or good.sum()<16:
        raise ValueError('Insufficient correspondences')
    a,b = x[good].astype('d'),y[good].astype('d')
    if a.std()<1.e-5 or b.std()<1.e-5:
        raise ValueError('Ambiguous scale')
    weights=np.ones_like(a)
    for _ in range(5):
        ax,by = np.average(a,weights=weights),np.average(b,weights=weights)
        scale = np.sum(weights*(a-ax)*(b-by))/max(1.e-12,np.sum(weights*(a-ax)**2))
        offset = by-scale*ax
        weights = np.minimum(1.,.025/np.maximum(abs(a*scale+offset-b),1.e-7))
    if scale<=0 or np.median(abs(a*scale+offset-b))>.1:
        raise ValueError('Unreliable depth calibration')
    return np.clip(x*float(scale)+float(offset),0,1).astype('f')


def refine(raw, shape, *, local=None, device_m=None, registered=False, geometry_changed=False):
    """Smooth small errors on locally coherent surfaces, keep real depth jumps.

    Local crops must already be placed on the output frame. Device measurements
    are positive optical-axis metres. Zero and NaN are holes, never a far plane.
    """
    z=plane(raw)
    if len(shape)!=2 or min(shape)<1:
        raise ValueError('Invalid target')
    if (local is not None or device_m is not None) and (not registered or geometry_changed):
        raise ValueError('Require new registration after geometry changes')
    confidence=np.ones_like(z)
    # On an affine interior each symmetric pair averages to its central value.
    for r in (1,3):
        p=np.pad(z,r,mode='reflect')
        acc=z.copy()
        den=np.ones_like(z)
        h,w=z.shape
        for dy,dx in ((0,r),(r,0),(r,r),(r,-r)):
            a=p[r+dy:r+dy+h,r+dx:r+dx+w]
            b=p[r-dy:r-dy+h,r-dx:r-dx+w]
            err=np.maximum(abs(a-z),abs(b-z))
            weight=1/(1+(err/(.035+.008*r))**4)
            # At a crop boundary discard incomplete symmetric pairs.
            if dy:
                weight[:abs(dy)]=weight[-abs(dy):]=0
            if dx:
                weight[:,:abs(dx)]=weight[:,-abs(dx):]=0
            acc+=weight*.5*(a+b)
            den+=weight
        z=np.clip(acc/den,0,1)
        confidence=np.minimum(confidence,den*.2)
    base=upsample(z,shape)
    conf=upsample(confidence,shape,edge=False)
    for data,is_device in ((local,False),(device_m,True)):
        if data is None:
            continue
        data=np.asarray(data,dtype='f')
        if data.shape!=base.shape:
            raise ValueError('Unregistered grid')
        valid=np.isfinite(data)
        if is_device:
            valid &= data>0
            data=np.divide(1.,data,out=np.zeros_like(base),where=valid)
        corrected=align(np.where(valid,data,0),base,valid)
        agree=np.exp(-((corrected-base)/.095)**2)*valid
        base += (.85 if is_device else .65)*agree*(corrected-base)
        conf = np.where(valid, .5*conf+.5*agree, conf)
    return base.astype('f'),np.clip(conf,0,1).astype('f')


def other_surface(depth, confidence, subject, opacity, prior):
    """Depth anchors for opaque props that the portrait matte excludes.

    Semantic support is a veto, never a coverage. This test is independent
    of the selected focus plane. Do not use for transparent materials.
    """
    z,c,s,a,p=map(plane,(depth,confidence,subject,opacity,prior))
    if any(m.shape!=z.shape for m in (c,s,a,p)):
        raise ValueError('Unregistered surface evidence')
    stable=(abs(z-box(z,1))<.045)&(c>.35)
    return stable&(s>.97)&(a>0)&(a<=.02)&(p<=.02)
