"""Multi-scale, linear-light highlight diffusion for the Light Studio."""
import cv2
import numpy as np


def diffuse(linear_rgb, luma_weights, threshold, knee, radius):
    """Return a low-resolution RGB light field with a smoothly gated highlight source."""
    light = linear_rgb @ luma_weights
    # Measure the levels in linear light. A quadratic knee continuously joins
    # the unlit region to the linear part of the highlight response.
    threshold = np.clip(threshold, .01, .99)
    width = max(1e-5, min(np.clip(knee, 0., 1.) * .25, threshold, 1. - threshold))
    delta = light - threshold
    shoulder = np.clip(delta + width, 0., 2. * width)
    excess = np.maximum(delta - width, 0.) + shoulder**2 / (4. * width)
    emitter = linear_rgb * (excess / np.maximum(light, 1e-6))[..., None]
    sigma = max(.55, max(light.shape) * (.0012 + .009 * np.clip(radius, 0., 1.)))
    core = cv2.GaussianBlur(emitter, (0, 0), sigma)
    middle = cv2.GaussianBlur(emitter, (0, 0), sigma * 2.55)
    outer = cv2.GaussianBlur(emitter, (0, 0), sigma * 5.1)
    return core * .52 + middle * .32 + outer * .16
