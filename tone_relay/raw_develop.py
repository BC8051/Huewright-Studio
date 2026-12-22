"""Render camera RAW with as-shot colour and a camera-preview tone reference."""
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
import os

import cv2
import numpy as np
from PIL import Image, ImageCms
import rawpy

from .libraw_threads import demosaic_options, deterministic
from .color import channel_max, channel_min, linear_to_srgb, srgb_to_linear, to_u16
from .buffers import owned_rgb16
from . import raw_clean

# Inverse of LibRaw's linear sRGB-to-ProPhoto (D65) output matrix.
PROPHOTO_TO_SRGB = np.array([
    [2.03419261, -0.72741982, -0.30676554],
    [-0.22881076, 1.23172923, -0.00292162],
    [-0.00856493, -0.15327259, 1.16183896],
], dtype=np.float32)
LUMINANCE = np.array([[0.2126729, 0.7151522, 0.0721750]], dtype=np.float32)
# The luminance `_tone_stripe` works on, as weights of the linear ProPhoto frame, and LibRaw's own output matrix.
PROPHOTO_LUMINANCE = (LUMINANCE @ PROPHOTO_TO_SRGB)[0]
SRGB_TO_PROPHOTO = np.linalg.inv(PROPHOTO_TO_SRGB.astype(np.float64))
ANALYSIS_SIDE = 416
QUANTILES = [.005, .02, .05, .10, .18, .28, .39, .50, .61, .72, .82, .90, .96, .985, .997]
SRGB = ImageCms.createProfile('sRGB')


def _analysis_image(image, aspect=None):
    if image.shape[0] > image.shape[1]:
        image = image.swapaxes(0, 1)
    height, width = image.shape[:2]
    if aspect is not None:
        if width / height > aspect:
            inner = max(1, round(height * aspect))
            left = (width - inner) // 2
            image = image[:, left:left + inner]
        else:
            inner = max(1, round(width / aspect))
            top = (height - inner) // 2
            image = image[top:top + inner]
    height, width = image.shape[:2]
    left, top = int(width * .02), int(height * .02)
    image = image[top:height - top, left:width - left]
    height, width = image.shape[:2]
    scale = min(1., ANALYSIS_SIDE / width)
    return cv2.resize(image, (max(1, round(width * scale)), max(1, round(height * scale))),
                      interpolation=cv2.INTER_AREA)


def _embedded_preview(raw):
    try:
        thumb = raw.extract_thumb()
        if thumb.format == rawpy.ThumbFormat.BITMAP:
            return np.array(thumb.data, copy=True, order="C") if thumb.data.size >= 19200 * 3 else None
        if thumb.format != rawpy.ThumbFormat.JPEG:
            return None
        with Image.open(BytesIO(thumb.data)) as jpeg:
            if jpeg.width * jpeg.height < 19200:
                return None
            profile = jpeg.info.get('icc_profile')
            jpeg.draft('RGB', (ANALYSIS_SIDE, ANALYSIS_SIDE))
            jpeg.thumbnail((ANALYSIS_SIDE * 2, ANALYSIS_SIDE * 2), Image.Resampling.BOX)
            preview = jpeg.convert('RGB')
            if profile:
                preview = ImageCms.profileToProfile(preview, ImageCms.getOpenProfile(BytesIO(profile)),
                                                    SRGB, outputMode='RGB')
            return np.asarray(preview)
    except (rawpy.LibRawError, OSError, ValueError, ImageCms.PyCMSError, Image.DecompressionBombError):
        return None


def _to_srgb_linear(prophoto):
    return cv2.transform(prophoto.astype(np.float32) * (1 / 65535), PROPHOTO_TO_SRGB)


def _luminance(rgb):
    return cv2.transform(rgb, LUMINANCE)


def _tone_curve(prophoto, preview, baseline_ev):
    aspect = None if preview is None else max(preview.shape[:2]) / min(preview.shape[:2])
    sample = _luminance(_to_srgb_linear(_analysis_image(prophoto, aspect))).clip(0, 1)
    if preview is not None:
        reference = srgb_to_linear(_analysis_image(preview).astype(np.float32) / 255)
        source = np.quantile(sample, QUANTILES)
        target = np.quantile(_luminance(reference), QUANTILES)
        if source[-1] - source[0] > 0.0004 and target[-1] - target[0] > 0.008:
            source, indexes = np.unique(source, return_index=True)
            inside = (source > 0) & (source < 1)
            x = source[inside]
            y = np.clip(target[indexes][inside], x * .25, np.minimum(.985, x * 40))
            # A small linear contribution retains separation in JPEG-clipped tones.
            y = .985 * np.maximum.accumulate(y) + .015 * x
            return np.r_[0., x, 1.], np.r_[0., y, 1.]
    if baseline_ev is None:
        gain = np.clip(.70 / max(.10, float(np.quantile(sample, .99))), 1., 2.25)
    else:
        gain = 2. ** np.clip(baseline_ev, -2., 3.)
    x = np.linspace(0, 1, 257, dtype=np.float64)
    return x, gain * x / (1 + (gain - 1) * x)


def develop_camera_raw(raw, half_size, baseline_ev=None, *, wb_gains=None, colour_noise=raw_clean.DEFAULT_AMOUNT,
                       luma_noise=0., hot_pixels=raw_clean.DEFAULT_AMOUNT):
    """`colour_noise`, `luma_noise`: 0 to 1, how much colour and luminance noise the develop removes
    (`raw_clean.finish`); `hot_pixels`: 0 to 1, how readily single hot photosites are repaired first
    (`raw_clean.repair_outliers`)."""
    preview = _embedded_preview(raw)
    wb = dict(use_camera_wb=True) if wb_gains is None else dict(use_camera_wb=False, user_wb=[float(v) for v in wb_gains])
    clean = raw_clean.enabled()
    floor = None
    if clean:
        raw_clean.repair_outliers(raw, hot_pixels)
        floor = raw_clean.lift_darks(raw, wb_gains, SRGB_TO_PROPHOTO)
    with deterministic(raw, half_size=half_size):   # RAW Lab K1: X-Trans OpenMP race
        image = raw.postprocess(no_auto_bright=True, **wb,
                                highlight_mode=rawpy.HighlightMode.Blend,
                                output_bps=16, half_size=half_size,
                                gamma=(1., 1.), output_color=rawpy.ColorSpace.ProPhoto,
                                **demosaic_options(raw, half_size=half_size))
    # Do not keep a decoder-owned allocation in the long-lived detail cache.
    image = owned_rgb16(image, force=True)
    if clean:
        raw_clean.finish(image, floor, colour_noise, luma=PROPHOTO_LUMINANCE, coarse=3 if half_size else 4,
                         luminance=luma_noise)
    x, y = _tone_curve(image, preview, baseline_ev)
    starts = range(0, len(image), 96)
    # The stripes do not depend on each other and NumPy leaves the interpreter lock inside each step, so a
    # full-size frame is toned on several threads: the same stripes, the same arithmetic, the same pixels.
    workers = min(4, os.cpu_count() or 1) if image.shape[0] * image.shape[1] >= 4_000_000 else 1
    if workers > 1:
        with ThreadPoolExecutor(workers, thread_name_prefix='tonerelay-tone') as pool:
            for _ in pool.map(lambda start: _tone_stripe(image[start:start + 96], x, y), starts):
                pass
    else:
        for start in starts:
            _tone_stripe(image[start:start + 96], x, y)
    return image


def _tone_stripe(stripe, x, y):
    linear = _to_srgb_linear(stripe)
    old_y = _luminance(linear).clip(0, 1)
    light = np.interp(old_y, x, y).astype(np.float32)
    chroma = linear * (light / np.maximum(old_y, 1.e-8))[..., None] - light[..., None]
    # Compress only colours outside the display gamut, along their hue direction.
    low = light / np.maximum(-channel_min(chroma), 1.e-8)
    high = (1 - light) / np.maximum(channel_max(chroma), 1.e-8)
    saturation = np.minimum(1., np.minimum(low, high))
    stripe[:] = to_u16(linear_to_srgb(light[..., None] + saturation[..., None] * chroma))
