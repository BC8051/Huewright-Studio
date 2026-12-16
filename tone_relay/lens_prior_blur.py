"""F8 research: avoid blurring optical bokeh twice.

A photograph that already has shallow depth of field carries defocus blur
b(p) that grew with the distance from the camera's own focus plane. Adding
the full target blur t(p) on top gives roughly sqrt(t^2 + b^2): backgrounds
that were already soft become mush, and the transition looks doubled.

1. Edge-based estimate (gradient ratio, Zhuo & Sim 2011): re-blur with a
   Gaussian sigma0; at a step edge blurred by sigma, the gradient ratio is
   R = sqrt(sigma^2 + sigma0^2) / sigma, so sigma = sigma0 / sqrt(R^2 - 1).
2. Physical fit: thin-lens defocus is linear in inverse depth, so the
   per-edge estimates are fitted as b = k * |z - z0| + c with a robust grid
   search over the camera's focus z0. Only k * |z - z0| is treated as
   optical blur; c is lens/sensor softness everywhere.
3. The renderer then applies sqrt(max(t^2 - b^2, 0)) (disk radii, px).

The fit is refused (no prior, ordinary rendering) when there are too few
edges, the slope is negligible, or the depth model explains the edge blur
no better than a constant. It is a hint derived from one image, not a
measurement of the lens.
"""
from dataclasses import dataclass

import cv2
import numpy as np


@dataclass
class PriorBlur:
    k: float            # px of disk radius per unit of relative inverse depth (full resolution)
    z0: float           # estimated focus of the original capture, same scale as the depth map
    c: float            # residual softness, px (not removed)
    edges: int
    gain: float         # 1 - robust residual(model) / robust residual(constant)
    accepted: bool
    reason: str

    def plane(self, depth):
        """Optical blur already present, disk radius in full-resolution px."""
        if not self.accepted:
            return None
        return (self.k * np.abs(np.asarray(depth, np.float32) - self.z0)).astype(np.float32)


def _luma(image):
    x = image.astype(np.float32) / (65535. if image.dtype == np.uint16 else 255. if image.dtype == np.uint8 else 1.)
    return (.2126 * x[..., 0] + .7152 * x[..., 1] + .0722 * x[..., 2]).astype(np.float32)


def edge_sigma(image, sigma0=1., work=1024):
    """Sparse Gaussian-equivalent blur at edges. Returns (ys, xs, sigma) in working px and the scale."""
    luma = _luma(image)
    h, w = luma.shape
    f = min(1., work / max(h, w))
    if f < 1:
        luma = cv2.resize(luma, (round(w * f), round(h * f)), interpolation=cv2.INTER_AREA)
    g1 = cv2.magnitude(cv2.Sobel(luma, cv2.CV_32F, 1, 0, ksize=3), cv2.Sobel(luma, cv2.CV_32F, 0, 1, ksize=3))
    soft = cv2.GaussianBlur(luma, (0, 0), sigma0)
    g2 = cv2.magnitude(cv2.Sobel(soft, cv2.CV_32F, 1, 0, ksize=3), cv2.Sobel(soft, cv2.CV_32F, 0, 1, ksize=3))
    u8 = np.clip(np.sqrt(np.clip(luma, 0, 1)) * 255, 0, 255).astype(np.uint8)
    edges = cv2.Canny(u8, 20, 50, L2gradient=True) > 0
    strong = g1 > max(float(np.percentile(g1, 70)), 1e-4)
    ys, xs = np.nonzero(edges & strong)
    ratio = g1[ys, xs] / np.maximum(g2[ys, xs], 1e-6)
    ok = ratio > 1.02
    sigma = np.full(ratio.shape, np.nan, np.float32)
    sigma[ok] = sigma0 / np.sqrt(ratio[ok] ** 2 - 1.)
    keep = np.isfinite(sigma) & (sigma < 12.)
    return ys[keep], xs[keep], sigma[keep], f


def _robust(residual):
    return float(np.median(np.abs(residual))) + 1e-9


def estimate(image, depth, *, sigma0=1., min_edges=300, min_gain=.15, min_k=.5):
    """Fit the capture's own defocus to the depth map. See module docstring."""
    ys, xs, sigma, f = edge_sigma(image, sigma0)
    if ys.size < min_edges:
        return PriorBlur(0., 0., 0., int(ys.size), 0., False, 'too few edges')
    d = np.asarray(depth, np.float32)
    h, w = image.shape[:2]
    z = cv2.resize(d, (round(w * f), round(h * f)), interpolation=cv2.INTER_LINEAR)[ys, xs]
    b = 2. * sigma / f                                   # disk radius ~ 2 sigma, back to full-res px
    base = _robust(b - np.median(b))
    best = None
    for z0 in np.linspace(0, 1, 101):
        a = np.abs(z - z0)
        A = np.stack([a, np.ones_like(a)], 1)
        wts = np.ones_like(b)
        for _ in range(4):                              # IRLS with Huber weights
            sw = np.sqrt(wts)
            (k, c), *_ = np.linalg.lstsq(A * sw[:, None], b * sw, rcond=None)
            k, c = max(float(k), 0.), max(float(c), 0.)
            r = b - (k * a + c)
            s = 1.345 * 1.4826 * _robust(r)
            wts = np.minimum(1., s / np.maximum(np.abs(r), 1e-9))
        score = _robust(b - (k * a + c))
        if best is None or score < best[0]:
            best = (score, k, float(z0), c)
    score, k, z0, c = best
    gain = 1. - score / base
    if k < min_k:
        return PriorBlur(k, z0, c, int(ys.size), gain, False, 'no depth-dependent blur')
    if gain < min_gain:
        return PriorBlur(k, z0, c, int(ys.size), gain, False, 'depth does not explain edge blur')
    return PriorBlur(k, z0, c, int(ys.size), gain, True, 'accepted')


def subtract(radii_px, prior_px):
    """Signed target radius minus blur already present (quadrature, disk radii in px)."""
    if prior_px is None:
        return radii_px
    remaining = np.sqrt(np.maximum(radii_px * radii_px - prior_px * prior_px, 0.))
    return (np.sign(radii_px) * remaining).astype(np.float32)
