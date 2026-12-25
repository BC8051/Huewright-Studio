"""Prototypes from the 2.8.0 lighting audit (L1). NOT part of the product's look.

Nothing here runs unless the environment variable HUEWRIGHT_RELIGHT_PROTO names features (comma separated)
or a script sets ACTIVE. With ACTIVE empty, relight.studio_fields and apply_studio_light are bit-for-bit
what they were. Features:

  normals   surface normals without the 42-degree cap, with the subject's relief rescaled to a plausible depth
  shadows   cast shadows: the relative depth is marched as a height field toward each lamp
  specular  a Blinn-Phong highlight added as light (not multiplied by the picture), so dark cloth gets a sheen
  ambient   the existing light is dimmed (value AMBIENT) so that a new key light can shape the subject
  range     depth.py keeps the nearest 4 % of the frame instead of clipping it flat (the nose of a close portrait)
  edge      subject / background scopes are cut with the matte at its own resolution, not on the 518 px depth grid
"""
import os
from math import cos, radians, sin, sqrt

import cv2
import numpy as np

ACTIVE = frozenset(part.strip() for part in os.environ.get('HUEWRIGHT_RELIGHT_PROTO', '').split(',') if part.strip())
AMBIENT = .55           # 'ambient': gain of the light already in the photograph
SPECULAR = .11          # 'specular': peak of the highlight for a white lamp of irradiance 1 (about 4 % Fresnel, roughness .3)
SHININESS = 24.
RELIEF_DEPTH = .45      # 'normals': a person is taken to be about this deep relative to the matte's equivalent width
SLOPE_LIMIT = 6.        # 'normals': slopes beyond this are treated as depth discontinuities (the product uses 1.8)
EDGE_SIDE = 1536        # 'edge': longest side of the grid the scoped gains are returned on


def on(feature):
    return feature in ACTIVE


def surface(depth, subject=None):
    """Height (image-side units) and unit normals. The product multiplies the globally normalised depth by .32,
    so a face in front of a distant wall keeps a few percent of its relief; here the relief inside the subject
    matte is rescaled so that the subject is about RELIEF_DEPTH times as deep as it is wide."""
    side = max(depth.shape)
    smooth = cv2.bilateralFilter(np.ascontiguousarray(depth, np.float32), 7, .085, 2.)
    height = smooth * .32
    if subject is not None:
        core = subject > .6
        count = int(core.sum())
        if count > 200:
            low, high = np.percentile(smooth[core], [5., 95.])
            span = max(float(high - low), .02) * .32
            target = RELIEF_DEPTH * sqrt(count) / side
            extra = float(np.clip(target / span, 1., 8.)) - 1.
            soft = cv2.GaussianBlur(subject, (0, 0), 1.2)
            height = (height + extra * .32 * np.clip(smooth - low, 0., None) * soft).astype(np.float32)
    gx, gy = _limited_slope(height, 1), _limited_slope(height, 0)
    gx *= side
    gy *= side
    certainty = 1. / (1. + (gx * gx + gy * gy) / (SLOPE_LIMIT * SLOPE_LIMIT))
    gx *= -certainty
    gy *= -certainty
    inv = 1. / np.sqrt(1. + gx * gx + gy * gy)
    return height, (gx * inv, gy * inv, inv)


def _limited_slope(height, axis):
    """Slope per pixel from the smaller of the two one-sided differences (minmod). On a smooth surface it equals
    the central difference; next to a depth step it takes the side that stays on the same surface, so the bright
    or dark ring a central difference draws around a silhouette does not appear."""
    padded = np.pad(height, [(2, 2) if i == axis else (0, 0) for i in range(2)], mode='edge')
    n = height.shape[axis]
    take = lambda start: np.take(padded, np.arange(start, start + n), axis=axis)
    ahead = (take(4) - take(2)) * .5
    behind = (take(2) - take(0)) * .5
    slope = np.where(ahead * behind > 0., np.where(np.abs(ahead) < np.abs(behind), ahead, behind), 0.)
    return slope.astype(np.float32)


def _march(height, step_x, step_y, rise, steps, softness):
    """1 where the lamp is seen, toward 0 where the height field rises above the ray. step_* are the whole march
    in pixels and rise the whole climb in height units (arrays or scalars); the samples are denser near the
    surface (quadratic spacing), where a nose or a collar is a few grid pixels wide."""
    h, w = height.shape
    xs, ys = np.meshgrid(np.arange(w, dtype=np.float32), np.arange(h, dtype=np.float32))
    seen = np.ones_like(height)
    for i in range(1, steps + 1):
        t = (i / steps) ** 2
        sample = cv2.remap(height, (xs + step_x * t).astype(np.float32), (ys + step_y * t).astype(np.float32),
                           cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT, borderValue=-1.)
        width = softness * (.2 + 3. * t)                 # the penumbra widens with the distance to the blocker
        np.minimum(seen, np.clip(1. - (sample - height - rise * t - .0015) / width, 0., 1.), out=seen)
    return seen


def visibility(light, height, steps=48):
    """Cast shadow of one lamp on the depth grid (screen-space height-field march)."""
    h, w = height.shape
    side = max(h, w)
    softness = .004 + .03 * light.size * (.3 + light.softness)
    if light.kind == 'directional':
        a, t = radians(light.azimuth), radians(light.tilt)
        flat = sin(t)
        if flat < 1e-3:
            return np.ones_like(height)
        reach = .6                                       # of the frame's longest side
        return _march(height, cos(a) * reach * side, sin(a) * reach * side, cos(t) / flat * reach, steps, softness)
    xs, ys = np.meshgrid(np.arange(w, dtype=np.float32) + .5, np.arange(h, dtype=np.float32) + .5)
    dx, dy = w * light.x - xs, h * light.y - ys
    lamp_z = .42 + .75 * light.distance
    # March 92 % of the way to the lamp, never farther than the frame's side: an off-frame lamp still samples
    # the surface densely.
    scale = np.minimum(.92, side / np.maximum(np.hypot(dx, dy), 1.))
    return _march(height, dx * scale, dy * scale, np.maximum(lamp_z - height, .045) * scale, steps, softness)


def highlight(light, normal, height, screen):
    """Blinn-Phong lobe of one lamp for a camera looking along -z, in 0..1."""
    nx, ny, nz = normal
    h, w = height.shape
    side = max(h, w)
    if light.kind == 'directional':
        a, t = radians(light.azimuth), radians(light.tilt)
        lx, ly, lz = cos(a) * sin(t), sin(a) * sin(t), cos(t)
        falloff = 1.
    else:
        px, py = screen
        lx = (w * light.x - px) / side
        ly = (h * light.y - py) / side
        lz = np.maximum(.42 + .75 * light.distance - height, .045)
        d2 = lx * lx + ly * ly + lz * lz
        inv = 1. / np.sqrt(d2)
        lx, ly, lz = lx * inv, ly * inv, lz * inv
        radius = .18 + .9 * light.size
        falloff = radius * radius / (radius * radius + d2)
    hx, hy, hz = lx, ly, lz + 1.
    inv = 1. / np.sqrt(hx * hx + hy * hy + hz * hz)
    lobe = np.clip((nx * hx + ny * hy + nz * hz) * inv, 0., 1.)
    shininess = SHININESS * (2.2 - 1.6 * light.softness)
    return lobe ** shininess * falloff * (np.clip(nx * lx + ny * ly + nz * lz, 0., 1.) > 0.)
