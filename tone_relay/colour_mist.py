"""藍柔, 橘柔 and 綠柔 (3.2): soft filters with a colour, in the manner of the three that Kenko sells beside its black mist.

An imitation, measured on pictures that the maker shows with and without each filter; not the maker's data, and not
promised to equal the glass. What was measured, and how far off this is: docs/studio/COLOUR-MIST-3.2.md.

What such a filter does
-----------------------
It colours the light that goes through (`Glass.through`) and sends a part of it astray (`Glass.share`), most of it far: with a
spread of a sixth of the picture's longer side and more. So the picture gets a veil that is brighter near bright places, and lamps
get a wide halo. Light is moved, not added: what the halo has is missing where it came from. Blue scatters much and colours little;
orange and green colour much and scatter little.

Where it is computed
--------------------
A filter sits before the lens; the light it mixes has not been through a tone curve yet. Mixed in the finished picture,
blacks came out two to three times as milky as in the measured pictures. So the picture's light is taken back to about what it was
(`_before`: a general curve of a camera), mixed there, and brought forward again (`_after`). What is added to the picture is the
difference between the two: an amount of 0 is the picture itself.

How bright a clipped place was
------------------------------
The picture does not say, and the halo depends on it: a street lamp is some hundred times as bright as white paper.
`_light` guesses, each step without a hard limit:
1. A colour whose strongest channel is at its end (blue sky, yellow petal, red dress) is not brighter than white: it counts to
   `SATURATED` for the light that is scattered, and little more for the light that goes straight through (`_bent`).
2. White at its end counts a little more (`WHITE`), and up to as often as `Glass.glare` says: orange and green veil the picture
   more against the light than elsewhere. The larger the white area, the less: an overexposed wall is no light.
3. A lamp is far brighter than white. It is a clipped place that is small, and either the surroundings are dark, or the lens itself
   has left a glow around it that is as bright as the surroundings. That glow says how strong the lamp is, and what colour its light
   has, which the clipped place has lost. Paper, a dress and a window have an edge and no such glow. The more light all lamps of a
   picture have together, the less each gets (`LAMPS`).
What lamps have beyond white is scattered by `HALO`: measured around a street lamp, lit machines and the sun it falls off within a
tenth of the longer side. Spread like the rest it lay as an even fog on the whole picture, whose far corners are black with the glass.

The ring (`Optics.diffusion_ring`)
----------------------------------
Light that is reflected between the coated filter and the lens: a thin ring around the sun and a small disc on the other side of the
middle of the picture, in the colour that the coating reflects. `_sun` looks for the one source that makes it: a lamp by the
rules above, strong, round, and far stronger than any other. Its strength goes to 0 with each of these: a wall, a window, an evenly
white sky have no ring, nor has a street with several lamps.

The sliders
-----------
擴散強度 50 is one filter, 100 is two on top of each other. 擴散半徑 35 is the spread that was measured (wide to normal lenses); more is
what a longer lens does, for the ring too: its radius is an eighth of the longer side there, a half at 100.

One picture at every size: all maps come from glow2's copy of the photo with 1100 px on the longer side.
"""
from dataclasses import dataclass

import cv2
import numpy as np

from .color import apply_cube, channel_max, channel_min, smoothstep, srgb_to_linear

MODES = ('mist_blue', 'mist_orange', 'mist_green')
LUMA = np.array([.2126, .7152, .0722], np.float32)
# Spread of the scattered light: the parts of four Gaussian blurs, by their sigma as a part of the longer side.
SPREAD = (.012, .05, .15, .45)
# The same for what lamps have beyond white: a halo that falls off, and far places that stay dark.
HALO = ((.12, .02), (.22, .05), (.66, .10))


@dataclass(frozen=True)
class Glass:
    through: tuple          # colour of the light that passes, red green blue, with the luminance of a grey kept
    share: tuple            # how much of it is scattered
    tail: tuple             # how the scattered part is divided among `SPREAD`
    glare: float            # how many times as bright as `WHITE` a small area of clipped white is taken to be
    ring: tuple             # light of the ring around a sun
    shift: tuple            # its radius in each colour, as a part of the radius: a narrow rainbow
    disc: float             # how much of the ring's light fills the circle inside it


GLASS = {
    'mist_blue': Glass((.986, .996, 1.083), (.29, .30, .33), (.06, .22, .54, .18), 1., (.16, .11, .01), (-.015, .005, .02), .70),
    'mist_orange': Glass((1.155, .987, .671), (.06, .06, .06), (.10, .45, .25, .20), 7., (.05, .25, .13), (-.065, -.012, .038), .10),
    'mist_green': Glass((.780, 1.083, .823), (.08, .08, .08), (.05, .20, .35, .40), 7., (.25, .11, .18), (-.030, .0, .025), .20),
}
# The curve: light / (1 + light), with a contrast of 1.8 in front and middle grey where it was.
_N, _TOP = 1.8, .995
_MID = .18 * (.82 / .18) ** (1. / _N)
SATURATED, WHITE = .90, .95             # linear values up to which a colour, and white, count as bright as they look
ENDS, BEND = .82, 2.2                   # where the last part of a channel begins; 1 counts as .93 there, in a colour
GLOW, MOST, SPOT = 40000., 10000., 60.  # a lamp's light: by the glow around it, and not above; by being small
GLARE = .03                             # the clipped area (the longer side = 1) at which half of that is left: a wall is no light
LAMPS = .09                             # the light of all lamps together (by area, the longer side = 1) at which each has half
RADIUS = .125                           # of the ring, as a part of the longer side, at 擴散半徑 35


def _before(light):
    """About the light before the tone curve of a picture whose linear values are `light`."""
    light = np.clip(light, 0., _TOP)
    light /= 1. - light
    return np.float32(_MID) * light ** np.float32(1. / _N)


def _after(light):
    light = (light * np.float32(1. / _MID)) ** np.float32(_N)
    return light / (1. + light)


def _bent(value, bend):
    """Rule 1 for the light that goes straight through: the last part of a channel of a colour that is not white, pressed together.
    `bend` 0: none of it, for white."""
    over = np.maximum(value - ENDS, 0.)
    return value - bend * over * over


def _unbent(value, bend):
    """The way back."""
    over = np.maximum(value - ENDS, 0.)
    return value - over + 2. * over / (1. + np.sqrt(np.maximum(1. - 4. * bend * over, 0.)))


def _reach(optics):
    return 2. ** (2. * (optics.diffusion_radius - .35) / .65)


# ------------------------------------------------------------------------------------------------ what shines, and how much
def _light(linear, white, glare):
    """(the light that falls on the filter without what lamps have beyond white; that, or None when there is no lamp; how alone each
    bright place is, 0 to 1), for the linear values of the whole picture in small. `white`: the linear values that the edit gives to
    white. Steps 1 to 3 above."""
    from .glow2 import _around, _sized, _step, _times
    shape, side = linear.shape[:2], max(linear.shape[:2])
    full = linear / white
    luma, peak, low = linear @ LUMA, channel_max(full), channel_min(full)
    end = _step(.72, .95, low)
    alone = _sized(1. - _step(.06, .22, _around(peak, .06)), shape)             # a coloured lamp, as in glow2._levels
    lamp = np.maximum(end, _step(.60, .90, 1. - low / np.maximum(peak, 1e-4)) * _step(.72, .95, peak) * alone)
    saturated = _before(np.minimum(linear, SATURATED))
    plain, above = saturated.copy(), channel_max(linear) > SATURATED
    plain[above] = _before(np.minimum(linear[above], WHITE))
    as_white = np.maximum(_step(.55, .90, low), lamp)
    wall = (glare - 1.) / (1. + float(end.sum()) / side ** 2 / GLARE)
    light = _times(saturated, 1. - as_white) + _times(plain, as_white + wall * end)
    clipped = np.maximum(np.clip((low - .60) / .24, 0., 1.), lamp)              # (an edit may have laid white a little lower)
    # A lamp: in the dark, or with a glow that by day is as bright as what is around. Only at these places from here on.
    around, glow = _sized(_around(luma, .16), shape), _sized(_glow(np.minimum(plain, 1.), side), shape)
    strength = channel_max(glow)
    there = (clipped > 0.) & ((around < .10) | (strength > .5 * (around + .02)))
    if not there.any():
        return light, None, None
    # How far the surroundings are bright themselves: a lamp is small. Taken from the fullest place nearby, or the edge of a window
    # and the seam of a dress would be small.
    crowd = _around(_step(.70, .95, luma / (white @ LUMA)), .03)
    lone = 1. - _sized(cv2.GaussianBlur(cv2.dilate(crowd, np.ones((15, 15), np.uint8)), (0, 0), 2.), shape)
    lone = np.clip(lone, 0., 1.) ** 2
    small, around, glow, strength, full, peak = (each[there] for each in (lone, around, glow, strength, full, peak))
    # From nearly white to white it grows in steps that look equal: the first hundredth of such a light is a halo already.
    begun = (np.exp(6. * clipped[there]) - 1.) * np.float32(1. / (np.exp(6.) - 1.))
    dark = 1. - _step(.04, .10, around)
    sunny = dark + (1. - dark) * _step(.5, 1.1, strength / (around + .02))
    colour = (glow / np.maximum(strength, 1e-6)[:, None]) ** np.float32(.65)    # (measured: paler than that darkest place)
    extra = np.zeros_like(linear)
    extra[there] = (colour * (begun * strength * GLOW * small ** 6 * sunny / (1. + strength * (GLOW / MOST)))[:, None]
                    + full * (begun * SPOT * small ** 8 * dark / peak)[:, None])
    return light, extra, lone


_NEXT = np.ones((3, 3), np.uint8)


def _glow(light, side):
    """The glow that the lens has left around a lamp: what the darkest place within 2 % has more than the darkest within 6 %.
    None where that darkest place is as bright as a surface can be: the inside of a window, a cloud, a wall."""
    def disc(radius):
        radius = max(1, round(radius * size))
        return cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * radius + 1, 2 * radius + 1))
    size = min(275, side)
    h, w = light.shape[:2]
    small = cv2.resize(light, (max(1, round(w * size / side)), max(1, round(h * size / side))), interpolation=cv2.INTER_AREA)
    near = cv2.erode(small, disc(.02))
    near = cv2.dilate(cv2.erode(near, _NEXT), _NEXT)        # (without the one pixel between the inside of a window and its edge)
    far = cv2.dilate(cv2.erode(small, disc(.06)), disc(.04))
    from .glow2 import _step
    glow = np.maximum(near - far, 0.) * (1. - _step(.45, .80, cv2.dilate(near @ LUMA, _NEXT)))[..., None]
    return cv2.GaussianBlur(glow, (0, 0), 2.)


# ------------------------------------------------------------------------------------------------ the ring
def _sun(extra, lone):
    """(x, y, strength 0 to 1) of the one source that makes a ring, in pixels of the small copy; None without one."""
    from .glow2 import _blur
    if extra is None:
        return None
    side, power = max(extra.shape[:2]), (extra @ LUMA) * lone
    heat = _blur(power, .01 * side)
    y, x = np.unravel_index(int(np.argmax(heat)), heat.shape)
    strength, rows, cols = float(heat[y, x]), np.arange(power.shape[0], dtype=np.float64), np.arange(power.shape[1], dtype=np.float64)
    others = heat * (1. - np.exp(-.5 * ((rows - y) / (.05 * side)) ** 2)[:, None] * np.exp(-.5 * ((cols - x) / (.05 * side)) ** 2))
    # (several lamps of about the same strength have none: so it never jumps from one to the other either)
    alone = 1. - smoothstep(.15, .45, others.max() / max(strength, 1e-6))
    strength = float(alone * smoothstep(np.log(10.), np.log(36.), np.log(max(strength, 1.))))
    if not strength:
        return None
    for _ in range(3):                                  # to its centre
        gauss = [np.exp(-.5 * ((axis - at) / (.03 * side)) ** 2) for axis, at in ((rows, y), (cols, x))]
        part = power * gauss[0][:, None] * gauss[1]
        total = part.sum()
        y, x = part.sum(1) @ rows / total, part.sum(0) @ cols / total
    down, along = rows - y, cols - x
    spread = np.array([[part.sum(1) @ down ** 2, down @ part @ along], [0., part.sum(0) @ along ** 2]]) / total
    thin, long = np.linalg.eigvalsh(spread, UPLO='U') + .1
    strength *= float(smoothstep(.10, .25, thin / long))        # a tube is no sun
    return (float(x), float(y), strength) if strength else None


def _ring(shape, sun, glass, reach):
    """The light of ring and ghost, three channels. Measured: the centre lies between the sun and the middle of the picture, the side
    towards the sun is brighter, the outer edge is sharp and the inner one soft."""
    h, w = shape
    x, y, strength = sun
    to_x, to_y = .5 * w - .5 - x, .5 * h - .5 - y
    radius = RADIUS * reach * max(h, w)
    across, down = np.arange(w, dtype=np.float32) - np.float32(x + .4 * to_x), np.arange(h, dtype=np.float32) - np.float32(y + .4 * to_y)
    away = np.sqrt(across ** 2 + down[:, None] ** 2)
    aside = np.hypot(to_x, to_y)
    lean = .5 * min(1., aside / (.05 * max(h, w))) / max(aside, 1e-6)
    side = 1. - lean * (across * to_x + down[:, None] * to_y) / np.maximum(away, 1e-3)
    light = np.empty((h, w, 3), np.float32)
    ghost = np.sqrt((across - np.float32(1.3 * to_x)) ** 2 + (down[:, None] - np.float32(1.3 * to_y)) ** 2) / (.1 * radius)
    ghost = .8 / (1. + np.minimum(ghost, 9.) ** 8)
    for channel, (colour, shift) in enumerate(zip(glass.ring, glass.shift)):
        at = away / radius - 1. - shift
        inside = (.75 - .5 * glass.disc) * np.exp(-.5 * (at / .030) ** 2) + .25 * np.exp(np.minimum(at, 0.) / .10) + .5 * glass.disc
        line = np.where(at < 0., inside, np.exp(-.5 * (at / .022) ** 2))
        light[..., channel] = colour * strength * (line * side + ghost)
    return light


# ------------------------------------------------------------------------------------------------ the filter on a frame
@dataclass
class Field:
    """The light that a frame gets from elsewhere, and the part of its own that stays. `apply` mixes them in rows of it."""
    stays: np.ndarray
    planes: tuple

    def apply(self, result, shape, y, stop, cols=None, mask=None):
        from .imaging import scale_map
        own = np.clip(result, 0., _TOP)
        high, low = channel_max(own), channel_min(own)
        # A blue of 1 in a sky is not seven times as bright as white: through orange glass it would stay 1, and the sky turn lavender.
        ends = np.flatnonzero((high > ENDS) & (low < .98 * high))
        seen = own
        if len(ends):
            bend = BEND * smoothstep(.02, .18, 1. - low.ravel()[ends] / high.ravel()[ends])[:, None]
            seen = own.copy()
            seen.reshape(-1, 3)[ends] = _bent(own.reshape(-1, 3)[ends], bend)
        light = _before(seen)
        light *= self.stays
        for channel, plane in enumerate(self.planes):
            light[..., channel] += scale_map(plane, shape, y, stop, cols)
        change = _after(light)
        if len(ends):
            change.reshape(-1, 3)[ends] = _unbent(change.reshape(-1, 3)[ends], bend)
        change -= own                                   # (nothing, where no light goes or comes)
        if mask is not None:
            change *= np.clip(scale_map(mask, shape, y, stop, cols), 0., 1.)[..., None]
        change += result
        return change


def active(optics):
    return bool(optics.diffusion_amount and optics.diffusion_mode in MODES)


def _seen(image, cube, relight=None, parts=None):
    """(the edited picture in small, linear; the linear values of its white)."""
    from . import glow2
    small = glow2._reduced(image)
    linear = srgb_to_linear(apply_cube(small, cube) if parts is None else parts.whole(small, cube))
    if relight is not None:
        linear = relight(linear)
    return np.clip(linear, 0., 1.).astype(np.float32), srgb_to_linear(np.clip(cube[-1, -1, -1], .6, 1.)).astype(np.float32)


def ring_source(image, cube, optics, relight=None, parts=None):
    """Where the ring of these settings would have its sun, and how strong: (x, y, strength), x and y as parts of the frame's width and
    height. None: this picture has none. Costs about as much as `field`."""
    linear, white = _seen(image, cube, relight, parts)
    sun = _sun(*_light(linear, white, 1.)[1:])
    return None if sun is None else ((sun[0] + .5) / linear.shape[1], (sun[1] + .5) / linear.shape[0], sun[2])


def field(image, cube, optics, relight=None, parts=None):
    """The scattered light of a frame (see `glow2.fields` for the parameters), or None when no such filter is on."""
    if not active(optics):
        return None
    from PIL import Image
    from .glow2 import _blur
    glass, filters, reach = GLASS[optics.diffusion_mode], 2. * optics.diffusion_amount, _reach(optics)
    linear, white = _seen(image, cube, relight, parts)
    side = max(linear.shape[:2])
    light, extra, lone = _light(linear, white, glass.glare)
    through = np.array(glass.through, np.float32) ** filters
    stays = through * (1. - np.array(glass.share, np.float32)) ** filters
    spread = sum(part * _blur(light, max(.55, sigma * reach * side)) for part, sigma in zip(glass.tail, SPREAD))
    if extra is not None:
        together = float((extra @ LUMA).sum(dtype=np.float64)) / side ** 2
        halo = sum(part * _blur(extra, max(.55, sigma * reach * side)) for part, sigma in HALO)
        spread += halo * np.float32(1. / (1. + together / LAMPS))
    spread = np.maximum(spread, 0.) * (through - stays)
    if optics.diffusion_ring:
        sun = _sun(extra, lone)
        if sun is not None:
            spread += _ring(spread.shape[:2], sun, glass, reach) * np.float32(filters * optics.diffusion_ring)
    return Field(stays, tuple(Image.fromarray(plane) for plane in cv2.split(spread)))
