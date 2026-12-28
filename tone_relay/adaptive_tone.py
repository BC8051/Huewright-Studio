"""The RAW look 'adaptive' (自適應色彩): tone and colour chosen for this one photo, as a starting point.

Owner, 2026-12-28 22:36 (Tokyo): "add a function, adaptive colour, the kind Lightroom has". Adobe's profile of that name
(blog.adobe.com, 2024-10-14) looks at the photo and gives it a gain for every place and brightness and colour tables
for the picture, the subject and the sky; no slider moves. This is a rendering of the same kind, made here: no model
of Adobe's, none of its tables, and it was not compared with its output.

It starts from the look 'standard' (raw_develop) and changes three things, all of them measured from one small image of
the frame (`SIDE` px), so that the preview and the export get the same:

  1. a gain in stops for every place, applied to the scene's light BEFORE the tone curve: bright areas come down to where
     the curve still separates them, dark areas come up, a subject that stands darker than what is around it is
     lifted, a flat picture gets more contrast. It is stored as two small planes, gain = slope * log2(light) + level
     (a guided filter's), so that it follows the edges of the full-size frame without halos and without any
     full-size filter;
  2. colour: a picture of weak colours gets more of them, the weak ones most; skin tones hardly;
  3. the sky, where SkySeg finds one: a little darker and, where it is blue, more colourful.

The strength (`RawOptions.adaptive`, 自適應強度) scales all three; 0 is the look 'standard', pixel for pixel.

What keeps it a starting point and not an effect: a photo that is dark or bright as a whole is taken to be meant so (`_key`);
a lift is held back by the ISO and in the blacks (noise); what the sensor clipped stays white. A network that cannot
run is left out (`_LOG`), it never stops a develop.
"""
from collections import OrderedDict
from dataclasses import dataclass
from hashlib import blake2b
import logging
from threading import Lock

import cv2
import numpy as np

from . import ai_masks
from .color import smoothstep

_LOG = logging.getLogger(__name__)
SIDE = 416                      # long side of the image that is looked at (raw_develop.ANALYSIS_SIDE)
STRENGTH = 0., 2.               # of the setting; 1 is the default
FLOOR = 2. ** -14               # scene light below this is all the same black
# All in L* of the look 'standard'.
DARK, BRIGHT = 42., 68.         # below and above these an area is moved
DARK_SHARE, BRIGHT_SHARE = .40, .50     # of the way to them, at most
KEY = 47., 62.                  # the picture's middle: between these it is left where it is
KEY_SHARE, KEY_MOST = .50, 8.   # of the way there, and L* at most
SPREAD = 38., 62.               # 5 % to 95 % of the frame: flat below the first, contrasty above the second
HOLD = .98, .86                 # of the contrast (standard deviation of L*) a flat and a contrasty picture keep
CONTRAST = .28                  # of the distance from the middle that a flat picture gets more
SUBJECT_MOST, SKY_MOST = 10., 5.
LIFT_MOST, DROP_MOST = 1.7, 1.5         # stops
ISO = 800., 12800.              # the lift falls from LIFT_MOST to LIFT_NOISY between these
LIFT_NOISY = .6
RADIUS, EDGE = .055, .35        # the guided filter: of SIDE, and in stops
CHROMA = 11., 26.               # mean chroma: weak below, strong above
VIBRANCE, SKY_VIBRANCE = .34, .14
LOCAL = .07                      # stops of local contrast given for every stop a place differs from its surroundings
SKIN = .35                      # share of it that skin tones get
_kept = OrderedDict()           # what the networks found on the last few photos, by the image they were shown
_lock = Lock()
KEEP = 6


@dataclass(frozen=True)
class Plan:
    """What the look does to one frame. `slope`, `level`: small planes; the gain of a pixel, in stops, is
    slope * log2(its scene light) + level, held between `least` and `most` (by scene light in 65536 steps).
    `vibrance`: a small plane; how much more colour a weak colour gets there."""
    slope: np.ndarray
    level: np.ndarray
    vibrance: np.ndarray
    least: np.ndarray
    most: np.ndarray
    # By scene light: 0 where every channel was measured, 1 where one reached the sensor's limit. There the colour is what
    # LibRaw blends in and not the scene's: it gets no more of it than the look 'standard' shows.
    clipped: np.ndarray


def _lightness(luminance):
    return np.where(luminance <= 216 / 24389, luminance * 24389 / 27, 116 * np.cbrt(luminance) - 16)


def _find(picture):
    """(subject, sky) of the small picture (8-bit sRGB), 0 to 1 at its size, None where a network cannot say."""
    key = blake2b(picture.tobytes(), digest_size=16).digest() + bytes(str(picture.shape), 'ascii')
    with _lock:
        if key in _kept:
            _kept.move_to_end(key)
            return _kept[key]
    found = []
    for kind in ('subject', 'sky'):
        try:
            found.append(cv2.resize(np.ascontiguousarray(ai_masks._u2net(picture, kind)), picture.shape[1::-1],
                                    interpolation=cv2.INTER_LINEAR).clip(0, 1).astype(np.float32))
        except Exception as error:              # noqa: BLE001 - the look works without it
            _LOG.warning('Adaptive look: no %s matte: %s', kind, error)
            found.append(None)
    if None not in [value if value is None else 0 for value in found]:
        with _lock:
            _kept[key] = tuple(found)
            while len(_kept) > KEEP:
                _kept.popitem(last=False)
    return tuple(found)


def _soft(values, low, high):
    return smoothstep(low, high, np.asarray(values, np.float32))


def _mean(values, weight, fallback):
    total = float(weight.sum())
    return float((values * weight).sum() / total) if total > 1e-6 else fallback


def _key(light):
    """L* the whole picture is moved by. A picture that is dark or bright all over with little in between is meant to
    be: night, snow, a low-key portrait. So the way is walked only as far as there is something at the other end."""
    middle = float(np.mean(np.quantile(light, (.35, .5, .65))))
    low, high = KEY
    if middle < low:
        other = float(_soft((light > 62).mean(), .01, .14))
        return min((low - middle) * KEY_SHARE * (.35 + .65 * other), KEY_MOST)
    if middle > high:
        other = float(_soft((light < 30).mean(), .01, .14))
        return max((high - middle) * KEY_SHARE * (.35 + .65 * other), -KEY_MOST)
    return 0.


def _against_the_light(light, subject):
    """0 to 1: how much darker the subject is than what is around it. By that difference and not by a lightness of our own:
    a dark coat and a dark face are not faults."""
    if subject is None or float(subject.mean()) <= .015:
        return 0.
    inside, outside = _mean(light, subject, 50.), _mean(light, 1 - subject, 50.)
    sure = float(_soft(np.quantile(subject, .98), .6, .95)) * (1 - float(_soft(subject.mean(), .6, .85)))
    return float(_soft(outside - inside, 6, 34)) * (1 - float(_soft(inside, 44, 62))) * sure


def _contrast_back(light, move, middle, hold):
    """What the moves took of the picture's contrast, given back around its middle: a picture with its dark areas up and its
    bright ones down is flat otherwise. The ends stay where they are, and what is bright is not made brighter."""
    moved = light + move
    had, has = float(light.std()), float(moved.std())
    if has < 1e-3 or has >= had * hold:
        return 0.
    away = moved - middle
    return away * min(had * hold / has - 1, .3) * (1 - (np.abs(away) / 52).clip(0, 1) ** 2) * (1 - _soft(light, 70, 88))


def plan(small, picture, tables, saturated, iso, amount):
    """The `Plan` for a frame. `small`: linear sRGB at SIDE px of the frame before the tone step; `picture`: the same as the
    look 'standard' shows it (8-bit sRGB); `tables`: that look's (`raw_develop._look_tables`); `saturated`: the scene light
    at which the sensor clips, in stops; `iso`: or None; `amount`: STRENGTH. None when there is nothing to do."""
    if amount <= 0:
        return None
    scene = np.maximum(cv2.transform(small, np.array([[.2126729, .7151522, .0721750]], np.float32)), FLOOR)
    stops = np.log2(scene)
    grid = np.log2(np.maximum(np.arange(65536, dtype=np.float32) / 65535., FLOOR))
    shown = _lightness(tables[0].astype(np.float64)).astype(np.float32)        # L* by scene light, 65536 steps
    index = np.clip(scene * 65535 + .5, 0, 65535).astype(np.uint16)
    subject, sky = _find(picture)
    side = max(small.shape[:2])
    radius = max(2, round(RADIUS * side))
    # The tone of an area, not of its texture: smoothed in stops along the picture's own edges.
    area = _guided(stops, stops, max(2, radius // 2), EDGE)
    light = np.interp(area, grid, shown).astype(np.float32)
    p5, p95 = np.quantile(light, (.05, .95))
    spread = float(p95 - p5)
    shade = _against_the_light(light, subject)
    key = _key(light)
    move = np.full_like(light, key * (1 - shade) if key < 0 else key)       # (not darker still)
    middle = float(np.clip(np.median(light), 35, 65))
    flat = 1 - float(_soft(spread, *SPREAD))
    contrasty = float(_soft(spread, SPREAD[0] - 8, SPREAD[1] + 8))
    # Dark areas up and bright ones down, more in a contrasty picture. A dark area counts where it is an area: a picture that
    # is nearly all black keeps its night.
    darkness = float((light < 24).mean())
    night = float(_soft(darkness, .55, .9)) * (1 - float(_soft((light > 70).mean(), .02, .12)))
    up = np.maximum(DARK - light, 0) * DARK_SHARE * (.35 + .65 * contrasty) * (1 - .8 * night)
    up *= .4 + .6 * float(_soft((light < 34).mean(), .12, .5))  # (a dark coat in a light picture is a dark coat)
    up *= _soft(light, 1.5, 14)                                 # (black stays black)
    down = np.maximum(light - BRIGHT, 0) * BRIGHT_SHARE * (.35 + .65 * contrasty)
    down *= 1 - .72 * _soft(light, 90, 99.5)                    # (and white white)
    move += up - down
    move += flat * CONTRAST * (light - middle) * (1 - (np.abs(light - middle) / 60).clip(0, 1))
    move += _contrast_back(light, move, middle, HOLD[0] + (HOLD[1] - HOLD[0]) * contrasty)
    if shade > 0:
        move += subject * SUBJECT_MOST * shade * (1 - .8 * night)
    blue = np.zeros_like(light)
    if sky is not None:
        bgr = picture.astype(np.float32) / 255
        blue = sky * _soft(bgr[..., 2] - bgr[..., 0], .02, .16)
        # (a grey sky brought down is only a duller one: it is left to the bright areas above)
        move -= sky * SKY_MOST * (.25 + .75 * _soft(blue, .1, .6)) * _soft(light, 45, 72) * (1 - .8 * _soft(light, 93, 99.5))
    move *= amount
    # From L* to stops, along this photo's own curve.
    wanted = np.interp(np.clip(light + move, .05, 99.6), shown, grid).astype(np.float32)
    gain = np.where(np.abs(move) > 1e-3, wanted - area, 0)
    most = LIFT_MOST if iso is None else LIFT_MOST + (LIFT_NOISY - LIFT_MOST) * float(
        _soft(np.log2(max(iso, 1.)), np.log2(ISO[0]), np.log2(ISO[1])))
    most, least = most * max(amount, 1.) ** .5, -DROP_MOST * max(amount, 1.) ** .5
    gain = np.clip(gain, least, most).astype(np.float32)
    slope, level = _guided(stops, gain, radius, EDGE, planes=True)
    # Local contrast, around the mean of a wide area: less in the blacks, where it would be noise.
    wide = cv2.GaussianBlur(stops, (0, 0), .06 * side, borderType=cv2.BORDER_REPLICATE)
    local = LOCAL * amount * _soft(cv2.GaussianBlur(light, (0, 0), .06 * side, borderType=cv2.BORDER_REPLICATE), 8, 30)
    slope, level = slope + local, level - local * wide
    # By a pixel's own light: no lift out of the noise, and what the sensor clipped is not turned grey.
    ceiling = most * _soft(grid, -13, -9.5)
    room = _soft(grid, saturated - 1.2, saturated)
    # (at the sensor's limit no lower than L* 96: the curve's own way back from there)
    white = min(float(np.interp(96., shown, grid)) - saturated, 0.)
    lower = least + (max(least, white) - least) * room
    # colour
    chroma = _chroma(picture)
    seen = (light > 18) & (light < 94)
    mean = float(chroma[seen].mean()) if seen.any() else 0.
    grey = float(_soft(mean, 2.5, 6))                           # (a grey picture is grey: nothing to bring out)
    weak = (1 - float(_soft(mean, *CHROMA))) * grey
    vibrance = (.35 + .65 * weak) * VIBRANCE * grey + blue * SKY_VIBRANCE
    if sky is not None and not np.any(blue > .05):
        vibrance = vibrance * (1 - .5 * sky)                    # (a grey sky does not turn blue)
    blurred = cv2.blur(np.asarray(vibrance, np.float32), (radius | 1, radius | 1), borderType=cv2.BORDER_REPLICATE)
    return Plan(slope, level, blurred * amount, lower.astype(np.float32), ceiling.astype(np.float32),
                _soft(grid, saturated - .45, saturated).astype(np.float32))


def _chroma(picture):
    lab = cv2.cvtColor(picture.astype(np.float32) / 255, cv2.COLOR_RGB2Lab)
    return np.hypot(lab[..., 1], lab[..., 2])


def _guided(guide, values, radius, edge, planes=False):
    """The guided filter of `values` along `guide` (He et al.): the filtered values, or its two planes."""
    size = (2 * radius + 1, 2 * radius + 1)

    def box(plane):
        return cv2.blur(plane, size, borderType=cv2.BORDER_REFLECT)
    guide, values = guide.astype(np.float32), values.astype(np.float32)
    mean, target = box(guide), box(values)
    variance = np.maximum(box(guide * guide) - mean * mean, 0)
    slope = (box(guide * values) - mean * target) / (variance + edge * edge)
    level = target - slope * mean
    slope, level = box(slope), box(level)
    return (slope, level) if planes else slope * guide + level


class Rows:
    """The planes of a `Plan` for rows of the full-size frame: wide already, blended down the frame row by row."""

    def __init__(self, plan, shape):
        self.plan, (self.height, self.width) = plan, shape
        self.rows = plan.slope.shape[0]
        self.wide = [self._widen(plane) for plane in (plan.slope, plan.level, plan.vibrance)]

    def _widen(self, plane):
        return cv2.resize(plane, (self.width, self.rows), interpolation=cv2.INTER_LINEAR)

    def at(self, start, stop):
        position = np.clip((np.arange(start, stop) + .5) * self.rows / self.height - .5, 0, self.rows - 1)
        above = np.minimum(position.astype(np.intp), max(self.rows - 2, 0))
        below = np.minimum(above + 1, self.rows - 1)
        share = (position - above).astype(np.float32)[:, None]
        return [wide[above] * (1 - share) + wide[below] * share for wide in self.wide]


_STOPS = np.log2(np.maximum(np.arange(65536, dtype=np.float32) / 65535., FLOOR)).astype(np.float32)


def apply(linear, index, rows, start):
    """`linear` (linear sRGB rows, changed in place) lifted by the plan, and how much more colour its pixels get.
    `index`: their scene light in 65536 steps."""
    plan = rows.plan
    slope, level, vibrance = rows.at(start, start + len(linear))
    gain = np.take(_STOPS, index)
    gain *= slope
    gain += level
    np.minimum(gain, np.take(plan.most, index), out=gain)
    np.maximum(gain, np.take(plan.least, index), out=gain)
    factor = np.exp2(gain)
    linear *= factor[..., None]
    # Weak colours most, skin hardly: by how far the channels lie apart, and by the hue between red and yellow.
    red, green, blue = linear[..., 0], linear[..., 1], linear[..., 2]
    top = np.maximum(np.maximum(red, green), blue)
    bottom = np.minimum(np.minimum(red, green), blue)
    span = np.maximum(top - bottom, 1e-7)
    apart = np.clip(span / np.maximum(top, 1e-7), 0, 1)
    hue = (green - bottom) / span                               # with red on top and blue below: 0 red, 1 yellow
    skin = ((red >= green) & (green >= blue)) * smoothstep(.05, .2, hue) * (1 - smoothstep(.5, .75, hue))
    colour = 1 + vibrance * (1 - apart * apart) * (1 - (1 - SKIN) * skin)
    return colour.astype(np.float32)
