"""Spectral synthetic portrait benchmark with exact per-layer ground truth.

Why synthetic: the public fixtures of P0 (COCO 872, raw.pixls.us RAWs) were not
reachable from this environment, and no public photo set offers, at once,
a known creative look, per-pixel intrinsic colour and true alpha. Every scene is
built from measured spectra (ColorChecker BabelColor average, CIE illuminants,
two NPL-measured camera sensitivities) plus one parametric Gaussian sensor.

What this is NOT: a realistic photograph, a face model, a hair simulator or a
spectral recovery test. Skin spectra are log-interpolations/extrapolations of the
two ColorChecker skin patches, wig dyes are smooth Gaussian reflectances. The
semantic models (portrait.onnx) are not expected to recognise these figures, so
masks come from the generator (oracle) or from deliberate degradations of it.
Model-mask behaviour is measured separately on real public photos.

All randomness is seeded; ``Scene.digest`` pins the rendered output.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from functools import lru_cache
from hashlib import sha256
import warnings

import cv2
import numpy as np

with warnings.catch_warnings():
    warnings.simplefilter('ignore')
    import colour

WL = np.arange(400, 690, 10, dtype=np.float64)            # 29 bands, shared by all sensors
CLASSES = ('background', 'sky', 'face', 'body_skin', 'hair', 'clothes')
PERSON = ('face', 'body_skin', 'hair', 'clothes')
SRGB_FROM_XYZ = np.array([[3.2404542, -1.5371385, -0.4985314],
                          [-0.9692660, 1.8760108, 0.0415560],
                          [0.0556434, -0.2040259, 1.0572252]])


def _sd(values):
    return np.interp(WL, values.wavelengths, values.values)


@lru_cache(maxsize=1)
def checker():
    cc = colour.SDS_COLOURCHECKERS['BabelColor Average']
    return {k: _sd(v) for k, v in cc.items()}


@lru_cache(maxsize=1)
def cmfs():
    c = colour.MSDS_CMFS['CIE 1931 2 Degree Standard Observer']
    return np.stack([np.interp(WL, c.wavelengths, c.values[:, i]) for i in range(3)], 1)


@lru_cache(maxsize=None)
def camera(name):
    if name == 'gauss':  # parametric holdout sensor, deliberately unlike both measured ones
        s = np.stack([np.exp(-.5 * ((WL - m) / w) ** 2) for m, w in ((605, 34), (535, 38), (458, 26))], 1)
        s[:, 0] += .12 * np.exp(-.5 * ((WL - 450) / 20) ** 2)  # small blue leak in red channel
    else:
        c = colour.characterisation.MSDS_CAMERA_SENSITIVITIES[
            {'nikon': 'Nikon 5100 (NPL)', 'sigma': 'Sigma SDMerill (NPL)'}[name]]
        s = np.stack([np.interp(WL, c.wavelengths, c.values[:, i]) for i in range(3)], 1)
    return s / s[:, 1].sum()


def illuminant(kind):
    """Relative SPD on WL. kind: D50/D65/D75 or 'A' or Planckian 'K<temp>'."""
    if kind.startswith('K'):
        sd = colour.sd_blackbody(float(kind[1:]), colour.SpectralShape(400, 680, 10))
        e = np.interp(WL, sd.wavelengths, sd.values)
    else:
        sd = colour.SDS_ILLUMINANTS[kind]
        e = np.interp(WL, sd.wavelengths, sd.values)
    return e / (e @ cmfs()[:, 1])


# ---------------------------------------------------------------- reflectances
def skin(tone):
    """tone 0 = ColorChecker light skin, 1 = dark skin, >1 extrapolates deeper in log space."""
    c = checker()
    lo, hi = np.log(c['light skin']), np.log(c['dark skin'])
    return np.exp(lo + tone * (hi - lo)).clip(.004, .95)


def gauss_dye(peaks, base=.03, gain=.75):
    r = np.full_like(WL, base)
    for mu, width, amp in peaks:
        r += gain * amp * np.exp(-.5 * ((WL - mu) / width) ** 2)
    return r.clip(.01, .95)


WIGS = {
    'pink': gauss_dye([(640, 60, 1.), (420, 25, .45)]),
    'blue': gauss_dye([(465, 32, 1.)]),
    'mint': gauss_dye([(505, 34, .9)], base=.05),
    'purple': gauss_dye([(430, 28, .7), (660, 40, .55)]),
    'silver': np.full_like(WL, .62) + .04 * (WL - 540) / 140,
    'black': np.full_like(WL, .035),
    'blonde': (.08 + .55 / (1 + np.exp(-(WL - 560) / 28))),
    'red': gauss_dye([(650, 45, 1.)], base=.04),
}


def clothes_spd(name):
    c = checker()
    table = {'black': np.full_like(WL, .025), 'white': np.full_like(WL, .86) + .05 * np.exp(-.5 * ((WL - 440) / 18) ** 2),
             'red': c['red'], 'navy': c['purplish blue'], 'yellow': c['yellow'], 'green': c['green'],
             'grey': c['neutral 5 (.70 D)'], 'magenta': c['magenta']}
    return table[name]


# ---------------------------------------------------------------- creative looks (display-referred operators)
def _l(x):
    return x @ np.array([.2126, .7152, .0722], np.float32)


def _curve(x, pts):
    xs, ys = zip(*pts)
    return np.interp(x, xs, ys).astype(np.float32)


def _split(x, shadow, highlight, pivot=.45, width=.22):
    lum = _l(x)[..., None]
    w = 1 / (1 + np.exp(-(lum - pivot) / width * 4))
    return x + (1 - w) * np.asarray(shadow, np.float32) + w * np.asarray(highlight, np.float32) * (lum > .02)


def _sat(x, s):
    lum = _l(x)[..., None]
    return lum + (x - lum) * s


LOOKS = {
    # development looks
    'teal_orange': lambda x: _split(_curve(x, [(0, 0), (.25, .2), (.75, .8), (1, 1)]), (-.035, .012, .045), (.05, .012, -.04)),
    'warm_fade': lambda x: _sat(_curve(x, [(0, .07), (.5, .52), (1, .96)]), .88) * np.array([1.05, 1., .9], np.float32),
    'cool_matte': lambda x: _curve(x, [(0, .05), (.5, .48), (1, .92)]) * np.array([.92, .99, 1.08], np.float32),
    'vivid': lambda x: _sat(_curve(x, [(0, 0), (.2, .16), (.8, .86), (1, 1)]), 1.28),
    'green_film': lambda x: _sat(_split(x, (-.02, .035, -.01), (.03, -.015, .025)), .86),
    # holdout looks: never looked at during development
    'bleach_bypass': lambda x: _sat(_curve(x, [(0, 0), (.3, .22), (.7, .8), (1, 1)]), .58),
    'sepia_soft': lambda x: _sat(_split(x, (.03, .005, -.03), (.06, .025, -.05)), .55),
    'cross_process': lambda x: np.stack([_curve(x[..., 0], [(0, 0), (.3, .22), (.7, .82), (1, 1)]),
                                         _curve(x[..., 1], [(0, .02), (.5, .55), (1, .97)]),
                                         _curve(x[..., 2], [(0, .12), (.5, .44), (1, .82)])], -1),
    'pastel': lambda x: _sat(_curve(x, [(0, .1), (.5, .58), (1, .97)]), .8) + np.array([.015, -.008, .012], np.float32),
    'cyan_night': lambda x: _curve(x, [(0, 0), (.5, .4), (1, .9)]) * np.array([.86, 1., 1.1], np.float32),
    'identity': lambda x: x,
}
DEV_LOOKS = ('teal_orange', 'warm_fade', 'cool_matte', 'vivid', 'green_film')
HOLD_LOOKS = ('bleach_bypass', 'sepia_soft', 'cross_process', 'pastel', 'cyan_night')
OPPOSITE = {'teal_orange': 'warm_fade', 'warm_fade': 'cool_matte', 'cool_matte': 'warm_fade',
            'vivid': 'bleach_bypass', 'green_film': 'pastel', 'bleach_bypass': 'vivid',
            'sepia_soft': 'cyan_night', 'cross_process': 'cool_matte', 'pastel': 'cyan_night',
            'cyan_night': 'sepia_soft'}


def grade(display_u16, look):
    """Apply a known look to an encoded sRGB16 image. Returns uint16."""
    x = display_u16.astype(np.float32) / 65535
    return np.rint(np.clip(LOOKS[look](x), 0, 1) * 65535).astype(np.uint16)


# ---------------------------------------------------------------- scene geometry
@dataclass(frozen=True)
class SceneSpec:
    seed: int
    skin_tone: float = .4
    wig: str = 'black'
    clothes: str = 'navy'
    setting: str = 'outdoor'          # outdoor | indoor | backlit | mixed
    camera: str = 'nikon'
    key: str = 'D65'
    wb_error_mired: float = 0.
    size: tuple = (480, 360)          # H, W

    @property
    def name(self):
        return (f's{self.seed}-{self.setting}-{self.camera}-t{self.skin_tone:.2f}-{self.wig}-{self.clothes}'
                f'-{self.key}')


@dataclass
class Scene:
    spec: SceneSpec
    image: np.ndarray                  # encoded sRGB16, camera rendering (the "ungraded" original)
    coverage: dict                     # class -> float32 HxW fraction, sums to 1
    layers: dict = field(default_factory=dict)   # 'person', 'backdrop' fully rendered layers (sRGB16)
    alpha: np.ndarray | None = None    # person coverage
    region: np.ndarray | None = None   # backdrop material index: 0 wall, 1 foliage, 2 ground/floor, 3+ coloured props

    @property
    def digest(self):
        return sha256(np.ascontiguousarray(self.image).tobytes()).hexdigest()


def _fbm(rng, shape, scales=(4, 12, 40), amp=(.5, .3, .2)):
    h, w = shape
    out = np.zeros(shape, np.float32)
    for s, a in zip(scales, amp):
        g = rng.standard_normal((max(2, h // s), max(2, w // s))).astype(np.float32)
        out += a * cv2.resize(g, (w, h), interpolation=cv2.INTER_CUBIC)
    return out


def _supersample_masks(spec, rng, ss=3):
    H, W = spec.size
    h, w = H * ss, W * ss
    m = {k: np.zeros((h, w), np.uint8) for k in CLASSES}
    horizon = int(h * rng.uniform(.30, .45)) if spec.setting in ('outdoor', 'backlit') else -1
    m['sky'][:max(horizon, 0)] = 255
    m['background'][max(horizon, 0):] = 255
    cx = int(w * rng.uniform(.42, .58))
    head_r = int(w * rng.uniform(.11, .14))
    cy = int(h * rng.uniform(.27, .33))
    tilt = rng.uniform(-12, 12)
    person = np.zeros((h, w), np.uint8)
    # torso + shoulders
    sw = int(head_r * rng.uniform(2.3, 2.8))
    top = cy + int(head_r * 1.55)
    torso = np.array([[cx - sw, h], [cx - int(sw * .95), top + head_r // 2], [cx - int(sw * .55), top],
                      [cx + int(sw * .55), top], [cx + int(sw * .95), top + head_r // 2], [cx + sw, h]], np.int32)
    cl = np.zeros((h, w), np.uint8)
    cv2.fillPoly(cl, [torso], 255, cv2.LINE_AA)
    # neck and an open collar (body skin)
    body = np.zeros((h, w), np.uint8)
    cv2.rectangle(body, (cx - int(head_r * .42), cy + int(head_r * .7)), (cx + int(head_r * .42), top + head_r // 3), 255, -1)
    cv2.ellipse(body, (cx, top + 4), (int(head_r * .5), int(head_r * .7)), 0, 0, 180, 255, -1, cv2.LINE_AA)
    # a forearm crossing the torso
    if rng.random() < .7:
        ay = top + int(head_r * rng.uniform(2.0, 2.8))
        cv2.ellipse(body, (cx + int(sw * .1), ay), (int(sw * .75), int(head_r * .28)), rng.uniform(-10, 10), 0, 360, 255, -1, cv2.LINE_AA)
    face = np.zeros((h, w), np.uint8)
    cv2.ellipse(face, (cx, cy), (head_r, int(head_r * 1.28)), tilt, 0, 360, 255, -1, cv2.LINE_AA)
    # hair / wig cap and long strands
    hair = np.zeros((h, w), np.uint8)
    cv2.ellipse(hair, (cx, cy - int(head_r * .22)), (int(head_r * 1.17), int(head_r * 1.2)), tilt, 180, 360, 255, -1, cv2.LINE_AA)
    length = rng.uniform(1.2, 3.2)
    for side in (-1, 1):
        x0 = cx + side * int(head_r * .95)
        for _ in range(int(140 * ss)):
            sx = x0 + side * rng.integers(-head_r // 3, head_r // 2)
            sy = cy - rng.integers(0, head_r)
            ex = sx + side * rng.integers(-head_r // 4, head_r // 2)
            ey = sy + int(head_r * length * rng.uniform(.6, 1.1))
            cv2.line(hair, (int(sx), int(sy)), (int(ex), int(ey)), 255, max(1, ss - 1), cv2.LINE_AA)
    # flyaway strands extending over the background (true partial alpha)
    for _ in range(int(25 * ss)):
        a = rng.uniform(-np.pi * .95, -np.pi * .05)
        r0 = head_r * 1.05
        r1 = head_r * rng.uniform(1.25, 1.7)
        p0 = (int(cx + r0 * np.cos(a)), int(cy - head_r * .2 + r0 * np.sin(a)))
        p1 = (int(cx + r1 * np.cos(a + rng.uniform(-.2, .2))), int(cy - head_r * .2 + r1 * np.sin(a)))
        cv2.line(hair, p0, p1, 255, 1, cv2.LINE_AA)
    # fringe covering the forehead
    cv2.ellipse(hair, (cx, cy - int(head_r * .55)), (int(head_r * .95), int(head_r * .45)), tilt, 0, 360, 255, -1, cv2.LINE_AA)
    # paint order (back to front): clothes, body, face, hair
    layers = [('clothes', cl), ('body_skin', body), ('face', face), ('hair', hair)]
    cover = {k: m[k].astype(np.float32) / 255 for k in ('sky', 'background')}
    remaining = np.ones((h, w), np.float32)
    person_cov = {}
    for name, mask in reversed(layers):  # front to back
        a = mask.astype(np.float32) / 255
        person_cov[name] = a * remaining
        remaining = remaining * (1 - a)
    for k in ('sky', 'background'):
        cover[k] = cover[k] * remaining
    cover.update(person_cov)
    small = {k: cv2.resize(v, (W, H), interpolation=cv2.INTER_AREA) for k, v in cover.items()}
    total = sum(small.values())
    small = {k: (v / np.maximum(total, 1e-6)).astype(np.float32) for k, v in small.items()}
    geo = dict(cx=cx / ss, cy=cy / ss, head_r=head_r / ss, horizon=horizon / ss)
    return small, geo


def _extend(values, valid):
    """Fill invalid pixels by multi-scale normalized convolution (keeps edge colours plausible)."""
    out = values.copy()
    w = valid.astype(np.float32)
    acc = values * w[..., None]
    for sigma in (2, 6, 18, 54, 160):
        num = cv2.GaussianBlur(acc, (0, 0), sigma)
        den = cv2.GaussianBlur(w, (0, 0), sigma)
        fill = (~valid) & (den > 1e-4)
        out[fill] = num[fill] / den[fill, None]
        valid = valid | fill
        w = valid.astype(np.float32)
        acc = out * w[..., None]
    return out


def _xyz(e, r):
    return (e * r) @ cmfs()


def _camera_pipeline(spec):
    """White balance gains and CCM from the ColorChecker under the key illuminant."""
    cam = camera(spec.camera)
    e = illuminant(spec.key)
    patches = np.stack(list(checker().values()))
    raw = (patches * e) @ cam
    white = e @ cam
    wb = white[1] / white
    if spec.wb_error_mired:
        # a deliberate as-shot error: gains of a different Planckian white
        e2 = illuminant(f'K{1e6 / (1e6 / max(2000, min(12000, _cct(spec.key))) + spec.wb_error_mired):.0f}')
        w2 = e2 @ cam
        wb = w2[1] / w2
    xyz = np.stack([_xyz(e, p) for p in patches])
    xyz_d65 = colour.chromatic_adaptation(xyz, colour.xy_to_XYZ(colour.XYZ_to_xy(_xyz(e, np.ones_like(WL)))),
                                          colour.xy_to_XYZ(colour.CCS_ILLUMINANTS['CIE 1931 2 Degree Standard Observer']['D65']),
                                          method='Von Kries', transform='Bradford')
    target = xyz_d65 @ SRGB_FROM_XYZ.T
    ccm, *_ = np.linalg.lstsq(raw * wb, target, rcond=None)
    return cam, wb, ccm


def _cct(key):
    return {'D50': 5003, 'D65': 6504, 'D75': 7504, 'A': 2856}.get(key, float(key[1:]) if key.startswith('K') else 6500)


def _render_display(linear_srgb, exposure):
    x = np.maximum(linear_srgb * exposure, 0)
    # fixed camera-style highlight shoulder, shared by every scene (not a creative look)
    y = x * (1 + x / 4.0) / (1 + x)
    srgb = np.where(y <= .0031308, 12.92 * y, 1.055 * np.power(np.clip(y, 0, None), 1 / 2.4) - .055)
    return np.clip(srgb, 0, 1)


def render(spec: SceneSpec) -> Scene:
    rng = np.random.default_rng(spec.seed)
    H, W = spec.size
    cover, geo = _supersample_masks(spec, rng)
    cam, wb, ccm = _camera_pipeline(spec)
    key_e = illuminant(spec.key)
    fill_e = illuminant('D75' if spec.setting in ('outdoor', 'backlit') else 'K3000')
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
    # ---- materials -> camera RGB under an illuminant
    c = checker()
    wall = c[rng.choice(['neutral 6.5 (.44 D)', 'neutral 8 (.23 D)', 'neutral 5 (.70 D)'])] * rng.uniform(.8, 1.)
    if spec.setting == 'indoor':
        wall = wall * (np.array([1.0]) + .12 * (WL - 540) / 140)  # beige paint
    foliage = c['foliage']
    accents = [c[k] for k in rng.choice(['orange', 'blue flower', 'yellow green', 'moderate red', 'cyan',
                                         'orange yellow', 'purple', 'bluish green'], 4, replace=False)]

    def cam_rgb(refl, e):
        return (refl * e) @ cam

    # ---- background composition (reflectance-weighted mix)
    bg = np.zeros((H, W, 3), np.float32)
    tex = _fbm(rng, (H, W))
    horizon = geo['horizon']
    region = np.zeros((H, W), np.int32)
    if spec.setting in ('outdoor', 'backlit'):
        region[(yy > horizon) & (tex > .1)] = 1             # foliage clumps
        region[yy > horizon + (H - horizon) * .62] = 2       # ground
    else:
        region[yy > H * .72] = 2                            # floor
    for i, acc in enumerate(accents):                       # coloured signs / props
        x0, y0 = rng.integers(0, W - 60), rng.integers(int(max(horizon, 0)) + 5, H - 50)
        region[y0:y0 + rng.integers(25, 50), x0:x0 + rng.integers(30, 60)] = 3 + i
    mats = [wall, foliage, c['neutral 3.5 (1.05 D)'] * .9 + c['dark skin'] * .3] + accents
    shade_bg = (1 + .18 * tex).clip(.5, 1.6)
    for i, refl in enumerate(mats):
        sel = region == i
        bg[sel] = cam_rgb(refl, key_e) * shade_bg[sel, None]
    # sky radiance: the ColorChecker 'blue sky' spectrum under daylight, brighter than the scene
    sky_rgb = cam_rgb(c['blue sky'] / c['blue sky'].max(), illuminant('D75' if spec.setting != 'backlit' else 'D50'))
    grad = (1.25 - .45 * yy / max(horizon, 1))[..., None]
    sky = sky_rgb * grad * 1.5  # sky is emissive, bluish
    # ---- person layer: shading model
    cx, cy, r = geo['cx'], geo['cy'], geo['head_r']
    if spec.setting == 'backlit':
        key_dir = np.array([.2, -.4, -.89])          # mostly from behind
        key_gain, fill_gain, bg_gain = .25, .32, 3.4
    else:
        key_dir = np.array([-.55, -.35, .76]) * rng.choice([-1, 1], 3) * np.array([1, 1, 0]) + np.array([0, 0, .76])
        key_gain, fill_gain, bg_gain = 1.0, .3, 1.0
    key_dir = key_dir / np.linalg.norm(key_dir)
    nx = ((xx - cx) / (r * 1.3)).clip(-1, 1)
    ny = ((yy - cy) / (r * 1.6)).clip(-1, 1)
    nz = np.sqrt(np.clip(1 - nx ** 2 - ny ** 2, 0, 1))
    lambert = np.clip(nx * key_dir[0] + ny * key_dir[1] + nz * key_dir[2], 0, 1)
    body_t = (np.clip((yy - (cy + r * 1.0)) / (r * .9), 0, 1)) ** 2 * (3 - 2 * np.clip((yy - (cy + r * 1.0)) / (r * .9), 0, 1))
    lambert = lambert * (1 - body_t) + body_t * (.55 + .45 * np.clip(1 - (yy - cy) / H, 0, 1))
    skin_r = skin(spec.skin_tone)
    materials = {'face': skin_r, 'body_skin': skin_r * .97, 'hair': WIGS[spec.wig], 'clothes': clothes_spd(spec.clothes)}
    person = np.zeros((H, W, 3), np.float32)
    alpha = sum(cover[k] for k in PERSON)
    detail = (1 + .06 * _fbm(rng, (H, W), (2, 6), (.6, .4))).clip(.7, 1.3)
    # rim light from the background illuminant near the silhouette (backlit only)
    rim = 0
    if spec.setting == 'backlit':
        inside = cv2.distanceTransform((alpha > .5).astype(np.uint8), cv2.DIST_L2, 3)
        rim = np.exp(-inside / 3.5) * 2.2
    for k, refl in materials.items():
        sel = cover[k] > 0
        key_c = cam_rgb(refl, key_e)
        fill_c = cam_rgb(refl, fill_e)
        sh = key_gain * lambert[sel] * detail[sel]
        if k == 'hair':
            sh = sh * (.6 + .4 * ((xx[sel] * 7 + yy[sel] * 3) % 5 > 1))  # strand shading
        val = key_c * sh[:, None] + fill_c * fill_gain
        if spec.setting == 'backlit':
            val += cam_rgb(refl, illuminant('D50')) * np.asarray(rim)[sel, None]
        if spec.setting == 'mixed':
            # window daylight from the left, tungsten from the right: spatially varying illuminant
            t = np.clip(xx[sel] / W, 0, 1)[:, None]
            val = ((1 - t) * cam_rgb(refl, illuminant('D65')) * 1.1 + t * cam_rgb(refl, illuminant('K2900'))) * sh[:, None] \
                + fill_c * fill_gain
        person[sel] += val * cover[k][sel, None]   # coverage-weighted mix of overlapping materials
    # eyes / brows / lips: small dark details inside the face class
    face_detail = np.zeros((H, W), np.float32)
    for side in (-1, 1):
        cv2.ellipse(face_detail, (int(cx + side * r * .38), int(cy - r * .1)), (max(2, int(r * .15)), max(1, int(r * .07))), 0, 0, 360, 1., -1, cv2.LINE_AA)
    cv2.ellipse(face_detail, (int(cx), int(cy + r * .55)), (max(2, int(r * .25)), max(1, int(r * .08))), 0, 0, 360, .6, -1, cv2.LINE_AA)
    person *= (1 - .7 * face_detail * cover['face'])[..., None]
    person = person / np.maximum(alpha, 1e-6)[..., None]
    backdrop = bg * bg_gain
    # full-frame backdrop layer = sky above horizon, ground/wall elsewhere
    if spec.setting in ('outdoor', 'backlit'):
        sky_w = (yy < horizon).astype(np.float32)
        sky_w = cv2.GaussianBlur(sky_w, (0, 0), .6)
    else:
        sky_w = np.zeros((H, W), np.float32)
    backdrop = backdrop * (1 - sky_w[..., None]) + sky * bg_gain * sky_w[..., None]
    person_full = _extend(person, alpha > 1e-3)
    noise = rng.standard_normal((H, W, 3)).astype(np.float32)

    def finish(cam_lin):
        return (cam_lin * wb) @ ccm

    lin_scene = finish(person * alpha[..., None] + backdrop * (1 - alpha[..., None]))
    lin_person = finish(person_full)
    lin_back = finish(backdrop)
    # meter an 18% grey card at the subject (key + fill), as a portrait photographer would;
    # skin tone therefore keeps its own brightness and backlit backgrounds clip.
    grey = np.full_like(WL, .18)
    card = finish(cam_rgb(grey, key_e) * key_gain * .8 + cam_rgb(grey, fill_e) * fill_gain)
    exposure = float(np.clip(.17 / max(card @ np.array([.2126, .7152, .0722]), 1e-5), .05, 80))

    def encode(lin, n=True):
        d = _render_display(lin, exposure)
        if n:
            d = d + noise * (.0015 + .002 * np.sqrt(np.clip(d, 0, 1)))
        return np.rint(np.clip(d, 0, 1) * 65535).astype(np.uint16)

    image = encode(lin_scene)
    layers = dict(person=encode(lin_person), backdrop=encode(lin_back))
    return Scene(spec, image, cover, layers, alpha.astype(np.float32), region.astype(np.int16))


# ---------------------------------------------------------------- case catalogue
def spec_grid(split):
    """Deterministic dev / holdout scene lists. Holdout uses unseen seeds, the 'gauss' sensor,
    and wig/skin/clothes/setting combinations not present in dev."""
    rng = np.random.default_rng(7 if split == 'dev' else 70707)
    out = []
    tones = (0., .4, .8, 1.2, 1.55)
    if split == 'dev':
        combos = [('outdoor', 'nikon', 'D65', 'black', 'navy'), ('indoor', 'sigma', 'K3200', 'pink', 'white'),
                  ('backlit', 'nikon', 'D50', 'blonde', 'black'), ('outdoor', 'sigma', 'D75', 'blue', 'red'),
                  ('mixed', 'nikon', 'D65', 'silver', 'grey'), ('indoor', 'nikon', 'A', 'mint', 'black'),
                  ('outdoor', 'nikon', 'D50', 'purple', 'white'), ('backlit', 'sigma', 'D65', 'red', 'yellow')]
        seeds = range(100, 100 + len(combos))
    else:
        combos = [('outdoor', 'gauss', 'D65', 'pink', 'black'), ('indoor', 'gauss', 'K2800', 'silver', 'white'),
                  ('backlit', 'sigma', 'D75', 'mint', 'white'), ('mixed', 'sigma', 'D50', 'blue', 'black'),
                  ('outdoor', 'nikon', 'D75', 'red', 'green'), ('indoor', 'sigma', 'A', 'blonde', 'magenta'),
                  ('backlit', 'gauss', 'D50', 'purple', 'grey'), ('outdoor', 'sigma', 'D50', 'black', 'white'),
                  ('mixed', 'gauss', 'D65', 'pink', 'navy'), ('indoor', 'nikon', 'K3400', 'black', 'red')]
        seeds = range(9000, 9000 + len(combos))
    for seed, (setting, cam, key, wig, cl) in zip(seeds, combos):
        tone = tones[int(rng.integers(len(tones)))]
        wb_err = float(rng.choice([0, 0, 25, -25]))
        out.append(SceneSpec(seed, tone, wig, cl, setting, cam, key, wb_err))
    return out


def reference_specs(spec, count, rng):
    """Other scenes (different content and illuminant) shot on the same camera."""
    out = []
    for i in range(count):
        out.append(SceneSpec(int(spec.seed * 31 + 7 + i), float(rng.choice([0., .6, 1.3])),
                             str(rng.choice(list(WIGS))), str(rng.choice(['black', 'white', 'red', 'green'])),
                             str(rng.choice(['outdoor', 'indoor', 'backlit'])), spec.camera,
                             str(rng.choice(['D50', 'D65', 'K3200'])), 0., spec.size))
    return out
