"""Density-based inversion of a scanned color or monochrome negative."""
from dataclasses import dataclass

import cv2
import numpy as np

from .color import as_float, linear_to_srgb, srgb_to_linear, to_u16

NEGATIVE_MODES = ('off', 'color', 'mono')
LUMA = np.asarray([.2126, .7152, .0722], np.float32)
MEASURE_SIDE = 1560     # the editor's preview: film base and density range are measured on a frame of this size


@dataclass(frozen=True)
class Negative:
    mode: str = 'off'
    sample: tuple[float, float] | None = None
    exposure: float = 0.
    contrast: float = 1.

    def __post_init__(self):
        if self.mode not in NEGATIVE_MODES or not -3 <= self.exposure <= 3 or not .5 <= self.contrast <= 2.:
            raise ValueError('底片轉正參數超出範圍')
        if self.sample is not None and (len(self.sample) != 2 or not all(0 <= v <= 1 for v in self.sample)):
            raise ValueError('片基取樣須在照片內')


def _film_base(linear, sample):
    h, w = linear.shape[:2]
    if sample is not None:
        x, y = round(sample[0] * (w - 1)), round(sample[1] * (h - 1))
        r = max(1, round(min(h, w) * .007))
        patch = linear[max(0, y - r):y + r + 1, max(0, x - r):x + r + 1]
        return np.median(patch.reshape(-1, 3), axis=0)
    mask_width = max(1, round(min(h, w) * .045))
    border = np.concatenate((linear[:mask_width].reshape(-1, 3),
                             linear[-mask_width:].reshape(-1, 3),
                             linear[:, :mask_width].reshape(-1, 3),
                             linear[:, -mask_width:].reshape(-1, 3)))
    usable = (border.min(axis=1) > .009) & (border.max(axis=1) < .998)
    if usable.any():
        border = border[usable]
    if not border.size:
        return np.ones(3, np.float32)
    bright = border @ LUMA
    return np.median(border[bright >= np.quantile(bright, .91)], axis=0)


def _density(linear, base, monochrome):
    transmitted = np.maximum(linear / base, 1e-4)
    if monochrome:
        transmitted = (transmitted @ LUMA)[..., None]
    return -np.log2(transmitted)


def invert_negative(image, settings, *, linear=False, progress=None):
    if settings.mode == 'off':
        return image
    h, w = image.shape[:2]
    # A full-size frame is measured as its preview is. Measured on its own pixels, the film's grain widened the
    # density range, and the 100 % view and the export came out lighter than the fitted preview.
    measured, scale = image, MEASURE_SIDE / max(h, w)
    if scale < 1:
        measured = cv2.resize(image, (max(1, round(w * scale)), max(1, round(h * scale))), interpolation=cv2.INTER_AREA)
    mh, mw = measured.shape[:2]
    small = as_float(measured[::max(1, round(mh / 850)), ::max(1, round(mw / 850))])
    if not linear:
        small = srgb_to_linear(small)
    base = np.maximum(_film_base(small, settings.sample), .004).astype(np.float32)
    monochrome = settings.mode == 'mono'
    density = _density(small, base, monochrome)
    margin_y, margin_x = int(density.shape[0] * .075), int(density.shape[1] * .075)
    content = density[margin_y:density.shape[0] - margin_y, margin_x:density.shape[1] - margin_x]
    low, high = np.quantile(content, (.007, .995), axis=(0, 1)).astype(np.float32)
    # Align a common exposure range in log-density, with bounded channel correction.
    common = np.median(high - low)
    span = np.clip(high - low, max(.30, common * .78), max(.50, common * 1.26))
    low = (np.median(low) * .72 + low * .28).astype(np.float32)
    offset = settings.exposure * .13
    out = np.empty(image.shape, np.uint16)
    total = (h + 191) // 192
    if progress:
        progress('底片密度轉正', 0, total)
    for done, y in enumerate(range(0, h, 192), start=1):
        rows = as_float(image[y:y + 192])
        if not linear:
            rows = srgb_to_linear(rows)
        signal = (_density(rows, base, monochrome) - low) / span
        levels = np.clip(.46 + (signal - .46) * settings.contrast + offset, 0, 1)
        # A shoulder and toe soften transition to white and black.
        levels = levels ** 1.68 * (.94 + .06 * levels)
        out[y:y + 192] = to_u16(linear_to_srgb(levels))
        if progress:
            progress('底片密度轉正', done, total)
    return out
