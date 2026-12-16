"""AI Color Matching 3.0 · P1 research engine (CPU, deterministic, replayable).

Layer contract (each layer is separate in the recipe and in the code):

  0. camera profile     - NOT edited here. Input is the encoded sRGB16 rendering the
                          editor already produced (RAW decode + camera matrix). Recorded
                          as ``input_domain`` so a replay can refuse a different domain.
  1. white balance      - von Kries gains in linear sRGB, estimated from the global part
                          of the reference neutral cast. Optional, can be guarded.
  2. global creative look - tone curve, per-tone-band neutral cast (split toning) and
                          chroma gain. Location-free, exportable as a 33^3 / 64^3 cube.
  3. spatial semantic guard - per-region masks with 0-100 % strength and a tone-pass
                          fraction. Never representable by a global cube.
  4. scene intrinsic colour - what the guard preserves: the original pixel's OKLab
                          chroma (and, with tone_pass < 1, lightness) in protected regions.

Single RGB images cannot identify reflectance spectra, illuminant and grade uniquely;
the estimator below only transfers differences that exceed the spread observed
between *ungraded* images (null calibration) and abstains otherwise.
"""
from __future__ import annotations

from dataclasses import dataclass, field, asdict, replace
from hashlib import sha256
import base64
import json
from pathlib import Path

import cv2
import numpy as np

from tone_relay.color import (apply_cube, as_float, lab_to_rgb, linear_to_srgb, rgb_to_lab,
                              smoothstep, srgb_to_linear, to_u16)

from .masks import REGIONS, Refine, Stroke, apply_strokes, refine, masks_digest, stroke_dict

SCHEMA = 'tonerelay.colormatch.p1/1'
ENGINE_VERSION = 'p1.2'   # p1.1: refine core, pairing v3; p1.2: unguarded pixels pass through, threaded strips
QUANT = (.005, .05, .25, .5, .75, .95, .995)
BANDS = (.30, .55, .80)                     # OKLab L centres for shadow / mid / highlight neutrals
DIMS = [f'q{q}' for q in QUANT] + [f'cast_{b}_{c}' for b in ('s', 'm', 'h') for c in 'ab'] + ['chroma']
CALIBRATION = Path(__file__).with_name('null_calibration.json')


def sha(image):
    return sha256(np.ascontiguousarray(image).tobytes()).hexdigest()


def checked(image):
    if not isinstance(image, np.ndarray) or image.ndim != 3 or image.shape[-1] != 3 or image.dtype != np.uint16:
        raise ValueError('P1 expects encoded sRGB16 H×W×3 input')
    if min(image.shape[:2]) < 8:
        raise ValueError('Image too small')
    return image


# =============================================================== recipe
@dataclass(frozen=True)
class WhiteBalance:
    gains: tuple = (1., 1., 1.)          # linear sRGB multipliers, luminance-normalised
    guarded: bool = True                 # True: protected regions keep their original white balance

    def active(self):
        return not np.allclose(self.gains, 1, atol=1e-6)


@dataclass(frozen=True)
class Look:
    """Global creative look in OKLab. All fields bounded; identity by default."""
    tone_x: tuple = ()                   # monotone lightness map knots (OKLab L)
    tone_y: tuple = ()
    cast: tuple = ((0., 0.),) * 3        # (a, b) offsets for shadow / mid / highlight neutrals
    chroma: float = 1.

    def __post_init__(self):
        if len(self.tone_x) != len(self.tone_y):
            raise ValueError('Tone knots mismatch')
        if self.tone_x and (np.any(np.diff(self.tone_x) <= 0) or np.any(np.diff(self.tone_y) < 0)):
            raise ValueError('Tone map must be monotone')
        if not (.25 <= self.chroma <= 2.5) or np.abs(np.asarray(self.cast)).max() > .12:
            raise ValueError('Look outside research bounds')

    def identity(self):
        return (not self.tone_x or np.allclose(self.tone_x, self.tone_y, atol=1e-6)) and \
            np.allclose(self.cast, 0, atol=1e-6) and abs(self.chroma - 1) < 1e-6

    def transform_lab(self, lab):
        out = np.array(lab, np.float32, copy=True)
        l = out[..., 0]
        if self.tone_x:
            out[..., 0] = np.interp(l, self.tone_x, self.tone_y)
        c = np.hypot(out[..., 1], out[..., 2])
        # chroma gain, softened near neutral so noise is not amplified
        gain = 1 + (self.chroma - 1) * smoothstep(.004, .03, c)
        out[..., 1:] *= gain[..., None]
        w = band_weights(out[..., 0])
        offset = np.einsum('...k,kc->...c', w, np.asarray(self.cast, np.float32))
        # offsets act fully on low/mid chroma, taper for saturated colours (gamut safety)
        out[..., 1:] += offset * (1 - .5 * smoothstep(.08, .22, c))[..., None]
        return out

    def cube(self, n=33):
        if n not in (33, 64):
            raise ValueError('Supported cube sizes: 33 and 64 (65 is rejected by current readers)')
        axis = np.linspace(0, 1, n, dtype=np.float32)
        rgb = np.stack(np.meshgrid(axis, axis, axis, indexing='ij'), -1)
        if self.identity():
            return rgb
        return lab_to_rgb(self.transform_lab(rgb_to_lab(rgb.reshape(-1, 3)))).reshape(rgb.shape).astype(np.float32)


def band_weights(l):
    centers = np.asarray(BANDS, np.float32)
    d = (np.asarray(l, np.float32)[..., None] - centers) / .16
    w = np.exp(-.5 * d * d)
    return w / np.maximum(w.sum(-1, keepdims=True), 1e-6)


@dataclass(frozen=True)
class Region:
    name: str
    strength: float = 0.                 # 0 = take the look, 1 = keep intrinsic colour
    tone_pass: float = 1.                # fraction of the look's lightness change allowed inside

    def __post_init__(self):
        if self.name not in REGIONS or not (0 <= self.strength <= 1 and 0 <= self.tone_pass <= 1):
            raise ValueError(f'Invalid region {self.name}')


MODES = {
    # people keep their own colour, still follow the look's tonal shape (no luminance seams)
    'person': dict(face=1., skin=1., hair=.85, clothes=.8, background=0., sky=0.),
    # environment keeps its intrinsic colours, people take the look
    'scene': dict(face=0., skin=0., hair=0., clothes=0., background=.75, sky=.85),
    'full': dict(face=0., skin=0., hair=0., clothes=0., background=0., sky=0.),
}


def preset(mode, tone_pass=1.):
    return tuple(Region(k, v, tone_pass) for k, v in MODES[mode].items())


@dataclass(frozen=True)
class Recipe:
    source_sha: str | None
    look: Look = Look()
    wb: WhiteBalance = WhiteBalance()
    regions: tuple = ()
    refine: Refine = Refine()
    strokes: tuple = ()
    strength: float = 1.
    mode: str = 'custom'
    cube_size: int = 33
    blend_space: str = 'oklab'           # 'oklab' (P1) | 'rgb' (P0 B behaviour)
    input_domain: str = 'encoded-sRGB16'
    mask_provenance: dict = field(default_factory=dict)
    fit: dict = field(default_factory=dict)  # estimator evidence, confidence, references, reasons
    cube: np.ndarray | None = field(default=None, compare=False)  # fitted global look; replaces `look`
    schema: str = SCHEMA
    engine: str = ENGINE_VERSION

    def __post_init__(self):
        if not 0 <= self.strength <= 1 or self.cube_size not in (33, 64) or self.blend_space not in ('oklab', 'rgb'):
            raise ValueError('Invalid recipe')

    def global_cube(self):
        return self.cube if self.cube is not None else self.look.cube(self.cube_size)

    def global_identity(self):
        return self.cube is None and self.look.identity()

    def to_json(self):
        d = asdict(self)
        d['strokes'] = [stroke_dict(s) for s in self.strokes]
        if self.cube is not None:
            c = np.ascontiguousarray(self.cube, np.float32)
            d['cube'] = dict(size=int(len(c)), sha256=sha256(c.tobytes()).hexdigest(),
                             float32_base64=base64.b64encode(c.tobytes()).decode())
        return json.dumps(d, sort_keys=True, allow_nan=False, default=_jsonable)

    @staticmethod
    def from_json(text):
        d = json.loads(text)
        if d.get('schema') != SCHEMA:
            raise ValueError('Unknown recipe schema')
        lk = d['look']
        d['look'] = Look(tuple(lk['tone_x']), tuple(lk['tone_y']), tuple(map(tuple, lk['cast'])), lk['chroma'])
        d['wb'] = WhiteBalance(tuple(d['wb']['gains']), d['wb']['guarded'])
        d['regions'] = tuple(Region(**r) for r in d['regions'])
        d['refine'] = Refine(**{'core': None, **d['refine']})   # pre-p1.1 recipes had no core
        d['strokes'] = tuple(Stroke(**{**s, 'points': tuple(map(tuple, s['points']))}) for s in d['strokes'])
        if d.get('cube') is not None:
            c = d['cube']
            raw = base64.b64decode(c['float32_base64'])
            if sha256(raw).hexdigest() != c['sha256']:
                raise ValueError('Recipe cube digest mismatch')
            n = c['size']
            d['cube'] = np.frombuffer(raw, np.float32).reshape(n, n, n, 3).copy()
        return Recipe(**d)

    def for_image(self, image):
        """Bind a template recipe (batch) to a new immutable original. Never carries masks or fit
        evidence of a previous photograph."""
        return replace(self, source_sha=sha(checked(image)), mask_provenance={}, strokes=())


def _jsonable(x):
    if isinstance(x, (np.floating, np.integer)):
        return x.item()
    if isinstance(x, np.ndarray):
        return x.tolist()
    raise TypeError(type(x))


# =============================================================== rendering
# p1.1: region masks are fractions of one partition (softmax classes / coverage), so strengths add.
# p1.0 used a probabilistic union, which protected a pixel split 50/50 between hair and face at
# only 75 % even with both regions at 100 %. Kept selectable for reproducing p1.0 results.
UNION = 'additive'
GUARD_MAX_PIXELS = 12_000_000
PASS_UNGUARDED = True   # p1.2 (False reproduces p1.1 bit-exactly)
THREADS = max(1, min(8, __import__('os').cpu_count() or 1))   # masks / guard weights are computed at most at this size


def guard_weight(recipe, masks, image, max_pixels=GUARD_MAX_PIXELS):
    """Soft union of strength-scaled, refined region masks.

    Above max_pixels the masks are refined at a working resolution (all refine lengths are
    fractions of the short side, so the result is resolution-independent) and the two weight
    planes are upsampled as float16. At or below max_pixels the computation is full-size.
    """
    h, w = image.shape[:2]
    scale = min(1., float(np.sqrt(max_pixels / (h * w))))
    if scale < 1:
        ws = (max(8, round(w * scale)), max(8, round(h * scale)))
        work = cv2.resize(image, ws, interpolation=cv2.INTER_AREA)
    else:
        work = image
    shape = work.shape[:2]
    planes = {k: (v if v.shape == shape else cv2.resize(np.asarray(v, np.float32), shape[::-1], interpolation=cv2.INTER_AREA))
              for k, v in masks.items()}
    if recipe.strokes:
        planes = apply_strokes(planes, recipe.strokes, shape)
    weight = np.zeros(shape, np.float32)
    tone_lock = np.zeros(shape, np.float32)
    for r in recipe.regions:
        if r.strength <= 0 or r.name not in planes:
            continue
        m = refine(planes[r.name], work, recipe.refine) * r.strength
        if UNION == 'probabilistic':           # p1.0 behaviour (under-protects class borders)
            tone_lock = np.maximum(tone_lock, m * (1 - r.tone_pass))
            weight = 1 - (1 - weight) * (1 - m)
        else:                                  # region planes are coverage fractions of one partition
            tone_lock += m * (1 - r.tone_pass)
            weight += m
    weight = np.clip(weight, 0, 1)
    tone_lock = np.clip(tone_lock, 0, 1)
    if scale < 1:
        weight = cv2.resize(weight, (w, h), interpolation=cv2.INTER_LINEAR).astype(np.float16)
        tone_lock = cv2.resize(tone_lock, (w, h), interpolation=cv2.INTER_LINEAR).astype(np.float16)
    return weight, tone_lock


def apply_wb(x, gains):
    lin = srgb_to_linear(x) * np.asarray(gains, np.float32)
    return np.clip(linear_to_srgb(lin), 0, 1)


def render(original, recipe: Recipe, masks=None, *, verify=True, return_weight=False):
    """Pure function of (immutable original, recipe, masks). Never reads earlier output."""
    checked(original)
    if verify and recipe.source_sha is not None and recipe.source_sha != sha(original):
        raise ValueError('Recipe is bound to a different original (cross-photo contamination guard)')
    needs_masks = any(r.strength > 0 for r in recipe.regions)
    if needs_masks and masks is None:
        raise ValueError('Guard requested but no masks supplied')
    weight = tone_lock = None
    if needs_masks:
        weight, tone_lock = guard_weight(recipe, masks, original)
    out = np.empty_like(original)
    cube = recipe.global_cube()
    identity = recipe.global_identity()

    def strip(y0, rows=256):
        s = slice(y0, y0 + rows)
        src = as_float(original[s])      # strip-wise: no full-frame float copy
        wb = apply_wb(src, recipe.wb.gains) if recipe.wb.active() else src
        looked = apply_cube(wb, cube) if not identity else wb
        # what a protected pixel may receive: unguarded WB or nothing
        base = wb if (recipe.wb.active() and not recipe.wb.guarded) else src
        if weight is None:
            res = looked
        elif recipe.blend_space == 'rgb':        # P0 B: straight RGB mix, tone locked too
            w = weight[s, ..., None].astype(np.float32)
            res = looked + (base - looked) * w
        else:
            w, t = weight[s].astype(np.float32), tone_lock[s].astype(np.float32)
            res = looked.copy()
            # p1.2: only guarded pixels take the OKLab round trip; unguarded pixels are the look itself
            sel = (w > 0) | (t > 0) if PASS_UNGUARDED else np.ones(w.shape, bool)
            if sel.any():
                la, lb = rgb_to_lab(looked[sel]), rgb_to_lab(base[sel])
                ws, ts = w[sel][:, None], t[sel]
                mix = la.copy()
                mix[:, 1:] = la[:, 1:] + (lb[:, 1:] - la[:, 1:]) * ws
                mix[:, 0] = la[:, 0] + (lb[:, 0] - la[:, 0]) * ts
                res[sel] = lab_to_rgb(mix)
        if recipe.strength < 1:
            res = src + (res - src) * recipe.strength
        out[s] = to_u16(res)

    starts = range(0, len(original), 256)
    if THREADS > 1 and len(original) > 1024:
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(THREADS) as pool:
            list(pool.map(strip, starts))
    else:
        for y0 in starts:
            strip(y0)
    return (out, weight) if return_weight else out


def export_cube(recipe, n=None):
    """Global part only (WB + look). The spatial guard is deliberately absent."""
    n = n or recipe.cube_size
    axis = np.linspace(0, 1, n, dtype=np.float32)
    rgb = np.stack(np.meshgrid(axis, axis, axis, indexing='ij'), -1)
    flat = rgb.reshape(-1, 3)
    if recipe.wb.active():
        flat = apply_wb(flat, recipe.wb.gains)
    if not recipe.global_identity():
        cube = recipe.global_cube()
        flat = apply_cube(flat, cube if len(cube) == n else _resize_cube(cube, n))
    if recipe.strength < 1:
        flat = rgb.reshape(-1, 3) + (flat - rgb.reshape(-1, 3)) * recipe.strength
    return flat.reshape(rgb.shape).astype(np.float32)


def _resize_cube(cube, n):
    axis = np.linspace(0, 1, n, dtype=np.float32)
    grid = np.stack(np.meshgrid(axis, axis, axis, indexing='ij'), -1)
    return apply_cube(grid.reshape(-1, 3), cube).reshape(grid.shape).astype(np.float32)


# =============================================================== estimator (E1: descriptor shrinkage)
def _analysis(image, side=320):
    x = as_float(checked(image))
    h, w = x.shape[:2]
    s = side / max(h, w)
    if s < 1:
        x = cv2.resize(x, (max(8, round(w * s)), max(8, round(h * s))), interpolation=cv2.INTER_AREA)
    return rgb_to_lab(np.clip(x, 0, 1))


def _neutral(lab_pixels, center):
    l, a, b = lab_pixels[:, 0], lab_pixels[:, 1], lab_pixels[:, 2]
    c = np.hypot(a, b)
    sel = (np.abs(l - center) < .11) & (c < .06)
    if sel.sum() < 40:
        return np.array([np.nan, np.nan])
    cs = c[sel]
    keep = cs <= np.quantile(cs, .4)
    return np.median(lab_pixels[sel][keep][:, 1:], axis=0)


def _descriptor(lab_pixels):
    l = lab_pixels[:, 0]
    q = np.quantile(l, QUANT)
    casts = np.concatenate([_neutral(lab_pixels, c) for c in BANDS])
    c = np.hypot(lab_pixels[:, 1], lab_pixels[:, 2])
    sel = (c > .015) & (l > .25) & (l < .92)
    chroma = np.log(np.median(c[sel])) if sel.sum() > 50 else np.nan
    return np.concatenate([q, casts, [chroma]])


def describe(image, *, tiles=6, boots=24, seed=0):
    """Style descriptor and its tile-bootstrap standard deviation (sampling uncertainty)."""
    lab = _analysis(image)
    h, w = lab.shape[:2]
    ty = (np.arange(h) * tiles) // h
    tx = (np.arange(w) * tiles) // w
    tile = (ty[:, None] * tiles + tx[None]).ravel()
    flat = lab.reshape(-1, 3)
    d = _descriptor(flat)
    rng = np.random.default_rng(seed)
    groups = [np.flatnonzero(tile == t) for t in range(tiles * tiles)]
    samples = []
    for _ in range(boots):
        pick = rng.integers(0, len(groups), len(groups))
        samples.append(_descriptor(flat[np.concatenate([groups[i] for i in pick])]))
    samples = np.array(samples)
    with np.errstate(invalid='ignore'):
        sd = np.nanstd(samples, 0)
    sd[~np.isfinite(sd)] = np.inf
    missing = ~np.isfinite(d)
    sd[missing] = np.inf
    # hue concentration: a single dominant hue makes the neutral estimate unreliable
    ab = flat[:, 1:]
    c = np.linalg.norm(ab, axis=1)
    concentration = float(np.linalg.norm(ab.mean(0)) / max(c.mean(), 1e-6))
    return dict(d=d, sd=sd, concentration=concentration, quantiles=d[:len(QUANT)])


def load_calibration():
    if not CALIBRATION.is_file():
        raise FileNotFoundError('null_calibration.json missing: run research.color_match_p1.calibrate')
    data = json.loads(CALIBRATION.read_text())
    return np.array(data['sigma_delta'], np.float64), data


@dataclass(frozen=True)
class FitConfig:
    k: float = 1.0                # soft-threshold in units of total sigma
    outlier: float = 2.5          # normalised distance from consensus to reject a reference
    min_agreement: float = .5     # retained weight fraction below which the fit is 'conflict'
    concentration_limit: float = .6
    wb_from_cast: bool = True     # move the global (band-mean) cast into the WB layer


def _soft(x, t):
    return np.sign(x) * np.maximum(np.abs(x) - t, 0)


def fit(source, references, weights=None, cfg: FitConfig = FitConfig()):
    """Estimate a transferable look. Returns (Look, WhiteBalance, evidence)."""
    if not references:
        raise ValueError('Need at least one reference')
    weights = np.ones(len(references)) if weights is None else np.asarray(weights, np.float64)
    if weights.shape != (len(references),) or not np.isfinite(weights).all() or (weights < 0).any() or weights.max() <= 0:
        raise ValueError('Invalid reference weights')
    sigma_null, _ = load_calibration()
    # sigma_delta was measured on differences of two ungraded images, i.e. sqrt(2) x the
    # per-image content spread. The source's own deviation is shared by every reference,
    # so it must not be averaged away across references.
    pop = sigma_null / np.sqrt(2)
    src = describe(source)
    deltas, sigmas, notes = [], [], []
    for i, ref in enumerate(references):
        r = describe(ref, seed=i + 1)
        dlt = r['d'] - src['d']
        sig = np.sqrt(pop ** 2 + r['sd'] ** 2)          # reference-specific part only
        note = []
        cast = slice(len(QUANT), len(QUANT) + 6)
        if r['concentration'] > cfg.concentration_limit or src['concentration'] > cfg.concentration_limit:
            sig[cast] *= 3.            # dominant-hue scene: neutral cast is ambiguous with content
            note.append('dominant hue: cast evidence down-weighted')
        miss = ~np.isfinite(dlt)
        if miss[cast].sum() >= 4:
            note.append('too few neutral samples for cast')
        dlt[miss] = 0.
        sig[miss] = np.inf
        deltas.append(dlt)
        sigmas.append(sig)
        notes.append(note)
    shared = np.sqrt(pop ** 2 + src['sd'] ** 2)
    deltas, sigmas = np.array(deltas), np.array(sigmas)
    z = np.where(np.isfinite(sigmas), deltas / np.sqrt(sigmas ** 2 + shared ** 2), 0.)
    # ---- multi-reference consensus: weighted median per dimension, reject outliers
    keep = weights > 0
    if keep.sum() >= 2:
        med = np.array([_wmedian(z[keep, j], weights[keep]) for j in range(z.shape[1])])
        dist = np.sqrt(np.mean((z - med) ** 2, axis=1))
        rejected = keep & (dist > cfg.outlier)
        if rejected.all() or weights[keep & ~rejected].sum() < cfg.min_agreement * weights[keep].sum():
            status = 'conflict'
            rejected = np.zeros_like(rejected)
        else:
            status = 'consensus' if not rejected.any() else 'consensus-with-rejection'
        keep = keep & ~rejected
    else:
        dist = np.zeros(len(references))
        rejected = np.zeros(len(references), bool)
        status = 'single'
    w = weights * keep
    w = w / w.sum()
    finite = np.isfinite(sigmas)
    inv = np.where(finite, 1 / np.maximum(sigmas, 1e-9) ** 2, 0.) * w[:, None]
    est = np.where(inv.sum(0) > 0, (inv * deltas).sum(0) / np.maximum(inv.sum(0), 1e-12), 0.)
    # sigma of the combined estimate, plus between-reference spread (disagreement)
    combined_sd = np.where(inv.sum(0) > 0, np.sqrt(np.sum(w[:, None] ** 2 * np.where(finite, sigmas, 0) ** 2, 0)), np.inf)
    spread = np.sqrt(np.sum(w[:, None] * (deltas - est) ** 2, 0))
    total = np.sqrt(combined_sd ** 2 + shared ** 2 + spread ** 2)
    shrunk = np.where(np.isfinite(total), _soft(est, cfg.k * total), 0.)
    if status == 'conflict':
        shrunk *= 0
    look, wb = _params(src, shrunk, cfg)
    zscore = np.where(np.isfinite(total), np.abs(est) / np.maximum(total, 1e-9), 0)
    significant = [DIMS[j] for j in np.flatnonzero(shrunk != 0)]
    abstain = look.identity() and not wb.active()
    reasons = []
    if abstain:
        reasons.append('no style difference above the ungraded-image spread: keep original'
                       if status != 'conflict' else 'references disagree: keep original')
    for i, n in enumerate(notes):
        reasons.extend(f'ref{i}: {x}' for x in n)
    for i in np.flatnonzero(rejected):
        reasons.append(f'ref{i}: rejected as outlier (distance {dist[i]:.2f})')
    evidence = dict(status=status, abstain=bool(abstain), significant=significant,
                    z=dict(zip(DIMS, map(float, zscore))), estimate=dict(zip(DIMS, map(float, est))),
                    transferred=dict(zip(DIMS, map(float, shrunk))), rejected=[int(i) for i in np.flatnonzero(rejected)],
                    distance=[float(x) for x in dist], weights=[float(x) for x in w], reasons=reasons,
                    confidence=float(np.clip(np.max(zscore) / 4, 0, 1)) if not abstain else 0.,
                    config=asdict(cfg))
    return look, wb, evidence


def _wmedian(v, w):
    o = np.argsort(v, kind='stable')
    cw = np.cumsum(w[o])
    return float(v[o][np.searchsorted(cw, .5 * cw[-1])])


def _params(src, delta, cfg):
    nq = len(QUANT)
    q = src['quantiles']
    dq = delta[:nq]
    # tone map: knots at the source quantiles, endpoints follow the floor/ceiling changes
    x = np.r_[0., q, 1.]
    y = np.r_[max(0., dq[0]), q + dq, 1. + min(0., dq[-1])]
    x, idx = np.unique(x, return_index=True)
    y = y[idx]
    y = np.clip(y, 0, 1)
    # enforce a minimum positive slope so that the map stays invertible and seam-free
    slope = np.maximum(np.diff(y) / np.maximum(np.diff(x), 1e-6), .25)
    y = np.r_[y[0], y[0] + np.cumsum(slope * np.diff(x))]
    if y[-1] > 1:
        y = y[0] + (y - y[0]) * (1 - y[0]) / (y[-1] - y[0])
    cast = delta[nq:nq + 6].reshape(3, 2)
    gains = (1., 1., 1.)
    if cfg.wb_from_cast and np.any(cast):
        g = cast.mean(0)
        if np.any(g):
            gains = _gains_for_cast(g)
            cast = cast - g
    chroma = float(np.exp(np.clip(delta[-1], -1.2, .8)))
    look = Look(tuple(map(float, x)), tuple(map(float, y)), tuple(map(lambda r: tuple(map(float, r)), np.clip(cast, -.12, .12))),
                float(np.clip(chroma, .25, 2.5)))
    if np.allclose(x, y, atol=1e-6):
        look = replace(look, tone_x=(), tone_y=())
    return look, WhiteBalance(gains)


def _gains_for_cast(ab):
    """Linear sRGB von Kries gains that move a mid-grey by the given OKLab (a, b)."""
    grey = np.array([[.6, 0, 0]], np.float32)
    target = np.array([[.6, ab[0], ab[1]]], np.float32)
    from tone_relay.color import lab_to_linear
    g0, g1 = lab_to_linear(grey)[0], lab_to_linear(target)[0]
    gains = g1 / np.maximum(g0, 1e-6)
    gains /= gains @ np.array([.2126, .7152, .0722])
    return tuple(map(float, np.clip(gains, .5, 2.)))


# =============================================================== Scene 2.2 baselines
def scene22_cube(source, references, weights=None):
    from tone_relay.color import build_cube, fit_match
    from tone_relay.scene_match import combine_scenes, sample_scene
    weights = [1.] * len(references) if weights is None else list(weights)
    group = combine_scenes(tuple(sample_scene(r) for r in references), tuple(weights))
    return build_cube(fit_match(source, group, 'scene'), tone=1., chroma=1., protect=.4, size=33)


def p0_b_weight(masks):
    """Exactly P0 B's protection field: smoothstep(.16, .78, skin + hair + wardrobe)."""
    w = masks['face'] + masks['skin'] + masks['hair'] + masks['clothes']
    return smoothstep(.16, .78, w).astype(np.float32)


def render_cube_guarded(original, cube, weight=None, *, space='rgb', tone_pass=0.):
    """Apply an arbitrary global cube (e.g. Scene 2.2) with an optional guard weight, strip-wise."""
    checked(original)
    out = np.empty_like(original)
    for y0 in range(0, len(original), 256):
        s = slice(y0, y0 + 256)
        x = as_float(original[s])
        mapped = apply_cube(x, cube)
        if weight is None:
            out[s] = to_u16(mapped)
            continue
        w = np.asarray(weight[s], np.float32)[..., None]
        if space == 'rgb':
            out[s] = to_u16(mapped + (x - mapped) * w)
            continue
        la, lb = rgb_to_lab(mapped), rgb_to_lab(x)
        mix = la.copy()
        mix[..., 1:] += (lb[..., 1:] - la[..., 1:]) * w
        mix[..., 0] += (lb[..., 0] - la[..., 0]) * w[..., 0] * (1 - tone_pass)
        out[s] = to_u16(lab_to_rgb(mix))
    return out
