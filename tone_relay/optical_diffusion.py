"""Display-linear soft-focus and contrast effects."""
import cv2
import numpy as np

from . import colour_mist
from .color import exposure_luminance, smoothstep


OWN_MODES = ('orton', 'black_mist', 'glimmer')
DIFFUSION_MODES = (*OWN_MODES, *colour_mist.MODES)        # (those are drawn by colour_mist.py)
_LUMA = np.array([.2126, .7152, .0722], dtype=np.float32)


def diffusion_field(linear_rgb, mode, radius):
    """Build the three channels of an image-space diffusion field."""
    if mode not in OWN_MODES:
        raise ValueError('Unknown optical diffusion mode')
    rgb = np.clip(np.asarray(linear_rgb, dtype=np.float32), 0., 1.)
    sigma = max(.55, max(rgb.shape[:2]) * (.003 + .030 * radius))
    if mode == 'orton':
        return cv2.GaussianBlur(rgb, (0, 0), sigma)
    luma = rgb @ _LUMA
    if mode == 'black_mist':
        emission = rgb * smoothstep(.48, .87, luma)[..., None]
        core = cv2.GaussianBlur(emission, (0, 0), .75 * sigma)
        halo = cv2.GaussianBlur(emission, (0, 0), 2.05 * sigma)
        return .72 * core + .28 * halo
    emission = rgb * (.14 + .86 * smoothstep(.23, .76, luma))[..., None]
    return cv2.GaussianBlur(emission, (0, 0), 1.32 * sigma)


def apply_diffusion(linear_rgb, scaled_field, mode, amount, *, mask=None):
    """Composite a diffusion field into the matching output tile in linear light."""
    if not amount:
        return linear_rgb
    if mode not in OWN_MODES:
        raise ValueError('Unknown optical diffusion mode')
    base = np.clip(linear_rgb, 0., 1.)
    field = np.clip(scaled_field, 0., 1.)
    if mode == 'orton':
        crisp = exposure_luminance(base, 1.7, knee=.62)
        soft = exposure_luminance(field, 2.05, knee=.62)
        style = crisp * soft
    elif mode == 'black_mist':
        shadow_protection = .34 + .66 * np.sqrt(base @ _LUMA)
        style = base + (1. - base) * field * (.8 * shadow_protection[..., None])
    else:
        style = base + (.72 * (1. - base) * field)
    weight = amount if mask is None else (amount * np.clip(mask, 0., 1.))[..., None]
    return linear_rgb + weight * (style - linear_rgb)
