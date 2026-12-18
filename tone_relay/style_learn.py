"""Learn a colour style from several references (P4 product candidate, off by default).

Port of research/color_match_p4/p4.py at research commit 598269c (frozen settings
p4-frozen-1), unchanged except that the dev prior and the frozen tunings are embedded here.
Holdout evidence: benchmarks/results/color-match-p4/ on research/color-matching-v3-p4.

Two modes:
* paired   ("learn my edits"): references come with their own ungraded originals, so the
             user's mean edit is observed and applied, shrunk by n / (n + 3) for few references.
* unpaired ("soft style suggestion"): only graded references; the target is moved toward the
             group's output consensus with per-component confidence (tone only is identifiable
             from one reference; white balance and chroma need several consistent references).
Protection withdraws hue/chroma changes (not lightness) inside caller-supplied masks.
Everything is computed from the immutable target original (non-destructive).
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field, replace
import json
from pathlib import Path
import warnings

import cv2
import numpy as np

from .color import apply_cube, as_float, lab_to_rgb, rgb_to_lab

VERSION = 'p4-style-1'
QUANT = np.array([.01, .05, .15, .3, .5, .7, .85, .95, .99])
BANDS = np.array([.25, .5, .75])               # OKLab L centres: shadows, mids, highlights
SECTORS = 6                                    # hue sectors for chroma / hue (selective colour)
NEUTRAL_C = .035                               # OKLab chroma below which a pixel counts as near-neutral
COMPONENTS = ('tone', 'wb', 'chroma')
BINS = 17
HERE = Path(__file__).resolve().parent


# ------------------------------------------------------------------ statistics
def analysis_lab(image, side=320):
    x = as_float(image)
    h, w = x.shape[:2]
    s = min(1., side / max(h, w))
    if s < 1:
        x = cv2.resize(x, (max(8, round(w * s)), max(8, round(h * s))), interpolation=cv2.INTER_AREA)
    return rgb_to_lab(np.clip(x, 0, 1)).reshape(-1, 3)


def stats(image):
    """Output statistics: tone quantiles, neutral casts per band, chroma and hue per sector."""
    lab = analysis_lab(image)
    L, a, b = lab[:, 0], lab[:, 1], lab[:, 2]
    c = np.hypot(a, b)
    hue = (np.degrees(np.arctan2(b, a)) + 360) % 360
    out = {'tone': np.quantile(L, QUANT)}
    neutral = c < NEUTRAL_C
    cast = np.full((3, 2), np.nan)
    for i, centre in enumerate(BANDS):
        w = neutral * np.exp(-.5 * ((L - centre) / .12) ** 2)
        if w.sum() > 30:
            cast[i] = [(a * w).sum() / w.sum(), (b * w).sum() / w.sum()]
    out['wb'] = cast.ravel()
    sec = (hue // (360 / SECTORS)).astype(int) % SECTORS
    chroma = np.full(SECTORS, np.nan)
    for k in range(SECTORS):
        sel = (sec == k) & (c > NEUTRAL_C)
        if sel.sum() > 50:
            chroma[k] = np.log(np.median(c[sel]))
    out['chroma'] = chroma
    out['clip_high'] = float((L > .985).mean())
    return out


def stack(items, key):
    return np.array([s[key] for s in items], float)


def dispersion(values):
    """Robust per-dimension spread (MAD * 1.4826), NaN-aware."""
    med = np.nanmedian(values, 0)
    return 1.4826 * np.nanmedian(np.abs(values - med), 0)


# ------------------------------------------------------------------ paired transform
def _grid(n):
    axis = np.linspace(0, 1, n, dtype=np.float32)
    return np.stack(np.meshgrid(axis, axis, axis, indexing='ij'), -1)


def _blur3(v, sigma):
    for axis in range(3):
        v = cv2.GaussianBlur(np.moveaxis(v, axis, -1).reshape(-1, v.shape[axis]).astype(np.float32), (0, 1), sigma,
                             borderType=cv2.BORDER_REPLICATE).reshape(np.moveaxis(v, axis, -1).shape)
        v = np.moveaxis(v, -1, axis)
    return v


def pair_fit(original, edited, n=BINS):
    """Lattice regression of the edit's OKLab displacement on the original's RGB (aligned pair).
    Returns (displacement [n,n,n,3], occupancy [n,n,n])."""
    src = as_float(original).reshape(-1, 3)
    dst = as_float(edited).reshape(-1, 3)
    if len(src) > 200_000:
        pick = np.random.default_rng(0).choice(len(src), 200_000, replace=False)
        src, dst = src[pick], dst[pick]
    ls, ld = rgb_to_lab(np.clip(src, 0, 1)), rgb_to_lab(np.clip(dst, 0, 1))
    idx = np.clip(np.rint(src * (n - 1)).astype(int), 0, n - 1)
    flat = (idx[:, 0] * n + idx[:, 1]) * n + idx[:, 2]
    count = np.bincount(flat, minlength=n ** 3).astype(np.float64)
    disp = np.stack([np.bincount(flat, ld[:, c] - ls[:, c], n ** 3) for c in range(3)], -1)
    known = count > 0
    disp[known] /= count[known][:, None]
    return disp.reshape(n, n, n, 3).astype(np.float32), count.reshape(n, n, n).astype(np.float32)


def merge_pairs(fits):
    """Occupancy-weighted mean displacement; empty cells filled from neighbours, then toward 0."""
    disp = np.zeros_like(fits[0][0])
    weight = np.zeros_like(fits[0][1])
    for d, c in fits:
        w = np.minimum(c, 50.)
        disp += d * w[..., None]
        weight += w
    known = weight > 0
    out = np.zeros_like(disp)
    out[known] = disp[known] / weight[known][:, None]
    conf = np.minimum(weight / 50., 1.)
    filled = known.copy()
    for sigma in (1., 2., 4.):
        num = np.stack([_blur3(out[..., c] * conf, sigma) for c in range(3)], -1)
        den = _blur3(conf, sigma)
        new = (~filled) & (den > 1e-3)
        out[new] = num[new] / den[new][:, None] * np.exp(-sigma / 4)
        filled |= new
    return np.stack([_blur3(out[..., c], .6) for c in range(3)], -1)


def cube_from_disp(disp, size=33):
    n = disp.shape[0]
    grid = _grid(n)
    cube = lab_to_rgb(rgb_to_lab(grid.reshape(-1, 3)) + disp.reshape(-1, 3)).reshape(grid.shape)
    if size != n:
        g = _grid(size)
        cube = apply_cube(g.reshape(-1, 3), cube.astype(np.float32)).reshape(g.shape)
    return np.clip(cube, 0, 1).astype(np.float32)


# ------------------------------------------------------------------ style + controls
@dataclass(frozen=True)
class Controls:
    """User-facing parameters (0..1 unless noted). Defaults are the frozen research defaults."""
    strength: float = 1.          # overall
    hue: float = 1.               # hue part of colour changes
    chroma: float = 1.            # chroma part of colour changes (incl. per-sector chroma)
    lightness: float = 1.         # tone / lightness
    white_balance: float = 1.     # neutral-cast (WB and split toning) normalisation
    skin: float = .6              # protection of skin hue/chroma
    objects: float = .4           # protection of clothes and other objects' intrinsic colour
    sky: float = .3               # protection of sky hue/chroma
    consistency: float = 1.       # how far the target is pulled toward the group's output consensus


@dataclass(frozen=True)
class Tuning:
    """Research hyper-parameters, chosen on dev/val and frozen before holdout."""
    n0: float = 2.                # confidence shrinkage n / (n + n0)
    single_prior: tuple = (.0, .0, .0)   # consistency prior for one reference (tone, wb, chroma)
    adapt_paired: tuple = (.5, .5, .5)   # weight of output-consensus normalisation after the paired cube
    max_tone: float = .12         # largest tone quantile move (OKLab L)
    max_cast: float = .03         # largest neutral-cast move (OKLab a/b)
    max_chroma: float = .35       # largest log chroma move per sector
    paired_n0: float = 0.         # paired cube shrinkage n / (n + paired_n0); 0 = apply the mean edit fully


@dataclass
class Style:
    mode: str                     # 'paired' | 'unpaired'
    n: int
    disp: np.ndarray | None       # paired mean displacement (OKLab, BINS^3)
    target_stats: dict            # consensus output statistics (median over references)
    confidence: dict              # per component, 0..1
    evidence: dict = field(default_factory=dict)


PRIOR = {"tone": [0.06270748885479567, 0.08245834326356649, 0.10539219403982164, 0.12499674399375914, 0.1405683239221573, 0.1514618251097203, 0.1523837126022577, 0.1146223979794986, 0.06582198312664037], "wb": [0.006373939248041628, 0.00916533176726313, 0.0069270821162325975, 0.010503446015452047, 0.0062495090824993245, 0.011379418393535581], "chroma": [0.3133831582546234, 0.2526156334161758, 0.2636747662067413, 0.201248539352417, 0.3618317497730255, 0.23954750053882598]}
CONSISTENCY = {"tone": 0.0947, "wb": 0.0, "chroma": 0.0}


def load_prior(path=None):
    if path is None:
        d = {'dispersion': PRIOR, 'consistency': CONSISTENCY}
    else:
        d = json.loads(Path(path).read_text())
    return {k: np.asarray(v) for k, v in d['dispersion'].items()} | {'consistency': d.get('consistency', {})}


def _confidence(ref_stats, prior, tuning, n, mode):
    conf = {}
    for i, comp in enumerate(COMPONENTS):
        if n >= 2:
            ratio = np.nanmedian(dispersion(stack(ref_stats, comp)) / np.maximum(prior[comp], 1e-4))
            c = float(np.clip(1 - ratio, 0, 1)) if np.isfinite(ratio) else 0.
        else:
            c = float(tuning.single_prior[i])
        conf[comp] = c * n / (n + tuning.n0)
    return conf


def estimate(refs, originals=None, prior=None, tuning: Tuning = Tuning()):
    """refs: graded references. originals: matching ungraded originals (paired mode) or None."""
    prior = prior or load_prior()
    ref_stats = [stats(r) for r in refs]
    consensus = {k: np.nanmedian(stack(ref_stats, k), 0) for k in COMPONENTS}
    disp = None
    mode = 'unpaired'
    if originals is not None:
        mode = 'paired'
        disp = merge_pairs([pair_fit(o, r) for o, r in zip(originals, refs)])
    conf = _confidence(ref_stats, prior, tuning, len(refs), mode)
    return Style(mode, len(refs), disp, consensus, conf, dict(version=VERSION, tuning=asdict(tuning)))


# ------------------------------------------------------------------ rendering
def _tone_map(Lx, src_q, dst_q):
    x = np.r_[0., src_q, 1.]
    y = np.r_[0., dst_q, 1.]
    order = np.argsort(x)
    x, y = x[order], np.maximum.accumulate(np.clip(y[order], 0, 1))
    x, keep = np.unique(x, return_index=True)
    return np.interp(Lx, x, y[keep])


def render(target, style: Style, controls: Controls = Controls(), masks=None, tuning: Tuning = Tuning()):
    """Returns (RGB16 image, info). masks: optional dict with 'skin', 'clothes', 'sky' float maps."""
    x = as_float(target)
    lab0 = rgb_to_lab(np.clip(x, 0, 1))
    if style.disp is not None:
        shrink = style.n / (style.n + tuning.paired_n0)
        x = apply_cube(x, cube_from_disp(style.disp * shrink))
    lab = rgb_to_lab(np.clip(x, 0, 1))
    cur = stats(np.clip(x, 0, 1))
    k = controls.strength * controls.consistency
    adapt = tuning.adapt_paired if style.mode == 'paired' else (1., 1., 1.)
    info = {}
    # tone: move the quantiles toward the consensus output distribution
    w_tone = k * controls.lightness * style.confidence['tone'] * adapt[0]
    if w_tone > 0:
        dq = np.clip(style.target_stats['tone'] - cur['tone'], -tuning.max_tone, tuning.max_tone) * w_tone
        lab[..., 0] = _tone_map(lab[..., 0], cur['tone'], cur['tone'] + dq)
    # white balance / split toning: neutral cast per band toward consensus
    w_wb = k * controls.white_balance * style.confidence['wb'] * adapt[1]
    if w_wb > 0:
        d = np.nan_to_num(np.clip((style.target_stats['wb'] - cur['wb']).reshape(3, 2), -tuning.max_cast, tuning.max_cast))
        L = lab[..., 0]
        wts = np.stack([np.exp(-.5 * ((L - c) / .15) ** 2) for c in BANDS], -1)
        wts /= np.maximum(wts.sum(-1, keepdims=True), 1e-6)
        lab[..., 1:] += (wts @ d) * w_wb
    # chroma per hue sector toward consensus
    w_c = k * controls.chroma * style.confidence['chroma'] * adapt[2]
    if w_c > 0:
        gain = np.nan_to_num(np.clip(style.target_stats['chroma'] - cur['chroma'], -tuning.max_chroma, tuning.max_chroma))
        a, b = lab[..., 1], lab[..., 2]
        hue = (np.degrees(np.arctan2(b, a)) + 360) % 360
        pos = hue / (360 / SECTORS) - .5
        lo = np.floor(pos).astype(int) % SECTORS
        t = pos - np.floor(pos)
        g = gain[lo] * (1 - t) + gain[(lo + 1) % SECTORS] * t
        lab[..., 1:] *= np.exp(g * w_c)[..., None]
    info['weights'] = dict(tone=round(w_tone, 3), wb=round(w_wb, 3), chroma=round(w_c, 3))
    # hue / chroma controls on the total colour change, then protection (lightness kept)
    d_ab = lab[..., 1:] - lab0[..., 1:]
    if controls.hue < 1 or controls.chroma < 1:
        c0 = np.hypot(lab0[..., 1], lab0[..., 2])[..., None]
        unit = lab0[..., 1:] / np.maximum(c0, 1e-6)
        radial = (d_ab * unit).sum(-1, keepdims=True) * unit
        d_ab = radial * controls.chroma + (d_ab - radial) * controls.hue
    if masks:
        protect = np.zeros(lab.shape[:2], np.float32)
        for key, amount in (('skin', controls.skin), ('clothes', controls.objects), ('sky', controls.sky)):
            if key in masks and amount > 0:
                protect = np.maximum(protect, masks[key] * amount)
        d_ab *= (1 - protect)[..., None]
    lab[..., 1:] = lab0[..., 1:] + d_ab * controls.strength
    lab[..., 0] = lab0[..., 0] + (lab[..., 0] - lab0[..., 0]) * controls.strength
    out = np.clip(lab_to_rgb(lab), 0, 1)
    info['clip_fraction'] = float(((out <= 0) | (out >= 1)).any(-1).mean())
    return np.rint(out * 65535).astype(np.uint16), info


# ------------------------------------------------------------------ frozen product settings
FROZEN = 'p4-frozen-1'
PAIRED_TUNING = Tuning(n0=4.0, single_prior=(0.0, 0.0, 0.0), adapt_paired=(0.0, 0.0, 0.0), max_tone=0.12, max_cast=0.03, max_chroma=0.35, paired_n0=3.0)
UNPAIRED_TUNING = Tuning(n0=1.0, single_prior=(0.0947, 0.0, 0.0), adapt_paired=(0.5, 0.5, 0.5), max_tone=0.12, max_cast=0.03, max_chroma=0.35, paired_n0=0.0)
SCHEMA = 'tonerelay.colormatch.style/1'


def learn(refs, originals=None):
    """refs: graded references (RGB16). originals: their ungraded originals for 'learn my edits'."""
    if not refs:
        raise ValueError('at least one reference is required')
    if originals is not None and len(originals) != len(refs):
        raise ValueError('each reference needs its own original')
    tuning = PAIRED_TUNING if originals is not None else UNPAIRED_TUNING
    with warnings.catch_warnings():
        warnings.simplefilter('ignore', RuntimeWarning)   # all-NaN statistics are expected and handled
        return estimate(list(refs), None if originals is None else list(originals), tuning=tuning)


def apply(target, style, controls: Controls = Controls(), masks=None):
    if controls.strength <= 0:   # exact no-op (the OKLab round trip alone moves values by ~36/65535)
        return np.asarray(target, np.uint16).copy(), {'weights': {}, 'clip_fraction': None}
    tuning = PAIRED_TUNING if style.mode == 'paired' else UNPAIRED_TUNING
    with warnings.catch_warnings():
        warnings.simplefilter('ignore', RuntimeWarning)
        return render(target, style, controls, masks, tuning)


def to_dict(style):
    return dict(schema=SCHEMA, engine=VERSION, frozen=FROZEN, mode=style.mode, n=style.n,
                disp=None if style.disp is None else np.asarray(style.disp, np.float32).round(6).tolist(),
                target_stats={k: [None if not np.isfinite(x) else float(x) for x in np.ravel(v)] for k, v in style.target_stats.items()},
                confidence=dict(style.confidence))


def from_dict(d):
    if d.get('schema') != SCHEMA or d.get('engine') != VERSION:
        raise ValueError('unsupported style record')
    disp = None if d['disp'] is None else np.asarray(d['disp'], np.float32)
    stats_ = {k: np.asarray([np.nan if v is None else v for v in vals], float) for k, vals in d['target_stats'].items()}
    return Style(d['mode'], int(d['n']), disp, stats_, dict(d['confidence']))
