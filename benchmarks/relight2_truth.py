"""Scenes with a known answer for the lamps of 多光源 (relight.py, relight2.py): solids whose surface, direction and
shadows can be worked out exactly, seen from straight ahead.

Units: one side of the (square) frame; x to the right, y down, z toward the camera. A scene is a union of ellipsoids in
front of a wall. Nothing here comes from the code under test.
"""
from dataclasses import dataclass, field

import numpy as np

# centre, half axes, albedo
HEAD = (
    ((.50, .40, .00), (.145, .195, .165), 'skin'),       # skull
    ((.50, .43, .160), (.026, .052, .046), 'skin'),      # nose
    ((.445, .345, .115), (.052, .017, .040), 'skin'),    # brows
    ((.555, .345, .115), (.052, .017, .040), 'skin'),
    ((.50, .545, .085), (.060, .036, .070), 'skin'),     # chin
    ((.50, .500, .140), (.036, .014, .026), 'skin'),     # mouth
    ((.50, .68, -.045), (.074, .175, .078), 'skin'),     # neck
    ((.50, 1.02, -.070), (.36, .250, .150), 'cloth'),    # shoulders
)
ARM = (((.62, .90, .13), (.24, .050, .050), 'skin'),)     # a forearm in front of the chest
SPHERE = (((.5, .5, .0), (.22, .22, .22), 'skin'),)
ALBEDO = {'skin': (.62, .42, .33), 'cloth': (.16, .18, .24), 'wall': (.42, .42, .40)}


@dataclass
class Truth:
    height: np.ndarray                  # z of what the camera sees
    normal: np.ndarray                  # (h, w, 3), unit
    part: np.ndarray                    # index of the solid, -1 = the wall
    albedo: np.ndarray
    solids: tuple
    wall: float
    points: np.ndarray = field(repr=False, default=None)

    @property
    def subject(self):
        return (self.part >= 0).astype(np.float32)


def scene(solids, wall, size=384):
    """`wall`: z of the wall (negative = behind the subject)."""
    axis = (np.arange(size, dtype=np.float64) + .5) / size
    x, y = np.meshgrid(axis, axis)
    z = np.full((size, size), float(wall))
    normal = np.zeros((size, size, 3))
    normal[..., 2] = 1.
    part = np.full((size, size), -1)
    albedo = np.broadcast_to(np.array(ALBEDO['wall']), (size, size, 3)).copy()
    for index, (centre, axes, colour) in enumerate(solids):
        u, v = (x - centre[0]) / axes[0], (y - centre[1]) / axes[1]
        inside = 1. - u * u - v * v
        top = centre[2] + axes[2] * np.sqrt(np.maximum(inside, 0.))
        seen = (inside > 0.) & (top > z)
        z[seen], part[seen] = top[seen], index
        n = np.stack([u / axes[0], v / axes[1], (top - centre[2]) / axes[2] ** 2], axis=-1)
        normal[seen] = (n / np.maximum(np.linalg.norm(n, axis=-1, keepdims=True), 1e-12))[seen]
        albedo[seen] = ALBEDO[colour]
    points = np.stack([x, y, z], axis=-1)
    return Truth(z.astype(np.float32), normal, part, albedo.astype(np.float32), tuple(solids), float(wall), points)


def seen_from(truth, lamp):
    """1 where nothing stands between the visible surface and the point `lamp`, else 0 (exact)."""
    start = truth.points + truth.normal * 1e-4
    ray = np.asarray(lamp) - start
    free = np.ones(ray.shape[:2], bool)
    for centre, axes, _ in truth.solids:
        o, d = (start - centre) / axes, ray / axes
        a, b, c = (d * d).sum(-1), (o * d).sum(-1), (o * o).sum(-1) - 1.
        disc = b * b - a * c
        root = np.sqrt(np.maximum(disc, 0.))
        near, far = (-b - root) / a, (-b + root) / a
        free &= ~((disc > 0.) & (far > 1e-6) & (near < 1.) & ((near > 1e-6) | (far < 1.)))
    return free.astype(np.float32)


def _disc(count):
    turn = np.pi * (3. - np.sqrt(5.))
    r = np.sqrt((np.arange(count) + .5) / count)
    a = np.arange(count) * turn
    return r * np.cos(a), r * np.sin(a)


def irradiance(truth, lamp, *, radius=0., reach=None, direction=None, samples=48):
    """Light on the surface from a round lamp of `radius` at `lamp` (or from `direction`, a unit vector toward a lamp
    far away, whose `radius` is then the tangent of half its angle). `reach`: falloff reach^2 / (reach^2 + distance^2).
    Returns (with shadows, without)."""
    if direction is not None:
        direction = np.asarray(direction, np.float64)
        lamp = np.array([.5, .5, 0.]) + direction * 40.
        radius, reach = radius * 40., None
    lamp = np.asarray(lamp, np.float64)
    aim = lamp - np.array([.5, .5, 0.])
    aim /= np.linalg.norm(aim)
    side = np.cross(aim, [0., 1., 0.] if abs(aim[1]) < .9 else [1., 0., 0.])
    side /= np.linalg.norm(side)
    up = np.cross(aim, side)
    spots = zip(*_disc(samples)) if radius > 0. else ((0., 0.),)
    lit, plain = 0., 0.
    count = samples if radius > 0. else 1
    for u, v in spots:
        spot = lamp + radius * (u * side + v * up)
        ray = spot - truth.points
        distance = np.linalg.norm(ray, axis=-1)
        cosine = np.maximum((ray * truth.normal).sum(-1) / distance, 0.)
        if reach is not None:
            cosine = cosine * reach * reach / (reach * reach + distance * distance)
        plain = plain + cosine
        lit = lit + cosine * seen_from(truth, spot)
    return (lit / count).astype(np.float32), (plain / count).astype(np.float32)


def photograph(truth, *, level=.55, key=(-.35, -.55, .76), fill=.35):
    """Display-linear picture under the light the photo was `taken` in: a soft key from above left and a fill."""
    key = np.array(key) / np.linalg.norm(key)
    light, _ = irradiance(truth, None, direction=key, radius=.35, samples=24)
    shade = fill + (1. - fill) * light
    return np.clip(truth.albedo * (level * shade[..., None]) / .62, 0., 1.).astype(np.float32)


def angle(normal, truth_normal, where):
    cosine = np.clip((np.stack(normal, axis=-1) * truth_normal).sum(-1), -1., 1.)
    return float(np.degrees(np.arccos(cosine))[where].mean())
