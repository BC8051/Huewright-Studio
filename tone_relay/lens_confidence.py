"""F5 depth evidence for Lens Blur. Opt-in research path, no model calls.

Relative monocular depth on a single receding surface can only be trusted
when an independent cue agrees. Here the independent cue is the projected
texture scale: on a plane seen through a pinhole lens, texture wavelength is
proportional to disparity. A stationary texture with no scale gradient gives
no evidence for either slope sign. Then the model's ramp is a guess and the
user is asked for direction rather than receiving a silent override.
"""
from dataclasses import dataclass
import math

import cv2
import numpy as np

SIGMAS = tuple(2 ** (k / 2) for k in range(0, 10))   # 1 .. 22.6 px on the analysis grid
ANALYSIS = 384


@dataclass(frozen=True)
class DepthEvidence:
    mode: str                 # 'plane', 'conflict', 'stationary', 'scene'
    confidence: float         # 0..1, for display and fusion weight
    model_direction: tuple    # unit (dx, dy) far -> near in display coordinates, or ()
    texture_direction: tuple  # same convention from texture scale, or ()
    model_planarity: float    # explained variance of a plane fit to the model
    texture_range: float      # log2 scale change across the frame
    texture_fit: float        # weighted R^2 of the texture-scale plane
    angle_deg: float | None   # model vs texture direction
    local: bool = False       # judged on the surface outside an excluded subject

    @property
    def low_confidence(self):
        return self.mode in ('conflict', 'stationary')

    def suggestion(self):
        """Far -> near endpoints for the existing manual plane, or None."""
        d = self.texture_direction or (self.model_direction if self.mode == 'plane' else ())
        if not d:
            return None
        dx, dy = d
        s = .35 / max(abs(dx), abs(dy), 1e-6)
        return (.5 - dx * s, .5 - dy * s, .5 + dx * s, .5 + dy * s)


def _gray(image):
    from .color import as_float
    rgb = as_float(image)
    h, w = rgb.shape[:2]
    f = min(1., ANALYSIS / max(h, w))
    if f < 1:
        rgb = cv2.resize(rgb, (max(16, round(w * f)), max(16, round(h * f))), interpolation=cv2.INTER_AREA)
    gray = cv2.cvtColor(rgb.astype('f'), cv2.COLOR_RGB2GRAY)
    return np.sqrt(np.maximum(gray, 0))   # perceptual-ish, equalizes dark textures


def texture_scale(image):
    """Energy-weighted log2 scale centroid, texture strength, fine-band energy share."""
    g = _gray(image)
    h, w = g.shape
    window = max(3., min(h, w) / 9)
    num = np.zeros_like(g)
    den = np.zeros_like(g)
    bands = []
    for s in SIGMAS:
        log = cv2.Laplacian(cv2.GaussianBlur(g, (0, 0), s), cv2.CV_32F) * (s * s)
        e = cv2.GaussianBlur(log * log, (0, 0), window)
        num += e * math.log2(s)
        den += e
        bands.append(float(e.mean()))
    centroid = num / np.maximum(den, 1e-12)
    # Share of energy at the three finest scales: a texture that is already
    # defocused in the source carries no usable scale gradient either way.
    return centroid, den, sum(bands[:3]) / max(sum(bands), 1e-12)


def _plane(values, weight=None):
    h, w = values.shape
    y, x = np.mgrid[:h, :w]
    u, v = x / max(1, w - 1) - .5, y / max(1, h - 1) - .5
    wt = np.ones_like(values) if weight is None else weight
    s = np.sqrt(wt.ravel())
    design = np.column_stack([u.ravel(), v.ravel(), np.ones(values.size)]) * s[:, None]
    coeff, *_ = np.linalg.lstsq(design, values.ravel() * s, rcond=None)
    fitted = (np.column_stack([u.ravel(), v.ravel(), np.ones(values.size)]) @ coeff).reshape(h, w)
    mean = np.average(values, weights=wt)
    total = np.average((values - mean) ** 2, weights=wt)
    resid = np.average((values - fitted) ** 2, weights=wt)
    return coeff, 1 - resid / max(total, 1e-12), fitted


def _unit(c):
    n = math.hypot(c[0], c[1])
    return (float(c[0] / n), float(c[1] / n)) if n > 1e-9 else ()


def _angle(a, b):
    if not a or not b:
        return None
    return math.degrees(math.acos(max(-1., min(1., a[0] * b[0] + a[1] * b[1]))))


def assess(image, depth, *, exclude=None, min_range=.35, min_fit=.6, planar=.85):
    """Classify the depth evidence. Thresholds were chosen on F5 dev scenes only."""
    d = np.asarray(depth, np.float32)
    if d.ndim != 2 or not np.isfinite(d).all():
        raise ValueError('Invalid relative depth')
    size = (64, max(8, round(64 * d.shape[0] / d.shape[1])))
    small = cv2.resize(d, size, interpolation=cv2.INTER_AREA)
    keep = None
    if exclude is not None:
        # Local perspective constraint: judge the surface behind a subject
        # without the subject itself. Dilate so its depth edge is excluded.
        ex = cv2.resize(np.asarray(exclude, np.float32), size, interpolation=cv2.INTER_AREA)
        keep = (cv2.dilate((ex > .2).astype('B'), np.ones((5, 5), 'B')) == 0).astype('d')
        if keep.mean() < .35:
            keep = None
    mc, explained, _ = _plane(small, keep)
    # Pixel-unit gradient so that aspect ratio does not bias the angle.
    mh, mw = small.shape
    model_dir = _unit((mc[0] / mw, mc[1] / mh))
    centroid, energy, fine = texture_scale(image)
    strong = energy > .05 * np.percentile(energy, 95)
    weight = np.where(strong, energy / np.percentile(energy, 95), 0).astype('d')
    if keep is not None:
        weight *= cv2.resize(keep, centroid.shape[::-1], interpolation=cv2.INTER_NEAREST)
    if weight.sum() < 1e-6 or strong.mean() < .25:
        tex_dir, rng, fit = (), 0., 0.
    else:
        tc, fit, _ = _plane(centroid.astype('d'), weight)
        th, tw = centroid.shape
        rng = float(abs(tc[0]) + abs(tc[1]))
        tex_dir = _unit((tc[0] / tw, tc[1] / th))
    evident = rng >= min_range and fit >= min_fit
    angle = _angle(model_dir, tex_dir) if evident else None
    slope = float(np.ptp(cv2.resize(small, (3, 3), interpolation=cv2.INTER_AREA)))
    stationary = not evident and strong.mean() > .8 and rng < min_range / 3 and fine >= .3
    if stationary and slope > .25:
        # Uniform texture everywhere, yet the depth has a large ramp. Even a
        # clean plane is then only a guess of the sign: never confirm it.
        mode, conf = 'stationary', .15
    elif explained >= planar and (not evident or angle < 45):
        mode, conf = 'plane', float(min(1, explained) * (1 if evident else .6))
    elif evident and explained >= planar and angle > 90:
        # Only a clean single-surface prediction can be contradicted by the
        # texture of that surface; mixed scenes (sky, buildings) are not.
        mode, conf = 'conflict', float(max(0., 1 - (angle or 180) / 180) * .5)
    else:
        mode, conf = 'scene', float(.5 + .5 * min(1, max(0, explained)))
    return DepthEvidence(mode, conf, model_dir, tex_dir if evident else (), float(explained),
                         float(rng), float(fit), angle, keep is not None)


def fused_depth(depth, evidence, exclude=None):
    """Automatic output. Only a confirmed plane is projected; never a direction flip.

    With an excluded subject only the backing surface is replaced. The subject
    keeps its model relief, mapped by the same affine model-to-surface fit, so
    props and limbs that stick out keep their relative depth.
    """
    d = np.asarray(depth, np.float32)
    if evidence.mode != 'plane':
        return d
    keep = None
    if evidence.local and exclude is not None:
        ex = cv2.resize(np.asarray(exclude, np.float32), d.shape[::-1], interpolation=cv2.INTER_LINEAR)
        r = max(2, round(.012 * max(d.shape)))
        keep = (cv2.dilate((ex > .2).astype('B'), np.ones((2 * r + 1,) * 2, 'B')) == 0)
    coeff, _, fitted = _plane(d.astype('d'), None if keep is None else keep.astype('d'))
    # Restore full support as fit_surface does: percentile normalization
    # compresses a receding surface. The frame corners bound the plane.
    corners = fitted[[0, 0, -1, -1], [0, -1, 0, -1]]
    lo, hi = float(corners.min()), float(corners.max())
    if hi - lo < 1e-6:
        return d
    plane = np.clip((fitted - lo) / (hi - lo), 0, 1).astype('f')
    if keep is None:
        return plane
    # Carry the subject through the same model->surface map so that its
    # order relative to the surface it stands on is unchanged.
    design = np.column_stack([d[keep], np.ones(int(keep.sum()))])
    (gain, offset), *_ = np.linalg.lstsq(design, plane[keep], rcond=None)
    if gain <= 0:
        return d
    carried = np.clip(gain * d + offset, 0, 1)
    blend = cv2.GaussianBlur(keep.astype('f'), (0, 0), max(1., r / 2)) * keep
    return np.clip(blend * plane + (1 - blend) * carried, 0, 1).astype('f')


def automatic_depth(image, depth, subject=None):
    """F5 automatic rule: F3 fit_surface first, then an evidence-gated local plane."""
    from .lens_surface import fit_surface
    fitted, ok = fit_surface(depth)
    if ok:
        return fitted, assess(image, depth)
    evidence = assess(image, depth, exclude=subject)
    return fused_depth(depth, evidence, subject), evidence
