"""The camera's own JPEG as the reference for the colours of its RAW (3.2).

A RAW has the JPEG the camera made of it inside. It is the same photograph, so the colour match of the same scene (`same_scene`) can
lay its tones and colours over the development: one table of colours for the whole photo, fitted to pixels that belong together. That
brings the photo near the camera's picture. It is not the camera's processing: grain, clarity, noise reduction and what the camera does
to one part of a picture and not to another are no matter of a colour table, and colours the photo does not have are not known.
"""
from PIL import Image, ImageOps
import numpy as np

from . import colour_spaces
from .failures import describe
from .imaging import RAW_EXTS, _raw_preview_image, _to_srgb, resize_photo

SMALLEST = 1000                 # pixels: a JPEG whose long side is shorter is a thumbnail, and too coarse to fit
INTEROP, SPACE = 40965, 40961   # EXIF
NONE = '這張 RAW 裡沒有相機的 JPEG，或是小到不能當參考。'
APART = '無法確認相機的 JPEG 和這張是同一次曝光（例如相機的降噪很強、多重曝光或 HDR 合成），沒有套用。'
SAME = '現在的顏色已經和相機的 JPEG 一樣，沒有需要改的。'


def has_one(path):
    """Whether it is worth asking (nothing is read)."""
    return path.suffix.lower() in RAW_EXTS


def _in_adobe_rgb(image):
    """A JPEG of a camera set to Adobe RGB has no profile: its EXIF says it (DCF option file)."""
    exif = image.getexif()
    return exif.get_ifd(INTEROP).get(1) == 'R03' or exif.get_ifd(34665).get(SPACE) == 2


def picture(path, side):
    """The camera's JPEG as RGB16 in sRGB, upright, at most `side` pixels long. For a worker. A ValueError says why there is none."""
    try:
        with open(path, 'rb'):              # (what LibRaw says of a file that is not there differs from system to system)
            pass
        image = _raw_preview_image(path, jpeg_only=True)
    except Exception as error:                  # noqa: BLE001 - LibRaw has its own kinds, and a JPEG can be broken in any way
        if isinstance(error, OSError) and error.errno:
            raise ValueError(describe(error, path)) from error
        raise ValueError(NONE) from error
    if image is None:
        raise ValueError(NONE)
    try:
        with image:
            if max(image.size) < SMALLEST:
                raise ValueError(NONE)
            profile = image.info.get('icc_profile') or (colour_spaces.profile('adobe') if _in_adobe_rgb(image) else None)
            image.draft('RGB', (side, side))
            upright = ImageOps.exif_transpose(image)
            pixels = np.asarray(_to_srgb(upright, profile).convert('RGB'))
    except (OSError, SyntaxError, Image.DecompressionBombError) as error:
        raise ValueError(NONE) from error
    return resize_photo(np.ascontiguousarray(pixels.astype(np.uint16) * 257), side)
