"""藍柔, 橘柔 and 綠柔 (3.2): soft filters with a colour, in the manner of the three that Kenko sells beside its black mist.

An imitation, measured on pictures that the maker shows with and without each filter; not the maker's data, and not
promised to equal the glass. What was measured, and how far off this is: docs/studio/COLOUR-MIST-3.2.md.

What such a filter does
-----------------------
It colours the light that goes through (`THROUGH`) and sends a share of it astray (`SHARE`), most of it far: with a spread of a
sixth of the picture's longer side and more. So the picture gets a veil that is brighter near bright places, and lamps get a
wide halo. Light is moved, not added: what the halo has is missing where it came from. Blue scatters much and colours little;
orange and green colour much and scatter little.

Where it is computed
--------------------
A filter sits before the lens; the light it mixes has not been through a tone curve yet. Mixed in the finished picture,
blacks came out two to three times as milky as in the measured pictures. So the picture's light is taken back to about what it was
(`_before`: a general curve of a camera, which also says that a clipped lamp was much brighter than white), mixed there, and
brought forward again (`_after`). What is added to the picture is the difference between the two, so that an amount of 0, and
a place where nothing changes, is the picture itself.

The slider
----------
擴散強度 50 is one filter, 100 is two on top of each other. 擴散半徑 35 is the spread that was measured (wide to normal lenses); more is
what a longer lens does. Ring: 彩色光環, off unless asked for.
"""
from dataclasses import dataclass

import cv2
import numpy as np

from .color import apply_cube, srgb_to_linear

MODES = ('mist_blue', 'mist_orange', 'mist_green')
LUMA = np.array([.2126, .7152, .0722], np.float32)
# Spread of the scattered light: the shares of four Gaussian blurs, by their sigma as a part of the longer side.
SPREAD = (.012, .05, .15, .45)


@dataclass(frozen=True)
class Glass:
    through: tuple          # colour of the light that passes, red green blue, with the luminance of a grey kept
    share: tuple            # how much of it is scattered
    tail: tuple             # how the scattered part is divided among `SPREAD`


GLASS = {
    'mist_blue': Glass((.986, .996, 1.083), (.29, .30, .33), (.10, .20, .52, .18)),
    'mist_orange': Glass((1.155, .987, .671), (.06, .06, .06), (.10, .45, .25, .20)),
    'mist_green': Glass((.780, 1.083, .823), (.08, .08, .08), (.05, .20, .35, .40)),
}
_N, _TOP = 1.8, .995
_MID = .18 * (.82 / .18) ** (1. / _N)


def _before(light):
    """About the light before the tone curve of a picture whose linear values are `light`."""
    light = np.clip(light, 0., _TOP)
    return _MID * cv2.pow(light / (1. - light), 1. / _N)


def _after(light):
    t = cv2.pow(light * np.float32(1. / _MID), _N)
    return t / (1. + t)


@dataclass
class Field:
    """The scattered light of one frame. `apply` mixes it into rows of it."""
    optics: object
    planes: tuple

    def apply(self, result, shape, y, stop, cols=None, mask=None):
        from .imaging import scale_map
        glass, filters = GLASS[self.optics.diffusion_mode], 2. * self.optics.diffusion_amount
        stays = (1. - np.array(glass.share, np.float32)) ** filters
        through = np.array(glass.through, np.float32) ** filters
        astray = np.stack([scale_map(plane, shape, y, stop, cols) for plane in self.planes], axis=-1)
        was = _before(result)
        change = _after(through * (stays * was + (1. - stays) * np.maximum(astray, 0.))) - _after(was)
        if mask is not None:
            change *= np.clip(scale_map(mask, shape, y, stop, cols), 0., 1.)[..., None]
        return result + change


def active(optics):
    return bool(optics.diffusion_amount and optics.diffusion_mode in MODES)


def field(image, cube, optics, relight=None, parts=None):
    """The scattered light of a frame (see `glow2.fields` for the parameters), or None when no such filter is on."""
    if not active(optics):
        return None
    from PIL import Image
    from . import glow2
    small = glow2._reduced(image)
    linear = srgb_to_linear(apply_cube(small, cube) if parts is None else parts.whole(small, cube))
    if relight is not None:
        linear = np.clip(relight(linear), 0., 1.)
    light = _before(linear.astype(np.float32))
    side, reach = max(light.shape[:2]), 2. ** (2. * (optics.diffusion_radius - .35) / .65)
    spread = sum(part * glow2._blur(light, max(.55, sigma * reach * side))
                 for part, sigma in zip(GLASS[optics.diffusion_mode].tail, SPREAD))
    return Field(optics, tuple(Image.fromarray(plane) for plane in cv2.split(spread)))
