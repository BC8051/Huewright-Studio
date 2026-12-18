"""Colour helpers (vendored from P5 `vol5.composite` / `vol5.params`, unchanged maths) and the P7
material-colour stage.

Everything is scene-linear with sRGB primaries. `shoulder_p5` is P5's channel-coherent shoulder;
`shoulder` is P6's two-stage version (coherent + per-channel residual). Both are copied verbatim so
the P7 package runs without the research tree (standalone test build) and stays bit-compatible.
"""
from __future__ import annotations

import colorsys
import math

import numpy as np

LUMA = np.array([.2126, .7152, .0722], np.float32)


def srgb_to_linear(x):
    x = np.asarray(x, np.float32)
    return np.where(x <= .04045, x / 12.92, np.power((np.maximum(x, 0.) + .055) / 1.055, 2.4)).astype(np.float32)


def linear_to_srgb(x):
    x = np.clip(np.asarray(x, np.float32), 0., 1.)
    return np.where(x <= .0031308, x * 12.92, 1.055 * np.power(x, 1 / 2.4) - .055).astype(np.float32)


def kelvin_rgb(temperature):
    """Planck locus at three wavelengths, normalised to max 1 (P5)."""
    wl = (610., 545., 460.)
    v = [1. / (wl_ ** 5 * (math.exp(1.4387769e7 / (wl_ * temperature)) - 1.)) for wl_ in wl]
    m = max(v)
    return tuple(c / m for c in v)


def shoulder_p5(base, added, strength=1., headroom=.985, knee_frac=.55):
    if strength <= 0.:
        return base + added
    peak = base.max(axis=-1)
    budget = np.maximum(headroom - peak, 0.)
    a = np.maximum(added.max(axis=-1), 0.)
    knee = knee_frac * budget
    roll = budget - knee
    over = np.maximum(a - knee, 0.)
    q = np.divide(over, roll, out=np.zeros_like(a), where=roll > 1e-8)
    limited = np.minimum(a, knee) + roll * -np.expm1(-q)
    scale = np.divide(limited, a, out=np.ones_like(a), where=a > 1e-9)
    scale = 1. - strength * (1. - scale)
    return base + added * scale[..., None]


def _soft(a, budget, knee_frac):
    knee = knee_frac * budget
    roll = budget - knee
    over = np.maximum(a - knee, 0.)
    q = np.divide(over, roll, out=np.zeros_like(a), where=roll > 1e-8)
    return np.minimum(a, knee) + roll * -np.expm1(-q)


def shoulder(base, added, strength=1., headroom=.985, knee_frac=.55, residual=1.):
    """P6 shoulder: coherent stage, then the unplaced light per channel (pixels roll toward white)."""
    if strength <= 0.:
        return base + added
    o1 = shoulder_p5(base, added, strength, headroom, knee_frac)
    if residual <= 0.:
        return o1
    res = np.maximum(added - (o1 - base), 0.) * residual * strength
    budget = np.maximum(headroom - o1, 0.)
    return o1 + _soft(res, budget, knee_frac)


def cie_kelvin_rgb(temperature):
    """Studio 2.4: Planckian-locus colour (CIE 1931 xy, Kim et al. 2002 cubic spline, 1667-25000 K) in
    linear sRGB / Rec.709 primaries (D65), normalised to max 1. Used when Light.kelvin_model == 'cie'."""
    t = float(min(max(temperature, 1667.), 25000.))
    if t <= 4000.:
        x = -.2661239e9 / t ** 3 - .2343589e6 / t ** 2 + .8776956e3 / t + .179910
    else:
        x = -3.0258469e9 / t ** 3 + 2.1070379e6 / t ** 2 + .2226347e3 / t + .240390
    if t <= 2222.:
        y = -1.1063814 * x ** 3 - 1.34811020 * x ** 2 + 2.18555832 * x - .20219683
    elif t <= 4000.:
        y = -.9549476 * x ** 3 - 1.37418593 * x ** 2 + 2.09137015 * x - .16748867
    else:
        y = 3.0817580 * x ** 3 - 5.87338670 * x ** 2 + 3.75112997 * x - .37001483
    X, Z = x / y, (1. - x - y) / y
    rgb = (3.2404542 * X - 1.5371385 - .4985314 * Z,
           -.9692660 * X + 1.8760108 + .0415560 * Z,
           .0556434 * X - .2040259 + 1.0572252 * Z)
    rgb = tuple(max(c, 1e-4) for c in rgb)          # 1667-2000 K: blue slightly outside sRGB, clamp at ~0
    m = max(rgb)
    return tuple(c / m for c in rgb)


CUSTOM_PEAK = 4.   # Studio 2.4: largest per-channel value of a luma-normalised custom colour (gamut guard)


def custom_colour(hue, sat):
    """Studio 2.4 colour wheel: hue (deg) and saturation (0 = neutral white at the centre, 1 = pure hue on
    the rim) of a display sRGB colour at full value, converted to linear sRGB. Normalised to luma 1, but no
    channel above CUSTOM_PEAK: a pure blue (luma .07) would otherwise need ×14 in one channel and clip.
    The automatic strength still aims each light at the same perceptual beam strength."""
    r, g, b = colorsys.hsv_to_rgb((hue % 360.) / 360., min(max(sat, 0.), 1.), 1.)
    c = np.maximum(srgb_to_linear(np.array([r, g, b], np.float32)), 1e-4)
    y = float(c @ LUMA)
    return (c / max(y, float(c.max()) / CUSTOM_PEAK)).astype(np.float32)


def light_colour(p):
    """Luma-normalised light colour.

    natural  — black-body temperature with a restrained green↔magenta tint (as P6).
    creative — additionally a free hue at `light_sat` (stage gels, neon); the black-body part
               still sets the white point, so sat 0 equals natural.
    custom   — (Studio 2.4) colour-wheel hue / saturation only, no black-body part (custom_colour).
    kelvin_model 'p8' keeps the P8 three-wavelength black body bit for bit; 'cie' uses the Planckian locus.
    """
    if getattr(p, 'color_mode', 'natural') == 'custom':
        return custom_colour(p.light_hue, p.light_sat)
    kelvin = cie_kelvin_rgb if getattr(p, 'kelvin_model', 'p8') == 'cie' else kelvin_rgb
    c = np.asarray(kelvin(p.temperature), np.float32)
    c = c * np.array([1. - .12 * p.tint, 1. + .2 * p.tint, 1. - .12 * p.tint], np.float32)
    if p.color_mode == 'creative' and p.light_sat > 0:
        h = (p.light_hue % 360.) / 360.
        r, g, b = colorsys.hsv_to_rgb(h, 1., 1.)
        hue = srgb_to_linear(np.array([r, g, b], np.float32))
        hue = hue / max(float(hue @ LUMA), 1e-4)
        c = c / max(float(c @ LUMA), 1e-4)
        c = (1. - p.light_sat) * c + p.light_sat * hue
    c = np.maximum(c, 1e-4)
    return (c / float(c @ LUMA)).astype(np.float32)


def material_protect(base, add, amount, sat_lo=.35, sat_hi=.65, gain_max=2.5):
    """Re-express part of the added light on saturated materials as *illumination* of that material.

    Additive light over a saturated surface (blue hair, red drape) lowers its chroma: the photo then
    reads as a white veil, not as light. Light falling on a surface scales its reflectance instead.
    For a pixel with base colour b and added light a (luma Ya, colour c = a / Ya):

        illum  = b ⊙ c · g,   g = min(Ya / Y(b ⊙ c), gain_max)        (same added luminance, material chroma)
        rest   = c · (Ya − Y(illum))                                 (what the gain limit cannot place)
        out    = (1 − m) · a + m · (illum + rest)

    m = amount · smoothstep(sat_lo, sat_hi, chroma(b)) · (visible-colour gate), chroma and gate on the
    sRGB-encoded colour (perceptual; a dim purple-grey trunk is not a 'saturated material'). Neutral / low-chroma
    pixels are unchanged (m = 0), so skies, skin highlights and grey air keep the additive look; the
    gain limit stops very dark saturated pixels from being multiplied into noise (their remaining
    light stays additive, i.e. the beam is still *in front* of them). This is not an RGB lock: the
    light colour still multiplies the material (warm light on blue hair dims its blue a little,
    as real light does), and the highlight shoulder afterwards still lets strong light roll to white.
    """
    if amount <= 0:
        return add
    enc = linear_to_srgb(base)
    mx = enc.max(-1)
    chroma = (mx - enc.min(-1)) / np.maximum(mx, 1e-4)      # perceptual (encoded) saturation
    vis = np.clip((mx - .12) / .2, 0., 1.)                   # very dark pixels: light stays in front (additive)
    t = np.clip((chroma - sat_lo) / (sat_hi - sat_lo), 0., 1.)
    m = (amount * t * t * (3. - 2. * t) * vis).astype(np.float32)
    Ya = add @ LUMA
    c = add / np.maximum(Ya, 1e-8)[..., None]
    bc = base * c
    Yi = bc @ LUMA
    g = np.minimum(np.divide(Ya, Yi, out=np.zeros_like(Ya), where=Yi > 1e-8), gain_max)
    illum = bc * g[..., None]
    rest = c * np.maximum(Ya - Yi * g, 0.)[..., None]
    return add + m[..., None] * (illum + rest - add)
