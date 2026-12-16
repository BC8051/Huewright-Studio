"""Renderer 2, explicit opt-in research entry. No Studio catalog or RAW imports."""
from dataclasses import dataclass

import numpy as np

from .geometry import box, plane
from .matte import extend, separate
from .optics import additional, pupil, virtual


@dataclass
class Layer:
    rgb: np.ndarray           # straight linear working-space RGB
    alpha: np.ndarray
    depth: np.ndarray         # relative disparity
    evidence: np.ndarray      # 1 observed, (0,1) local estimate, 0 unknown


def _cuts(z):
    """Conservative split only in empty depth bands. Never slice a smooth ramp."""
    values=np.flatnonzero(np.histogram(z,bins=256,range=(0,1))[0])
    gaps=np.diff(values)
    indices=np.flatnonzero(gaps>20)
    indices=indices[np.argsort(gaps[indices])[-3:]]
    return sorted((values[i]+values[i+1]+1)/512 for i in indices)


def reconstruct(image, z, alpha, reach):
    """Near-to-far estimates from one observed image, never oracle RGB."""
    if alpha is not None:
        a=plane(alpha)
        if a.shape!=z.shape:
            raise ValueError('Unregistered opacity')
        if a.max()>.005 and a.min()<.995:
            fg,bg,cf,cb=separate(image,a,max(reach,48))
            # Propagate only into missing support. Keep body relief and independent
            # people where the observed surface is valid.
            front,sf=extend(z,a>=.995,max(48,reach))
            # Mixed pixels can carry a foreground depth even at alpha 0.001.
            # Prefer unambiguous anchors whenever there is adequate coverage.
            open_background=a==0
            if open_background.mean()<.01:
                open_background=a<=.005
            rear,sb=extend(z,open_background,max(48,reach))
            missing=(a>0)&(a<1)&(sf>0)&(sb>0)&(z<front-.04)&(front>rear+.08)
            front=np.where((a>0)&~missing,z,front)
            # A measured closer object outside this matte must not be moved behind it.
            ordered=(sb>0)&(front>=rear)
            joint=(sf>0)&(sb>0)
            if joint.any() and np.mean(ordered[joint])>.65:
                # Preserve observed color under unsupported mixed pixels.
                uncertain=(a>0)&(a<1)&~ordered
                fg[uncertain]=bg[uncertain]=image[uncertain]
                front[uncertain]=rear[uncertain]=z[uncertain]
                # The surface depth still controls the inverse warp in empty
                # pixels. Use its median only outside supported geometry.
                front[(sf==0)&(a==0)]=np.median(front[sf>0])
                rear[sb==0]=np.median(rear[sb>0])
                bg,hidden=extend(bg,a<.995,reach)
                return [Layer(fg,a,front,cf),Layer(bg,np.ones_like(a),rear,np.minimum(cb,hidden))]
    cuts=_cuts(z)
    if not cuts:
        return [Layer(image,np.ones_like(z),z,np.ones_like(z))]
    labels=np.searchsorted(cuts,z)
    layers=[]
    for i in reversed(range(len(cuts)+1)):
        visible=labels==i
        behind=labels>i
        # Presence through a nearer occluder is unknown. Use only bounded
        # local support. For a missing middle surface prefer the visible rear.
        rgba,conf=extend(np.dstack([image,z]),visible,reach)
        continuation=behind&(conf>0)
        coverage=(visible|continuation).astype('f')
        if i==0:
            coverage.fill(1)
        depth=rgba[...,3]
        depth[conf==0]=np.median(z[visible])
        layers.append(Layer(rgba[...,:3],coverage,depth,conf))
    return layers


def _rays(radii, points, weights):
    """Coalesce identical discrete mappings without losing inter-layer correlation."""
    if all(np.ptp(r)<1.e-5 for r in radii):
        shifts=np.rint(points[:,None,:]*np.array([r[0,0] for r in radii])[None,:,None])
        rays,idx=np.unique(shifts.astype(np.int32),axis=0,return_inverse=True)
        return True,rays,np.bincount(idx.ravel(),weights)
    return False,points,weights


def integrate(layers, radii, points, weights, *, tile=512, progress=None, diagnostic=False, source=None, continuous=False):
    """Share a pupil sample across all layers. Filter transmittance before summation.

    Square-pixel lookup. Two source radius updates for smooth non-constant sheets.
    Exact shift grouping is restricted to constant-depth sheets.
    """
    if not layers or len(layers)!=len(radii) or tile<1:
        raise ValueError('Invalid layer request')
    h,w=layers[0].alpha.shape
    fixed,rays,masses=_rays(radii,points,weights)
    # Solve for the source on smooth disparity sheets before rounding the
    # address. Discontinuities retain the original visibility iteration.
    gradients = None
    if continuous and not fixed and min(h,w)>1:
        candidate = [np.gradient(r) for r in radii]
        if all(max(float(abs(g).max()) for g in pair) < .25 for pair in candidate):
            gradients = candidate
    out=np.empty((h,w,3),'f')
    vis=np.zeros((len(layers),h,w),'f') if diagnostic else None
    reliability=np.zeros((h,w),'f') if diagnostic else None
    # Planar shifts use cheap contiguous slices, with replicate camera borders.
    if fixed:
        pad=int(abs(rays).max())
        packed=[np.pad(np.dstack([s.rgb,s.alpha,s.evidence]),
                       ((pad,pad),(pad,pad),(0,0)),mode='edge') for s in layers]
    done=0
    count=((h+tile-1)//tile)*((w+tile-1)//tile)*len(rays)
    for top in range(0,h,tile):
        for left in range(0,w,tile):
            y1,x1=min(h,top+tile),min(w,left+tile)
            region=np.s_[top:y1,left:x1]
            result=out[region]
            result.fill(0)
            y,x=np.ogrid[top:y1,left:x1]
            trans=np.empty(result.shape[:2],'f')
            moved=np.zeros(trans.shape,bool)
            for k,(ray,mass) in enumerate(zip(rays,masses)):
                if progress and k%16==0:
                    progress(done,count)
                trans.fill(mass)
                for i,s in enumerate(layers):
                    if fixed:
                        dx,dy=ray[i]
                        row,col=pad+top-dy,pad+left-dx
                        src=packed[i][row:row+y1-top,col:col+x1-left]
                        rgb,a,evidence=src[...,:3],src[...,3],src[...,4]
                    else:
                        dx,dy=map(float,ray)
                        r=radii[i][region]
                        steps=3
                        if gradients is not None:
                            gy,gx=gradients[i]
                            factor=1+dx*gx[region]+dy*gy[region]
                            # Avoid folds for unusual squeezed pupils.
                            if factor.min()>.3:
                                r=r/factor
                                steps=1
                        for step in range(steps):
                            xi=np.clip(x-np.rint(dx*r).astype(np.int32),0,w-1)
                            yi=np.clip(y-np.rint(dy*r).astype(np.int32),0,h-1)
                            if step+1<steps:
                                r=radii[i][yi,xi]
                        rgb=s.rgb[yi,xi]
                        a=s.alpha[yi,xi]
                        evidence=s.evidence[yi,xi] if diagnostic else None
                    contribution=trans*a
                    if source is not None:
                        if not fixed:
                            moved |= (contribution>0)&((xi!=x)|(yi!=y))
                        elif dx or dy:
                            moved |= contribution>0
                    result+=contribution[...,None]*rgb
                    if diagnostic:
                        vis[i][region]+=contribution
                        reliability[region]+=contribution*evidence
                    trans-=contribution
                done+=1
            if source is not None:
                np.copyto(result,source[region],where=(~moved)[...,None])
    if progress:
        progress(done,count)
    return out,vis,reliability


def render(linear, depth, interval, *, amount=.32, alpha=None, samples=512, shape='circle',
           near=1., far=1., shoulder=0., measured=None, debug=None, progress=None,
           tile=512, blades=0, rotation=0., spherical=0., squeeze=1., lens=None, metric_m=None,
           visible_surface=None, continuous=False, boost=0.):
    """Opt-in CPU reference. Identity before any analysis. No gamma, tone map or clipping."""
    if amount==0:
        return linear
    if (linear.dtype!=np.float32 or linear.ndim!=3 or linear.shape[2]!=3
            or not np.isfinite(linear).all()):
        raise ValueError('Expected finite FP32 linear RGB')
    z=plane(depth)
    if z.shape!=linear.shape[:2]:
        raise ValueError('Unregistered depth')
    if lens is not None or metric_m is not None:
        if lens is None or metric_m is None or amount!=1 or alpha is not None:
            raise ValueError('Metric mode requires measured lens, depth and unit strength')
        metric=plane(metric_m,bounded=False)
        if metric.shape!=z.shape:
            raise ValueError('Metric grid mismatch')
        # With metric geometry the relative scale must come from those same samples.
        inv=1/metric.astype('d') if metric.min()>0 else None
        if inv is None:
            raise ValueError('Invalid metric depth')
        span=np.ptp(inv)
        z=((inv-inv.min())/span if span else inv*0).astype('f')
        def radius(d):
            return lens.radius(1/(d*float(span)+float(inv.min())))
    else:
        def radius(d):
            return virtual(d,interval,max(z.shape),amount,near=near,far=far,shoulder=shoulder)
    if not np.any(radius(z)):
        return linear
    points,weights=pupil(samples,shape,blades,rotation,spherical,squeeze)
    max_radius=float(np.abs(radius(z)).max())*max(1,squeeze)
    reach=max(2,min(64,int(np.ceil(2*max_radius))+1))
    if visible_surface is not None:
        visible_surface=np.asarray(visible_surface)
        if (alpha is None or visible_surface.shape!=z.shape or visible_surface.dtype!=np.bool_
                or plane(alpha).shape!=z.shape or np.any(plane(alpha)[visible_surface]>.02)):
            raise ValueError('Require registered visible non-portrait samples')
    layers=reconstruct(linear,z,alpha,reach)
    radii=[radius(s.depth) for s in layers]
    planar_baseline=None
    if visible_surface is not None and visible_surface.any() and len(layers)==2:
        # The measured second surface can be a prop at portrait distance.
        # Don't propagate it underneath the person or modify alpha.
        if all(np.ptp(r)<1.e-5 for r in radii):
            planar_baseline=radii.copy()
        layers[-1].depth[visible_surface]=z[visible_surface]
        radii[-1]=radius(layers[-1].depth)
    if measured is not None:
        if len(layers)>1:
            raise ValueError('A measured PSF must be assigned to a single surface')
        radii=[additional(radii[0],*measured)]
    if not any(np.any(r) for r in radii):
        return linear
    if not np.isfinite(boost) or not 0<=boost<=1:
        raise ValueError('Invalid highlight boost')
    if boost:
        for layer, r in zip(layers, radii):
            # Detect isolated sources only in visible radiance. Keep the
            # chromaticity and leave diffuse whites and in-focus light alone.
            peak=layer.rgb.max(axis=2)
            support=layer.evidence*layer.alpha
            surround=box(peak*support,6)/np.maximum(box(support,6),1.e-6)
            bright=np.clip((peak-.68)*4,0,1)
            isolated=np.clip((peak-surround-.48)*3.2,0,1)
            gain=boost*8*bright*isolated*np.minimum(1,abs(r)/3)*support
            layer.rgb=layer.rgb*(1+gain[...,None])
    planar=all(np.ptp(r)<1.e-5 for r in radii)
    if planar:
        # Repeated offsets are cheap after grouping. Keep enough pupil samples
        # per illuminated pixel as spot size grows.
        density=min(16384,int(np.ceil(32*np.pi*max_radius**2)))
        if density>samples:
            points,weights=pupil(density,shape,blades,rotation,spherical,squeeze)
    if max_radius>max(z.shape):
        raise ValueError('Physical footprint exceeds reference frame limit')
    out,vis,confidence=integrate(layers,radii,points,weights,tile=tile,progress=progress,
                                 diagnostic=debug is not None,source=linear,continuous=continuous)
    if planar_baseline is not None and not planar:
        # A local intervention must not change global quadrature density or
        # reduction order elsewhere. Replay the cheap grouped pass when needed.
        count=min(16384,max(samples,int(np.ceil(32*np.pi*max_radius**2))))
        xy,w=pupil(count,shape,blades,rotation,spherical,squeeze)
        original,coverage,conf=integrate(layers,planar_baseline,xy,w,tile=tile,
                                        diagnostic=debug is not None,source=linear,continuous=continuous)
        outside=box(visible_surface.astype('f'),int(np.ceil(max_radius))+1)<1.e-9
        out[outside]=original[outside]
        if debug is not None:
            vis[:,outside]=coverage[:,outside]
            confidence[outside]=conf[outside]
    if debug is not None:
        debug.update(visibility=vis,hidden_confidence=confidence,
                     layer_rgb=np.stack([s.rgb for s in layers]),
                     layer_alpha=np.stack([s.alpha for s in layers]),
                     layer_depth=np.stack([s.depth for s in layers]),
                     layer_evidence=np.stack([s.evidence for s in layers]),
                     layer_signed_radius=np.stack(radii))
    # Sharp pixels stay bit-identical unless a defocused emitter can reach them.
    if len(layers)==1:
        out[radii[0]==0]=linear[radii[0]==0]
    else:
        top=(layers[0].alpha==1)&(radii[0]==0)
        out[top]=linear[top]
    return out
