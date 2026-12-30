"""The colour spaces an export can be written in, and their ICC profiles (3.2).

    pixels = convert(image, 'p3')           RGB16 of the program (sRGB) as the same colours in Display P3
    profile('p3')                           the ICC profile that says so

The program works in sRGB: the develop brings every colour into it. So a file in a wider space has no colour that the sRGB one
has not; it is for a printer or a workflow that asks for that space, and the numbers in it are other ones for the same colours.
`docs/studio/WIDE-GAMUT-3.2.md` says what it would take to keep more. A file whose numbers were left as they are and given another
profile would show other colours: nothing here does that.

The profiles are made here from the published primaries, white and curves, not copied from anyone's file: matrix profiles of about
a kilobyte, always the same bytes. LittleCMS, which the program ships, comes to the same numbers with them (test_colour_spaces32).
"""
from dataclasses import dataclass
from functools import lru_cache
from hashlib import md5
import struct

import cv2
import numpy as np

D50 = np.array([.9642, 1., .8249])                      # the ICC connection space's white
D65 = .3127, .3290
BRADFORD = np.array([[.8951, .2664, -.1614], [-.7502, 1.7135, .0367], [.0389, -.0685, 1.0296]])
MADE = 2026, 1, 1, 0, 0, 0                              # (in the profile: the same file whenever it is written)
RIGHTS = 'No copyright, use freely'
FINE = (1 << 18) - 1                                    # steps of the table that encodes, along the square root of the light


@dataclass(frozen=True)
class Space:
    key: str
    name: str                       # what the profile is called in other programs
    primaries: tuple                # x, y of red, green and blue
    gamma: float | None = None      # None: the curve of sRGB
    exif: int = 65535               # EXIF ColorSpace: 1 is sRGB, 65535 says "see the profile"
    interop: str = ''               # EXIF interoperability index: R03 is Adobe RGB (DCF option)


# (Adobe's name is a trademark: a profile that is not Adobe's says what it is compatible with.)
SPACES = {
    'srgb': Space('srgb', 'sRGB', ((.64, .33), (.30, .60), (.15, .06)), None, 1),
    'p3': Space('p3', 'Display P3', ((.68, .32), (.265, .69), (.15, .06))),
    'adobe': Space('adobe', 'Compatible with Adobe RGB (1998)', ((.64, .33), (.21, .71), (.15, .06)), 563 / 256, interop='R03'),
}
USUAL = 'srgb'


def known(key):
    return key if key in SPACES else USUAL


def _xyz(point):
    x, y = point
    return np.array([x / y, 1., (1. - x - y) / y])


def to_xyz(space):
    """Linear RGB of the space to XYZ under its own white (D65), columns red, green, blue."""
    columns = np.stack([_xyz(point) for point in space.primaries], -1)
    return columns * np.linalg.solve(columns, _xyz(D65))


def _adaptation():
    """Bradford: XYZ under D65 to XYZ under D50."""
    return np.linalg.inv(BRADFORD) @ np.diag((BRADFORD @ D50) / (BRADFORD @ _xyz(D65))) @ BRADFORD


# ---- the pixels ------------------------------------------------------------------------------------------------------------

def decode(values, gamma=None):
    """Light from the numbers of a file, both 0 to 1."""
    values = np.asarray(values, np.float64)
    return values ** gamma if gamma else np.where(values <= .04045, values / 12.92, ((values + .055) / 1.055) ** 2.4)


def encode(light, gamma=None):
    light = np.asarray(light, np.float64)
    return light ** (1. / gamma) if gamma else np.where(light <= .0031308, light * 12.92, 1.055 * light ** (1. / 2.4) - .055)


@lru_cache(maxsize=len(SPACES))
def _way(key):
    """(the light of every 16-bit number of sRGB, the matrix from its light to the space's, the number for a light: at the square
    root of it, for the curves are steep where it is dark)."""
    space = SPACES[key]
    matrix = np.linalg.solve(to_xyz(space), to_xyz(SPACES[USUAL]))
    numbers = np.rint(encode((np.arange(FINE + 1) / FINE) ** 2, space.gamma) * 65535.).astype(np.uint16)
    return decode(np.arange(65536) / 65535.).astype(np.float32), matrix.astype(np.float32), numbers


def convert(image, key):
    """An RGB16 picture in sRGB as the same colours in another space; for sRGB the picture itself. Both spaces hold all of sRGB, so
    nothing is cut. The picture is only read."""
    if key == USUAL:
        return image
    light_of, matrix, numbers = _way(key)
    made = np.empty_like(image)
    for start in range(0, len(image), 256):
        light = cv2.transform(np.take(light_of, image[start:start + 256]), matrix)
        np.clip(light, 0., 1., out=light)
        np.sqrt(light, out=light)
        light *= FINE
        light += .5
        made[start:start + 256] = np.take(numbers, light.astype(np.int32))
    return made


# ---- the profiles ----------------------------------------------------------------------------------------------------------

def _fixed(*values):
    return struct.pack(f'>{len(values)}i', *(round(float(value) * 65536) for value in values))


def _words(text):
    """A text of ICC version 4, in one language."""
    coded = text.encode('utf-16-be')
    return b'mluc' + struct.pack('>4xII2s2sII', 1, 12, b'en', b'US', len(coded), 28) + coded


def _description(text):
    """The name in a profile of version 2: its ASCII form, and empty ones for Unicode and the Macintosh."""
    plain = text.encode('ascii') + b'\0'
    return b'desc' + struct.pack('>4xI', len(plain)) + plain + bytes(4 + 4 + 2 + 1 + 67)


@lru_cache(maxsize=len(SPACES))
def profile(key):
    """The ICC profile of a space. For sRGB the one every export has had."""
    if key == USUAL:
        from .imaging import SRGB_PROFILE
        return SRGB_PROFILE.tobytes()
    space = SPACES[key]
    adaptation = _adaptation()
    columns = (adaptation @ to_xyz(space)).T
    # Version 2 where a plain gamma says the curve: every program and printer reads it. The curve of sRGB is a formula in version 4
    # and a table of thousands of numbers in version 2.
    fourth = space.gamma is None
    if fourth:
        curve = b'para' + struct.pack('>4xHxx', 3) + _fixed(2.4, 1 / 1.055, .055 / 1.055, 1 / 12.92, .04045)
        tags = [(b'desc', _words(space.name)), (b'cprt', _words(RIGHTS)), (b'wtpt', b'XYZ \0\0\0\0' + _fixed(*D50)),
                (b'chad', b'sf32\0\0\0\0' + _fixed(*adaptation.ravel()))]
    else:
        curve = b'curv' + struct.pack('>4xIH', 1, round(space.gamma * 256))
        tags = [(b'desc', _description(space.name)), (b'cprt', b'text\0\0\0\0' + RIGHTS.encode('ascii') + b'\0'),
                (b'wtpt', b'XYZ \0\0\0\0' + _fixed(*_xyz(D65)))]
    tags += [(letter + b'XYZ', b'XYZ \0\0\0\0' + _fixed(*column)) for letter, column in zip((b'r', b'g', b'b'), columns)]
    tags += [(letter + b'TRC', curve) for letter in (b'r', b'g', b'b')]
    at, table, body, placed = 128 + 4 + 12 * len(tags), b'', b'', {}
    for name, data in tags:
        if data not in placed:                          # (the three curves are one)
            placed[data] = at + len(body)
            body += data + bytes(-len(data) % 4)
        table += name + struct.pack('>II', placed[data], len(data))
    head = struct.pack('>I4sI4s4s4s6H4s4sI4s4s2I', at + len(body), b'\0' * 4, 0x04400000 if fourth else 0x02400000, b'mntr', b'RGB ', b'XYZ ',
                       *MADE, b'acsp', b'\0' * 4, 0, b'\0' * 4, b'\0' * 4, 0, 0) + struct.pack('>I', 0) + _fixed(*D50) + b'\0' * 48
    whole = head + struct.pack('>I', len(tags)) + table + body
    if fourth:                                          # (its number is that of the file without what a program may change)
        whole = whole[:84] + md5(whole, usedforsecurity=False).digest() + whole[100:]
    return whole
