"""Linear-light finishing for flattened photo exports."""
from dataclasses import dataclass

import cv2
import numpy as np

from .color import as_float, linear_to_srgb, srgb_to_linear, to_u16

ANCHORS = ('top-left', 'top', 'top-right', 'left', 'center', 'right',
           'bottom-left', 'bottom', 'bottom-right')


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


def finish_output(image, long_edge=0, watermark=None):
    return apply_watermark(resize_output(image, long_edge), watermark)
