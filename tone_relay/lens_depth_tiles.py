"""Two-stage relative depth for Lens Blur (F7 research, opt-in, no new model).

Stage 1  whole frame through Depth Anything V2 Small at its native 518 px:
         global layout, perspective and near/far ordering.
Stage 2  overlapping tiles of the same image, each again at 518 px, so the
         model sees `scale` times more pixels per object. Each tile's relative
         output is aligned to stage 1 by a robust affine fit (inverse depth is
         only defined up to scale and shift), blended with raised-cosine
         windows, and fused by frequency: low frequencies (ordering, planes)
         from stage 1, high frequencies (edges, thin parts) from stage 2.

Confidence combines three disagreements that a single image cannot resolve:
stage 1 against stage 2 at low frequency, the horizontal flip consistency of
stage 1, and the affine residual of each tile. It is a hint for the user
interface and for the renderer's evidence mode, not a claim of metric depth.
"""
from dataclasses import dataclass
import math

import cv2
import numpy as np

SIDE = 518
_MEAN = np.array([.485, .456, .406], np.float32)
_STD = np.array([.229, .224, .225], np.float32)


@dataclass
class TwoStage:
    depth: np.ndarray          # [0,1] relative inverse depth, same convention as depth.depth_map
    confidence: np.ndarray     # [0,1], 1 = stage 1, flip and tiles agree
    global_depth: np.ndarray   # stage 1 only, normalized like depth
    tiles: int                 # tiles evaluated in stage 2
    scene_confidence: float    # mean confidence, weighted toward the focus-relevant mid range


def _as_float(image):
    return image.astype(np.float32) / (65535. if image.dtype == np.uint16 else 255. if image.dtype == np.uint8 else 1.)


def infer(session, image, side=SIDE):
    """Raw relative output of DA V2 Small (larger = nearer), model resolution."""
    h, w = image.shape[:2]
    scale = side / max(h, w)
    width, height = (max(14, min(side, 14 * round(size * scale / 14))) for size in (w, h))
    sample = cv2.resize(_as_float(image), (width, height), interpolation=cv2.INTER_CUBIC)
    rgb = np.ascontiguousarray(((sample - _MEAN) / _STD).transpose(2, 0, 1)[None])
    out = session.run(['predicted_depth'], {'pixel_values': rgb})[0][0]
    if not np.isfinite(out).all():
        raise ValueError('Depth model returned non-finite values')
    return out.astype(np.float32)


def normalize(relative):
    """Same 4 %/96 % normalization as tone_relay.depth.depth_map."""
    near, far = np.percentile(relative, [96, 4])
    return np.clip((relative - far) / max(float(near - far), 1e-5), 0, 1).astype(np.float32)


def _align(tile, target, weight, iterations=3):
    """Weighted Huber fit target ~ a * tile + b. Returns a, b, robust residual."""
    t, g, wt = tile.ravel(), target.ravel(), weight.ravel().astype(np.float64)
    a, b = 1., 0.
    scale = max(float(np.std(g)), 1e-6)
    for _ in range(iterations):
        sw = wt.sum()
        if sw <= 1e-9:
            break
        mt, mg = (wt * t).sum() / sw, (wt * g).sum() / sw
        var = (wt * (t - mt) ** 2).sum()
        a = float((wt * (t - mt) * (g - mg)).sum() / var) if var > 1e-12 else 0.
        a = max(a, 0.)                      # never invert near/far inside a tile
        b = float(mg - a * mt)
        r = np.abs(a * t + b - g)
        k = 1.345 * max(float(np.median(r)) * 1.4826, .02 * scale)
        wt = weight.ravel() * np.minimum(1., k / np.maximum(r, 1e-12))
    resid = float(np.average(np.abs(a * t + b - g), weights=np.maximum(weight.ravel(), 1e-9)))
    return a, b, resid / scale


def _window(n):
    return np.sin(np.linspace(0, math.pi, n + 2)[1:-1]).astype(np.float32) ** 2 + 1e-3


def two_stage(session, image, *, scale=2., overlap=.33, roi=None, flip=True, sigma=None):
    """Return TwoStage at a working resolution of `scale` x 518 px (long edge).

    roi: optional boolean map (any size) of where stage 2 is worth running;
         tiles that do not touch it keep stage 1 (and its confidence).
    """
    h, w = image.shape[:2]
    work_side = int(round(SIDE * scale))
    f = work_side / max(h, w)
    ww, wh = max(14, round(w * f)), max(14, round(h * f))
    g_raw = infer(session, image)
    g = cv2.resize(g_raw, (ww, wh), interpolation=cv2.INTER_CUBIC)
    span = max(float(np.percentile(g, 96) - np.percentile(g, 4)), 1e-5)
    flip_err = np.zeros_like(g)
    if flip:
        gf = cv2.resize(infer(session, image[:, ::-1])[:, ::-1], (ww, wh), interpolation=cv2.INTER_CUBIC)
        a, b, _ = _align(gf, g, np.ones_like(g))
        flip_err = np.abs(a * gf + b - g) / span
        g = .5 * (g + a * gf + b)          # test-time augmentation of stage 1
    tile = min(SIDE, ww, wh) if scale > 1 else max(ww, wh)
    step = max(14, int(tile * (1 - overlap)))
    ys = sorted({*range(0, max(1, wh - tile + 1), step), max(0, wh - tile)})
    xs = sorted({*range(0, max(1, ww - tile + 1), step), max(0, ww - tile)})
    roi_w = None if roi is None else cv2.resize(roi.astype(np.uint8), (ww, wh), interpolation=cv2.INTER_NEAREST) > 0
    acc = np.zeros_like(g)
    wsum = np.zeros_like(g)
    resid_map = np.zeros_like(g)
    count = 0
    edges = cv2.Sobel(g, cv2.CV_32F, 1, 0) ** 2 + cv2.Sobel(g, cv2.CV_32F, 0, 1) ** 2
    flat = 1. / (1. + edges / max(float(np.percentile(edges, 75)), 1e-12))   # fit on smooth regions
    for y in ys:
        for x in xs:
            th, tw = min(tile, wh - y), min(tile, ww - x)
            if roi_w is not None and not roi_w[y:y + th, x:x + tw].any():
                continue
            # Same image region at full input resolution.
            y0, y1 = int(y / f), min(h, int(math.ceil((y + th) / f)))
            x0, x1 = int(x / f), min(w, int(math.ceil((x + tw) / f)))
            t = cv2.resize(infer(session, image[y0:y1, x0:x1]), (tw, th), interpolation=cv2.INTER_CUBIC)
            a, b, r = _align(t, g[y:y + th, x:x + tw], flat[y:y + th, x:x + tw])
            win = _window(th)[:, None] * _window(tw)[None, :]
            acc[y:y + th, x:x + tw] += win * (a * t + b)
            wsum[y:y + th, x:x + tw] += win
            resid_map[y:y + th, x:x + tw] += win * r
            count += 1
    covered = wsum > 1e-6
    fine = np.where(covered, acc / np.maximum(wsum, 1e-6), g)
    resid = np.where(covered, resid_map / np.maximum(wsum, 1e-6), 0.)
    # Frequency fusion: ordering from stage 1, detail from stage 2.
    s = sigma or max(2., tile / 10.)
    low_g = cv2.GaussianBlur(g, (0, 0), s)
    low_f = cv2.GaussianBlur(fine, (0, 0), s)
    fused = low_g + (fine - low_f)
    drift = np.abs(low_f - low_g) / span
    conf = np.exp(-drift / .06) * np.exp(-flip_err / .08) * np.exp(-resid / .5)
    conf = np.where(covered, conf, np.exp(-flip_err / .08)).astype(np.float32)
    lo, hi = np.percentile(g, [4, 96])
    depth = np.clip((fused - lo) / max(float(hi - lo), 1e-5), 0, 1).astype(np.float32)
    mid = np.exp(-((depth - .5) / .35) ** 2)
    return TwoStage(depth=depth, confidence=conf, global_depth=normalize(g), tiles=count,
                    scene_confidence=float((conf * mid).sum() / max(mid.sum(), 1e-6)))


def edge_roi(depth, subject=None, alpha=None, band=.04):
    """Where stage 2 can matter: depth discontinuities and matte transitions."""
    d = np.asarray(depth, np.float32)
    grad = cv2.morphologyEx(d, cv2.MORPH_GRADIENT, np.ones((3, 3), np.uint8))
    roi = grad > band
    for m in (subject, alpha):
        if m is not None:
            m = cv2.resize(np.asarray(m, np.float32), d.shape[::-1])
            roi |= (m > .05) & (m < .95)
            roi |= cv2.morphologyEx((m > .5).astype(np.uint8), cv2.MORPH_GRADIENT, np.ones((5, 5), np.uint8)) > 0
    return cv2.dilate(roi.astype(np.uint8), np.ones((9, 9), np.uint8)) > 0
