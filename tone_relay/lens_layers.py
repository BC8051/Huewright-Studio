"""Bounded two-surface approximation for independently moving portrait edges."""
import math

import numpy as np

from .lens_detail import _mean


def pair(rgb, opacity, front, rear):
    """Solve straight radiance using pure neighbors and weighted residuals.

    Alpha is coverage, never a saliency score. Do not extend a portrait through
    a nearer object. Keep the mixed observation on both sides if unsupported.
    """
    fg = opacity >= .99999
    bg = opacity <= .00001
    a = np.where(fg, 1., np.where(bg, 0., opacity)).astype('f')
    estimates = []
    for valid, radius in ((fg,front), (bg,rear)):
        measured = np.dstack([rgb, radius, rgb**2])
        layer = measured.copy()
        confidence = valid.astype('f')
        for scale in (2, 7, 16, 32):
            mean, weight = _mean(measured, valid, scale)
            take = (confidence==0) & (weight>.001)
            layer[take] = mean[take]
            confidence[take] = np.sqrt(weight[take])/(1+.1*scale)
        variance = np.maximum(layer[...,4:]-layer[...,:3]**2,0).mean(-1)
        estimates.append((layer[..., :3].copy(), layer[..., 3], confidence, variance))
    (f, fr, cf, vf), (b, br, cb, vb) = estimates
    mixed = ~(fg | bg)
    good = mixed & (cb>0) & (fr>=br)
    x = a[good, None]
    y = 1-x
    # If the foreground is nearly opaque give it the larger share of error.
    # Missing or sparse evidence should carry more uncertainty.
    df = (.0002+vf[good,None])/(.003+cf[good,None])**2
    db = (.0002+vb[good,None])/(.003+cb[good,None])**2
    residual = (rgb[good]-x*f[good]-y*b[good])/(x*x*df+y*y*db)
    premul = np.clip(x*(f[good]+x*df*residual),0,rgb[good])
    f[good] = premul/x
    b[good] = (rgb[good]-premul)/y
    unknown = mixed & ~good
    f[unknown] = b[unknown] = rgb[unknown]
    fr[unknown] = front[unknown]
    br[unknown] = rear[unknown]
    # Measured near-opaque surfaces retain relief and user corrections.
    observed = good & (front >= rear) & (front >= fr-.35)
    fr[observed] = front[observed]
    return a, f, b, fr, br


def layered(rgb, opacity, front, rear, settings, frame, origin, *, explicit=False):
    """Normalized foreground scatter over a locally supported backing sheet."""
    from .bokeh_renderer import _filter_layer, _radiance, composite, nodes_for

    a, fg, bg, fr, br = pair(rgb, opacity, front, rear)
    if explicit:
        # Color can be estimated from neighbors, but do not smooth the
        # registered depths across a correction or a painted focus boundary.
        fr, br = front, rear
    under = composite(bg, br, settings, frame, origin)
    premul = a[...,None]*_radiance(fg, fr, settings.boost)
    radius = abs(fr)
    # Keep unsupported background samples out of the active pupil range.
    limit = float(radius[a>0].max(initial=0))
    if limit <= .5:
        return premul + (1-a[...,None])*under
    nodes = nodes_for(limit, False, True)
    acc = np.zeros((*a.shape,5), 'f')
    for i, node in enumerate(nodes):
        left = nodes[i-1] if i else -1
        right = nodes[i+1] if i+1 < len(nodes) else node+1
        mass = np.clip(np.minimum((radius-left)/(node-left),(right-radius)/(right-node)),0,1)
        if not mass.any():
            continue
        values = np.dstack([premul,a,np.ones_like(a)])*mass[...,None]
        if node:
            values = _filter_layer(values, node, settings, frame, origin, False)
        acc += values
    density = np.maximum(acc[...,4],1.e-6)
    coverage = np.clip(acc[...,3]/density,0,1)
    out = acc[...,:3]/np.maximum(acc[...,3:4],1.e-6)*coverage[...,None]+under*(1-coverage[...,None])
    locked = (a==1)&(fr==0)
    out[locked] = rgb[locked]
    return np.maximum(out,0)


def refine_coverage(base, rgb, opacity, front, rear, settings, frame, origin, corrected=None):
    """Feather only within reach of ordered, translucent source pixels."""
    import cv2
    witness = (opacity > .001) & (opacity < .999) & (front-rear > .5)
    if not witness.any():
        return base
    # Do not invert nearer, nonportrait foreground crossing the matte.
    influence = min(32, max(2, int(np.ceil(.023*max(frame)*settings.amount))))
    distance = cv2.distanceTransform((~witness).astype('B'),cv2.DIST_C,3)
    weight = np.clip(1-distance/(influence+1),0,1)
    # A broad translucent region can lose the second depth in its interior.
    # It still needs two emitters when surrounded by ordered mixed samples.
    middle = (opacity>.01) & (opacity<.99) & (front>=rear)
    weight[middle] = np.maximum(weight[middle], np.clip((32-distance[middle])/5, 0, 1))
    if corrected is not None and corrected.any():
        brush_dist = cv2.distanceTransform((~corrected).astype('B'),cv2.DIST_C,3)
        weight *= np.clip((brush_dist-influence)/3,0,1)
    weight[(opacity<.001)&(rear>0)] = 0
    weight[(opacity>=.999)&(front==0)] = 0
    # Weak alpha residue on a focused object must not borrow defocused
    # radiance from an unrelated mixed edge. Preserve the base (which
    # already accounts for legitimate nearer occlusion) at both extremes.
    coplanar = (front == 0) & (rear == 0)
    # Do allow a genuinely defocused foreground to spill onto sharp
    # background. Bound this test by the local reach of the added pass.
    near = np.where(opacity>.025, front, 0).astype('f')
    if near.max()>.5:
        coplanar &= cv2.dilate(near, np.ones((2*influence+1,)*2,'B')) <= .5
    purity = np.minimum(opacity[coplanar], 1-opacity[coplanar])
    weight[coplanar] *= np.clip((purity-.025)/.05, 0, 1)
    x,y,w,h = cv2.boundingRect((weight>0).astype('B'))
    if not w:
        return base
    # Bound the second pass to the visible transition plus both full PSF
    # supports, the color search and the highlight detector. Align to the
    # same reduction grid used by render_lens, including cropped edge tiles.
    from .bokeh_renderer import nodes_for
    limit = nodes_for(.023*max(frame)*settings.amount, False, True)[-1]
    step = 2 ** max(0, int(math.log2(max(1.,limit/8))))
    pad = 40 + 2*math.ceil(limit) + 6*step
    top, left = max(0,y-pad)//step*step, max(0,x-pad)//step*step
    roi = np.s_[top:math.ceil((y+h+pad)/step)*step, left:math.ceil((x+w+pad)/step)*step]
    proposed = layered(rgb[roi], opacity[roi], front[roi], rear[roi], settings,
                       frame, (origin[0]+top,origin[1]+left))
    result = base.copy()
    result[roi] += (proposed-base[roi])*weight[roi][...,None]
    return result
