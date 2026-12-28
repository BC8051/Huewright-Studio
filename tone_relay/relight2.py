"""Relighting, version 2 (`Optics.light_model == 2`): the lamps of 多光源 as light that shapes, shades and falls off.

Version 1 (`relight.studio_fields`, `relight.apply_studio_light`) multiplies the photo by a brightness map that can
only add. It stays as it is, bit for bit, for every photo edited before: a record without `light_model` is version 1.
This module holds version 2 and nothing of it runs for version 1.

What the two sides of this module may count on:

    scene = prepare(relative, subject, image, fine)      # what is known of the photo, from ONE frame (see light_scene.py)
    rig   = fields(scene, optics, frame_shape)  # the lamps' light on a grid that does not depend on the output size
    out   = rig.apply(linear, shape, y, stop, cols)      # rows y..stop of a frame of any size, display-linear RGB

`relative` is the depth model's own answer (near = large), before any clipping; `subject` the subject matte at its own
resolution, or None; `image` the frame both were taken from (16-bit RGB), a guide for edges; `fine`: the matte is that
of the user's fine subject model. The same scene and settings give the same rig, whatever the size of the frame it is
applied to.

How a lamp becomes light: `_Relief` makes a surface out of the depth (once per scene); `_shading` is the light that
falls on it, `_visibility` what other parts of the surface leave of it (both on the depth grid, kept per lamp in
`_Work`); `_Edges` lays the result on the photo's own edges; `Rig.apply` puts it on the photo.
benchmarks/relight2.py measures all of it against scenes whose answer is known.
"""
from collections import OrderedDict
from dataclasses import dataclass, field, replace
from math import cos, hypot, pi, radians, sin
from threading import Lock

import cv2
import numpy as np
from PIL import Image

from .color import channel_max, channel_min, smoothstep
from .relight import MAX_STUDIO_LIGHTS, _lamp_color, shaft_grid

MODEL = 2
AMBIENT_STOPS = 4.          # `Optics.light_ambient` = 1 takes this many stops off the light the photo was taken in

FINE_SIDE = 1536            # longest side of the grid the light of all lamps is returned on
# Light of a lamp of strength 1 on a surface that faces it from close by. More than the 2.6 of version 1, since much of
# a real surface is turned away: the default lamp brightens a face as much on the whole (+0.6 stops, six portraits).
GAIN = 4.
GAIN_LIMIT = 10.
# What is white in the photo was brighter than white. Turned down by the ambient light it loses less than the middle
# tones do: at 35 % a clipped white shirt in the lamps' shadow keeps sRGB 198 instead of a dead 165. (0: x * keep.)
SPARE = .65
VIVID = .5                  # how much of a colour's strength the shoulder leaves below white (0: as film does)
EVEN = .8                   # share of it for light from one direction, which does not fall off


@dataclass(frozen=True, eq=False)
class LightScene:
    """What version 2 knows about a photo. `depth`: 0 (far) to 1 (near) on the depth model's grid, or None.
    `guide`: the photo, 8 bit, at most FINE_SIDE long. `fine`: the matte is the user's fine subject model's, not that
    of the small network."""
    depth: np.ndarray | None = None
    subject: np.ndarray | None = None
    fine: bool = False
    guide: np.ndarray | None = None
    floor: float = .15          # the depth model's zero below the farthest point, as a share of the photo's range
    relief: np.ndarray | None = None        # the matte that sets the relief when it is not `subject` (see `prepare`)
    work: '_Work' = field(default_factory=lambda: _Work(), repr=False)


class _Work:
    """What has been worked out for one scene: its relief, and the light of the lamps last used. It lives and goes
    with the scene; the preview, the live frame and the export may ask at the same time."""
    LAMPS = 12

    def __init__(self):
        self.lock = Lock()
        self.relief = self.edge = None
        self.lamps = OrderedDict()
        self.still = None           # (lamps, their light on the fine grid): those that rest while another is dragged

    def surface(self, scene):
        with self.lock:
            if self.relief is None:
                self.relief = _Relief(scene)
            return self.relief

    def edges(self, scene):
        relief = self.surface(scene)
        with self.lock:
            if self.edge is None:
                self.edge = _Edges(scene, relief, scene.guide.shape[:2])
            return self.edge

    @staticmethod
    def _key(light, grid, live):
        blockers = light.scope if light.scope in ('background', 'far') else ''
        place = () if light.kind == 'directional' else (light.x, light.y, light.distance, light.size)
        aim = () if light.kind == 'point' else (light.azimuth, light.tilt)
        cone = light.cone if light.kind == 'spot' else None
        return light.kind, place, aim, cone, light.softness, light.use_depth, blockers, grid, live

    def knows(self, light, grid):
        with self.lock:
            found = [key for key in (self._key(light, grid, live) for live in (True, False)) if key in self.lamps]
            for key in found:
                self.lamps.move_to_end(key)
            return bool(found)

    def light(self, scene, relief, light, grid, live):
        """One lamp's light on the depth grid, without its strength, colour and scope."""
        key = self._key(light, grid, live)
        with self.lock:
            for known in (self._key(light, grid, False), key):
                if known in self.lamps:
                    self.lamps.move_to_end(known)
                    return self.lamps[known]
        if light.use_depth:
            plane = _shading(light, relief.height, relief.normal, CLEAR + REACH * light.distance)
            plane *= _visibility(relief, light, live)
        else:
            zero = np.zeros(grid, np.float32)
            plane = _shading(light, zero, (zero, zero, zero + 1.), .42 + REACH * light.distance)
        plane.setflags(write=False)
        with self.lock:
            self.lamps[key] = plane
            while len(self.lamps) > self.LAMPS:
                self.lamps.popitem(last=False)
        return plane


def active(optics):
    """Whether version 2 has something to do in this edit. The ambient light belongs to the lamps: without one that is
    on, it does nothing. One turned down to strength 0 still holds it, or the picture would jump back to its own
    light at the end of that slider."""
    return optics.light_model >= MODEL and any(light.active or light.enabled and optics.light_ambient > 0.
                                               for light in optics.studio_lights)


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


def prepare(relative, subject=None, image=None, fine=False, relief=None):
    """See the top of the module. `relief`: a matte for the relief alone. When it is always the small network's, a lamp
    on the whole frame keeps its shape and shadows when another lamp asks for the fine model's subject (only its edge
    along the outline then follows the fine matte)."""
    guide = None
    if image is not None:
        ratio = min(1., FINE_SIDE / max(image.shape[:2]))
        size = tuple(max(1, round(n * ratio)) for n in image.shape[1::-1])
        guide = image if ratio == 1. else cv2.resize(image, size, interpolation=cv2.INTER_AREA)
        guide = (guide >> 8).astype(np.uint8) if guide.dtype == np.uint16 else guide.astype(np.uint8)
        guide.setflags(write=False)
    if relative is None:
        return LightScene(None, subject, fine, guide, relief=relief)
    near, far = float(relative.max()), float(relative.min())        # (nothing is cut flat: often it is the nose)
    span = max(near - far, 1e-5)
    depth = np.clip((relative - far) / span, 0., 1.).astype(np.float32)
    depth.setflags(write=False)
    return LightScene(depth, subject, fine, guide, float(np.clip(far / span, 0., 8.)), relief)


# The relief. Lengths are in units of the frame's longest side, heights are toward the camera.
ROUGH = .06                 # share of the depth range below which distance is not resolved
RELIEF = .55                # relief of a photo without a subject (.45 to .6 for people, .6 to 1 for views)
LEAN = .65                  # slope (tangent) that the middle of a subject's surface is given: about 33 degrees
SLOPE_LIMIT = 5.
STEP = .11                  # a rise by this much between neighbours is an edge between two things, not a slope
HAZE = 1.2                  # surfaces this far behind the subject (in the depth model's log scale) are taken as flat
CALM = .35, .8              # from here on behind the subject the surface is smoothed ...
WAVE = .60                  # ... where its folds are less steep than about this (tangent)
STEEP = 2.                  # ... and nowhere steeper than this: far away small errors of the model are steep slopes
FAR, BEFORE = .45, .15      # the most that the lamps' distance grows behind, and shrinks before, the subject
CLEAR, REACH = .10, .75     # a lamp hangs CLEAR + REACH * distance in front of the subject

# The shadows.
BIAS = .003                 # a ray starts this far before the surface, and one grid pixel's worth of its slope
INNER = .3                  # share of the half shadow that lies outside the edge of the full one
TALL = 1.3                  # things are this much taller for the shadows than for the shading. Measured on scenes with a
                            # known answer: a third less light in the true shadows, and a smaller error on the whole
BETWEEN = .25               # what stands between two samples of a ray counts as if a little before
THICK = .32                 # a thing is taken to be this deep: light passes behind it (the photo does not show backs)
GAP = (1.5, 2.4)            # what lies this far behind the things around it (log scale) is not shaded by them
BORDER = 3                  # grid pixels at the frame's border that cast no shadow: the depth model is unsure there
WIDE = .38                  # a rise by this much: the background behind the subject, not the neck behind the chin
HALO = 11                   # width of the seam behind an edge where the depth model's distance is not to be trusted
BLURS = (0., 1.2, 2.4, 4.8, 9.6, 19.2)
GROWTH = (.11, .15)         # steps along a ray, as a share of the way behind them: settled, live
NEAR = 9.                   # grid pixels from the shaded point that are searched on the full grid


def _box(radius):
    return np.ones((2 * radius + 1,) * 2, np.uint8)


def _reach(z, radius):
    """Highest less lowest value within `radius` pixels, and both."""
    high, low = cv2.dilate(z, _box(radius)), cv2.erode(z, _box(radius))
    return high - low, high, low


def _snap(z):
    """Pixels that the depth model left halfway between two things go to the nearer value of the two: an edge is then a
    step between two grid pixels, not a steep slope that a lamp would light as if it were a side of the subject."""
    for _ in range(2):
        rise, high, low = _reach(z, 1)
        edge = (rise > STEP) & (rise > .55 * _reach(z, 3)[0])        # (a steep slope goes on, a step does not)
        z = np.where(edge, np.where(high - z < z - low, high, low), z).astype(np.float32)
    return z


def _from_same_side(planes, z, where, doubtful, reach, apart):
    """`planes` with the pixels `where` averaged with their neighbours on the same side of an edge, that is those whose
    height differs by no more than `apart` (a plane). Those that are `doubtful` themselves count for next to nothing."""
    y, x = np.nonzero(where)
    if not len(y):
        return planes
    h, w = z.shape
    here, apart = z[y, x], apart[y, x]
    total, sums = np.zeros(len(y), np.float32), [np.zeros(len(y), np.float32) for _ in planes]
    for dy in range(-3, 4):
        for dx in range(-3, 4):
            v, u = np.clip(y + dy, 0, h - 1), np.clip(x + dx, 0, w - 1)
            weight = np.where(doubtful[v, u], 1e-3, 1.) * np.exp(-.5 / reach ** 2 * (dx * dx + dy * dy))
            weight = (weight * (np.abs(z[v, u] - here) <= apart)).astype(np.float32)
            total += weight
            for add, plane in zip(sums, planes):
                add += weight * plane[v, u]
    planes = [plane.copy() for plane in planes]
    for add, plane in zip(sums, planes):
        plane[y, x] = add / total                               # (the pixel itself is always among them)
    return planes


def _halo(z):
    """A function that takes a plane and carries it, from where the background is known, over the seam behind an edge:
    there the depth model lets the distance rise toward the thing in front. None without such an edge."""
    rise = _reach(z, 1)[0]
    edge = (rise > WIDE) & (rise > .5 * _reach(z, 3)[0])
    if not edge.any():
        return None
    near = cv2.dilate(edge.astype(np.uint8), _box(HALO)) > 0
    rise, _, low = _reach(z, HALO)
    ring = near & (rise > WIDE) & (z - low < np.where(rise > 1., .6, .35) * rise)
    _, high, low = _reach(z, 2 * HALO + 2)
    known = (~near & (z <= .5 * (high + low))).astype(np.float32)
    share = cv2.GaussianBlur(known, (0, 0), .7 * HALO)
    ring &= share > .01

    def carry(plane):
        spread = cv2.GaussianBlur(plane * known, (0, 0), .7 * HALO) / np.maximum(share, 1e-6)
        return np.where(ring, spread, plane).astype(np.float32)
    return carry


def _slope(z, axis, edges):
    """Slope per pixel: the mean of the differences to both neighbours, and close to `edges` the smaller of the two.
    There it stays on its own surface, so no bright or dark ring appears on the wall around the subject."""
    n = z.shape[axis]
    z = np.pad(z, [(1, 1) if i == axis else (0, 0) for i in range(2)], mode='edge')
    diff = np.diff(z, axis=axis)
    ahead, behind = np.take(diff, np.arange(1, n + 1), axis=axis), np.take(diff, np.arange(n), axis=axis)
    small = np.where(ahead * behind > 0., np.where(np.abs(ahead) < np.abs(behind), ahead, behind), 0.)
    return np.where(edges, small, .5 * (ahead + behind)).astype(np.float32)


def _smoothed(z):
    """`z` strongly smoothed, except across edges (a guided filter that has the picture itself as its guide)."""
    size = (2 * max(1, round(.04 * max(z.shape))) + 1,) * 2
    mean = cv2.blur(z, size)
    share = np.maximum(cv2.blur(z * z, size) - mean * mean, 0.)
    share = share / (share + .03 ** 2)
    return cv2.blur(share, size) * z + cv2.blur(mean * (1. - share), size)


def _calm(gx, gy, where):
    """Slopes without the faint waves the depth model draws on a wall around the subject; clear folds stay."""
    share = np.maximum(cv2.GaussianBlur(where, (0, 0), 8.), 1e-4)
    base = [cv2.GaussianBlur(g * where, (0, 0), 8.) / share for g in (gx, gy)]
    fold = [g - b for g, b in zip((gx, gy), base)]
    size = fold[0] * fold[0] + fold[1] * fold[1]
    less = where * (WAVE * WAVE / (size + WAVE * WAVE))
    gx, gy = (g - f * less for g, f in zip((gx, gy), fold))
    limit = 1. / np.sqrt(1. + where * (gx * gx + gy * gy) * (1. / STEEP ** 2))
    return (gx * limit).astype(np.float32), (gy * limit).astype(np.float32)


def _press(z, smooth, middle, room):
    """Heights with the large gaps between things pressed together (at most `room` behind the subject's middle) and
    the relief of each thing kept."""
    apart = smooth - middle
    pressed = np.where(apart < 0., -room * (1. - np.exp(apart / room)), BEFORE * (1. - np.exp(-apart / BEFORE)))
    return (z - smooth + pressed).astype(np.float32)


def _half(z):
    return tuple(max(1, n // 2) for n in z.shape[::-1])


def _way(aim, shape):
    """The longest way to the lamp from any pixel of a grid, in pixels (`aim`: see `_march`)."""
    h, w = shape
    corners = np.array([[0, w - 1, 0, w - 1], [0, 0, h - 1, h - 1], [1, 1, 1, 1]], np.float64)
    return float(np.hypot(*(aim @ corners)).max())


def _halved(z):
    """`z` on every second pixel, taken from one side of an edge, never from between the two."""
    size = _half(z)
    mean = cv2.resize(z, size, interpolation=cv2.INTER_AREA)
    high, low = (cv2.resize(p, size, interpolation=cv2.INTER_AREA) for p in _reach(z, 1)[1:])
    return np.where(high - low > .5 * STEP, np.where(high - mean <= mean - low, high, low), mean).astype(np.float32)


class _Relief:
    """The surface the lamps fall on, on the depth model's grid.

    normal   unit vector (x, y, z)
    height   0 = the front of the subject; large gaps pressed together, so that lamps still reach the background
    block    the same for the shadows: a wall behind the subject is taken to be close to it (see `shaded`)
    play     how far from the surface a ray toward a lamp starts
    shaded   0 where the background is so far that nothing before it can be told to shade it
    steps    pixels next to an edge between two things; `sure`: 1, or little on the edge itself
    zone     1 = near, 0 = far: what version 1 selects as 近景 and 遠景
    """

    def __init__(self, scene):
        depth = scene.depth
        self.shape = h, w = depth.shape
        self.side = max(h, w)
        near, far = (float(v) for v in np.percentile(depth, [96, 4]))
        self.zone = smoothstep(.44, .76, (depth - far) / max(near - far, 1e-5)).astype(np.float32)
        # The depth model answers with one over the distance: a step in its logarithm, times the focal length, is a
        # step in depth as wide as the same step in the picture. So a face keeps its relief before any background,
        # where a depth stretched to 0..1 (version 1) leaves it a few percent.
        whole = (1. + scene.floor) ** 2 + ROUGH * ROUGH
        z = (.5 * np.log(((depth + scene.floor) ** 2 + ROUGH * ROUGH) / whole)).astype(np.float32)

        def distance(z):                # the logarithm itself, without the softening of what is far
            return .5 * np.log(np.maximum(np.exp(2. * z) * whole - ROUGH * ROUGH, 1e-4))
        plain, z = z, _snap(z)
        z, = _from_same_side((z,), z, z != plain, z != plain, .6, np.full_like(z, STEP))
        z = cv2.bilateralFilter(z, 7, STEP * .25, 2.)
        # (the last pixels before an edge, also a small one like the chin's, take the slope of those behind them)
        rise = _reach(z, 1)[0]
        rim = cv2.dilate(((rise > .8 * STEP) & (rise > .55 * _reach(z, 3)[0])).astype(np.uint8), _box(1))
        close = cv2.dilate(rim, _box(2)) > 0
        gx, gy = _from_same_side([_slope(z, axis, close) * self.side for axis in (1, 0)], z, close, rim > 0, 1.5,
                                 .4 * _reach(z, 2)[0])
        gx, gy = _to_the_rim(gx), _to_the_rim(gy)
        carry = _halo(z)
        if carry is not None:
            z, gx, gy = carry(z), carry(gx), carry(gy)
        subject, front, middle = None, 95., 80.
        matte = scene.subject if scene.relief is None else scene.relief
        if matte is not None:
            matte = (cv2.resize(matte, (w, h), interpolation=cv2.INTER_AREA) > .7).astype(np.uint8)
            matte[0] = matte[-1] = matte[:, 0] = matte[:, -1] = 0
            matte = cv2.erode(matte, _box(3)) > 0
            if matte.sum() > .01 * h * w:
                subject, front, middle = matte, 85., 50.
        chosen = (lambda p: p) if subject is None else (lambda p: p[subject])
        middle = float(np.percentile(chosen(z), middle))
        smooth = _smoothed(z)
        gap = np.maximum(distance(middle) - distance(smooth), 0.)
        gx, gy = _calm(gx, gy, smoothstep(CALM[0], CALM[1], gap))
        # The model does not know the focal length nor where infinity lies, so the relief is off by a factor: found
        # from how steep the subject is on the whole, one factor for the photo (a wrong matte cannot bend anything).
        self.scale = RELIEF
        if subject is not None:
            lean = float(np.median(np.hypot(gx, gy)[subject]))
            self.scale = float(np.clip(LEAN / max(lean, 1e-3), .45, 1.))
        gone = self.scale / (1. + (gap / HAZE) ** 4)
        gx, gy = gx * gone, gy * gone
        limit = 1. / np.sqrt(1. + (gx * gx + gy * gy) / (SLOPE_LIMIT * SLOPE_LIMIT))
        gx, gy = -gx * limit, -gy * limit
        inv = 1. / np.sqrt(1. + gx * gx + gy * gy)
        self.play = (BIAS + np.minimum(np.hypot(gx, gy), SLOPE_LIMIT) / self.side).astype(np.float32)
        self.normal = tuple(p.astype(np.float32) for p in (gx * inv, gy * inv, inv))
        rise = _reach(z, 1)[0]
        edge = (rise > .5 * STEP) & (rise > .5 * _reach(z, 3)[0])
        self.steps = cv2.dilate(edge.astype(np.uint8), _box(2)) > 0
        self.sure = np.where(edge, .02, 1.).astype(np.float32)
        # Behind a wide gap the true shadow falls far aside and is pale; how far, the photo does not tell.
        tiny = cv2.resize(z, tuple(max(1, n // 8) for n in z.shape[::-1]), interpolation=cv2.INTER_AREA)
        around = max(1, round(.12 * max(tiny.shape)))
        ahead = cv2.dilate(tiny, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * around + 1,) * 2))
        ahead = cv2.resize(cv2.GaussianBlur(ahead, (0, 0), .5 * around + .3), (w, h), interpolation=cv2.INTER_LINEAR)
        if subject is not None:
            ahead = np.maximum(ahead, middle)
        self.shaded = (1. - smoothstep(GAP[0], GAP[1], distance(ahead) - distance(z))).astype(np.float32)
        z, smooth, middle = z * self.scale, smooth * self.scale, middle * self.scale
        self.height, self.block = (_press(z, smooth, middle, room) for room in (FAR, .25))
        self.block *= TALL
        for p in (self.height, self.block):
            p -= float(np.percentile(chosen(p), front))
        self.scene = scene
        self._heights = {}

    def heights(self, scope, half):
        """(height from which rays start, blockers blurred by BLURS), on the full or on half the grid. A lamp on the
        background or on the far part of the scene is not shaded by what stands before that part."""
        key = scope if scope in ('background', 'far') else 'all', half
        found = self._heights.get(key)
        if found is None:
            z = self.block.copy()
            lowest = float(z.min())
            if key[0] == 'background':
                matte = cv2.resize(self.scene.subject, z.shape[::-1], interpolation=cv2.INTER_AREA)
                z[cv2.dilate(matte, _box(2)) > .3] = lowest
            elif key[0] == 'far':
                z[self.zone > .5] = lowest
            z[:BORDER] = z[-BORDER:] = lowest
            z[:, :BORDER] = z[:, -BORDER:] = lowest
            ground = self.block + self.play
            if half:
                play = cv2.resize(self.play, _half(z), interpolation=cv2.INTER_AREA)
                z, ground = _halved(z), _halved(self.block) + play
            found = ground, tuple(z if s == 0. else cv2.GaussianBlur(z, (0, 0), s) for s in BLURS), lowest
            self._heights[key] = found
        return found


def _to_the_rim(slope, width=3):
    """The outermost pixels take the slope of those next to them. A difference needs a neighbour on both sides and the
    smoothing before it repeats the last pixel, so the slope went to 0 there, and a tilted wall or floor had a darker
    or a brighter line along the frame (seven pixels of the preview)."""
    if min(slope.shape) <= 4 * width:
        return slope
    return np.pad(slope[width:-width, width:-width], width, mode='edge')


def _toward(light):
    """Unit vector from the scene to the lamp. `azimuth` says where the light comes FROM, for every kind."""
    a, t = radians(light.azimuth), radians(light.tilt)
    return cos(a) * sin(t), sin(a) * sin(t), cos(t)


def _lamp_radius(light):
    """Half the width of the lamp as the shadows see it, from 陰影柔和度 and the size. For light from one direction:
    the tangent of half the angle it comes from."""
    soft = light.softness ** 1.5
    if light.kind == 'directional':
        return .30 * soft
    return (.30 if light.kind in ('softbox', 'ring') else .17) * (.35 + 1.3 * light.size) * soft


def _lambert(cosine, width):
    """Cosine law for a lamp that covers `width` (sine of half its angle): the edge of the lit side is as soft as the
    lamp is wide."""
    soft = (cosine + width) * (cosine + width) / (4. * width)
    return np.where(cosine >= width, cosine, np.where(cosine <= -width, 0., soft))


def _shading(light, height, normal, above):
    """Light of one lamp that hangs `above` height 0, before anything stands in its way; 1 = a surface that faces it
    from close by."""
    nx, ny, nz = normal
    h, w = height.shape
    side = max(h, w)
    ax, ay, az = _toward(light)
    radius = _lamp_radius(light)
    if light.kind == 'directional':
        return (EVEN * _lambert(nx * ax + ny * ay + nz * az, max(.03, .6 * radius))).astype(np.float32)
    x = ((w * light.x - .5) - np.arange(w, dtype=np.float32)[None, :]) / side
    y = ((h * light.y - .5) - np.arange(h, dtype=np.float32)[:, None]) / side
    z = np.maximum(above - height, .045)
    reach = (.18 + .9 * light.size) ** 2
    spots = ((0., 0.),)
    if light.kind in ('softbox', 'ring'):
        width = .03 + .29 * light.size
        a, tilt = radians(light.azimuth), radians(light.tilt)
        spots = (((-.64, -.40), (-.64, .40), (.64, -.40), (.64, .40)) if light.kind == 'softbox' else
                 tuple((cos(i * pi / 4), sin(i * pi / 4)) for i in range(8)))
    total = 0.
    for u, v in spots:
        dx, dy, dz = x, y, z
        if len(spots) > 1:
            dx = x + width * (u * cos(a) * cos(tilt) - v * sin(a))
            dy = y + width * (u * sin(a) * cos(tilt) + v * cos(a))
            dz = np.maximum(z - width * u * sin(tilt), .045)
        square = dx * dx + dy * dy + dz * dz
        inv = 1. / np.sqrt(square)
        part = _lambert((nx * dx + ny * dy + nz * dz) * inv, np.clip(radius * inv, .03, .5))
        part = part * (reach / (reach + square))
        if light.kind != 'point':
            facing = (ax * dx + ay * dy + az * dz) * inv
            if light.kind == 'spot':
                inner = light.cone * (1. - .85 * max(.03, light.softness))
                part = part * smoothstep(cos(radians(light.cone)), cos(radians(inner)), facing)
            else:
                part = part * np.clip(facing, 0., 1.)
        total = total + part
    return (total / len(spots)).astype(np.float32)


def _spots(radius, live):
    """Points of a round lamp, the same after a mirror image or a quarter turn, and with the same spread in both."""
    a, b, c = (radius * share for share in (.39, .55, .436))
    if live:
        return (c, c), (-c, c), (c, -c), (-c, -c)
    return (a, 0.), (-a, 0.), (0., a), (0., -a), (b, b), (-b, b), (b, -b), (-b, -b)


def _march(ground, levels, aim, lamp, radius, start, stop, growth):
    """How much of its way to the lamp is closed for each pixel, 0..1.

    `aim`: 2 x 3 matrix from (x, y, 1) to the way to the lamp in grid pixels; `lamp`: its height, or for light from one
    direction (None, rise over that way). Looks at the way from `start` to `stop` pixels, in steps that grow with the
    distance and at heights that are blurred as wide as the steps and the lamp: a wide lamp has a soft shadow without
    steps in it.
    """
    h, w = ground.shape
    side = max(h, w)
    longest = _way(aim, ground.shape)
    closed = np.zeros_like(ground)
    over, part, sample = (np.empty_like(ground) for _ in range(3))
    identity = np.float64([[1, 0, 0], [0, 1, 0]])
    at, before = start, 0. if longest < 1e-3 else max(0., start - 1.25) / longest
    while longest >= 1e-3 and at < min(stop, longest):
        step = max(1.25, at * growth)
        t = at / longest
        cone = radius * t
        level = max(i for i, b in enumerate(BLURS) if b <= min(max(.35 * step, .5 * cone * side), .4 * at))
        cv2.warpAffine(levels[level], identity + aim * t, (w, h), dst=sample, borderMode=cv2.BORDER_CONSTANT,
                       flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP, borderValue=-9.)
        if isinstance(lamp, tuple):
            rise, share = lamp[1], 1.
        else:
            rise, share = lamp, 1. - t
        # over: height of the blocker over the ray to the middle of the lamp
        np.multiply(ground, -share, out=over)
        over += sample
        over -= rise * (t - BETWEEN * (t - before))
        width = cone + .004 + .3 * BLURS[level] / side
        np.multiply(over, 1. / ((1. + INNER) * width), out=part)
        part += INNER / (1. + INNER)
        np.negative(over, out=over)                         # light passes behind a thing that is THICK deep
        over += 1.6 * THICK + (rise if share == 1. else rise - float(ground.min())) * (t - before)
        over *= 1. / (.6 * THICK)
        np.minimum(part, over, out=part)
        np.maximum(closed, part, out=closed)
        at, before = at + step, t
    return np.minimum(closed, 1., out=closed)


def _visibility(relief, light, live):
    """Share of the lamp each point of the relief sees past the rest of it, 0..1."""
    radius = _lamp_radius(light)
    full = relief.heights(light.scope, False)
    deep = float(-full[2])
    ax, ay, az = _toward(light)
    flat = hypot(ax, ay)
    if light.kind == 'directional' and flat < .02:
        return np.ones(relief.shape, np.float32)

    def way(h, w, u, v):
        """(aim, lamp, radius) for `_march`, for the point (u, v) of a round lamp, and the share of the way in which
        something can still stand between."""
        side = max(h, w)
        if light.kind == 'directional':
            length = min(1.4, (deep + .1) * flat / az)
            wide = radius * length / flat
            aim = [[0, 0, (ax / flat * length + u * wide) * side], [0, 0, (ay / flat * length + v * wide) * side]]
            return np.float64(aim), (None, az / flat * length), wide, 1.
        above = CLEAR + REACH * light.distance
        aim = [[-1, 0, w * light.x - .5 + u * radius * side], [0, -1, h * light.y - .5 + v * radius * side]]
        return np.float64(aim), above, radius, min(.97, (deep + .1) / (deep + above))

    def closed(heights, spots, start, stop):
        ground, levels, _ = heights
        total = 0.
        for u, v in spots:
            aim, lamp, wide, reach = way(*ground.shape, u, v)
            end = min(stop, _way(aim, ground.shape) * reach, hypot(*ground.shape))
            total = total + _march(ground, levels, aim, lamp, wide, start, end, growth)
        return total / len(spots)

    growth = GROWTH[live]
    if radius < .012:                   # a crisp shadow: one ray, finer steps, all on the full grid
        growth = growth if live else .07
        crisp = closed(full, ((0., 0.),), 1., 1e9)
        # The steps of the grid along a slanted outline must not show in its shadow (but nothing crosses an edge).
        return 1. - relief.shaded * np.where(relief.steps, crisp, cv2.GaussianBlur(crisp, (0, 0), 1.3))
    # Close to the shaded point the lamp's width matters little and every pixel counts; farther away it is the reverse.
    near = closed(full, ((0., 0.),), 1., NEAR)
    far = _doubled(closed(relief.heights(light.scope, True), _spots(1., live), .5 * NEAR, 1e9), relief)
    return 1. - relief.shaded * np.maximum(near, far)


def _doubled(plane, relief):
    """A plane on half the grid on the full one; along edges each side keeps its own value (a guided filter whose
    guide is the height)."""
    size = relief.shape[::-1]
    out = cv2.resize(plane, size, interpolation=cv2.INTER_LINEAR)
    if not relief.steps.any():
        return out
    guide = relief.heights('all', True)[0]
    box = (5, 5)
    mean, level = cv2.blur(guide, box), cv2.blur(plane, box)
    spread = np.maximum(cv2.blur(guide * guide, box) - mean * mean, 0.)
    gain = (cv2.blur(guide * plane, box) - mean * level) / (spread + 2e-4)
    base = level - gain * mean
    apart = cv2.resize(gain, size) * relief.block + cv2.resize(base, size)
    return np.where(relief.steps, np.clip(apart, 0., 1.), out).astype(np.float32)


class _Edges:
    """How the light of the depth grid is laid on the finer grid of the photo.

    Along an edge between two things each fine pixel takes the light of the near side, of the far side, or a mixture,
    by the share of the near thing that the photo (or the fine matte) shows in it; both are read a little away from
    the edge. Plain enlarging would let a lit cheek glow over the dark wall behind it.
    """

    def __init__(self, scene, relief, shape):
        self.shape = h, w = shape
        coarse = relief.shape
        zone = cv2.resize(relief.steps.astype(np.float32), (w, h), interpolation=cv2.INTER_LINEAR) > 0.
        self.where = np.nonzero(zone.ravel())[0]
        if not len(self.where):
            return
        row, col = np.divmod(self.where, w)
        cx = ((col + .5) * coarse[1] / w - .5).astype(np.float32)
        cy = ((row + .5) * coarse[0] / h - .5).astype(np.float32)
        z = relief.block
        _, high, low = _reach(z, 2)
        middle = .5 * (high + low)
        x0, y0 = np.rint(cx).astype(np.int32), np.rint(cy).astype(np.int32)
        inside = lambda i, n: np.clip(i, 0, n - 1)
        level = middle[inside(y0, coarse[0]), inside(x0, coarse[1])]
        photo = cv2.cvtColor(cv2.resize(scene.guide, (w, h), interpolation=cv2.INTER_AREA), cv2.COLOR_RGB2Lab)
        cells = cv2.resize(photo, coarse[::-1], interpolation=cv2.INTER_AREA).astype(np.float32)
        here = photo.reshape(-1, 3)[self.where].astype(np.float32)
        matte = cell = None
        if scene.fine and scene.subject is not None:
            matte = np.clip(cv2.resize(scene.subject, (w, h), interpolation=cv2.INTER_LINEAR), 0., 1.)
            cell, matte = cv2.resize(matte, coarse[::-1], interpolation=cv2.INTER_AREA), matte.ravel()[self.where]
        own = np.zeros((2, 5, len(cx)), np.float32)         # near, far: weight, x, y, weight by colour, matte
        for dy in range(-2, 3):
            for dx in range(-2, 3):
                x, y = inside(x0 + dx, coarse[1]), inside(y0 + dy, coarse[0])
                ox, oy = x - cx, y - cy
                weight = np.exp(-.5 / 1.3 ** 2 * (ox * ox + oy * oy)) * relief.sure[y, x]
                shade = cells[y, x] - here
                colour = weight * np.exp(-.5 / 11. ** 2 * (shade * shade).sum(-1))
                near = z[y, x] > level
                for part, member in zip(own, (near, ~near)):
                    mine = weight * member
                    part[0] += mine
                    part[1] += mine * ox
                    part[2] += mine * oy
                    part[3] += colour * member
                    if cell is not None:
                        part[4] += mine * cell[y, x]
        share = np.maximum(own[:, 0], 1e-6)
        self.maps = [((cx + part[1] / n).astype(np.float32), (cy + part[2] / n).astype(np.float32))
                     for part, n in zip(own, share)]
        # (where the photo's colours do not decide, the share of each side by area does)
        near, far = own[0, 3] + .02 * own[0, 0], own[1, 3] + .02 * own[1, 0]
        self.near = (near / np.maximum(near + far, 1e-9)).astype(np.float32)
        if matte is not None:                               # the edge of the subject itself: the matte knows it better
            near, far = own[:, 4] / share
            apart = near - far
            known = smoothstep(.2, .5, np.abs(apart))
            mine = np.clip((matte - far) / np.where(np.abs(apart) < .1, .1, apart), 0., 1.)
            self.near += (known * (mine - self.near)).astype(np.float32)

    def lay(self, plane):
        h, w = self.shape
        out = cv2.resize(plane, (w, h), interpolation=cv2.INTER_LINEAR)
        if len(self.where):
            near, far = (self._read(plane, *m) for m in self.maps)
            out.ravel()[self.where] = far + self.near * (near - far)
        return out

    @staticmethod
    def _read(plane, x, y):
        n, width = len(x), 1024
        pad = -n % width
        x, y = (np.pad(p, (0, pad)).reshape(-1, width) for p in (x, y))
        return cv2.remap(plane, x, y, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE).ravel()[:n]


def _filled(plane, where):
    """`plane` carried on from inside `where` over everything outside it."""
    known = where.astype(np.float32)
    out, open_ = plane * known, 1. - known
    held = plane * known
    for sigma in (1.5, 5., 16., 60.):
        share = cv2.GaussianBlur(known, (0, 0), sigma)
        spread = cv2.GaussianBlur(held, (0, 0), sigma) / np.maximum(share, 1e-6)
        take = open_ * smoothstep(.02, .10, share)
        out += take * spread
        open_ = open_ - take
    return (out + open_ * float(held.sum() / max(known.sum(), 1.))).astype(np.float32)


class Rig:
    """The light of all lamps. `gain`: one plane, or three (R, G, B); `keep`: what is left of the photo's own light."""

    def __init__(self, gain, keep):
        self.keep = float(keep)
        self.gain = tuple(Image.fromarray(plane) for plane in gain)

    def apply(self, linear, shape, y, stop, cols=None):
        """The photo x under its own light (times keep) and the lamps' (times gain), through a film-like shoulder:
        with s = x / sqrt(1 - x^2) as the light behind a display value x, the result is that of s * (keep + gain).
        Written out it needs no division by zero at white. Where no lamp shines it is x * keep, but for what is near
        white: there the photo had more light than it shows, see SPARE.

        More light never makes a channel darker. White light keeps the hue (see `_shoulder`), coloured light then moves
        each channel by itself: a bright forehead goes toward the lamp's colour and to white.
        """
        from .imaging import scale_map
        planes = [scale_map(plane, shape, y, stop, cols) for plane in self.gain]
        white = planes[0] if len(planes) == 1 else np.minimum(np.minimum(*planes[:2]), planes[2])
        out = _shoulder(linear, (white + self.keep)[..., None], self.keep)
        if len(planes) == 3:
            tint = np.stack(planes, axis=-1)
            tint += self.keep
            tint /= (white + self.keep)[..., None]
            out = _curve(out, tint, 1.)
        if self.keep == 1.:
            dark = planes[0] == 0.
            for plane in planes[1:]:
                dark &= plane == 0.
            np.copyto(out, linear, where=dark[..., None])
        return out


def _curve(x, gain, keep):
    out = x * x
    out *= gain * gain - keep * keep - SPARE * (1. - keep * keep)
    out += 1.
    np.sqrt(out, out=out)
    np.divide(gain, out, out=out)
    out *= x
    return out


def _shoulder(x, gain, keep):
    """`_curve` for the same gain in all channels, without its change of hue. Alone it would turn skin yellow (red
    reaches the shoulder first): the brightest channel is taken from it, and the others lie below that one as they do
    in the photo, only closer. Seen on six portraits, skin became pale that way: half of what is lost comes back, less
    and less toward white."""
    out = _curve(x, gain, keep)
    high, top = channel_max(x), channel_max(out)
    closer = (top - channel_min(out)) / np.maximum(high - channel_min(x), 1e-6)
    closer += (VIVID * (1. - np.minimum(top, 1.) ** 2)) * (top / np.maximum(high, 1e-6) - closer)
    np.subtract(x, high[..., None], out=out)
    out *= closer[..., None]
    out += top[..., None]
    return out


def fields(scene, optics, frame_shape, *, live=False):
    """The light of the lamps of `optics` on `scene`. `live`: fewer rays, for a frame while a control is dragged."""
    lights = tuple(light for light in optics.studio_lights if light.active)[:MAX_STUDIO_LIGHTS]
    keep = 2. ** (-AMBIENT_STOPS * optics.light_ambient)
    relief = scene.work.surface(scene) if scene.depth is not None else None
    if relief is None and any(light.needs_depth for light in lights):
        raise ValueError('Studio lighting needs a depth map for this edit')
    if scene.subject is None and any(light.scope in ('subject', 'background') for light in lights):
        raise ValueError('Studio lighting scope needs a subject matte')
    grid = relief.shape if relief is not None else shaft_grid(frame_shape)
    scoped = any(light.scope in ('subject', 'background') for light in lights)
    edges = scene.work.edges(scene) if relief is not None and scene.guide is not None and any(
        light.needs_depth for light in lights) else None
    fine = edges.shape if edges is not None else grid
    if scoped and edges is None:
        fine = tuple(max(1, round(n * min(1., FINE_SIDE / max(scene.subject.shape)))) for n in scene.subject.shape)
    lay = edges.lay if edges is not None else (lambda p: p if fine == grid else cv2.resize(p, fine[::-1]))
    colours = {light: _lamp_color(light.temperature, light.color) for light in lights}
    neutral = all(colour[0] == colour[1] == colour[2] for colour in colours.values())
    matte = inner = None
    if scoped:
        matte = np.clip(cv2.resize(scene.subject, fine[::-1], interpolation=cv2.INTER_LINEAR), 0., 1.)
        inner = cv2.resize(scene.subject, grid[::-1], interpolation=cv2.INTER_AREA)

    def together(lamps, gain):
        for light in lamps:
            plane = scene.work.light(scene, relief, light, grid, live)
            if light.scope in ('near', 'far'):
                plane = plane * (relief.zone if light.scope == 'near' else 1. - relief.zone)
            elif light.scope != 'all':
                # The light is carried on over the outline and cut there by the matte at its own resolution.
                plane = _filled(plane, inner > .9 if light.scope == 'subject' else inner < .1)
            plane = lay(plane)
            if light.scope in ('subject', 'background'):
                plane = plane * (matte if light.scope == 'subject' else 1. - matte)
            for channel, part in zip(gain, colours[light]):
                channel += plane * (GAIN * light.strength * float(part))
        return gain

    gain = np.zeros((1 if neutral else 3, *fine), np.float32)
    moving = [light for light in lights if not scene.work.knows(light, grid)] if live and len(lights) > 2 else ()
    if len(moving) == 1:
        rest = tuple(light for light in lights if light not in moving)
        still = scene.work.still
        if still is None or still[0] != (rest, gain.shape):
            still = scene.work.still = (rest, gain.shape), together(rest, gain.copy())
        np.add(gain, still[1], out=gain)
        lights = moving
    elif not live:
        scene.work.still = None
    together(lights, gain)
    np.clip(gain, 0., GAIN_LIMIT, out=gain)
    return Rig(gain, keep)
