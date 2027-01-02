"""3.3: what a mask can do besides light and colour temperature: 紋理, 清晰度 and 色彩分級.

紋理 and 清晰度 are added to the global sliders' amounts, pixel by pixel, and applied by the same step at the same place
(`imaging.render_color`), so a mask that covers everything is the global slider. 色彩分級 is the four wheels of the
global panel (`color._grade_wheels`, 混合 and 平衡 at their defaults) as a shift in OKLab, applied after the mask's
other adjustments. The global wheels are in the colour table; these are worked out at each pixel."""
from functools import lru_cache

import cv2
import numpy as np

from .color import (GAMUT_INSIDE, GAMUT_MARGIN, LAB, LAB_INV, LMS, LMS_INV, Color, GradeWheel, _grade_wheels, channel_max,
                    channel_min, smoothstep)

DETAILS = ('texture', 'clarity')
WHEELS = (GradeWheel(),) * 4
# Of the global amount and the masks' together. Below -1 a detail would turn into its negative.
REACH = -1., 2.
_STEPS = 32768                  # of lightness: a step is less than a code of 16 bits in the result


def graded(mask):
    return any(wheel.saturation or wheel.luminance for wheel in mask.wheels)


def toned(mask):
    return bool(mask.whites or mask.blacks)


def added(mask):
    """Whether it has anything of this module: a mask no version before 3.1 could make."""
    return bool(mask.texture or mask.clarity or graded(mask))


def amount(name, base, masks, covers):
    """How much 紋理 or 清晰度 (`name`) each pixel gets: the global amount `base`, and more where masks have some."""
    total = None
    for mask, cover in zip(masks, covers):
        value = getattr(mask, name)
        if value:
            total = cover * value if total is None else total + cover * value
    return base if total is None else np.clip(base + total, *REACH)


@lru_cache(maxsize=32)
def _shifts(wheels):
    """What the wheels add to L, a and b of a colour, by its lightness 0 to 1."""
    lab = np.zeros((_STEPS + 1, 3), np.float32)
    lab[:, 0] = np.linspace(0, 1, _STEPS + 1)
    before = lab[:, 0].copy()
    _grade_wheels(lab, Color(wheels=wheels))
    lab[:, 0] -= before
    lab[0] = lab[-1] = 0.                   # (black and white stay what they are)
    lab.setflags(write=False)
    return lab


def _to_lab(rows):
    """`color.linear_to_lab` of (n, 3) colours, by OpenCV: a fifth of the time."""
    return cv2.transform(np.cbrt(cv2.transform(rows[None], LMS)), LAB)[0]


def _to_linear(rows):
    cones = cv2.transform(rows[None], LAB_INV)
    return cv2.transform(cones * cones * cones, LMS_INV)[0]


def _held(shift, step):
    """Several masks together move a colour no further than one with all its wheels turned up can."""
    envelope = np.sin(np.pi / _STEPS * step.astype(np.float32))
    reach = np.hypot(shift[:, 1], shift[:, 2])
    shift[:, 1:] *= (np.minimum(reach, .30 * envelope) / np.maximum(reach, 1e-9))[:, None]
    shift[:, 0] = np.clip(shift[:, 0], -.42 * envelope, .42 * envelope)
    return shift


def grade(linear, masks, covers):
    """`linear` (rows of linear light, some of it above 1) with the masks' 色彩分級; the array itself is changed."""
    used = [(mask, cover) for mask, cover in zip(masks, covers) if graded(mask)]
    if not used:
        return linear
    where = used[0][1] > 0
    for _, cover in used[1:]:
        where |= cover > 0
    if not where.any():
        return linear
    whole = bool(where.all())
    rgb = linear.reshape(-1, 3) if whole else linear[where]
    lab = _to_lab(rgb)
    # At and above white nothing is shifted, as at the white end of the colour table.
    step = np.rint(np.clip(lab[:, 0], 0., 1.) * _STEPS).astype(np.int32)
    shift = None
    for mask, cover in used:
        part = np.take(_shifts(mask.wheels), step, axis=0)
        part *= (cover.reshape(-1) if whole else cover[where])[:, None]
        shift = part if shift is None else shift + part
    if len(used) > 1:
        shift = _held(shift, step)
    lab += shift
    np.clip(lab[:, 0], 0., np.maximum(lab[:, 0] - shift[:, 0], 1.), out=lab[:, 0])
    # Into the range as `color.lab_to_rgb` does it: less chroma, the same lightness and hue. What was above 1 may stay so.
    # Within the margin it sets in little by little: with a step there, a rounding in what comes in (the graphics device,
    # another processor) could show as half a level in what goes out.
    top, low = np.maximum(channel_max(rgb), 1.), np.minimum(channel_min(rgb), 0.)
    result = _to_linear(lab)
    over = np.maximum(channel_max(result) - top, low - channel_min(result))
    outside = over > GAMUT_INSIDE
    if outside.any():
        held = _less_chroma(lab[outside], low[outside] - GAMUT_INSIDE, top[outside] + GAMUT_INSIDE)
        result[outside] += (held - result[outside]) * np.minimum(over[outside] / GAMUT_MARGIN, 1.)[:, None]
    if whole:
        return result.reshape(linear.shape)
    linear[where] = result
    return linear


def _in_range(lab, rgb, result):
    """`result` (linear light made of `lab`) brought into the range `rgb` had, as `grade` does it: less chroma, the same
    lightness and hue."""
    top, low = np.maximum(channel_max(rgb), 1.), np.minimum(channel_min(rgb), 0.)
    over = np.maximum(channel_max(result) - top, low - channel_min(result))
    outside = over > GAMUT_INSIDE
    if outside.any():
        held = _less_chroma(lab[outside], low[outside] - GAMUT_INSIDE, top[outside] + GAMUT_INSIDE)
        result[outside] += (held - result[outside]) * np.minimum(over[outside] / GAMUT_MARGIN, 1.)[:, None]
    return result


def turn(linear, masks, covers):
    """`linear` with the masks' 色相: every colour turned round the colour circle of OKLab by the degrees of the masks that
    cover it (lightness and chroma stay). The array itself may be changed."""
    degrees = None
    for mask, cover in zip(masks, covers):
        if mask.hue:
            degrees = cover * (mask.hue * 100.) if degrees is None else degrees + cover * (mask.hue * 100.)
    if degrees is None:
        return linear
    where = degrees != 0
    if not where.any():
        return linear
    rgb = linear[where]
    lab = _to_lab(rgb)
    angle = np.radians(np.clip(degrees[where], -360., 360.))
    cos, sin = np.cos(angle), np.sin(angle)
    a, b = lab[:, 1].copy(), lab[:, 2]
    lab[:, 1] = a * cos - b * sin
    lab[:, 2] = a * sin + b * cos
    linear[where] = _in_range(lab, rgb, _to_linear(lab))
    return linear


def tone(linear, masks, covers):
    """`linear` with the masks' 白色 and 黑色: what the sliders of the whole photo do to the lightness of a colour
    (`color.build_cube`: the same two terms, the same order), here by as much as the masks cover the pixel. Light above
    white stays above it. The array itself may be changed."""
    whites = blacks = None
    for mask, cover in zip(masks, covers):
        if mask.whites:
            whites = cover * mask.whites if whites is None else whites + cover * mask.whites
        if mask.blacks:
            blacks = cover * mask.blacks if blacks is None else blacks + cover * mask.blacks
    if whites is None and blacks is None:
        return linear
    where = (whites != 0) if blacks is None else (blacks != 0) if whites is None else (whites != 0) | (blacks != 0)
    if not where.any():
        return linear
    rgb = linear[where]
    lab = _to_lab(rgb)
    light = lab[:, 0]
    before = light.copy()
    if whites is not None:
        light += np.clip(whites[where], -2., 2.) * .15 * smoothstep(.53, .99, light)
    if blacks is not None:
        light += np.clip(blacks[where], -2., 2.) * .14 * (1 - smoothstep(.02, .49, light))
    np.clip(light, 0., np.maximum(before, 1.), out=light)
    top, low = np.maximum(channel_max(rgb), 1.), np.minimum(channel_min(rgb), 0.)
    result = _to_linear(lab)
    # Into the range as `grade` does it. A colour made lighter may be one no display has; one made darker never is,
    # but black itself must not go below nothing.
    over = np.maximum(channel_max(result) - top, low - channel_min(result))
    outside = over > GAMUT_INSIDE
    if outside.any():
        held = _less_chroma(lab[outside], low[outside] - GAMUT_INSIDE, top[outside] + GAMUT_INSIDE)
        result[outside] += (held - result[outside]) * np.minimum(over[outside] / GAMUT_MARGIN, 1.)[:, None]
    linear[where] = result
    return linear


def _less_chroma(lab, low, top):
    chroma = lab[:, 1:].copy()
    lo, hi = np.zeros(len(lab), np.float32), np.ones(len(lab), np.float32)
    for _ in range(12):
        middle = (lo + hi) * .5
        lab[:, 1:] = chroma * middle[:, None]
        sample = _to_linear(lab)
        fits = (channel_max(sample) <= top) & (channel_min(sample) >= low)
        lo, hi = np.where(fits, middle, lo), np.where(fits, hi, middle)
    lab[:, 1:] = chroma * lo[:, None]
    return np.clip(_to_linear(lab), low[:, None], top[:, None])
