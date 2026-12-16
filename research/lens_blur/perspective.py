"""Pinhole checker planes. Disparity is affine on a plane, projected spacing is not."""
import numpy as np
from .charts import Chart, Sheet


def planes(w=320, h=192):
    y, x = np.mgrid[:h, :w].astype('f')
    u, v = x / (w - 1), y / (h - 1)
    for name, tilt in [('pavement', 0.), ('tilted', .42), ('opposite', -.55)]:
        # Ray-plane intersection on a ground surface rotated in the image plane.
        a = (v + tilt * (u - .5) + abs(tilt) / 2) / (1 + abs(tilt))
        inv_m = .08 + .70 * a
        across = (u - .5 - tilt * (v - .5)) / inv_m
        along = 1 / inv_m
        tile = np.floor(across * 6) + np.floor(along * 3)
        joint = np.minimum(abs((across * 6 + .5) % 1 - .5), abs((along * 3 + .5) % 1 - .5))
        texture = (.22 + .36 * (tile % 2)) * np.clip(joint * 28 + .16, 0, 1)
        rgb = texture[..., None] * np.array([1., .81, .65], 'f')
        z = (.04 + .92 * a).astype('f')
        yield Chart(name, .5, [Sheet(rgb.astype('f'), np.ones_like(z), z)])
