"""P3 style analysis: prior-anchored, multi-reference consensus of a shared look.

Why E1 (P1) failed and what changes here
---------------------------------------
E1 described each reference relative to the *target*: delta = d(ref) - d(target). The target's own
content deviation is shared by every reference, so adding references never removes it; the
estimate converges to "make this photo's statistics look like the references' content".

P3 describes each reference relative to a *prior* of ungraded photographs (mean and robust spread
of the same descriptor, measured on p3dev ungraded renders only):

    s_i = d(ref_i) - mu_prior          (content deviation of ref_i is independent across refs)
    s   = robust consensus of s_i      (content averages out ~ 1/sqrt(k); the shared look remains)

and applies s as a parametric look (tone map anchored at the prior quantiles, band casts, chroma
gain) to the target. A spatial component (radial vignette) is estimated first from radial
luminance profiles, also relative to the prior, and divided out of each reference before the
global descriptors are measured: local and global style are separated.

What cannot be separated from sRGB references alone (camera response, true illuminant, scene
reflectance) stays inside the prior's spread; it is reported as uncertainty, not as a measurement.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
import json
from pathlib import Path

import cv2
import numpy as np

from tone_relay.color import apply_cube, as_float, rgb_to_lab

from research.color_match_p1 import engine as G

HERE = Path(__file__).resolve().parent
PRIOR = HERE / 'prior_p3dev_v2.json'      # v2: symmetric (least-darkened quadrant) radial profile
PRIOR_V1 = HERE / 'prior_p3dev.json'
NQ = len(G.QUANT)
CAST = slice(NQ, NQ + 6)
RINGS = np.linspace(0, 1.15, 9)          # radius bins (normalised, corner ~ 1.0-1.15)
LUMA = np.array([.2126, .7152, .0722], np.float32)
VERSION = 'p3-style-2'


# ------------------------------------------------------------------ descriptors
def radius(shape):
    h, w = shape
    yy, xx = np.mgrid[:h, :w].astype(np.float32)
    return np.hypot((xx + .5) / w * 2 - 1, (yy + .5) / h * 2 - 1)


def radial_profile(image):
    """log(mean display luma in ring / centre), 8 rings, taken from the least-darkened quadrant.

    A lens or creative vignette darkens all four quadrants alike; scene content (sky above,
    floor below, a dark wall at one side) does not. Using the brightest quadrant at each ring
    keeps a symmetric vignette and drops most one-sided content (p3dev: v1 profile gave 25-80 %
    false vignettes)."""
    x = as_float(image)
    small = cv2.resize(x, (96, max(8, round(96 * x.shape[0] / x.shape[1]))), interpolation=cv2.INTER_AREA)
    y = small @ LUMA
    h, w = y.shape
    r = radius(y.shape)
    idx = np.clip(np.digitize(r, RINGS) - 1, 0, len(RINGS) - 2)
    centre = max(float(y[idx == 0].mean()), 1e-4)
    yy, xx = np.mgrid[:h, :w]
    quads = [(yy < h / 2) & (xx < w / 2), (yy < h / 2) & (xx >= w / 2), (yy >= h / 2) & (xx < w / 2), (yy >= h / 2) & (xx >= w / 2)]
    prof = np.full((4, len(RINGS) - 1), np.nan)
    for q, sel in enumerate(quads):
        for i in range(len(RINGS) - 1):
            m = sel & (idx == i)
            if m.sum() >= 4:
                prof[q, i] = np.log(max(float(y[m].mean()), 1e-4) / centre)
    return np.nanmax(prof, axis=0)


def vignette_shape(r, start=.35, stop=1.15):
    t = np.clip((np.asarray(r, np.float32) - start) / (stop - start), 0, 1)
    return t * t * (3 - 2 * t)


def ring_centres():
    return (RINGS[:-1] + RINGS[1:]) / 2


def devignette(image, amount):
    if amount <= 0:
        return image
    x = as_float(image)
    f = 1 - amount * vignette_shape(radius(x.shape[:2]))
    return np.rint(np.clip(x / np.maximum(f, .2)[..., None], 0, 1) * 65535).astype(np.uint16)


def apply_vignette(image, amount):
    if amount <= 0:
        return image
    x = as_float(image)
    f = 1 - amount * vignette_shape(radius(x.shape[:2]))
    return np.rint(np.clip(x * f[..., None], 0, 1) * 65535).astype(np.uint16)


# ------------------------------------------------------------------ prior
def build_prior(images):
    """Mean and robust spread of the descriptor and radial profile over ungraded images."""
    d = np.array([G.describe(im)['d'] for im in images])
    p = np.array([radial_profile(im) for im in images])
    mad = lambda a: 1.4826 * np.nanmedian(np.abs(a - np.nanmedian(a, 0)), 0)
    return dict(version=VERSION, n=len(images), dims=G.DIMS, mu=np.nanmean(d, 0).tolist(),
                sigma=np.maximum(mad(d), 1e-3).tolist(), profile_mu=np.nanmean(p, 0).tolist(),
                profile_sigma=np.maximum(mad(p), 1e-3).tolist())


def load_prior(path=PRIOR):
    data = json.loads(Path(path).read_text())
    return {k: np.asarray(v) if isinstance(v, list) and k not in ('dims',) else v for k, v in data.items()}


# ------------------------------------------------------------------ estimation
@dataclass(frozen=True)
class P3Config:
    reject: float = 2.0          # robust distance (prior-sigma units) above which a reference is excluded
    shrink: float = .5           # soft threshold in units of sigma / sqrt(n_kept)
    vignette: bool = True
    vignette_min: float = .06    # do not apply a vignette below this amount
    vignette_refs: int = 3       # p3dev: one or two references cannot separate a vignette from content
    min_kept: float = .5         # keep at least this fraction of the reference weight
    tone: bool = False           # p3dev SNR: the tone curve needs ~76 cross-scene references (z = 2)
    reject_on: str = 'colour'    # 'colour' (casts + chroma) or 'all' descriptor dimensions


@dataclass
class StyleEstimate:
    delta: np.ndarray
    vignette: float
    kept: list
    rejected: list
    distance: list
    reliability: list
    n_eff: float
    evidence: dict = field(default_factory=dict)


def _wmedian(v, w):
    ok = np.isfinite(v) & (w > 0)
    if not ok.any():
        return np.nan
    return G._wmedian(v[ok], w[ok])


def estimate_vignette(refs, prior, weights):
    """Consensus of (profile - prior profile) across references, fitted to the vignette shape."""
    dev = np.array([radial_profile(r) for r in refs]) - prior['profile_mu']
    w = np.asarray(weights, float)
    med = np.array([_wmedian(dev[:, j], w) for j in range(dev.shape[1])])
    shape = vignette_shape(ring_centres())
    # log(1 - v s) ~ -v s for moderate v; least squares on rings beyond the centre
    sel = shape > 0
    v = float(-(med[sel] * shape[sel]).sum() / max((shape[sel] ** 2).sum(), 1e-9))
    return float(np.clip(v, 0, .6)), med


def estimate(refs, weights=None, prior=None, cfg: P3Config = P3Config()):
    prior = prior or load_prior()
    n = len(refs)
    weights = np.ones(n) if weights is None else np.asarray(weights, float)
    mu, sigma = prior['mu'], prior['sigma']
    v = 0.
    if cfg.vignette:
        v, _ = estimate_vignette(refs, prior, weights)
        if (weights > 0).sum() < cfg.vignette_refs or v < cfg.vignette_min:
            v = 0.
    descs = [G.describe(devignette(r, v), seed=i + 1) for i, r in enumerate(refs)]
    s = np.array([dd['d'] - mu for dd in descs])
    sd = np.array([dd['sd'] for dd in descs])
    zs = s / sigma
    med = np.array([_wmedian(zs[:, j], weights) for j in range(zs.shape[1])])
    dims = slice(NQ, None) if cfg.reject_on == 'colour' else slice(None)
    dist = np.sqrt(np.nanmean((zs[:, dims] - med[dims]) ** 2, axis=1))
    keep = weights > 0
    rejected = np.zeros(n, bool)
    if keep.sum() >= 3:
        rejected = keep & (dist > cfg.reject)
        if weights[keep & ~rejected].sum() < cfg.min_kept * weights[keep].sum():
            rejected[:] = False
    keep &= ~rejected
    var = sigma ** 2 + np.where(np.isfinite(sd), sd, np.inf) ** 2
    wmat = np.where(np.isfinite(s), weights[:, None] * keep[:, None] / var, 0.)
    est = np.where(wmat.sum(0) > 0, np.nansum(wmat * np.nan_to_num(s), 0) / np.maximum(wmat.sum(0), 1e-12), 0.)
    n_eff = float(weights[keep].sum() ** 2 / max((weights[keep] ** 2).sum(), 1e-12)) if keep.any() else 0.
    threshold = cfg.shrink * sigma / np.sqrt(max(n_eff, 1.))
    delta = np.sign(est) * np.maximum(np.abs(est) - threshold, 0)
    if not cfg.tone:
        delta[:NQ] = 0.
    reliability = (1 / (1 + dist ** 2)).tolist()
    return StyleEstimate(delta, v, np.flatnonzero(keep).tolist(), np.flatnonzero(rejected).tolist(),
                         dist.tolist(), reliability, n_eff,
                         dict(version=VERSION, config=asdict(cfg), consensus_z=med.tolist(), estimate=est.tolist()))


# ------------------------------------------------------------------ rendering
def look_from(delta, prior):
    """Parametric look: tone map anchored at the prior quantiles, band casts, chroma gain."""
    mu = prior['mu']
    q = mu[:NQ]
    x = np.r_[0., q, 1.]
    y = np.r_[max(0., delta[0]), q + delta[:NQ], 1. + min(0., delta[NQ - 1])]
    x, idx = np.unique(x, return_index=True)
    y = np.clip(y[idx], 0, 1)
    slope = np.maximum(np.diff(y) / np.maximum(np.diff(x), 1e-6), .25)
    y = np.r_[y[0], y[0] + np.cumsum(slope * np.diff(x))]
    if y[-1] > 1:
        y = y[0] + (y - y[0]) * (1 - y[0]) / (y[-1] - y[0])
    cast = np.clip(delta[CAST].reshape(3, 2), -.12, .12)
    chroma = float(np.clip(np.exp(np.clip(delta[-1], -1.2, .8)), .25, 2.5))
    tone = (tuple(map(float, x)), tuple(map(float, y))) if not np.allclose(x, y, atol=1e-6) else ((), ())
    return G.Look(tone[0], tone[1], tuple(map(lambda r: tuple(map(float, r)), cast)), chroma)


def render(target, est: StyleEstimate, prior=None):
    prior = prior or load_prior()
    look = look_from(est.delta, prior)
    out = target if look.identity() else np.rint(apply_cube(as_float(target), look.cube(33)) * 65535).astype(np.uint16)
    return apply_vignette(out, est.vignette)


def content_difference(target, ref, prior=None):
    """Distance between target and reference content, in prior-sigma units (lower = more alike)."""
    prior = prior or load_prior()
    a, b = G.describe(target)['d'], G.describe(ref)['d']
    z = (a - b) / prior['sigma']
    return float(np.sqrt(np.nanmean(z ** 2)))


if __name__ == '__main__':
    import sys
    from research.color_match_p1 import synth as S
    from . import data as D
    if sys.argv[1] == 'prior':
        if PRIOR.exists():
            raise SystemExit(f'{PRIOR} exists: the frozen prior is never overwritten')
        images = []
        for spec in D.specs('p3dev'):           # ungraded dev renders only
            images.append(S.render(spec).image)
            images += [S.render(r).image for r in D.pool(spec)]
        PRIOR.write_text(json.dumps(build_prior(images), indent=1) + '\n')
        print('prior from', len(images), 'ungraded p3dev images ->', PRIOR)
