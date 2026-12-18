"""Tile-local edge guidance and sparse, editable corrections in CoC space."""
import cv2
import numpy as np

from .color import as_float
from .lens_blur import sample_plane


def guided(guide, plane, radius):
    return guided_many(guide, (plane,), radius)[0]


def _blur_stack(planes, size):
    """cv2.blur on each plane. (A single multi-channel blur was measured 2x slower: OpenCV's
    path for more than four channels plus the stacking copy.)"""
    return [cv2.blur(p, size) for p in planes]


def guided_many(guide, planes, radius):
    """He et al. guided filter of several planes with one guide; equals guided() per plane.
    The guide's own mean and variance are computed once (2.4.1)."""
    size = (2 * radius + 1,) * 2
    luma = cv2.blur(guide, size)
    variance = np.maximum(0., cv2.blur(guide * guide, size) - luma * luma) + .001
    out = []
    for plane in planes:
        base = cv2.blur(plane, size)
        slope = (cv2.blur(guide * plane, size) - luma * base) / variance
        out.append(np.clip(cv2.blur(slope, size) * guide + cv2.blur(base - slope * luma, size), 0., 1.))
    return out


def strand_depth(depth, alpha):
    """Propagate depth from adjacent opaque cores onto disconnected wisps.

    Work once on the registered matte grid. A fine strand can be dozens of
    pixels away from any reliable foreground depth in the underlying model.
    Never grow its opacity or guess a depth from screen position alone.
    """
    if alpha is None:
        return None
    h, w = alpha.shape
    z = cv2.resize(depth, (w, h))
    radius = max(2, round(max(h, w) * .012))
    core = cv2.erode(alpha, np.ones((2*radius+1,)*2, np.uint8)) > .93
    if not core.any() or core.all():
        return None
    distance, labels = cv2.distanceTransformWithLabels(
        (~core).astype(np.uint8), cv2.DIST_L2, 5, labelType=cv2.DIST_LABEL_PIXEL)
    values = np.zeros(int(labels.max()) + 1, np.float32)
    values[labels[core]] = cv2.medianBlur(z, 5)[core]
    anchor = values[labels]
    anchor[distance > .13*max(h, w)] = 0.
    anchor.setflags(write=False)
    return anchor


def edge_refiner(subject=None, alpha=None, anchor=None):
    """Use local support for both opacity and depth, preserving subject relief."""
    def refine(rgb, z, frame, box):
        guide = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
        radius = max(1, min(6, round(max(frame)/520)))
        if subject is None and alpha is None:
            return guided(guide, z, radius), None
        plane = alpha if alpha is not None else subject
        # Both guided filters share the guide statistics (2.4.1: one stacked pass, same values).
        z, matte = guided_many(guide, (z, sample_plane(plane, frame, box)), radius)
        # Local two-sided depth reconstruction only at transitions. A mask
        # cannot assign the same depth to every face or every part of a body.
        fg, near, mean_z = _blur_stack([matte, matte * z, z], (2 * radius + 3,) * 2)
        a = near / np.maximum(fg, 1e-5)
        b = (mean_z - near) / np.maximum(1. - fg, 1e-5)
        confidence = np.minimum(1., np.minimum(fg, 1. - fg) * 12)
        refined = np.clip(z + confidence * (matte - fg) * (a - b), 0., 1.)
        if alpha is None:
            return refined, None
        # A segmentation probability alone is not an opacity measurement.
        # Borrow two local depths only where the portrait matte has support
        # on both sides. Leave distant surfaces and depth within faces alone.
        opacity = .7 * sample_plane(alpha, frame, box) + .3 * matte
        opaque = opacity**4
        empty = (1.-opacity)**4
        f, g, front, back = _blur_stack([opaque, empty, opaque*z, empty*z], (31, 31))
        front = front / np.maximum(f, 1e-6)
        back = back / np.maximum(g, 1e-6)
        supported = (f > .012) & (g > .012) & (front > back+.07)
        if anchor is not None:
            core = sample_plane(anchor, frame, box)
            # Preserve the measured depth of objects missed by the matte.
            # Keep the two-layer model for partially transparent pixels.
            supported &= (opacity > .002) | (refined < back+.10)
            strand = ((opacity > .002) & (g > .012) & (core > back+.12)
                      & (front < core-.035) & (z < core))
            front = np.where(strand, core, front)
            supported |= strand
        front = np.where(supported, front, refined)
        back = np.where(supported, back, refined)
        z = np.where(opacity > .5, front, back)
        return z, (opacity, front, back) if supported.any() else None
    return refine


def emitters(linear, opacity, front, rear):
    """Recover a sparse pair of emitters with conserved incident energy.

    Local background radiance is constrained so the residual foreground
    stays nonnegative. No additional texture is synthesized.
    """
    indices = np.nonzero((opacity > .001) & (opacity < .999) & (abs(front-rear) > 1e-4))
    if not indices[0].size:
        return None
    a = opacity[indices]
    weights = (1.-opacity)**4
    estimate = cv2.blur(linear * weights[..., None], (19, 19))[indices]
    support = cv2.blur(weights, (19, 19))[indices]
    estimate /= np.maximum(support[:, None], 1e-6)
    rgb = linear[indices]
    estimate[support < .008] = rgb[support < .008]
    bg = np.minimum((1.-a[:, None])*estimate, rgb)
    bg = np.maximum(bg, rgb - a[:, None] * np.maximum(1., rgb))
    return indices, a, front[indices], rear[indices], rgb-bg, bg


def correct(image, rgb, coc, box, strokes):
    """Rasterize one continuous dab footprint per stroke, independent of event rate."""
    h, w = image.shape[:2]
    top, left, end, right = box
    result = coc.copy()
    for stroke in strokes:
        r = max(1., .5 * stroke.size * min(h, w))
        path = np.asarray(stroke.points) * (w - 1, h - 1)
        if not len(path):
            continue
        x0, y0 = np.floor(path.min(0) - r).astype(int)
        x1, y1 = np.ceil(path.max(0) + r + 1).astype(int)
        x0, y0, x1, y1 = max(left, x0), max(top, y0), min(right, x1), min(end, y1)
        if x0 >= x1 or y0 >= y1:
            continue
        region = np.s_[y0-top:y1-top, x0-left:x1-left]
        # Compute distance in frame coordinates so a brush centred just
        # outside the current tile still contributes its feather.
        mask = np.zeros((y1-y0, x1-x0), np.float32)
        for p, q in zip(path, np.vstack((path[1:], path[-1]))):
            a, b = np.maximum(np.floor(np.minimum(p, q)-r), (x0, y0)).astype(int)
            c, d = np.minimum(np.ceil(np.maximum(p, q)+r+1), (x1, y1)).astype(int)
            if c <= a or d <= b:
                continue
            xx = np.arange(a, c, dtype=np.float32) - float(p[0])
            yy = np.arange(b, d, dtype=np.float32)[:, None] - float(p[1])
            vx, vy = map(float, q - p)
            t = np.clip((xx * vx + yy * vy) / max(1e-7, vx*vx + vy*vy), 0., 1.)
            distance = np.hypot(xx - vx*t, yy - vy*t)
            weight = np.clip((r - distance) / max(.5, r * stroke.feather), 0., 1.)
            view = mask[b-y0:d-y0, a-x0:c-x0]
            np.maximum(view, weight, out=view)
        if stroke.auto_mask:
            x, y = np.rint(path[0]).astype(int)
            delta = rgb[region] - as_float(image[y, x])
            mask *= np.exp(-np.sum(delta * delta, axis=2) / .055)
        target = result[region]
        if stroke.mode == 'erase':
            goal = coc[region]
        elif stroke.mode == 'focus':
            goal = 0.
        else:
            goal = np.where(coc[region] > 0., 1., -1.)
        target += (goal - target) * mask * (stroke.amount * stroke.flow)
    return result
