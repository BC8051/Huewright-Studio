"""Lens numbers measured by others (a `.lcp` file: lens_lcp; Lensfun: lens_database), as the tables of one photo (3.2).

Such numbers hold for a sensor and a focal length, the light for an aperture too. `Setting` says how the photo was taken and how large
its sensor is; `tables` makes `lens_profile.LensTables` of what a profile gives for that.

`pack` writes these tables as a short text. It goes into the photo's record (`RawOptions.lens_numbers`): a later version of the
database, a `.lcp` that was deleted, another computer do not change a photo that was edited. The develop always goes by the text, so
the picture is the same before it is stored and after."""
from dataclasses import dataclass, replace
import re

import numpy as np

from . import lens_profile

FULL_FRAME = 43.2666                            # mm: the diagonal of 36 x 24, which a crop factor compares with
KNOTS = np.arange(1, 33) / 32 * 1.1             # radii on the sensor, as shares of half the diagonal of the picture
_TEXT = re.compile(r'1\|(-|-?\d{1,6}(?:,-?\d{1,6}){31})\|(-|\d{1,6}(?:,\d{1,6}){31})')


@dataclass(frozen=True)
class Setting:
    """`crop`: the crop factor of the picture; `focal` in mm and `aperture` (f-number), 0 where the file does not say."""
    crop: float
    focal: float = 0.
    aperture: float = 0.

    @property
    def half(self):
        """Half the diagonal of the picture on the sensor, in mm."""
        return FULL_FRAME / self.crop / 2


def between(values, wanted):
    """The two of the sorted `values` that `wanted` lies between, and the share of the second: (first, second, share)."""
    at = int(np.searchsorted(values, wanted))
    if at == 0 or at == len(values):
        end = values[0] if at == 0 else values[-1]
        return end, end, 0.
    low, high = values[at - 1], values[at]
    return low, high, (wanted - low) / (high - low)


def tables(factor, light):
    """The text for a lens that has a point of the corrected picture at `factor(o)` times its radius o on the sensor and gives
    `light(s)` of the light at the radius s there (both shares of half the diagonal of the picture; None: not known), or ''."""
    from .lens_makers import _usable
    bent = fallen = '-'
    if factor is not None:
        radii = np.linspace(0., 1.25, 1251)
        drawn = _usable(radii, np.asarray(factor(radii), np.float64))
        if drawn is not None and np.abs(drawn / drawn[0] - 1).max() > 1e-4:
            percent = 100 * (np.interp(KNOTS, radii * drawn, drawn) / drawn[0] - 1)
            if np.abs(percent).max() <= lens_profile.LIMIT_DISTORTION:                 # (a fisheye drawn straight is none of ours)
                bent = ','.join(str(round(value * 1000)) for value in percent)
    if light is not None:
        percent = 100 * np.asarray(light(KNOTS), np.float64)
        if np.all(np.isfinite(percent)) and np.all(percent > 1) and np.all(percent < 130) and np.abs(percent - 100).max() > .1:
            fallen = ','.join(str(round(min(value, 105.) * 1000)) for value in percent)
    return '' if bent == fallen == '-' else f'1|{bent}|{fallen}'


def pack_is_known(text):
    return isinstance(text, str) and (not text or _TEXT.fullmatch(text) is not None)


def unpack(text, fringes=False):
    """`LensTables` of the text, or None."""
    found = _TEXT.fullmatch(text or '')
    if found is None:
        return None
    bent, fallen = (None if part == '-' else tuple(int(value) / 1000 for value in part.split(',')) for part in found.groups())
    if bent is not None and max(map(abs, bent)) > lens_profile.LIMIT_DISTORTION or fallen is not None and min(fallen) <= 0:
        return None
    # (reference below 0: the corner of the camera's picture in the frame at hand, `lens_profile.placed`)
    return lens_profile.LensTables(tuple(float(value) for value in KNOTS), bent, fallen, fringes, reference=-1.)


def only(tables_, distortion, vignetting):
    """The tables without what is not wanted, or None."""
    if tables_ is None:
        return None
    found = replace(tables_, distortion=tables_.distortion if distortion else None, vignetting=tables_.vignetting if vignetting else None)
    return found if found else None


def plain(name):
    """A lens's or a camera's name without what makers write differently: 'EF24-105mm f/4L' and 'Canon EF 24-105mm F4 L' are alike,
    but for the maker (`lens_database`)."""
    name = (name or '').casefold().replace('ƒ', 'f')
    name = re.sub(r'\bf\s*/?\s*(?=\d)|(?<=\d)\s*mm\s*f\s*/?\s*(?=\d)', lambda found: 'mmf' if 'mm' in found[0] else 'f', name)
    name = re.sub(r'(\d)\.0(?!\d)', r'\1', name)
    return re.sub(r'[^\w.\-]+|_', '', name).strip('.-')
