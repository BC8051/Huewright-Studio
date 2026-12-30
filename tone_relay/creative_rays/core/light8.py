"""Creative Rays P8 engine: 2.5-D single-scattering approximation for photographs, per-mode lights.

For each light (up to four), at the work resolution:

  1  visibility V(p)   P7's gather (engine.scatter_stage, C core): emission — photo highlights (sky gaps,
                       sun), a finite-area gobo (window, blinds, leaves) or a cone (iris) — multiplied by
                       occluders (subject alpha, near AI depth, the occlusion brush) and gathered along rays
                       to the source. Shafts appear only where emission and occluders line up; synthetic
                       beam texture is 0 except for stage / top column haze.
  2  source footprint  a manual source's own shape is removed from V (a window frame is not a glowing
                       rectangle in mid-air; the beams start at its edge).
  3  penumbra          V is blurred with a radius growing with the distance from the source,
                       r = penumbra · tan(angular size) · distance (finite-area source), blended from four
                       blur levels — soft, widening shadow edges instead of hard seams.
  4  air light         L_air = V · σs·ρ(p) · T_l · p_HG(cos θ) · (1 − e^{−σt d(p)}) / (1 − e^{−σt})
                         ρ      multi-scale density (seeded fBm in ray coordinates, + ground fog)
                         T_l    Beer-Lambert along the beam, e^{−κ·distance}, (+ mild spreading for points)
                         p_HG   Henyey-Greenstein phase for the angle between the light's propagation and
                                the direction to the camera (pinhole, focal ≈ 1.1 × diagonal); the light's
                                out-of-plane component is `toward_camera` — backlight puts the forward-
                                scattering peak around the sun (a glow, not spokes)
                         d(p)   pseudo distance from AI depth (nearness n): d = d₀ + (1−d₀)(1 − trust·n)²;
                                a near subject has little lit air in front of it
  5  surface light     S = surface · lum(V) · T_l on non-emitting pixels, applied multiplicatively
                       (base ⊙ S): pools on floors / walls keep the material's chroma
  6  receiver weights  depth term, gentle dark keep, subject protection (air) / subject light (surface),
                       brushes (protect, erase, clear); guided filter on the photo's luminance.
  7  strength          automatic: per light, the gain whose perceptual beam strength V′ (band-pass ΔY′ p95,
                       the P6/P7 'visible strength') equals the mode's target on a small proxy; then
                       intensity_ev relative to it.
Composite (C, crays8.c cr_composite8_rows): base·T (scene dimmed through the haze, `fog_dim`),
+ base ⊙ S + air, full-resolution matte gate air ⊙ (1 − α(1 − F)), P7 material protection on the air
part, highlight shoulder. All per-light colours and gains are folded into one 14-channel map.

This is an estimate from one photo: d(p) is relative, V is image-space, σ / κ / g are photographic
controls. Nothing here is a physical measurement.
"""
from __future__ import annotations

import math
import time
from dataclasses import dataclass, field as dfield
from types import SimpleNamespace

import cv2
import numpy as np

from . import native
from .color import LUMA, light_colour, linear_to_srgb, srgb_to_linear
from .engine import (QUALITY, _blur, _resize, _wide_blur, guided_coeffs, ray_noise, scatter_stage, smoothstep,
                     to_linear, _lut_for, _shape)
from .params import Rays as Rays7
from .params8 import Light, Scene


# ------------------------------------------------------------------------------------- inputs
@dataclass
class Aux8:
    depth: np.ndarray | None = None      # AI nearness 0..1 (1 = near)
    subject: np.ndarray | None = None    # subject alpha
    occlude: np.ndarray | None = None    # brush: blocks light (casts shadows into the beams)
    protect: np.ndarray | None = None    # brush: no light added (air or surface)
    erase: np.ndarray | None = None      # brush: local erase of the effect (same as protect, separate layer)
    clear: np.ndarray | None = None      # brush: allow light regardless of protection
    rev: int = 0

    def key(self):
        return (self.rev,) + tuple((k, id(v), None if v is None else v.shape) for k, v in self.__dict__.items()
                                   if k != 'rev')


PARTS = 512             # long side at which the parts of a matte are judged: the same for a drag, the preview and the file
BRIGHT, CLIPPED = .8, .97       # encoded luminance: as bright as what the light is taken from (`threshold`); white


def subject_parts(subject, lin):
    """(Studio 3.1, `Scene.subject_rule` 2) What of a matte is a subject: a map 0..1 to multiply it with, or None where the
    rule of P8 gives the same (a matte that covers 2 % of the picture or more counts whole, a smaller one not at all).

    P8 dropped the small ones because many are spurious, and a hiker far away got several times the light of what is around
    him. Each connected part of a small matte counts by its size (from a person of about 25 px on a picture of 1000) and by
    how sure the matte is of it. The smaller a part, the farther away it is and the more lit air there is in front of it:
    from the full protection of a subject of 2 % down to half of it. Kept as dark as a person close by, the hiker looked
    cut out and pasted into the haze.

    What shines is no subject, at any size: a window and the letters of a neon sign are found as 'subjects' too, and then
    blocked the light that comes from them. A small part when most of it is bright, a large one when most of it is white
    (a wedding dress is bright). Everything fades in, so that a preview and a file of slightly different size do not
    differ by a whole person."""
    h, w = subject.shape
    s = min(1., PARTS / max(h, w))
    size = max(8, int(round(w * s))), max(8, int(round(h * s)))
    small = _resize(subject, *size)
    count, labels, stats, _ = cv2.connectedComponentsWithStats((small > .5).astype(np.uint8), connectivity=8)
    if count < 2:
        return None
    area = np.maximum(stats[:, cv2.CC_STAT_AREA].astype(np.float64), 1.)
    share, tiny = area / labels.size, area[1:].sum() < .02 * labels.size
    luma = linear_to_srgb(np.clip(_resize(lin, *size) @ LUMA, 0, 1))
    shines = np.bincount(labels.ravel(), (luma > (BRIGHT if tiny else CLIPPED)).ravel(), count) / area
    weight = 1. - smoothstep(.35, .55, shines)
    if tiny:
        sure = np.bincount(labels.ravel(), small.ravel(), count) / area
        near = np.clip(np.log(share / .0003) / math.log(.02 / .0003), 0., 1.)
        weight = weight * smoothstep(.00015, .0004, share) * smoothstep(.65, .85, sure) * (.5 + .5 * near)
        weight[0] = 0.
        if weight.max() <= 0.:
            return None
    else:
        weight[0] = 1.
        if weight[share >= .0004].min() >= 1.:
            return None
        weight = 1. - weight
    # The soft edge of a part lies outside of it: a few pixels around each belong to it.
    disc = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (7, 7))
    keep = _blur(cv2.dilate(weight.astype(np.float32)[labels], disc), 1.)
    return keep if tiny else 1. - keep


def _inputs(image, aux: Aux8, long_, rule=1):
    H, W = image.shape[:2]
    s = min(1., long_ / max(H, W))
    w, h = max(8, int(round(W * s))), max(8, int(round(H * s)))
    if image.dtype in (np.uint8, np.uint16):
        small = cv2.resize(image, (w, h), interpolation=cv2.INTER_AREA) if (w, h) != (W, H) else image
        lin = to_linear(small)
    else:
        lin = _resize(image, w, h)
    lin = np.ascontiguousarray(lin, np.float32)
    a = {k: _resize(getattr(aux, k), w, h) for k in ('depth', 'subject', 'occlude', 'protect', 'erase', 'clear')}
    a = {k: (None if v is None else np.clip(v, 0, 1).astype(np.float32)) for k, v in a.items()}
    small = a['subject'] is not None and (a['subject'] > .5).mean() < .02
    keep = subject_parts(a['subject'], lin) if rule >= 2 and a['subject'] is not None else None
    if keep is not None:
        a['subject'] = np.ascontiguousarray(a['subject'] * _resize(keep, w, h))
    elif small:
        a['subject'] = None          # same rule as P6/P7: ignore tiny / spurious mattes
    Y = lin @ LUMA
    yenc = linear_to_srgb(_blur(Y, 1.2))
    return dict(lin=lin, aux=a, w=w, h=h, yenc=yenc, D=math.hypot(w, h), keep=keep, small=small)


def pseudo_distance(inp, scene: Scene):
    """Relative view distance d ∈ (d₀, 1]; 1 = far (sky / background). Without AI depth: subject → .3, else 1."""
    h, w = inp['h'], inp['w']
    d0 = scene.depth_near
    dep = inp['aux']['depth']
    if dep is not None and scene.depth_trust > 0:
        d = d0 + (1. - d0) * np.power(np.clip(1. - scene.depth_trust * dep, 0., 1.), 2.)
    else:
        d = np.ones((h, w), np.float32)
    sub = inp['aux']['subject']
    if sub is not None:
        d = d * (1. - sub) + np.minimum(d, .3) * sub
    return d.astype(np.float32)


# ------------------------------------------------------------------------------------- per light
def resolved_emitter(L: Light):
    if L.emitter != 'auto':
        return L.emitter
    return 'photo' if (0. <= L.x <= 1. and 0. <= L.y <= 1.) else 'gobo'


def to_rays7(L: Light, scene: Scene) -> Rays7:
    mode7 = {'photo': 'auto', 'gobo': 'manual', 'cone': 'manual', 'both': 'both'}[resolved_emitter(L)]
    gobo = L.gobo if resolved_emitter(L) != 'cone' else ('iris' if L.gobo in ('none', 'iris') else L.gobo)
    return Rays7(mode=mode7, x=L.x, y=L.y, direction=L.direction, divergence=L.divergence, spread=L.spread,
                 cone_softness=L.cone_softness, source_size=L.source_size, source_ev=0., gobo=gobo,
                 gobo_cols=L.gobo_cols, gobo_rows=L.gobo_rows, gobo_bar=L.gobo_bar, gobo_aspect=L.gobo_aspect,
                 gobo_angle=L.gobo_angle, threshold=L.threshold, knee=L.knee, hdr_boost=L.hdr_boost,
                 source_chroma=L.source_chroma, chroma_gate=1., length=L.length,
                 decay=max(.05, 1.3 * (1.08 - L.length)), beam_count=L.beam_count if L.texture > 0 else 0,
                 beam_width=L.beam_width, texture=L.texture, shimmer=.25 if L.texture > 0 else 0., seed=L.seed,
                 irregularity=L.irregularity, width_var=.55, length_var=L.length_var, beam_gaps=0.,
                 medium_scale=L.density_scale, depth_cut=.62, depth_trust=scene.depth_trust,
                 occlude_feather=min(1., .2 + .3 * L.penumbra)).validated()


GEOM_KEYS = ('mode', 'emitter', 'x', 'y', 'direction', 'divergence', 'spread', 'cone_softness', 'source_size',
             'gobo', 'gobo_cols', 'gobo_rows', 'gobo_bar', 'gobo_aspect', 'gobo_angle', 'threshold', 'knee',
             'hdr_boost', 'source_chroma', 'length', 'beam_count', 'irregularity', 'beam_width', 'texture',
             'length_var', 'density_scale', 'seed', 'penumbra', 'beam_rule')
PHYS_KEYS = ('angular_size', 'penumbra', 'beam_softness', 'toward_camera', 'separation', 'density', 'haze', 'extinction',
             'phase_g', 'density_var', 'density_scale', 'ground_fog', 'air', 'surface', 'subject_light',
             'silhouette_keep')
SCENE_RECV_KEYS = ('subject_protect', 'depth_trust', 'depth_near', 'dark_keep', 'dark_level', 'feather')
COMPOSITE_KEYS = ('intensity_ev', 'auto_strength', 'target', 'temperature', 'tint', 'color_mode', 'light_hue',
                  'light_sat', 'kelvin_model', 'enabled')


FROZEN = {'density': 'auto_density', 'haze': 'auto_haze', 'surface': 'auto_surface', 'density_var': 'auto_density_var',
          'threshold': 'auto_threshold'}


def solved_at(L: Light):
    """The light whose automatic strength is used for L: L itself, or L with the values that the sliders of FROZEN had when they
    were first moved. From then on they act: the strength no longer takes back what they do."""
    kept = {name: getattr(L, auto) for name, auto in FROZEN.items() if getattr(L, auto) >= 0}
    return L.with_(**kept) if kept else L


def hg(g, cos):
    """Henyey-Greenstein phase function (normalised to 1/4π for g = 0)."""
    return (1. - g * g) / (4. * math.pi * np.power(np.maximum(1. + g * g - 2. * g * cos, 1e-6), 1.5))


@dataclass
class LightField:
    air: np.ndarray        # (h, w, 3) air light before receiver weights and colour
    surf: np.ndarray       # (h, w) surface light gain before receiver weights
    vis: np.ndarray        # (h, w) visibility after penumbra (normalised, diagnostics)
    trans: np.ndarray      # (h, w) Beer-Lambert along the beam × view-path term (diagnostics)
    depth_term: np.ndarray  # (h, w) (1 − e^{−σd}) normalised
    sigma: float
    seconds: dict = dfield(default_factory=dict)


def light_field(L: Light, scene: Scene, inp, q, geo_cache: dict, dist, step=lambda: None):
    t0 = time.perf_counter()
    h, w, D = inp['h'], inp['w'], inp['D']
    p7 = to_rays7(L, scene)
    gk = (q['n'], tuple(getattr(L, k) for k in GEOM_KEYS), scene.depth_trust)
    if gk not in geo_cache:
        aux7 = {'depth': inp['aux']['depth'], 'subject': inp['aux']['subject'], 'occlude': inp['aux']['occlude']}
        geo_cache.clear()
        geo_cache[gk] = scatter_stage(p7, inp['lin'], aux7, q, L.beam_rule)
        step()
    S = geo_cache[gk]
    t1 = time.perf_counter()
    g = S.g
    Lp, Tp = g.pad[0], g.pad[1]
    ax, ay = g.ax - Lp, g.ay - Tp
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32) + .5
    R = S.R
    # 2  remove a manual source's own footprint (beams start at its edge)
    em = resolved_emitter(L)
    manual = em in ('gobo', 'cone', 'both')
    emit = None
    if em == 'gobo':          # a frame / blinds / leaves gobo is not itself a glowing shape in the air
        env_p = p7.with_(gobo='none') if p7.gobo in ('leaves', 'iris') else p7.with_(gobo_bar=0.)
        gg = SimpleNamespace(**g.__dict__)
        gg.ax, gg.ay = ax, ay
        env = _shape(env_p, xx, yy, gg)
        env = _blur(env.astype(np.float32), max(1., p7.source_size * D * .25))
        emit = np.clip(env * 1.5, 0, 1)
        R = R * (1. - emit)[..., None]
    if em in ('photo', 'both'):
        ph = smoothstep(L.threshold - L.knee, L.threshold + L.knee, inp['yenc'])
        emit = ph if emit is None else np.maximum(emit, ph)
    # distance from the source along the light
    if g.parallel or L.divergence < .5:
        dn = np.maximum((xx - ax) * g.dx + (yy - ay) * g.dy, 0.) / D
        l2x, l2y = np.full_like(xx, g.dx), np.full_like(yy, g.dy)
    else:
        rx, ry = xx - ax, yy - ay
        rr = np.maximum(np.hypot(rx, ry), 1e-3)
        dn = rr / D
        l2x, l2y = rx / rr, ry / rr
    # 3  penumbra: blur radius grows with distance (finite-area source)
    rad = L.penumbra * (math.tan(math.radians(L.angular_size)) * dn * D + .004 * D) * (.6 + .8 * L.beam_softness)
    sig = [0., .004 * D, .012 * D, .035 * D]
    lv = [R, _blur(R, sig[1]), _blur(R, sig[2]), _wide_blur(R, sig[3])]
    t = np.interp(rad, sig, [0., 1., 2., 3.]).astype(np.float32)       # piecewise-linear level index
    Rp = np.zeros_like(R)
    for k in range(4):
        wt = np.clip(1. - np.abs(t - k), 0., 1.)
        Rp += lv[k] * wt[..., None]
    # 3b beam / veil separation (P7): remove the local floor under the shafts, keep their peak level —
    #    defined beams instead of a uniform veil (the veil comes back only through `haze` via d(p))
    if L.separation > 0:
        Y2 = Rp @ LUMA
        Mf = _wide_blur(Y2, .06 * D)
        c = .9 * L.separation
        x = Y2 - c * Mf
        kk = .25 * c * Mf + 1e-7
        e = .5 * (x + np.sqrt(x * x + kk * kk))
        Rs = Rp * (e / np.maximum(Y2, 1e-9))[..., None]
        p_old = float(np.percentile(Y2, 99.5))
        p_new = float(np.percentile(Rs @ LUMA, 99.5))
        Rp = Rs * min(p_old / max(p_new, 1e-12), 3.)
    # 4  air light
    Tl = np.exp(-L.extinction * 1.2 * dn)
    if not (g.parallel or L.divergence < .5):
        Tl = Tl * np.power(1. + 2.5 * dn, -.5)
    ds = L.density_scale
    rho = np.ones((h, w), np.float32)
    if L.density_var > 0:
        z = ray_noise(S.u01, S.v01, L.seed * 17 + 3, 16 - 10 * ds, 6 - 4 * ds, S.periodic)
        if not (g.parallel or L.divergence < .5):
            # the noise lives in (angle, radius) coordinates; close to an in-frame source its angular
            # period shrinks to a few pixels and reads as a pinwheel / vortex — fade it out there (P8 fix,
            # found on the smoke holdout; placement unchanged)
            z = z * smoothstep(.02, .15, dn)
        rho = np.exp(.9 * L.density_var * z)
        rho = rho / float(rho.mean())
    if L.ground_fog > 0:
        gf = 1. + 2. * L.ground_fog * (yy / h) ** 2
        rho = rho * gf / float(gf.mean())
    f = 1.1 * D
    vx, vy, vz = (xx - w / 2) / f, (yy - h / 2) / f, np.ones_like(xx)
    vn = np.sqrt(vx * vx + vy * vy + 1.)
    tc = L.toward_camera
    s2 = math.sqrt(max(0., 1. - tc * tc))
    # light propagation l = (s2·l2, −tc) [−z = toward the camera]; cos θ with the direction to the camera (−v)
    cos = (-(s2 * l2x * vx + s2 * l2y * vy) + tc * vz) / vn
    ph = hg(L.phase_g, cos)
    ph = ph / float(ph.mean())
    ph = 6. * ph / (6. + ph)          # soft cap: the forward peak brightens around the sun, it must not swallow the shafts
    sigma = .8 * L.haze      # thin-haze regime: lit-air share ≈ proportional to the view-path length
    dterm = (1. - np.exp(-sigma * dist)) / max(1. - math.exp(-sigma), 1e-6) if sigma > 0 else dist
    shaped = (Tl * rho * ph).astype(np.float32)
    air = Rp * (shaped * L.density * L.air)[..., None]
    # 5  surface light (multiplicative), not on emitters (sky, the window itself)
    surf = (Rp @ LUMA) * Tl * L.surface
    if emit is not None:
        surf = surf * (1. - emit)
    vis = Rp @ LUMA
    vis = vis / max(float(np.percentile(vis, 99.5)), 1e-9)
    return LightField(np.ascontiguousarray(air, np.float32), surf.astype(np.float32), np.clip(vis, 0, 1).astype(np.float32),
                      (Tl * dterm).astype(np.float32), dterm.astype(np.float32), sigma,
                      dict(gather=t1 - t0, physics=time.perf_counter() - t1))


def receivers(L: Light, scene: Scene, inp, lf: LightField):
    a = inp['aux']
    dark = 1. - smoothstep(0., scene.dark_level, inp['yenc'])
    w_air = lf.depth_term * (1. - scene.dark_keep * dark)
    w_s = np.ones_like(w_air)
    if L.silhouette_keep > 0:
        # large dark areas (crowd, branches close by, furniture) read as silhouettes: little lit air in
        # front of them, even when the AI depth puts them far away (half weight without depth support)
        D = inp['D']
        ys = cv2.GaussianBlur(inp['yenc'], (0, 0), .006 * D)
        sil = 1. - smoothstep(.04, .16, ys)
        near = .5 if a['depth'] is None else np.maximum(.5, smoothstep(.3, .7, a['depth']))
        w_air = w_air * (1. - L.silhouette_keep * sil * near)
    if a['subject'] is not None:
        w_air = w_air * (1. - .85 * scene.subject_protect * a['subject'])
        w_s = w_s * (1. - a['subject'] * (1. - L.subject_light))
    for k in ('protect', 'erase'):
        if a[k] is not None:
            w_air = w_air * (1. - a[k])
            w_s = w_s * (1. - a[k])
    if a['clear'] is not None:
        w_air = np.maximum(w_air, a['clear'] * lf.depth_term)
        w_s = np.maximum(w_s, a['clear'])
    return np.clip(w_air, 0, 1).astype(np.float32), np.clip(w_s, 0, 1).astype(np.float32)


# ------------------------------------------------------------------------------------- engine
def _visibility(base_lin, out_lin, masked=False):
    """P6/P7 visible beam strength V′ (band-pass ΔY′, p95). masked=True ignores pixels already near white
    (light added over a blown sky or the sun itself is not seen) — used by the automatic strength."""
    yb = linear_to_srgb(np.clip(base_lin @ LUMA, 0, 1))
    de = linear_to_srgb(np.clip(out_lin @ LUMA, 0, 1)) - yb
    D = math.hypot(*de.shape)
    dog = np.abs(cv2.GaussianBlur(de, (0, 0), .004 * D) - cv2.GaussianBlur(de, (0, 0), .03 * D))
    if masked:
        sel = cv2.GaussianBlur(yb, (0, 0), .01 * D) < .8
        if sel.mean() > .1:
            dog = dog[sel]
    return float(np.percentile(dog, 95))


@dataclass
class Result:
    K: np.ndarray
    matte: np.ndarray | None
    gains: list
    maps: dict
    timings: dict
    work: tuple


class Engine8:
    """Caches: inputs (per image/aux/quality), gather per light (geometry keys), physics per light,
    receivers, automatic gains. Composite-only changes (intensity, colour, opacity, look target) reuse the
    field."""

    def __init__(self):
        self.k_in = None
        self.inp = None
        self.dist = None
        self.geo = {}
        self.phys = {}
        self.auto = {}
        self.proxy = None
        self.last_gain = {}     # light index → last automatic gain (reused while dragging: freeze_auto)

    def _input_key(self, image, aux, long_, scene):
        return id(image), image.shape, long_, aux.key(), scene.depth_trust, scene.depth_near, scene.subject_rule

    def solved(self, image, scene: Scene, aux: Aux8, quality):
        """Studio 3.2: whether `field` has the light of this scene at this quality already. Colours and strengths are quick."""
        scene = scene.validated()
        if self._input_key(image, aux, QUALITY[quality]['work'], scene) != self.k_in:
            return False
        receive = tuple(getattr(scene, k) for k in SCENE_RECV_KEYS)
        return all((i, quality, tuple(getattr(L, k) for k in GEOM_KEYS + PHYS_KEYS), receive) in self.phys
                   for i, L in enumerate(scene.lights) if L.enabled)

    def _prepare(self, image, aux, long_, scene):
        k = self._input_key(image, aux, long_, scene)
        if k != self.k_in:
            self.inp = _inputs(image, aux, long_, scene.subject_rule)
            self.dist = pseudo_distance(self.inp, scene)
            self.k_in = k
            self.geo, self.phys, self.auto = {}, {}, {}
            h, w = self.inp['h'], self.inp['w']
            s = min(1., 360 / max(h, w))
            self.proxy = cv2.resize(self.inp['lin'], (max(8, round(w * s)), max(8, round(h * s))),
                                    interpolation=cv2.INTER_AREA)
        return self.inp

    def field(self, image, scene: Scene, aux: Aux8 | None = None, quality='final', work=None, freeze_auto=False,
              step=lambda: None):
        """freeze_auto: reuse each light's last automatic gain instead of re-solving it (interactive drags;
        the release render re-solves). Has no effect on a light that has no gain yet. `step` (Studio 3.2) is called before
        each long part and may raise to stop."""
        t0 = time.perf_counter()
        scene = scene.validated()
        aux = aux or Aux8()
        q = QUALITY[quality]
        inp = self._prepare(image, aux, work or q['work'], scene)
        h, w = inp['h'], inp['w']
        K = np.zeros((h, w, 14), np.float32)
        gains, maps = [], dict(energy=np.zeros((h, w), np.float32), surface=np.zeros((h, w), np.float32),
                               visibility=np.zeros((h, w), np.float32), transmittance=np.ones((h, w), np.float32),
                               depth_term=np.ones((h, w), np.float32))
        sig_max = 0.
        tim = {}
        gr = int(round(2 + 14 * scene.feather * (w / 1600.) + 1))
        geps = float((.03 * (1. - scene.feather) + .001) ** 2)
        front = np.ones((h, w), np.float32)
        for i, L in enumerate(scene.lights):
            if not L.enabled:
                gains.append(0.)
                continue
            pk = (i, quality, tuple(getattr(L, k) for k in GEOM_KEYS + PHYS_KEYS),
                  tuple(getattr(scene, k) for k in SCENE_RECV_KEYS))
            if pk not in self.phys:
                step()
                tp = time.perf_counter()
                lf = light_field(L, scene, inp, q, self.geo.setdefault(i, {}), self.dist, step)
                step()
                wa, ws = receivers(L, scene, inp, lf)
                (aa, ba), (as_, bs) = guided_coeffs(inp['yenc'], [wa, ws], gr, geps)
                self.phys = {k: v for k, v in self.phys.items() if k[0] != i}
                self.phys[pk] = (lf, wa, ws, aa, ba, as_, bs)
                tim[f'l{i}_receivers'] = time.perf_counter() - tp - sum(lf.seconds.values())
            lf, wa, ws, aa, ba, as_, bs = self.phys[pk]
            col = light_colour(L)
            gain = 2. ** L.intensity_ev
            if L.auto_strength:
                # Studio 2.8.1: solved at the density and haze the light had when those sliders were first moved; 3.1: others
                basis = solved_at(L)
                bk = pk if basis is L else (i, quality, tuple(getattr(basis, k) for k in GEOM_KEYS + PHYS_KEYS), pk[3])
                ak = (bk, L.target, tuple(float(v) for v in col))   # Studio 2.4: colour in the key (replay is order independent)
                if ak not in self.auto and freeze_auto and i in self.last_gain:
                    a_gain = self.last_gain[i]
                else:
                    if ak not in self.auto:
                        ta = time.perf_counter()
                        solved = lf, wa, ws
                        if bk != pk:
                            # (another threshold is another gather: it must not push this light's own out of the cache)
                            gathered = self.geo.setdefault(i if basis.threshold == L.threshold else (i, 'auto'), {})
                            field = light_field(basis, scene, inp, q, gathered, self.dist)
                            solved = field, *receivers(basis, scene, inp, field)
                        self.auto[ak] = self._auto_gain(*solved, col, L.target)
                        tim[f'l{i}_auto'] = time.perf_counter() - ta
                        if len(self.auto) > 64:
                            self.auto.pop(next(iter(self.auto)))
                    a_gain = self.last_gain[i] = self.auto[ak]
                gain *= a_gain
            gains.append(gain)
            c = (col * gain).astype(np.float32)
            K[..., 0:3] += lf.air * aa[..., None] * c
            K[..., 3:6] += lf.air * ba[..., None] * c
            K[..., 6:9] += (lf.surf * as_)[..., None] * c
            K[..., 9:12] += (lf.surf * bs)[..., None] * c
            maps['energy'] += (lf.air * wa[..., None] * c) @ LUMA
            maps['surface'] += lf.surf * ws * gain
            maps['visibility'] = np.maximum(maps['visibility'], lf.vis)
            maps['transmittance'] = np.minimum(maps['transmittance'], lf.trans)
            maps['depth_term'] = np.minimum(maps['depth_term'], lf.depth_term)
            front = np.minimum(front, lf.depth_term)
            sig_max = max(sig_max, lf.sigma)
            for k, v in lf.seconds.items():
                tim[f'l{i}_{k}'] = v
        T = np.exp(-scene.fog_dim * sig_max * self.dist) if scene.fog_dim > 0 else np.ones((h, w), np.float32)
        K[..., 12] = T
        K[..., 13] = front
        maps['occlusion'] = inp['aux']['occlude'] if inp['aux']['occlude'] is not None else np.zeros((h, w), np.float32)
        matte = inp['aux']['subject'] if (scene.matte and inp['aux']['subject'] is not None) else None
        if matte is not None and aux.subject is not None and aux.subject.shape[0] > h:
            matte = np.clip(aux.subject, 0, 1).astype(np.float32)      # full-res matte if given larger
            if inp['keep'] is not None:
                matte = np.ascontiguousarray(matte * _resize(inp['keep'], matte.shape[1], matte.shape[0]))
        tim['field'] = time.perf_counter() - t0
        return Result(np.ascontiguousarray(K), matte, gains, maps, tim, (w, h))

    def _auto_gain(self, lf, wa, ws, col, target):
        """Gain whose perceptual beam strength V′ (masked) on a ≤ 360 px proxy reaches `target`.

        V′ is not monotone in the gain (past a point the image saturates and contrast falls), so: coarse
        scan of log₂ gain, first bracket that crosses the target, bisection inside it. If the target is
        unreachable, the gain of maximum V′ is used, capped so the mean added ΔY′ stays ≤ .2 (no white-out).
        """
        P = self.proxy
        ph, pw = P.shape[:2]
        rs = lambda a: cv2.resize(a, (pw, ph), interpolation=cv2.INTER_AREA)  # noqa: E731
        air = rs(lf.air * wa[..., None]) * col
        S = rs(lf.surf * ws)[..., None] * col
        yb = linear_to_srgb(np.clip(P @ LUMA, 0, 1))

        def ev(lg):
            gn = 2. ** lg
            out = P + (P * S + air) * gn
            out = np.minimum(out, .985 + (out - .985) * .2)
            mean_add = float((linear_to_srgb(np.clip(out @ LUMA, 0, 1)) - yb).mean())
            return _visibility(P, out, masked=True), mean_add

        grid = np.arange(-10., 8.01, 1.)
        vals = [ev(g) for g in grid]
        lo = hi = None
        for k in range(len(grid)):
            if vals[k][1] > .2:
                break
            if vals[k][0] >= target:
                lo, hi = (grid[k - 1] if k > 0 else grid[0] - 1.), grid[k]
                break
        if lo is None:
            ok = [k for k in range(len(grid)) if vals[k][1] <= .2] or [0]
            return 2. ** grid[max(ok, key=lambda k: vals[k][0])]
        for _ in range(7):
            mid = (lo + hi) / 2
            lo, hi = (mid, hi) if ev(mid)[0] < target else (lo, mid)
        return 2. ** ((lo + hi) / 2)

    def composite(self, image, r: Result, scene: Scene, out='linear'):
        t0 = time.perf_counter()
        ot = {'linear': 0, 'rgb16': 1, 'rgb8': 2, 'added': 3}[out]
        o = native.composite8(image, _lut_for(image), r.K, r.matte, scene.opacity, scene.material_protect, False,
                              scene.shoulder, ot)
        return o, time.perf_counter() - t0

    def render(self, image, scene: Scene, aux: Aux8 | None = None, quality='final', out='linear'):
        r = self.field(image, scene, aux, quality)
        o, tc = self.composite(image, r, scene, out)
        return dict(image=o, result=r, timings=dict(r.timings, composite=tc, total=r.timings['field'] + tc))


def render(image, scene, aux=None, quality='final', out='linear'):
    return Engine8().render(image, scene, aux, quality, out)
