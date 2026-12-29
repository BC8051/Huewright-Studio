"""Creative Rays P7 engine: image-space light scattering for photographs (P6 pipeline, refined).

Stages, each cached separately (see `FieldCache`) so a slider only recomputes what it affects:

  A  scatter   emitter (photo highlights and/or a finite-area source with gobo, on a padded canvas,
               multiplied by occluders) → ray texture → per-beam length → multi-pass gather (C core).
  B  look      softness, beam definition (density), beam/veil separation, air haze & glow (the *veil*
               part), long-distance falloff, air-medium density variation. Output: two linear RGB maps,
               `beam` and `veil`, at the work resolution.
  C  receiver  where light may be added, separately for beams and veil: dark keep, veil dark keep,
               subject protection, near-depth share (beams / veil), dark-and-near silhouettes, brushes.
               Refined edge-aware at output resolution with a guided filter on the photo's luminance.
  D  composite light colour (natural / creative), intensity, opacity, material-colour protection,
               highlight shoulder — per output pixel, in scene-linear, row strips (40/61 MP safe).

What P7 changes against P6 (creative_p6/crays/engine.py):
  * beam texture — gamma-gap beam spacing (irregularity), log-normal widths with a soft shoulder,
    soft-union of beams, 4-octave fBm shimmer at non-harmonic frequencies, per-beam length via a
    per-ray decay (C core), 2-D seeded medium in ray coordinates (local beam gaps on the emitter side,
    density variation along the beams). No fixed equal-angle spokes.
  * beam vs veil — the light is split into a beam part (local floor removed: `separation`) and a veil
    part (haze, glow). Darks and near depth can keep beams while refusing the veil.
  * colour — `material_protect` re-expresses added light on saturated materials as illumination of
    that material (color.material_protect); natural vs creative light colour.
  * protection — veil dark keep, near veil, dark-and-near silhouettes, depth trust, occluder feather.
  * speed — stage caching, intensity / colour / opacity without a field recompute, composite
    coefficients pre-multiplied at work resolution (one 6-channel warp per strip), portable threads.

Determinism: OpenCV/numpy ops used are deterministic; C core has no fast-math / FMA contraction and its
output does not depend on the thread count; RNG is PCG64 seeded from `seed`.
"""
from __future__ import annotations

import math
import time
from dataclasses import dataclass, field as dfield

import cv2
import numpy as np

from . import native
from .color import LUMA, light_colour, linear_to_srgb, material_protect, shoulder, srgb_to_linear
from .params import Rays

QUALITY = {
    'drag_lo': dict(work=384, n=6, passes=3),    # P8: interactive drag on slow machines (adaptive, see Lab)
    'drag': dict(work=512, n=8, passes=3),       # interactive drag (with a smaller display composite)
    'draft': dict(work=640, n=10, passes=3),     # slider moves
    'preview': dict(work=1024, n=14, passes=3),  # viewer, after release
    'final': dict(work=1600, n=18, passes=3),    # export / comparisons
}

SCATTER_KEYS = ('mode', 'x', 'y', 'direction', 'divergence', 'spread', 'cone_softness', 'source_size',
                'source_ev', 'gobo', 'gobo_cols', 'gobo_rows', 'gobo_bar', 'gobo_aspect', 'gobo_angle',
                'threshold', 'knee', 'hdr_boost', 'source_chroma', 'chroma_gate', 'length', 'decay',
                'beam_count', 'beam_width', 'texture', 'shimmer', 'seed', 'irregularity', 'width_var',
                'length_var', 'beam_gaps', 'medium_scale', 'depth_cut', 'depth_trust', 'occlude_feather')
LOOK_KEYS = ('softness', 'density', 'separation', 'haze', 'glow', 'distance_falloff', 'falloff_power',
             'medium', 'medium_scale', 'physical_mix')
RECV_KEYS = ('dark_keep', 'dark_level', 'subject_protect', 'fg_mix', 'depth_cut', 'feather', 'veil_dark_keep',
             'near_veil', 'fg_dark_keep', 'depth_trust')
COMP_KEYS = ('intensity_ev', 'temperature', 'tint', 'color_mode', 'light_hue', 'light_sat', 'material_protect',
             'opacity', 'blend', 'shoulder')

_LUT8 = srgb_to_linear(np.arange(256, dtype=np.float32) / 255.)
_LUT16 = None


def to_linear(img):
    """uint8/uint16 sRGB-encoded → float32 linear; float input is taken as linear."""
    global _LUT16
    if img.dtype == np.uint8:
        return _LUT8[img]
    if img.dtype == np.uint16:
        if _LUT16 is None:
            _LUT16 = srgb_to_linear(np.arange(65536, dtype=np.float32) / 65535.)
        return _LUT16[img]
    return np.asarray(img, np.float32)


def smoothstep(a, b, x):
    if np.isscalar(a) and np.isscalar(b) and a == b:
        return (np.asarray(x) >= a).astype(np.float32)
    t = np.clip((np.asarray(x, np.float32) - a) / (np.asarray(b, np.float32) - a), 0., 1.)
    return t * t * (3. - 2. * t)


@dataclass
class Aux:
    """Optional inputs (any resolution, resized internally). All 0..1 float."""
    depth: np.ndarray | None = None     # nearness, 1 = near (Depth Anything convention)
    subject: np.ndarray | None = None   # subject alpha
    occlude: np.ndarray | None = None   # brush: blocks emission (casts ray shadows)
    protect: np.ndarray | None = None   # brush: no light added here
    clear: np.ndarray | None = None     # brush: light allowed regardless of protection
    physical: np.ndarray | None = None  # C3: P5 added light, linear RGB
    rev: int = 0                        # bump after editing a brush array in place

    def key(self):
        """Identity of the aux arrays (object ids + shapes) and `rev`: cache invalidation without hashing."""
        return (self.rev,) + tuple((k, id(v), None if v is None else v.shape)
                                   for k, v in self.__dict__.items() if k != 'rev')


def _resize(a, w, h, interp=cv2.INTER_AREA):
    if a is None:
        return None
    a = np.asarray(a, np.float32)
    if a.shape[1] == w and a.shape[0] == h:
        return a
    if a.shape[1] < w:
        interp = cv2.INTER_LINEAR
    return cv2.resize(a, (w, h), interpolation=interp)


def _blur(a, sigma):
    if sigma <= .3:
        return a
    return cv2.GaussianBlur(a, (0, 0), sigma, borderType=cv2.BORDER_REPLICATE)


def _wide_blur(a, sigma):
    if sigma < 6:
        return _blur(a, sigma)
    h, w = a.shape[:2]
    f = 4
    s = cv2.resize(a, (max(1, w // f), max(1, h // f)), interpolation=cv2.INTER_AREA)
    s = cv2.GaussianBlur(s, (0, 0), sigma / f, borderType=cv2.BORDER_REPLICATE)
    return cv2.resize(s, (w, h), interpolation=cv2.INTER_LINEAR)


# ---------------------------------------------------------------- geometry (P6, unchanged)
@dataclass
class Geo:
    w: int
    h: int
    D: float
    ax: float
    ay: float
    dx: float
    dy: float
    pad: tuple
    parallel: bool
    lx: float
    ly: float
    ext_total: float
    angular_cone: bool


def geometry(p: Rays, w, h):
    D = math.hypot(w, h)
    ax, ay = p.x * w, p.y * h
    a = math.radians(p.direction)
    dx, dy = math.cos(a), math.sin(a)
    need = 0.
    if p.mode in ('manual', 'both'):
        need = max(p.source_size * D * 1.6, 3.)
    cap = 1.0 * D

    def outside(px, py):
        return max(-px + need, px + need - w, -py + need, py + need - h, 0.)
    if p.mode in ('manual', 'both') and outside(ax, ay) > cap:
        for _ in range(64):
            if outside(ax, ay) <= cap:
                break
            ax += dx * .05 * D
            ay += dy * .05 * D
    edge = .12 * D
    left = max(0., -(ax - need)) + (edge if ax < 0 else 0.)
    top = max(0., -(ay - need)) + (edge if ay < 0 else 0.)
    right = max(0., ax + need - w) + (edge if ax > w else 0.)
    bottom = max(0., ay + need - h) + (edge if ay > h else 0.)
    pad = tuple(int(math.ceil(min(v, cap + edge))) for v in (left, top, right, bottom))
    cx, cy = ax + pad[0], ay + pad[1]
    W2, H2 = w + pad[0] + pad[2], h + pad[1] + pad[3]
    div = p.divergence
    if div <= 1e-4:
        parallel = True
        lx, ly = -dx, -dy
        ext = p.length * 1.25 * D
    else:
        parallel = False
        dist = D * 2. * (1. - div) / div
        lx, ly = cx - dx * dist, cy - dy * dist
        corners = [(0, 0), (W2, 0), (0, H2), (W2, H2)]
        r_far = max(math.hypot(x - lx, y - ly) for x, y in corners)
        frac = min(.985, p.length * 1.25 * D / max(r_far, 1.))
        ext = -math.log(1. - frac) if frac > 0 else 0.
    return Geo(w, h, D, cx, cy, dx, dy, pad, parallel, lx, ly, ext, (not parallel) and div >= .5)


# ---------------------------------------------------------------- manual source shapes (P6)
def _shape(p: Rays, X, Y, g: Geo):
    r = max(p.source_size * g.D, 1.5)
    a = math.radians(p.gobo_angle)
    u = (X - g.ax) * math.cos(a) + (Y - g.ay) * math.sin(a)
    v = -(X - g.ax) * math.sin(a) + (Y - g.ay) * math.cos(a)
    aa = 1.0
    if p.gobo in ('window', 'blinds'):
        hw = r * math.sqrt(p.gobo_aspect)
        hh = r / math.sqrt(p.gobo_aspect)
        inside = smoothstep(-aa, aa, hw - np.abs(u)) * smoothstep(-aa, aa, hh - np.abs(v))
        cols, rows = (1, p.gobo_rows * 4) if p.gobo == 'blinds' else (p.gobo_cols, p.gobo_rows)
        cw, ch = 2 * hw / cols, 2 * hh / rows
        bar = p.gobo_bar * min(cw, ch) * (1. if p.gobo == 'window' else 2.5)
        fu = (u + hw) / cw
        fv = (v + hh) / ch
        du = np.abs(fu - np.round(fu)) * cw
        dv = np.abs(fv - np.round(fv)) * ch
        open_ = smoothstep(bar * .5 - aa, bar * .5 + aa, du) if p.gobo == 'window' else 1.
        open_ = open_ * smoothstep(bar * .5 - aa, bar * .5 + aa, dv)
        return inside * open_
    rr = np.hypot(u, v)
    if p.gobo == 'iris':
        ang = np.arctan2(v, u)
        k = 6
        rr = rr * np.cos(math.pi / k) / np.cos(((ang + math.pi / k) % (2 * math.pi / k)) - math.pi / k)
    disc = smoothstep(r + aa, r * .8 - aa, rr) if r > 4 else smoothstep(r + aa, 0., rr)
    if p.gobo == 'leaves':
        rng = np.random.Generator(np.random.PCG64(p.seed * 7919 + 11))
        holes = np.zeros_like(rr)
        for _ in range(48):
            t, q = rng.uniform(0, 2 * math.pi), r * math.sqrt(rng.uniform(0, 1))
            s = r * rng.uniform(.05, .16)
            hx, hy = q * math.cos(t), q * math.sin(t)
            holes = np.maximum(holes, np.exp(-((u - hx) ** 2 + (v - hy) ** 2) / (2 * s * s)))
        disc = disc * smoothstep(.45, .7, holes)
    return disc


# ---------------------------------------------------------------- P7 texture
def _vnoise1(u, f, rng, periodic):
    """1-D value noise on u ∈ [0,1) with f cells (smoothstep interpolation)."""
    f = max(1, int(f))
    k = rng.uniform(0, 1, f + 1)
    if periodic:
        k[-1] = k[0]
    x = np.clip(u, 0, 1) * f
    i = np.minimum(np.floor(x).astype(int), f - 1)
    fr = x - i
    fr = fr * fr * (3 - 2 * fr)
    return k[i] * (1 - fr) + k[i + 1] * fr


def beam_layout(p: Rays, periodic=True, rng=None):
    """Beam centres (u), widths and amplitudes: gamma-gap renewal process + log-normal widths."""
    rng = rng or np.random.Generator(np.random.PCG64(p.seed))
    K = p.beam_count
    shape = .8 + 60. * (1. - p.irregularity) ** 3
    gaps = rng.gamma(shape, 1. / shape, K)
    pos = np.cumsum(gaps)
    pos = pos / pos[-1]
    centres = (pos + rng.uniform()) % 1.
    if not periodic:
        centres = -.04 + 1.08 * centres
    base = (p.beam_width * .9 + .05) / K
    widths = base * np.clip(np.exp(rng.normal(0., .1 + .8 * p.width_var, K)), .25, 4.)
    amps = rng.uniform(.3, 1., K)
    return centres, widths, amps


def texture_lut(p: Rays, periodic=True, n=4096):
    """Seeded beam texture and per-beam length factor on u ∈ [0,1).

    Beams: K centres from a gamma-gap renewal process — shape ≈ 60 gives near-even spacing
    (irregularity 0), shape → 0.8 gives clusters and wide gaps (irregularity 1); log-normal widths
    (width_var); amplitudes uniform .3..1; profile = Gaussian core + 2.6× wider shoulder (35 %);
    beams combine as a soft union 1 − Π(1 − aᵢ·profᵢ), so overlaps do not saturate into flat bands.
    Shimmer: 4-octave fBm with lacunarity 2.17 (non-harmonic), so no single spatial frequency dominates.
    Length factor ℓ(u) ∈ [1 − length_var, 1]: value noise with ~one cell per beam.
    """
    rng = np.random.Generator(np.random.PCG64(p.seed))
    u = (np.arange(n, dtype=np.float64) + .5) / n
    K = p.beam_count
    if K > 0 and p.texture > 0:
        centres, widths, amps = beam_layout(p, periodic, rng)
        keep = np.ones(n)
        for c, s, a in zip(centres, widths, amps):
            dd = u - c
            if periodic:
                dd = dd - np.round(dd)
            prof = (np.exp(-.5 * (dd / s) ** 2) + .35 * np.exp(-.5 * (dd / (2.6 * s)) ** 2)) / 1.35
            keep *= 1. - a * prof
        beams = 1. - keep
    else:
        beams = np.ones(n)
        rng.gamma(1., 1., max(K, 1))  # keep the RNG stream layout independent of texture == 0
    t = (1. - p.texture) + p.texture * beams
    if p.shimmer > 0:
        f0 = max(8., 3. * K + 20.) * rng.uniform(.85, 1.2)
        nz, amp, tot = np.zeros(n), 1., 0.
        for o in range(4):
            f = f0 * 2.17 ** o
            nz += amp * _vnoise1(u, round(f) if periodic else math.ceil(f), rng, periodic)
            tot += amp
            amp *= .55
        nz /= tot
        t = t * (1. + 1.3 * p.shimmer * .2 * (nz - float(nz.mean())) / max(float(nz.std()), 1e-3))
    lf = np.ones(n)
    if p.length_var > 0:
        f = max(3, int(round(.8 * max(K, 4) + 3)))
        lf = 1. - p.length_var * _vnoise1(u, f, rng, periodic)
    return np.maximum(t, 0.).astype(np.float32), lf.astype(np.float32)


def ray_noise(u01, v01, seed, fu, fv, periodic_u, octaves=3):
    """Standardised 2-D fBm (mean 0, std 1 over the given pixels) in ray coordinates.

    A small seeded grid is sampled with bicubic remap (BORDER_WRAP across u when the angle wraps);
    cost is a few remaps at work resolution regardless of the noise scale.
    """
    rng = np.random.Generator(np.random.PCG64(seed))
    out = np.zeros(u01.shape, np.float32)
    amp = 1.
    for o in range(octaves):
        gu, gv = max(2, int(round(fu * 2.13 ** o))), max(2, int(round(fv * 2.13 ** o)))
        grid = rng.normal(0., 1., (gv + 4, gu + (0 if periodic_u else 4))).astype(np.float32)
        mx = (u01 * gu + (0. if periodic_u else 2.)).astype(np.float32)
        my = (v01 * gv + 2.).astype(np.float32)
        if periodic_u:
            # wrap in x, reflect in y: remap needs one border mode, so wrap is done by hand
            mx = np.mod(mx, gu).astype(np.float32)
            grid = np.concatenate([grid[:, -2:], grid, grid[:, :3]], 1)
            mx = mx + 2.
        out += amp * cv2.remap(grid, mx, my, cv2.INTER_CUBIC, borderMode=cv2.BORDER_REFLECT)
        amp *= .5
    s = float(out.std())
    return ((out - float(out.mean())) / max(s, 1e-6)).astype(np.float32)


def _ray_u(coord, g: Geo, L, T, w, h):
    """Texture coordinate u ∈ [0,1] (P6 rule: beams count across the visible frame)."""
    if g.parallel:
        corners = np.array([[L, T], [L + w, T], [L, T + h], [L + w, T + h]], np.float32)
        cs = corners[:, 0] * (-g.ly) + corners[:, 1] * g.lx
        return np.clip((coord - cs.min()) / max(float(cs.max() - cs.min()), 1.), 0, 1), False
    fx0, fy0, fx1, fy1 = L, T, L + w, T + h
    if fx0 <= g.lx <= fx1 and fy0 <= g.ly <= fy1:
        return (coord + math.pi) / (2 * math.pi), True
    ang = np.array([math.atan2(y - g.ly, x - g.lx) for x, y in [(fx0, fy0), (fx1, fy0), (fx0, fy1), (fx1, fy1)]])
    base = ang[0]
    rel = (ang - base + math.pi) % (2 * math.pi) - math.pi
    lo, hi = base + rel.min(), base + rel.max()
    rc = (coord - lo + math.pi) % (2 * math.pi) - math.pi
    return np.clip(rc / max(hi - lo, 1e-4), 0, 1), False


def _ray_v(vcoord, g: Geo):
    """Along-ray coordinate in [0, ~1]: log distance (radial: patches grow with distance) or linear."""
    if g.parallel:
        lo = float(vcoord.min())
        return ((vcoord - lo) / (1.6 * g.D)).astype(np.float32)
    r0 = .04 * g.D
    return (np.log1p(vcoord / r0) / math.log1p(2.5 * g.D / r0)).astype(np.float32)


# ---------------------------------------------------------------- stage A: emitter + scatter
@dataclass
class Scatter:
    g: Geo
    R: np.ndarray          # in-frame gathered light (h, w, 3), before look
    Ef: np.ndarray         # in-frame emitter (for glow)
    cone: np.ndarray | None
    u01: np.ndarray        # in-frame ray coordinates (for the medium)
    v01: np.ndarray
    periodic: bool
    seconds: float


def _occluders(p: Rays, aux_w):
    parts = [aux_w['occlude']]
    if aux_w['subject'] is not None:
        parts.append(aux_w['subject'])
    if aux_w['depth'] is not None and p.depth_trust > 0:
        parts.append(p.depth_trust * smoothstep(p.depth_cut - .1, p.depth_cut + .1, aux_w['depth']))
    parts = [x for x in parts if x is not None]
    if not parts:
        return None
    occ = np.maximum.reduce(parts).astype(np.float32)
    if p.occlude_feather > 0:
        h, w = occ.shape
        occ = _blur(occ, p.occlude_feather * .006 * math.hypot(w, h))
    return np.clip(occ, 0, 1)


def reach(p: Rays, g: Geo):
    """(Studio 3.1, `Light.beam_rule` 2) How far towards the virtual source a manual light is gathered, or None: the whole way.

    P8 always goes the whole way, with the samples of each pixel moved at random. With a near-parallel beam the source is many
    picture widths away and the emitter a small spot on the way, so where the beam begins a few pixels meet it by chance;
    divided by an envelope of next to nothing they become full white: dots, others in the preview than in the file. Here the
    way ends just past the emitter as the farthest pixel sees it. A source at the emitter itself (divergence 1) has none of
    this."""
    near = math.hypot(g.ax - g.lx, g.ay - g.ly) - 1.6 * max(p.source_size * g.D, 1.5)
    if near <= 0.:
        return None
    W2, H2 = g.w + g.pad[0] + g.pad[2], g.h + g.pad[1] + g.pad[3]
    far = max(math.hypot(x - g.lx, y - g.ly) for x in (0, W2) for y in (0, H2))
    ext = math.log(max(far / near, 1.01))
    return ext if ext < -math.log(1. - .985) else None


def scatter_stage(p: Rays, lin_w, aux_w, q, beam_rule=1):
    t0 = time.perf_counter()
    h, w = lin_w.shape[:2]
    g = geometry(p, w, h)
    L, T, R_, B = g.pad
    H2, W2 = h + T + B, w + L + R_
    occ = _occluders(p, aux_w)
    E = np.zeros((H2, W2, 3), np.float32)
    if p.mode in ('auto', 'both'):
        img = cv2.copyMakeBorder(lin_w, T, B, L, R_, cv2.BORDER_REPLICATE)
        if any(g.pad):
            yy, xx = np.mgrid[0:H2, 0:W2].astype(np.float32)
            ox = np.maximum(np.maximum(L - xx, xx - (L + w - 1)), 0.)
            oy = np.maximum(np.maximum(T - yy, yy - (T + h - 1)), 0.)
            fade = np.exp(-np.hypot(ox, oy) / (.06 * g.D))
        else:
            fade = 1.
        Y = img @ LUMA
        m = smoothstep(p.threshold - p.knee, p.threshold + p.knee, linear_to_srgb(Y))
        hdr = 1. + p.hdr_boost * smoothstep(.88, .995, linear_to_srgb(img.max(-1)))
        enc = linear_to_srgb(img)
        sat = (enc.max(-1) - enc.min(-1)) / np.maximum(enc.max(-1), 1e-4)
        gate = 1. - p.chroma_gate * (1. - smoothstep(.22, .5, sat))
        cm = (p.source_chroma * gate)[..., None]
        col = (1. - cm) * Y[..., None] + cm * img
        E += col * (m * hdr * fade)[..., None]
    Em = np.zeros((H2, W2, 4), np.float32)
    manual = p.mode in ('manual', 'both')
    if manual:
        yy, xx = np.mgrid[0:H2, 0:W2].astype(np.float32) + .5
        S = _shape(p, xx, yy, g)
        Em[..., :3] = (S * (1.5 * 2. ** p.source_ev))[..., None]
        if p.gobo in ('none', 'leaves', 'iris'):
            env = S if p.gobo == 'none' else _shape(p.with_(gobo='none'), xx, yy, g)
        else:
            env = _shape(p.with_(gobo_bar=0.), xx, yy, g)
        Em[..., 3] = env * 1.5
    if occ is not None:
        o = 1. - cv2.copyMakeBorder(occ, T, B, L, R_, cv2.BORDER_REPLICATE)
        E *= o[..., None]
        Em[..., :3] *= o[..., None]
    coord, vcoord = native.ray_coord(H2, W2, g.lx, g.ly, g.parallel, want_v=True)
    u, periodic = _ray_u(coord, g, L, T, w, h)
    v01 = _ray_v(vcoord, g)
    lut, lenf = texture_lut(p, periodic=periodic)
    idx = np.clip((u * (len(lut) - 1)).astype(np.int32), 0, len(lut) - 1)
    Tx_raw = lut[idx]
    manual = p.mode in ('manual', 'both')
    # local beam gaps: an unseen medium blocks parts of the emission (2-D, seeded)
    Gm = 1.
    if p.beam_gaps > 0:
        s = p.medium_scale
        z = ray_noise(u.astype(np.float32), v01, p.seed * 31 + 5, 34 - 22 * s + .6 * p.beam_count, 5 - 3 * s,
                      periodic, octaves=3)
        Gm = 1. - p.beam_gaps * smoothstep(.2, 1.4, z)
    cone = None
    if p.spread < 359.5:
        half = p.spread * .5
        soft = max(p.cone_softness * half, .5)
        if g.angular_cone:
            ang = np.degrees(coord - math.atan2(g.dy, g.dx))
            ang = np.abs((ang + 180.) % 360. - 180.)
            cone = smoothstep(half + soft * .5, half - soft, ang)
        else:
            yy, xx = np.mgrid[0:H2, 0:W2].astype(np.float32) + .5
            tr = np.abs((xx - g.ax) * (-g.dy) + (yy - g.ay) * g.dx)
            bw = half / 180. * g.D
            cone = smoothstep(bw + soft / 180. * g.D * .5, max(bw - soft / 180. * g.D, 0.), tr)
    env_tx = Gm * (1. if cone is None else cone)
    E *= (Tx_raw * env_tx)[..., None]
    # manual radial source: the beam texture is applied after the gather, faded in over the first few
    # source radii (a finite source has no sharp spokes at its centre); it is constant along each ray,
    # so further out this equals emitter-side texturing. Gaps and cone stay on the emitter.
    tex_after = manual and not g.parallel
    if manual:
        Em[..., :3] *= np.asarray(env_tx if tex_after else Tx_raw * env_tx, np.float32)[..., None]
    # per-beam length: decay level by ray coordinate (constant along each ray)
    lvl = ts = None
    if p.length_var > 0:
        NL = 16
        ts = (1. - p.length_var * np.arange(NL) / (NL - 1)).astype(np.float32)
        lf = lenf[idx]
        lvl = np.clip(np.rint((1. - lf) / max(p.length_var, 1e-6) * (NL - 1)), 0, NL - 1).astype(np.uint8)

    def integrate(src, gg, pp, jitter=1.):
        n, P = q['n'], q['passes']
        if gg.ext_total <= 0:
            return np.zeros_like(src)
        ratios = [n ** k for k in range(P)]
        tot = sum(ratios)
        tau = 0. if pp.decay <= 0 else gg.ext_total / (pp.decay * 2.5)
        passes = [(gg.lx, gg.ly, gg.parallel, gg.ext_total * ratios[k] / tot, n, tau, pp.seed * 3 + k, jitter)
                  for k in range(P)]
        if ACCEL['scatter'] == 'gpu':
            from . import gpu
            return gpu.integrate(src, passes, lvl, ts)
        Rr = src
        for a in passes:
            Rr = native.scatter(Rr, *a, lvl, ts)
        return Rr

    auto = p.mode in ('auto', 'both')
    if manual and g.parallel:
        if auto:
            Rs = integrate(np.concatenate([E, Em[..., :1]], -1), g, p)[T:T + h, L:L + w]
            R, Rs = Rs[..., :3], np.repeat(Rs[..., 3:4], 3, axis=2)
        else:
            R = np.zeros((h, w, 3), np.float32)
            Rs = np.repeat(integrate(np.ascontiguousarray(Em[..., :1]), g, p)[T:T + h, L:L + w], 3, axis=2)
    else:
        R = integrate(E, g, p)[T:T + h, L:L + w] if auto else np.zeros((h, w, 3), np.float32)
    if manual:
        if g.parallel:
            Rm = Rs
        else:
            short = reach(p, g) if beam_rule > 1 else None
            gm = Geo(**{**g.__dict__, 'ext_total': -math.log(1. - .985) if short is None else short})
            # the manual emitter is grey (colour is applied in the composite): gather one intensity
            # channel and the envelope instead of RGB + envelope (half the taps)
            # (each pass steps by just the length that the one before has averaged: without the random shift the passes together
            # are the whole integral, sample beside sample)
            Rs = integrate(np.ascontiguousarray(Em[..., 2:4]), gm, p.with_(decay=0.), 1. if short is None else 0.)[T:T + h, L:L + w]
            Rm, env = np.repeat(Rs[..., :1], 3, axis=2), Rs[..., 1]
            floor = max(.002 * float(env.max()), 1e-8)
            Rm = Rm / np.maximum(env, floor)[..., None] * smoothstep(floor, 3 * floor, env)[..., None] * .35
            yy, xx = np.mgrid[0:h, 0:w].astype(np.float32) + .5
            if short is not None:       # the light comes up over the length of the emitter, not on the line where it begins
                chord = env * np.hypot(xx + L - g.lx, yy + T - g.ly)
                Rm = Rm * smoothstep(0., .8, chord / max(float(chord.max()), 1e-8))[..., None]
            rn = np.hypot(xx + L - g.ax, yy + T - g.ay) / max(p.length * 1.25 * g.D, 1.)
            lf_in = lenf[idx[T:T + h, L:L + w]] if p.length_var > 0 else 1.
            Rm = Rm * (smoothstep(lf_in, .55 * lf_in, rn) * np.exp(-p.decay * 1.2 * rn / lf_in))[..., None]
            rs = max(p.source_size * g.D, 1.5)
            r_px = rn * max(p.length * 1.25 * g.D, 1.)
            fade = smoothstep(.6 * rs, 4. * rs, r_px)
            tx = Tx_raw[T:T + h, L:L + w]
            Rm = Rm * (float(tx.mean()) * (1. - fade) + tx * fade)[..., None]
        R = R + Rm
        E = E + Em[..., :3]
    if cone is not None:
        R = R * cone[T:T + h, L:L + w, None]
    return Scatter(g, np.ascontiguousarray(R, np.float32), np.ascontiguousarray(E[T:T + h, L:L + w]),
                   None if cone is None else cone[T:T + h, L:L + w], np.ascontiguousarray(u[T:T + h, L:L + w]),
                   np.ascontiguousarray(v01[T:T + h, L:L + w]), periodic, time.perf_counter() - t0)


# ---------------------------------------------------------------- stage B: look
def look_stage(p: Rays, S: Scatter, physical=None):
    t0 = time.perf_counter()
    g = S.g
    h, w = S.R.shape[:2]
    D = math.hypot(w, h)
    L, T = g.pad[0], g.pad[1]
    R = _blur(S.R, .6 + p.softness * .012 * D)
    RY = R @ LUMA
    if p.density > 0:   # P6 beam definition (mean-preserving)
        M = _wide_blur(RY, .05 * D)
        ratio = np.clip((RY + 1e-6) / (M + 1e-6), 0., 8.) ** (1.6 * p.density)
        Rb = R * ratio[..., None]
        R2 = Rb * (float(RY.mean()) / max(float((Rb @ LUMA).mean()), 1e-9))
    else:
        R2 = R
    beam = R2
    if p.separation > 0:
        # remove the local floor under the beams (soft ReLU), then restore the beam *peak* level:
        # beams keep their brightness, the fog between them goes.
        Y2 = R2 @ LUMA
        Mf = _wide_blur(Y2, .06 * D)
        c = .9 * p.separation
        x = Y2 - c * Mf
        k = .25 * c * Mf + 1e-7
        e = .5 * (x + np.sqrt(x * x + k * k))   # smooth max(x, 0)
        beam = R2 * (e / np.maximum(Y2, 1e-9))[..., None]
        p_old = float(np.percentile(Y2, 99.5))
        p_new = float(np.percentile(beam @ LUMA, 99.5))
        beam = beam * min(p_old / max(p_new, 1e-12), 3.)
    veil = np.zeros_like(R)
    if p.haze > 0:
        veil = veil + p.haze * 1.5 * _wide_blur(R, .12 * D)
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32) + .5
    if p.distance_falloff > 0 or p.falloff_power > 0:
        if g.parallel or p.divergence < .5:
            dn = np.maximum((xx + L - g.ax) * g.dx + (yy + T - g.ay) * g.dy, 0.) / D
        else:
            dn = np.hypot(xx + L - g.ax, yy + T - g.ay) / D
        att = (np.exp(-p.distance_falloff * dn) * (1. + 4. * dn) ** (-p.falloff_power)).astype(np.float32)
        beam = beam * att[..., None]
        veil = veil * att[..., None]
    if p.medium > 0:
        s = p.medium_scale
        z = ray_noise(S.u01, S.v01, p.seed * 17 + 3, 18 - 12 * s + .3 * p.beam_count, 7 - 5 * s, S.periodic)
        fac = np.exp(.8 * p.medium * z)
        fac = fac / float(fac.mean())
        beam = beam * fac[..., None]
        veil = veil * np.sqrt(fac)[..., None]
    if p.glow > 0:
        # glow belongs to the source (its bright core seen through the air): it goes with the beams,
        # so the veil dark keep does not cut rays off from their own source on a black background
        win = np.exp(-((xx + L - g.ax) ** 2 + (yy + T - g.ay) ** 2) / (2 * (.22 * D) ** 2))
        G = .6 * _blur(S.Ef, .012 * D) + .4 * _wide_blur(S.Ef, .05 * D)
        beam = beam + (p.glow * 1.2) * G * win[..., None]
    if p.physical_mix > 0 and physical is not None:
        ph = np.maximum(_resize(physical, w, h), 0.)
        tot = beam + veil
        k = float((tot @ LUMA).mean()) / max(float((ph @ LUMA).mean()), 1e-9)
        beam = (1. - p.physical_mix) * beam + p.physical_mix * ph * k
        veil = (1. - p.physical_mix) * veil
    return (np.ascontiguousarray(beam, np.float32), np.ascontiguousarray(veil, np.float32),
            time.perf_counter() - t0)


# ---------------------------------------------------------------- stage C: receiver
def receiver_stage(p: Rays, lin_w, aux_w):
    t0 = time.perf_counter()
    Y = lin_w @ LUMA
    Yenc = linear_to_srgb(_blur(Y, 1.2))
    dark = 1. - smoothstep(0., p.dark_level, Yenc)
    dark_v = 1. - smoothstep(0., min(.6, p.dark_level * 1.8), Yenc)
    wb = 1. - p.dark_keep * dark
    wv = 1. - p.veil_dark_keep * dark_v
    if aux_w.get('subject') is not None:
        s = p.subject_protect * aux_w['subject']
        wb = wb * (1. - s)
        wv = wv * (1. - s)
    if aux_w.get('depth') is not None and p.depth_trust > 0:
        d = aux_w['depth']
        near = p.depth_trust * smoothstep(p.depth_cut - .12, p.depth_cut + .12, d)
        wb = wb * (p.fg_mix + (1. - p.fg_mix) * (1. - near))
        wv = wv * (p.near_veil + (1. - p.near_veil) * (1. - near))
        if p.fg_dark_keep > 0:
            near_w = p.depth_trust * smoothstep(p.depth_cut - .3, p.depth_cut, d)
            fgd = p.fg_dark_keep * dark_v * near_w
            wb = wb * (1. - fgd)
            wv = wv * (1. - fgd)
    if aux_w.get('protect') is not None:
        wb = wb * (1. - aux_w['protect'])
        wv = wv * (1. - aux_w['protect'])
    if aux_w.get('clear') is not None:
        wb = np.maximum(wb, aux_w['clear'])
        wv = np.maximum(wv, aux_w['clear'])
    return (np.clip(wb, 0, 1).astype(np.float32), np.clip(wv, 0, 1).astype(np.float32), Yenc,
            time.perf_counter() - t0)


def guided_coeffs(I, maps, r, eps):
    """He et al. guided filter: (a, b) for each map, sharing the guide statistics."""
    k = (2 * r + 1, 2 * r + 1)
    bf = lambda x: cv2.boxFilter(x, -1, k, borderType=cv2.BORDER_REPLICATE)  # noqa: E731
    mI = bf(I)
    vI = bf(I * I) - mI * mI
    out = []
    for pm in maps:
        mp = bf(pm)
        a = (bf(I * pm) - mI * mp) / (vI + eps)
        b = mp - a * mI
        out.append((bf(a), bf(b)))
    return out


# ---------------------------------------------------------------- field (cached)
@dataclass
class Field:
    params: Rays
    quality: str
    w: int
    h: int
    beam: np.ndarray
    veil: np.ndarray
    wb: np.ndarray
    wv: np.ndarray
    guide: np.ndarray
    gr: int
    geps: float
    timings: dict = dfield(default_factory=dict)
    _ab: tuple | None = None

    def coeffs(self):
        """Pre-multiplied composite coefficients at work res: added = guide · A + B (6 channels).

        A = beam·a_b + veil·a_v, B = beam·b_b + veil·b_v, where (a, b) are the guided-filter
        coefficients of the beam / veil receiver weights. Linear in the light, so intensity and
        colour scale it afterwards; the full-res pass is one 6-channel warp per strip.
        """
        if self._ab is None:
            (ab, bb), (av, bv) = guided_coeffs(self.guide, [self.wb, self.wv], self.gr, self.geps)
            A = self.beam * ab[..., None] + self.veil * av[..., None]
            B = self.beam * bb[..., None] + self.veil * bv[..., None]
            self._ab = np.ascontiguousarray(np.concatenate([A, B], -1), np.float32)
        return self._ab


def _work_inputs(image, aux, long_):
    H, W = image.shape[:2]
    s = min(1., long_ / max(H, W))
    w, h = max(8, int(round(W * s))), max(8, int(round(H * s)))
    if image.dtype in (np.uint8, np.uint16):
        small = cv2.resize(image, (w, h), interpolation=cv2.INTER_AREA) if (w, h) != (W, H) else image
        lin_w = to_linear(small)
    else:
        lin_w = _resize(image, w, h)
    lin_w = np.ascontiguousarray(lin_w, np.float32)
    aux = aux or Aux()
    aux_w = {k: _resize(getattr(aux, k), w, h) for k in ('depth', 'subject', 'occlude', 'protect', 'clear')}
    aux_w = {k: (None if v is None else np.clip(v, 0, 1)) for k, v in aux_w.items()}
    return lin_w, aux_w, w, h


class FieldCache:
    """Recomputes only the stages whose parameters changed (A scatter, B look, C receiver).

    Composite-only parameters (intensity, colour, opacity, material protection, shoulder) never touch
    the field. Keys include the aux array identities, the quality and the work size.
    """

    def __init__(self):
        self.k_in = self.k_a = self.k_b = self.k_c = None
        self.inp = self.A = self.Bv = self.C = None
        self.stats = dict(scatter=0, look=0, receiver=0, hits=0)

    def field(self, image, p: Rays, aux=None, quality='final', work=None):
        t0 = time.perf_counter()
        p = p.validated()
        q = QUALITY[quality]
        long_ = work or q['work']
        aux = aux or Aux()
        k_in = (id(image), image.shape, long_, aux.key())
        if k_in != self.k_in:
            self.inp = _work_inputs(image, aux, long_)
            self.k_in, self.k_a, self.k_b, self.k_c = k_in, None, None, None
        lin_w, aux_w, w, h = self.inp
        t1 = time.perf_counter()
        k_a = (quality, tuple(getattr(p, k) for k in SCATTER_KEYS))
        if k_a != self.k_a:
            self.A = scatter_stage(p, lin_w, aux_w, q)
            self.k_a, self.k_b = k_a, None
            self.stats['scatter'] += 1
        k_b = tuple(getattr(p, k) for k in LOOK_KEYS)
        if k_b != self.k_b:
            self.Bv = look_stage(p, self.A, aux.physical)
            self.k_b = k_b
            self.stats['look'] += 1
        k_c = tuple(getattr(p, k) for k in RECV_KEYS)
        if k_c != self.k_c:
            self.C = receiver_stage(p, lin_w, aux_w)
            self.k_c = k_c
            self.stats['receiver'] += 1
        beam, veil, tb = self.Bv
        wb, wv, guide, tc = self.C
        gr = int(round(2 + 14 * p.feather * (w / 1600.) + 1))
        geps = float((.03 * (1. - p.feather) + .001) ** 2)
        t2 = time.perf_counter()
        return Field(p, quality, w, h, beam, veil, wb, wv, guide, gr, geps,
                     dict(prepare=t1 - t0, scatter=self.A.seconds, look=tb, receiver=tc, field=t2 - t0,
                          work=[w, h], canvas=[w + sum(self.A.g.pad[0::2]), h + sum(self.A.g.pad[1::2])]))


def compute_field(image, p: Rays, aux: Aux | None = None, quality='final', work=None):
    return FieldCache().field(image, p, aux, quality, work)


# ---------------------------------------------------------------- stage D: composite
def _warp(a, w_full, y0, y1, sx, sy):
    M = np.array([[sx, 0, .5 * sx - .5], [0, sy, (y0 + .5) * sy - .5]], np.float32)
    return cv2.warpAffine(a, M, (w_full, y1 - y0), flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP,
                          borderMode=cv2.BORDER_REPLICATE)


def _lut_for(image):
    global _LUT16
    if image.dtype == np.uint8:
        return _LUT8
    if image.dtype == np.uint16:
        if _LUT16 is None:
            _LUT16 = srgb_to_linear(np.arange(65536, dtype=np.float32) / 65535.)
        return _LUT16
    return None


BACKEND = 'c'   # 'c' = fused native kernel (default), 'numpy' = reference implementation
ACCEL = {'scatter': 'c', 'composite': 'c'}   # set_accel('gpu') moves both heavy kernels to WebGPU


def set_accel(mode):
    """'cpu' (C kernels) or 'gpu' (WebGPU kernels; falls back to 'cpu' if no adapter). Returns the mode used."""
    if mode == 'gpu':
        from . import gpu
        if gpu.available():
            ACCEL.update(scatter='gpu', composite='gpu')
            return 'gpu'
    ACCEL.update(scatter='c', composite='c')
    return 'cpu'


def composite(image, f: Field, out='linear', strip=256, return_added=False, params: Rays | None = None,
              backend=None):
    """Full-resolution composite. out: 'linear' float32, 'rgb16' uint16 or 'rgb8' uint8 (sRGB-encoded).

    `params` may override composite-only fields (intensity, colour, opacity, …) without a new field.
    backend 'c' (default) runs the fused native kernel; 'numpy' is the reference (row strips).
    """
    t0 = time.perf_counter()
    p = (params or f.params).validated()
    H, W = image.shape[:2]
    sx, sy = f.w / W, f.h / H
    AB = f.coeffs()
    gain = (light_colour(p) * np.float32(2. ** p.intensity_ev * p.opacity)).astype(np.float32)
    be = backend or BACKEND
    if be == 'c' and ACCEL['composite'] == 'gpu' and image.dtype in (np.uint8, np.uint16) and not return_added:
        be = 'gpu'
    if be == 'gpu':
        from . import gpu
        ot = {'linear': 0, 'rgb16': 1, 'rgb8': 2}[out]
        res = gpu.composite(image, _lut_for(image), AB, gain, p.material_protect, p.blend == 'screen', p.shoulder, ot)
        return res, None, time.perf_counter() - t0
    if be == 'c':
        ot = {'linear': 0, 'rgb16': 1, 'rgb8': 2}[out]
        args = (_lut_for(image), AB, gain, p.material_protect, p.blend == 'screen', p.shoulder)
        res = native.composite(image, *args, ot)
        added = native.composite(image, *args, 3) if return_added else None
        return res, added, time.perf_counter() - t0
    # split 6 channels for cv2 (warpAffine handles ≤4 channels per call portably)
    Aw, Bw = np.ascontiguousarray(AB[..., :3]), np.ascontiguousarray(AB[..., 3:])
    res = np.empty((H, W, 3), {'linear': np.float32, 'rgb16': np.uint16, 'rgb8': np.uint8}[out])
    added = np.empty((H, W, 3), np.float32) if return_added else None
    for y0 in range(0, H, strip):
        y1 = min(H, y0 + strip)
        base = to_linear(image[y0:y1])
        guide = linear_to_srgb(base @ LUMA)
        add = _warp(Aw, W, y0, y1, sx, sy) * guide[..., None] + _warp(Bw, W, y0, y1, sx, sy)
        add = np.maximum(add, 0.) * gain
        if p.material_protect > 0:
            add = material_protect(base, add, p.material_protect)
        if p.blend == 'screen':
            o = 1. - (1. - np.clip(base, 0, 1)) * (1. - np.clip(add, 0, 1))
        else:
            o = shoulder(base, add, strength=p.shoulder)
        if return_added:
            added[y0:y1] = o - base
        if out == 'linear':
            res[y0:y1] = o
        elif out == 'rgb8':
            res[y0:y1] = np.rint(linear_to_srgb(o) * 255.).astype(np.uint8)
        else:
            res[y0:y1] = np.rint(linear_to_srgb(o) * 65535.).astype(np.uint16)
    return res, added, time.perf_counter() - t0


def render(image, p: Rays, aux: Aux | None = None, quality='final', out='linear', work=None, return_added=False,
           cache: FieldCache | None = None):
    f = (cache or FieldCache()).field(image, p, aux, quality, work)
    img, added, tc = composite(image, f, out, return_added=return_added)
    tim = dict(f.timings, composite=tc, total=f.timings['field'] + tc)
    return dict(image=img, added=added, field=f, timings=tim)
