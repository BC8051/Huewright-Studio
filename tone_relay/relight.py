"""A display-linear point light estimated from a relative inverse-depth map."""
import cv2
import numpy as np

from .color import exposure_luminance

RELIGHT_LIMITS = dict.fromkeys((
    'relight', 'relight_x', 'relight_y', 'relight_radius', 'relight_distance', 'relight_shadows',
), (0., 1.))


def light_field(depth, optics):
    """Evaluate diffuse lighting on an approximate surface in image coordinates."""
    h, w = depth.shape
    side = max(h, w)
    x = (np.arange(w, dtype=np.float32) + .5 - w * optics.relight_x) / side
    y = (np.arange(h, dtype=np.float32) + .5 - h * optics.relight_y) / side
    # Preserve depth transitions while reducing small slope artifacts. At a
    # discontinuity the surface orientation is unreliable, so use a facing normal.
    height = cv2.bilateralFilter(depth, 7, .085, 2.) * .34
    dx = cv2.Sobel(height, cv2.CV_32F, 1, 0, ksize=3, scale=side / 8)
    dy = cv2.Sobel(height, cv2.CV_32F, 0, 1, ksize=3, scale=side / 8)
    slope = np.hypot(dx, dy)
    certainty = 1 / (1 + (slope / 1.8)**2)
    nx, ny = -dx * certainty, -dy * certainty
    normal_length = np.sqrt(1 + nx**2 + ny**2)

    z = .39 + .75 * optics.relight_distance - height
    distance_sq = x[None, :]**2 + y[:, None]**2 + z**2
    cosine = (z - nx * x[None, :] - ny * y[:, None]) / (normal_length * np.sqrt(distance_sq))
    radius = .15 + .85 * optics.relight_radius
    falloff = radius**2 / (radius**2 + distance_sq)
    # Finish with a sub-pixel smoothing pass on the model grid, independent
    # of the output tile size.
    return cv2.GaussianBlur(np.clip(cosine, 0., 1.) * falloff, (0, 0), .85)


def apply_light(rgb, field, optics):
    """Boost diffuse light in linear RGB while keeping clipped whites neutral."""
    stops = optics.relight * (3.5 * field - .85 * optics.relight_shadows * (1 - field))
    warm = optics.relight_warmth * optics.relight * field
    gain = np.exp2(stops[..., None] + warm[..., None] * np.array([.76, -.08, -.92], np.float32))
    peak = np.clip(rgb.max(axis=-1), 0., 1.)
    mapped = exposure_luminance(peak, gain.max(axis=-1), knee=.58)
    boosted = rgb * gain
    new_peak = boosted.max(axis=-1)
    boosted *= np.divide(mapped, new_peak, out=np.ones_like(new_peak), where=new_peak > 1e-7)[..., None]
    # Reduce color tint near saturation without blurring image texture.
    neutral = rgb * np.divide(mapped, peak, out=np.ones_like(peak), where=peak > 1e-7)[..., None]
    protection = np.clip((peak - .65) / .35, 0., 1.)[..., None]
    return boosted + protection * (neutral - boosted)
