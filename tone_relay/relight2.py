"""Relighting, version 2 (`Optics.light_model == 2`): the lamps of 多光源 as light that shapes, shades and falls off.

Version 1 (`relight.studio_fields`, `relight.apply_studio_light`) multiplies the photo by a brightness map that can
only add. It stays as it is, bit for bit, for every photo edited before: a record without `light_model` is version 1.
This module holds version 2 and nothing of it runs for version 1.

What the two sides of this module may count on:

    scene = prepare(relative, subject, image, fine)   # what is known of the photo, from ONE frame (see light_scene.py)
    rig   = fields(scene, optics, frame_shape)  # the lamps' light on a small grid that does not depend on the output size
    out   = rig.apply(linear, shape, y, stop, cols)      # rows y..stop of a frame of any size, display-linear RGB

`relative` is the depth model's own answer (near = large), before any clipping; `subject` the subject matte at its own
resolution, or None; `image` the frame both were taken from (16-bit RGB), a guide for edges. The same scene and settings give the same rig, whatever the size of the frame it is applied to.
"""
from dataclasses import dataclass, replace
from math import cos, radians, sin, sqrt

import cv2
import numpy as np
from PIL import Image

from .color import smoothstep

MODEL = 2
AIMED = ('spot', 'softbox', 'ring')     # version 1 stores where these throw their light, version 2 where it comes from
AMBIENT_STOPS = 4.          # `Optics.light_ambient` = 1 takes this many stops off the light the photo was taken in


@dataclass(frozen=True, eq=False)
class LightScene:
    """What version 2 knows about a photo. `depth`: 0 (far) to 1 (near) on the depth model's grid, or None. `fine`:
    `subject` comes from the user's fine subject model; otherwise it is the small network's, coarse, or None."""
    depth: np.ndarray | None = None
    subject: np.ndarray | None = None
    fine: bool = False


def active(optics):
    """Whether version 2 has something to do in this edit. (The ambient light belongs to the lamps: without one
    that is on, it does nothing.)"""
    return optics.light_model >= MODEL and any(light.active for light in optics.studio_lights)


def without_lamps(optics):
    """The edit as the code of version 1 may see it: the lamps of version 2 are not its business."""
    return replace(optics, studio_lights=()) if optics.light_model >= MODEL and optics.studio_lights else optics


def needs_depth(optics):
    return active(optics) and any(light.active and light.needs_depth for light in optics.studio_lights)


def needs_subject(optics):
    """The matte is indispensable: a lamp lies on the subject or on the background."""
    return active(optics) and any(light.active and light.scope in ('subject', 'background')
                                  for light in optics.studio_lights)


def wants_subject(optics):
    """The matte makes the relief better but the lamps work without it."""
    return needs_depth(optics)


def prepare(relative, subject=None, image=None, fine=False):
    if relative is None:
        return LightScene(None, subject, fine)
    near, far = np.percentile(relative, [99.8, 4])
    depth = np.clip((relative - far) / max(float(near - far), 1e-5), 0., 1.).astype(np.float32)
    depth.setflags(write=False)
    return LightScene(depth, subject, fine)


class Rig:
    """The light of all lamps. `gain`: three planes (R, G, B); `keep`: what is left of the photo's own light."""

    def __init__(self, gain, keep):
        self.keep = keep
        self.gain = tuple(Image.fromarray(plane) for plane in gain)

    def apply(self, linear, shape, y, stop, cols=None):
        from .imaging import scale_map
        light = np.stack([scale_map(plane, shape, y, stop, cols) for plane in self.gain], axis=-1)
        return np.clip(linear * (self.keep + light), 0., 1.)


def fields(scene, optics, frame_shape, *, live=False):
    """SKELETON (first commit of feature/relight-v2): version 1's lamps with the ambient light. To be replaced."""
    from .relight import _illumination, _lamp_color, _scope_weight, _surface, shaft_grid
    depth = scene.depth
    h, w = depth.shape if depth is not None else shaft_grid(frame_shape)
    screen = (np.arange(w, dtype=np.float32)[None, :] + .5, np.arange(h, dtype=np.float32)[:, None] + .5)
    subject = None if scene.subject is None else cv2.resize(scene.subject, (w, h), interpolation=cv2.INTER_AREA)
    near = smoothstep(.44, .76, depth) if depth is not None else None
    zero = np.zeros((h, w), np.float32)
    gain = np.zeros((3, h, w), np.float32)
    for light in optics.studio_lights:
        if light.active:
            surface = _surface(depth) if light.needs_depth else (zero, (0., 0., np.ones_like(zero)))
            # (`azimuth` is where the light comes from; version 1 has these three kinds the other way round)
            aimed = replace(light, azimuth=(light.azimuth + 180) % 360) if light.kind in AIMED else light
            field = _illumination(aimed, surface, screen) * (2.6 * light.strength)
            field = field * _scope_weight(light.scope, near, subject)
            gain += field[None] * _lamp_color(light.temperature, light.color)[:, None, None]
    return Rig(gain, 2. ** (-AMBIENT_STOPS * optics.light_ambient))
