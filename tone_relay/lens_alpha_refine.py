"""F8 research: local, hair-aware refinement of a coarse matte at full resolution.

BiRefNet Lite runs at 1024 px; on a 40 MP photo its matte is upsampled ~7x
and strands, glasses rims and translucent cloth turn into a soft blob that the
layered renderer then treats as a depth boundary. This module only touches
the uncertain band of the coarse matte (a trimap), so the large model never
runs at 40 MP and definite foreground/background stay exactly as predicted.

Inside the band: colour guided filter (He et al. 2013, 3x3 covariance per
window) at two scales. The strand scale (small window, small epsilon) follows
thin structures in the photo; the coarse scale keeps the matte's overall
shape where the photo has no contrast to follow. They are mixed by local
colour contrast. F5's `guided_alpha` (grey guide, whole frame) is the
baseline to beat.
"""
import cv2
import numpy as np


def _box(x, r):
    return cv2.blur(x, (2 * r + 1, 2 * r + 1), borderType=cv2.BORDER_REFLECT)


def color_guided(guide, p, r, eps):
    """He et al. colour guided filter. guide HxWx3 float32 [0,1], p HxW float32."""
    I = guide.astype(np.float32)
    mean_I = _box(I, r)
    mean_p = _box(p, r)
    mean_Ip = _box(I * p[..., None], r)
    cov_Ip = mean_Ip - mean_I * mean_p[..., None]
    var = np.empty(I.shape[:2] + (3, 3), np.float32)
    for i in range(3):
        for j in range(i, 3):
            v = _box(I[..., i] * I[..., j], r) - mean_I[..., i] * mean_I[..., j]
            var[..., i, j] = var[..., j, i] = v
    var += eps * np.eye(3, dtype=np.float32)
    a = np.linalg.solve(var, cov_Ip[..., None])[..., 0]
    b = mean_p - (a * mean_I).sum(-1)
    return (_box(a, r) * I).sum(-1) + _box(b, r)


def trimap(alpha, band):
    a = np.asarray(alpha, np.float32)
    k = np.ones((3, 3), np.uint8)
    unknown = ((a > .03) & (a < .97)).astype(np.uint8)
    unknown |= cv2.morphologyEx((a > .5).astype(np.uint8), cv2.MORPH_GRADIENT, k)
    return cv2.dilate(unknown, np.ones((2 * band + 1, 2 * band + 1), np.uint8)) > 0


def refine(image, alpha, *, strand=2, coarse=8, eps_strand=1e-4, eps_coarse=4e-3, band=None):
    """Refined alpha at the image's resolution. `alpha` may be any size."""
    srgb = image.astype(np.float32) / (65535. if image.dtype == np.uint16 else 255. if image.dtype == np.uint8 else 1.)
    h, w = srgb.shape[:2]
    p = np.clip(cv2.resize(np.asarray(alpha, np.float32), (w, h), interpolation=cv2.INTER_LINEAR), 0, 1)
    scale = max(1., max(h, w) / max(np.asarray(alpha).shape))
    band = band or int(np.ceil(2 * scale + coarse))
    unknown = trimap(p, band)
    if not unknown.any():
        return p
    ys, xs = np.nonzero(unknown)
    pad = coarse * 2 + 2
    y0, y1, x0, x1 = max(0, ys.min() - pad), min(h, ys.max() + pad + 1), max(0, xs.min() - pad), min(w, xs.max() + pad + 1)
    g, q = srgb[y0:y1, x0:x1], p[y0:y1, x0:x1]
    fine = color_guided(g, q, strand, eps_strand)
    broad = color_guided(g, q, coarse, eps_coarse)
    gray = g @ np.array([.2126, .7152, .0722], np.float32)
    contrast = np.sqrt(np.maximum(_box(gray * gray, strand) - _box(gray, strand) ** 2, 0))
    mix = np.clip(contrast / .04, 0, 1)                  # follow the photo only where it has structure
    out = p.copy()
    region = unknown[y0:y1, x0:x1]
    blended = np.clip(mix * fine + (1 - mix) * broad, 0, 1)
    out[y0:y1, x0:x1][region] = blended[region]
    return out.astype(np.float32)
