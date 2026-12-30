"""TIFF files as Photoshop saves them, where the reader of `imaging` opened them wrongly or not at all (3.2).

Nearly all of them it reads: 8, 16 and 32 bits, LZW and ZIP, either byte order, planes apart, layers (they are beside the picture,
which is there as one), profiles of every RGB space, indexed, grey and CMYK. What is read here instead:

    Lab, 16 bits                    was refused as damaged
    RGB or grey with selections     a saved selection is one more channel. Two of them beside grey were taken for green and blue;
                                    with RGB the file was refused
    CMYK, 16 bits, a spot colour    was refused as damaged; the spot colour is left out, as the other extra channels are
    premultiplied transparency      what is transparent was black. It is white, as paper is and as other programs show it

Only what a file calls premultiplied (ExtraSamples 1) is taken for transparency: a channel without a meaning (0) may be any selection
the user saved, and one of its own (2) leaves the colours whole, which are shown.

Every other TIFF goes the way it always went, to the pixel (`unusual`). A file in a mode that is not known says so, and what to do.
"""
import numpy as np
from PIL import Image

from .color import linear_to_srgb, to_u16

WHITE_IS_ZERO, BLACK_IS_ZERO, RGB, INKS, LAB = 0, 1, 2, 5, 8
PREMULTIPLIED = 1
MODES = {4: '遮罩', 6: 'YCbCr', 9: 'ICC Lab', 10: 'ITU Lab', 32844: 'LogL', 32845: 'LogLuv'}
D50 = np.array([.9642, 1., .8249], np.float32)


def unusual(photometric, samples, bits, extras=()):
    """Whether `read` is asked for a picture of this kind."""
    if photometric == LAB:
        return bits != 8
    if photometric == INKS:
        return samples < 4 or samples > 4 and bits != 8
    if photometric in (WHITE_IS_ZERO, BLACK_IS_ZERO):
        return samples > 2
    if photometric == RGB:
        return samples > 4 and bits != 8 or samples >= 4 and tuple(extras)[:1] == (PREMULTIPLIED,)
    return photometric in (9, 10, 32844, 32845)


def unusual_tags(tags):
    """The same from Pillow's tags of a file."""
    bits, extras = tags.get(258, (1,)), tags.get(338, ())
    return unusual(tags.get(262), tags.get(277, 1), bits[0] if isinstance(bits, tuple) else bits, extras if isinstance(extras, tuple) else (extras,))


def read(page, icc=None):
    """RGB16 in sRGB of a `tifffile` page that is `unusual`, not turned yet."""
    from .imaging import _rgb16, _to_srgb
    photometric, samples = int(page.photometric), page.samplesperpixel
    if photometric not in (WHITE_IS_ZERO, BLACK_IS_ZERO, RGB, INKS, LAB) or photometric == INKS and samples < 4:
        mode = MODES.get(photometric, f'{photometric}' if photometric != INKS else '雙色調或多色版')
        raise ValueError(f'這個 TIFF 是「{mode}」色彩模式，無法開啟。請在 Photoshop 用「影像 › 模式」改成 RGB 色彩，再存一次。')
    values = page.asarray()
    if page.planarconfig == 2:
        values = np.moveaxis(values, 0, -1)
    if photometric == LAB:
        if values.dtype.kind != 'u' or values.dtype.itemsize != 2:
            raise ValueError('這個 TIFF 是 Lab 色彩模式，位元深度不是 8 或 16，無法開啟。請在 Photoshop 改成 RGB 色彩，再存一次。')
        return _from_lab(values[..., :3])
    if photometric == INKS:                         # (as the four inks without more: 8 bits, through the file's profile)
        inks = np.ascontiguousarray(values[..., :4] >> 8 * (values.dtype.itemsize - 1)).astype(np.uint8)
        return np.asarray(_to_srgb(Image.fromarray(inks, 'CMYK'), icc).convert('RGB')).astype(np.uint16) * 257
    if photometric != RGB:
        values = values[..., 0]
        if photometric == WHITE_IS_ZERO:
            values = np.iinfo(values.dtype).max - values if values.dtype.kind == 'u' else 1 - values
        return _rgb16(values, icc)
    if tuple(page.extrasamples)[:1] == (PREMULTIPLIED,):
        values = _over_white(values[..., :3], values[..., 3:4])
    return _rgb16(values[..., :3], icc)


def _over_white(colours, alpha):
    most = np.iinfo(colours.dtype).max if colours.dtype.kind == 'u' else 1.
    if colours.dtype.kind != 'u':
        return colours + (most - np.clip(alpha, 0., most))
    return colours + np.minimum(most - alpha, most - colours)       # (never beyond white, whatever the file says)


def _from_lab(values):
    """TIFF's CIELab of 16 bits, under D50: L from 0 to 65535, a and b with their sign, 256 to the unit."""
    from .imaging import XYZ_D50_TO_SRGB
    made = np.empty(values.shape, np.uint16)
    for start in range(0, len(values), 128):
        stripe = values[start:start + 128]
        light = (stripe[..., 0].astype(np.float32) / 655.35 + 16.) / 116.
        a, b = (stripe[..., channel].astype(np.uint16).view(np.int16).astype(np.float32) / 256. for channel in (1, 2))
        f = np.stack([light + a / 500., light, light - b / 200.], -1)
        xyz = np.where(f > 6 / 29, f ** 3, (f - 4 / 29) * (3 * (6 / 29) ** 2)) * D50
        made[start:start + 128] = to_u16(linear_to_srgb(np.clip(xyz @ XYZ_D50_TO_SRGB.T, 0., 1.)))
    return made
