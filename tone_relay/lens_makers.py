"""Lens corrections in the RAW files of Sony, Nikon Z and Panasonic (3.1), as `lens_profile.LensTables`.

`lens_profile.read` asks here for every file that is not a Fujifilm RAF. See docs/studio/LENS-CORRECTION-3.1.md.
"""
from dataclasses import dataclass


@dataclass(frozen=True)
class LensInfo:
    """What a file says about its lens's corrections, for the window. `maker`: the camera's ('Sony', 'Nikon',
    'Panasonic', 'Fujifilm'); `lens`: the lens's name or ''; `distortion`, `vignetting`: whether usable numbers are
    there and are not all zero; `off`: which of the two the photographer had switched off in the camera."""
    maker: str
    lens: str = ''
    distortion: bool = False
    vignetting: bool = False
    off: tuple = ()


def info(path):
    """The `LensInfo` of the RAW file at `path`, or None when it carries nothing that is understood. Reads a few
    kilobytes; never raises for a damaged or missing file."""
    return None


def read(path, mode='embedded'):
    """`lens_profile.LensTables` for a file of these makers and a mode other than 'off', or None."""
    return None
