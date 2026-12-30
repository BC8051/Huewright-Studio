"""TIFF files as Photoshop saves them that the reader of `imaging` refuses (3.2).

Nearly all of them it reads: 8, 16 and 32 bits, LZW and ZIP, either byte order, planes apart, layers (they are beside the picture,
which is there as one), profiles of every RGB space, indexed, grey and CMYK. It is asked first, always, and what it opens stays as it
is to the pixel, for the photo may have been edited. Only where it gives up `read` is asked:

    Lab, 16 bits                    was refused as damaged
    RGB with saved selections       each is one more channel; with two or more the file was refused
    CMYK, 16 bits, a spot colour    was refused as damaged; the spot colour is left out, as the other extra channels are

A file in a mode that is not known says so, and what to do about it.

Two kinds it opens, and shows wrongly: grey with two or three saved selections (they are taken for colours), and transparency that is
premultiplied (it is black). Shown rightly, a photo that was edited in 3.1 or before would come out of an export as another one. So
they stay, and `warning` has the words that the window shows beside the photo.
"""
import numpy as np
from PIL import Image
import tifffile

from .color import linear_to_srgb, to_u16

WHITE_IS_ZERO, BLACK_IS_ZERO, RGB, INKS, LAB = 0, 1, 2, 5, 8
PREMULTIPLIED = 1
MODES = {4: '遮罩', 6: 'YCbCr', 9: 'ICC Lab', 10: 'ITU Lab', 32844: 'LogL', 32845: 'LogLuv'}
D50 = np.array([.9642, 1., .8249], np.float32)


def warning(path):
    """What is to be said of a TIFF that opens and is not shown as it was meant, or ''."""
    try:
        with tifffile.TiffFile(path) as file:
            page = file.pages[0]
            if page.photometric in (WHITE_IS_ZERO, BLACK_IS_ZERO) and page.samplesperpixel in (3, 4):
                return '這個灰階 TIFF 帶有存起來的選取範圍，顏色會不對。請在 Photoshop 刪除多餘的色版，再存一次。'
            if page.photometric == RGB and page.samplesperpixel == 4 and tuple(page.extrasamples)[:1] == (PREMULTIPLIED,):
                values = page.asarray()
                alpha = values[3] if page.planarconfig == 2 else values[..., 3]
                if alpha.min() < (np.iinfo(alpha.dtype).max if alpha.dtype.kind == 'u' else 1.):
                    return '這個 TIFF 有透明的區域，會顯示成黑色。請在 Photoshop 把圖層平面化，再存一次。'
    except Exception:                           # noqa: BLE001 - it was opened, that is what counts; a word less
        pass
    return ''


def read(page, icc=None):
    """RGB16 in sRGB of a `tifffile` page that was refused, not turned yet; None where the reason lies elsewhere (a damaged file)."""
    from .imaging import _rgb16, _to_srgb
    photometric, samples = int(page.photometric), page.samplesperpixel
    if photometric not in (WHITE_IS_ZERO, BLACK_IS_ZERO, RGB, INKS, LAB) or photometric == INKS and samples < 4:
        mode = MODES.get(photometric, f'{photometric}' if photometric != INKS else '雙色調或多色版')
        raise ValueError(f'這個 TIFF 是「{mode}」色彩模式，無法開啟。請在 Photoshop 用「影像 › 模式」改成 RGB 色彩，再存一次。')
    if photometric == LAB and page.bitspersample == 8 or photometric == INKS and samples == 4 or photometric == RGB and samples < 5 or photometric < 2 and samples < 5:
        return None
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
