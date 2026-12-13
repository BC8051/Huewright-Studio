"""Local repair with context-aware native tiles and seam compensation."""
import cv2
import numpy as np

from .color import as_float, smoothstep
from .lama import SIDE, RepairError, inpaint_region

_LUMA = np.array([.2126, .7152, .0722], np.float32)


def classical_fill(rgb, mask):
    return np.stack([cv2.inpaint(np.ascontiguousarray(channel), mask, 4., cv2.INPAINT_NS)
                     for channel in np.moveaxis(rgb, -1, 0)], axis=-1)


def _context_tiles(mask):
    height, width = mask.shape
    step = SIDE - 112
    for y in dict.fromkeys(min(y, max(0, height - SIDE)) for y in range(0, height, step)):
        for x in dict.fromkeys(min(x, max(0, width - SIDE)) for x in range(0, width, step)):
            bottom, right = min(height, y + SIDE), min(width, x + SIDE)
            crop = mask[y:bottom, x:right]
            fraction = np.count_nonzero(crop) / crop.size
            if 0 < fraction < .43:
                yield x, y, right, bottom, fraction


def _window(height, width, edges):
    left, top, right, bottom = edges
    x = np.arange(width, dtype=np.float32)[None, :]
    y = np.arange(height, dtype=np.float32)[:, None]
    horizontal = (smoothstep(8, 75, x) if left else 1.) * (smoothstep(8, 75, width - 1 - x) if right else 1.)
    vertical = (smoothstep(8, 75, y) if top else 1.) * (smoothstep(8, 75, height - 1 - y) if bottom else 1.)
    return np.broadcast_to(horizontal, (1, width)) * np.broadcast_to(vertical, (height, 1))


def compensate(rgb, predicted, mask, *, grain=0., seed=9137):
    """Match local seam color and, optionally, the donor's small grain amplitude."""
    target = mask != 0
    distance = cv2.distanceTransform(mask, cv2.DIST_L2, 5)
    ring = cv2.dilate(mask, np.ones((13, 13), np.uint8)).astype(bool) & ~target
    if not ring.any():
        return predicted
    samples = ring.astype(np.float32)
    weight = cv2.GaussianBlur(samples, (0, 0), 7.)
    residual = cv2.GaussianBlur((rgb - predicted) * samples[..., None], (0, 0), 7.)
    residual /= np.maximum(weight[..., None], 1.e-6)
    fade = (1 - smoothstep(2., 20., distance)) * smoothstep(.005, .12, weight)
    result = predicted + np.clip(residual, -.09, .09) * fade[..., None]
    if grain > 0:
        light = rgb @ _LUMA
        hp = light - cv2.GaussianBlur(light, (0, 0), 1.)
        sigma = min(.025, float(np.median(np.abs(hp[ring]))) * 1.4826)
        dy, dx = np.nonzero(target)
        noise = np.random.default_rng(seed).normal(0., sigma * grain, size=len(dy)).astype(np.float32)
        result[dy, dx] += (noise * smoothstep(1., 4., distance[dy, dx]))[:, None]
    return np.clip(result, 0., 1.)


def restore_region(image, mask, *, neural=True, progress=None, required_model=None, seed=9137):
    rgb = as_float(image)
    hard = np.ascontiguousarray(mask != 0, dtype=np.uint8)
    distance = cv2.distanceTransform(hard, cv2.DIST_L2, 5)
    # A thin isolated defect can interpolate from both sides of its boundary.
    if not neural or (required_model is None and np.count_nonzero(hard) < 1400 and float(distance.max()) <= 3.6):
        return classical_fill(rgb, hard)
    height, width = hard.shape
    windows = sorted(_context_tiles(hard), key=lambda box: box[-1], reverse=True)[:10] if max(height, width) > SIDE else []
    total = len(windows) + 1
    def infer(pixels, hole, done):
        return inpaint_region(pixels, hole, required_model=required_model,
                              check=(lambda: progress(done, total)) if progress else None)

    global_fill = infer(rgb, hard, 0)
    if progress:
        progress(1, total)
    if global_fill is None:
        if required_model is not None:
            raise RepairError('LaMa 無法完成推論')
        return classical_fill(rgb, hard)
    if windows:
        weights = np.full(mask.shape, .32, np.float32)
        direct = global_fill * .32
        for done, (left, top, right, bottom, _) in enumerate(windows, 2):
            position = np.s_[top:bottom, left:right]
            candidate = infer(rgb[position], hard[position], done - 1)
            if candidate is not None:
                window = _window(bottom - top, right - left, (left > 0, top > 0, right < width, bottom < height))
                direct[position] += candidate * window[..., None]
                weights[position] += window
            if progress:
                progress(done, total)
        global_fill = direct / weights[..., None]
    return compensate(rgb, global_fill, hard, grain=.36, seed=seed)
