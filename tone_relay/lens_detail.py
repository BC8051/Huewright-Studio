"""Local portrait support on the registered analysis grid. No focus-dependent labels."""
import cv2
import numpy as np


def _mean(value, mask, radius):
    side = (2*radius+1,)*2
    support = cv2.blur(mask.astype('f'), side)
    m = mask[..., None] if value.ndim == 3 else mask
    denominator = np.maximum(support, 1.e-6)
    if value.ndim == 3:
        denominator = denominator[..., None]
    return cv2.blur(value*m, side)/denominator, support


def portrait_detail(linear, depth, opacity, semantic):
    """Use connected depth witnesses to add opaque props to a portrait prior.

    The saliency score gates candidates. It is never used directly as alpha.
    Small isolated objects and mixed transparency do not qualify as anchors.
    """
    z, p, s = (np.asarray(x, 'f') for x in (depth, opacity, semantic))
    if (z.ndim != 2 or not z.size or p.shape != z.shape or s.shape != z.shape or
            linear.shape != (*z.shape, 3) or not np.isfinite(linear).all() or
            any(not np.isfinite(m).all() or m.min() < 0 or m.max() > 1 for m in (p, s, z))):
        raise ValueError('Expected finite registered portrait evidence')
    # Bound component processing by the largest instances. A 2 % foreground
    # patch in a large selection cannot lend depth to the whole selection.
    _, labels, stats, _ = cv2.connectedComponentsWithStats((s > .50).astype('B'))
    anchors = (p >= .97) & (s >= .98)
    seeds = np.zeros_like(anchors)
    attached = np.zeros_like(anchors)
    stable = abs(z - cv2.medianBlur(z, 3)) < .035
    for i in np.argsort(-stats[1:, 4])[:12]+1:
        x, y, w, h, area = stats[i]
        if area < 48:
            break
        roi = np.s_[y:y+h, x:x+w]
        component = labels[roi] == i
        core = component & anchors[roi]
        if core.sum() < max(32, .15*area):
            continue
        lo, hi = np.percentile(z[roi][core], (5, 95))
        if hi-lo > .34:
            continue
        attached[roi] |= component
        match = (z[roi] >= lo-.055) & (z[roi] <= hi+.055)
        seeds[roi] |= component & match & stable[roi] & (p[roi] < .025) & (s[roi] > .96)
    if not seeds.any():
        return z, p, seeds

    radius = max(2, min(8, round(max(z.shape)*.006)))
    # Only use local pure samples. Find a color line in linear RGB at the
    # actual image resolution, bounded by both geometric and semantic support.
    fg, nf = _mean(np.dstack((linear, z)), seeds, radius)
    bg, nb = _mean(linear, (s < .025) & (p < .005), radius)
    # Thin tips can extend past the reliable depth grid. Use a wider
    # search only when the small window has no usable foreground. Do not
    # connect separate semantic components or promote new seeds recursively.
    missing = attached & (nf <= .02) & (nb > .035) & (p < .025)
    if missing.any():
        outer, count = _mean(np.dstack((linear, z)), seeds, radius*2)
        # Veto an extension when a different component contributes seeds.
        ids = np.where(seeds, labels, 0).astype('f')
        kernel = np.ones((4*radius+1,)*2, 'B')
        largest = cv2.dilate(ids, kernel)
        smallest = cv2.erode(np.where(seeds, ids, np.inf), kernel)
        take = missing & (count > .02) & (largest == labels) & (smallest == labels)
        take &= z <= outer[..., 3]+.055
        fg[take], nf[take] = outer[take], count[take]
    axis = fg[..., :3]-bg
    contrast = np.sum(axis**2, axis=2)
    projection = np.sum((linear-bg)*axis, axis=2)/np.maximum(contrast, 1.e-6)
    t = np.clip(projection, 0, 1)
    err = ((linear-bg-t[..., None]*axis)**2).mean(axis=2)
    band = (nf > .02) & (nb > .035) & (p < .025) & (s > .045)
    fitted = band & (contrast > .01) & (err < .006)
    # A darker rim may lie beyond the measured foreground on the same
    # color line. Require both a semantic attachment and low chroma error.
    residual = ((linear-bg-projection[..., None]*axis)**2).mean(axis=2)
    fitted |= (band & attached & (contrast > .04) & (projection > 1)
               & (projection < 1.8) & (residual < .006))
    # In the interior of a thick textured prop the averaged foreground
    # color is a poor predictor. Keep depth-supported opaque samples.
    interior = cv2.erode(seeds.astype('B'), np.ones((5, 5), 'B')) > 0
    fitted &= ~interior
    # Veto background-like pixels even if a segmentation contour overshoots.
    matte = np.where(seeds, 1., p)
    matte = np.where(fitted & (~seeds | (t < .85)), np.maximum(p, t), matte)
    use = (matte > p) & (nf > .02) & (z < fg[..., 3]-.035)
    resolved = np.where(use, fg[..., 3], z)
    return np.clip(resolved, 0, 1).astype('f'), matte.astype('f'), seeds
