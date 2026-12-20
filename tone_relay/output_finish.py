"""Linear-light finishing for flattened photo exports."""
from dataclasses import dataclass
from math import ceil

import cv2
import numpy as np

from .color import as_float, channel_max, linear_to_srgb, smoothstep, srgb_to_linear, to_u16

ANCHORS = ('top-left', 'top', 'top-right', 'left', 'center', 'right',
           'bottom-left', 'bottom', 'bottom-right')
SHARPENING_MEDIA = {
    'screen': (.65, 1.0),
    'glossy': (.9, 1.15),
    'matte': (1.25, 1.35),
}
_LUMA = np.array([[.2126, .7152, .0722]], dtype=np.float32)
_NEIGHBORHOOD = np.ones((3, 3), dtype=np.uint8)
_LAST_UNCLIPPED = srgb_to_linear(np.float32(65534 / 65535)).item()


@dataclass(frozen=True)
class Sharpening:
    medium: str = 'none'
    strength: float = .60

    def __post_init__(self):
        if self.medium not in ('none', *SHARPENING_MEDIA) or not 0 <= self.strength <= 1:
            raise ValueError('輸出銳化設定超出範圍。')

    @property
    def active(self):
        return self.medium != 'none' and self.strength > 0


@dataclass(frozen=True)
class EncodingOptions:
    jpeg_quality: int = 96
    jpeg_subsampling: int = 0
    webp_lossless: bool = True
    webp_quality: int = 80
    tiff_compression: str = 'deflate'
    png_compression: int = 4
    preserve_metadata: bool = False

    def __post_init__(self):
        if not (1 <= self.jpeg_quality <= 100 and self.jpeg_subsampling in (0, 1, 2)
                and 0 <= self.webp_quality <= 100 and self.tiff_compression in ('deflate', 'none')
                and 0 <= self.png_compression <= 9):
            raise ValueError('輸出編碼設定超出範圍。')


@dataclass(frozen=True, eq=False)
class Watermark:
    rgba: np.ndarray
    width: float = .22
    opacity: float = .7
    inset: float = .03
    anchor: str = 'bottom-right'

    def __post_init__(self):
        rgba = np.asarray(self.rgba)
        if rgba.ndim != 3 or rgba.shape[2] != 4 or rgba.dtype != np.uint8 or not rgba.size:
            raise ValueError('浮水印影像必須是 RGBA。')
        if (self.anchor not in ANCHORS or not .01 <= self.width <= .8
                or not 0 <= self.opacity <= 1 or not 0 <= self.inset <= .2):
            raise ValueError('浮水印設定超出範圍。')
        rgba = rgba.copy(order='C')
        rgba.setflags(write=False)
        object.__setattr__(self, 'rgba', rgba)


def _dimensions(height, width, long_edge):
    ratio = min(1., long_edge / max(height, width))
    return max(1, round(width * ratio)), max(1, round(height * ratio))


def resize_output(image, long_edge):
    """Area-resample linear light for reduction; leave full-size output untouched."""
    height, width = image.shape[:2]
    if not long_edge or long_edge >= max(height, width):
        return image
    target_width, target_height = _dimensions(height, width, long_edge)
    output = np.empty((target_height, target_width, 3), dtype=np.uint16)
    # Process each channel separately to bound the temporary footprint on 61 MP RAWs.
    for channel in range(3):
        source = srgb_to_linear(as_float(image[..., channel]))
        averaged = cv2.resize(source, (target_width, target_height), interpolation=cv2.INTER_AREA)
        output[..., channel] = to_u16(linear_to_srgb(averaged))
    return output


def apply_watermark(image, mark):
    if mark is None or not mark.opacity:
        return image
    height, width = image.shape[:2]
    side = min(height, width)
    inset = min(round(mark.inset * side), (side - 1) // 2)
    mark_height, mark_width = mark.rgba.shape[:2]
    fitted = min(max(1., side * mark.width) / mark_width,
                 (width - 2 * inset) / mark_width, (height - 2 * inset) / mark_height)
    ww, hh = max(1, round(mark_width * fitted)), max(1, round(mark_height * fitted))
    row, col = divmod(ANCHORS.index(mark.anchor), 3)
    left = (inset, (width - ww) // 2, width - inset - ww)[col]
    top = (inset, (height - hh) // 2, height - inset - hh)[row]
    region = np.s_[top:top + hh, left:left + ww]
    rgba = as_float(mark.rgba)
    alpha = rgba[..., 3]
    premultiplied = srgb_to_linear(rgba[..., :3]) * alpha[..., None]
    method = cv2.INTER_AREA if fitted <= 1. else cv2.INTER_LINEAR
    coverage = cv2.resize(alpha, (ww, hh), interpolation=method)[..., None] * mark.opacity
    glow = cv2.resize(premultiplied, (ww, hh), interpolation=method) * mark.opacity
    under = srgb_to_linear(as_float(image[region]))
    combined = to_u16(linear_to_srgb(under * (1. - coverage) + glow))
    output = image.copy()
    output[region] = np.where(coverage > 0., combined, image[region])
    return output


def sharpen_output(image, settings=Sharpening()):
    """Sharpen linear luminance with a local edge envelope and RGB headroom."""
    if not settings.active:
        return image
    radius, media_gain = SHARPENING_MEDIA[settings.medium]
    halo = ceil(radius * 3)
    kernel_size = 2 * halo + 1
    amount = media_gain * settings.strength
    height = image.shape[0]
    output = np.empty_like(image)
    for start in range(0, height, 128):
        end = min(start + 128, height)
        first = max(0, start - halo)
        stop = min(height, end + halo)
        band = slice(start - first, end - first)
        rgb = srgb_to_linear(as_float(image[first:stop]))
        luma = cv2.transform(rgb, _LUMA)
        blurred = cv2.GaussianBlur(luma, (kernel_size, kernel_size), radius)
        detail = luma[band] - blurred[band]
        low = cv2.erode(luma, _NEIGHBORHOOD)[band]
        high = cv2.dilate(luma, _NEIGHBORHOOD)[band]
        detail *= smoothstep(.001, .012, np.abs(detail))
        detail *= 1. - .70 * smoothstep(.08, .38, high - low)
        value = luma[band]
        target = np.clip(value + amount * detail, low, high)
        gain = np.divide(target, value, out=np.ones_like(value), where=value > 1e-7)
        pixels = rgb[band]
        headroom = np.maximum(1., _LAST_UNCLIPPED / np.maximum(channel_max(pixels), 1e-7))
        gain = np.minimum(gain, headroom)
        adjusted = to_u16(linear_to_srgb(pixels * gain[..., None]))
        output[start:end] = np.where((gain != 1.)[..., None], adjusted, image[start:end])
    return output


def finish_output(image, long_edge=0, watermark=None, *, sharpening=Sharpening()):
    resized = resize_output(image, long_edge)
    return apply_watermark(sharpen_output(resized, sharpening), watermark)
