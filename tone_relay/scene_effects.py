"""場景特效 (3.2): petals, snow, sparks or rain in the scene of a photo. Everything is made by the program, no picture is used.

    edit        `EffectEdit`, in `Optics.scene_effects`: what falls, how much of it, how large, which way
    where       `on_photo`: a `Scene`, found once per photo on the frame that preview, 100 % view and export share (light_scene.py):
                how near each place is, where the faces are, what the lens is focused on
    the pixels  `Plan.lay(frame)`: any size of the photo, in rows

Each piece has its place, its distance, its size and its turn from the edit's seed and its own number alone (`pieces`), in
fractions of the photo: the same in every size of it, on every computer. More of them adds some; none of those that are there moves.
A piece is seen where it is nearer than what the photo shows there. The far ones are small, pale and behind the person, the near
ones large and out of focus in front.

Where it is laid (docs/studio/SCENE-EFFECTS-3.2.md): after the retouch, the noise reduction, another sky, the beams and the lens
blur, before the lamps, the colours, the glow and the film. So sparks glow and take the look of the photo, and what the
networks find comes from the photo without them. All of it in linear light."""
from dataclasses import dataclass, replace
from math import ceil, cos, sin
from random import SystemRandom
from threading import Lock

import cv2
import numpy as np
from PIL import Image

from . import ai_masks, depth, sky
from .color import as_float, linear_to_srgb, smoothstep, srgb_to_linear, to_u16

KINDS = ('petals', 'snow', 'sparks', 'rain')
COLOURS = {'petals': '#f6bccd', 'snow': '#ffffff', 'sparks': '#ff8a2b', 'rain': '#e3ebf4'}
WORK = sky.WORK
STRIP = 192                 # rows worked on at once
LOOKING = '分析照片的遠近…'
# The most pieces on a square photo; the longer the shorter side the more there are.
MOST = {'petals': 1100, 'snow': 3200, 'sparks': 2000, 'rain': 3000}
# What a kind begins with, and goes back to: (amount, size, angle, motion, focus)
STARTS = {'petals': (.5, 1., 25., .25, .5), 'snow': (.5, 1., 12., .2, .5), 'sparks': (.5, 1., 15., .5, .4), 'rain': (.5, 1., 8., .6, .4)}
_LUMA = np.array([.2126, .7152, .0722], np.float32)


@dataclass(frozen=True)
class EffectEdit:
    kind: str = ''              # one of KINDS; '': nothing
    amount: float = .5          # 0 .. 1
    size: float = 1.            # .3 .. 3
    angle: float = 0.           # degrees from straight down (sparks: from straight up) towards the right of the finished picture
    motion: float = .2          # 0 .. 1: how far a piece moves while the shutter is open
    focus: float = .5           # 0 .. 1: how much what is not at the distance of the subject is out of focus
    colour: str = ''            # '#rrggbb'; '': the kind's own
    seed: int = 1
    face: bool = True           # nothing in front of a face
    view: tuple = ()            # how the finished picture is turned (`facing`). Never in a record: it follows from the geometry

    @property
    def active(self):
        return bool(self.kind) and self.amount > 0


LIMITS = {'amount': (0., 1.), 'size': (.3, 3.), 'angle': (-90., 90.), 'motion': (0., 1.), 'focus': (0., 1.)}
SEEDS = 999_999


class EffectError(ValueError):
    """The effect cannot be drawn; the text says why, for the user."""


def start(kind):
    return EffectEdit(kind, *STARTS[kind]) if kind in KINDS else EffectEdit()


def another_seed():
    return SystemRandom().randint(1, SEEDS)


def on_another(optics, target):
    """`optics` pasted onto a photo whose own were `target`: with an arrangement of its own. The same petals at the same places on
    every photo of a series would look like a frame laid over them."""
    if not optics.scene_effects.active:
        return optics
    seed = target.scene_effects.seed if target.scene_effects.active else another_seed()
    return replace(optics, scene_effects=replace(optics.scene_effects, seed=seed))


def decode(data):
    """A stored edit, every value made safe."""
    if not isinstance(data, dict) or data.get('kind') not in KINDS:
        return EffectEdit()
    values = {}
    for name, (low, high) in LIMITS.items():
        value = data.get(name, getattr(EffectEdit, name))
        if isinstance(value, (int, float)) and not isinstance(value, bool) and np.isfinite(value):
            values[name] = float(min(max(value, low), high))
    seed, colour = data.get('seed'), data.get('colour')
    if isinstance(colour, str) and len(colour) == 7 and colour[0] == '#' and all(c in '0123456789abcdef' for c in colour[1:].lower()):
        values['colour'] = colour.lower()
    if isinstance(seed, int) and not isinstance(seed, bool):
        values['seed'] = min(max(seed, 1), SEEDS)
    return EffectEdit(data['kind'], face=data.get('face') is not False, **values)


def encode(edit):
    return {name: getattr(edit, name) for name in ('kind', *LIMITS, 'colour', 'seed', 'face')}


def facing(optics, geometry):
    """`optics` whose new sky stands upright and whose snow falls down in the finished picture (sky.facing)."""
    optics = sky.facing(optics, geometry)
    if not optics.scene_effects.active:
        return optics if not optics.scene_effects.view else replace(optics, scene_effects=replace(optics.scene_effects, view=()))
    view = sky.turned(geometry)
    return optics if optics.scene_effects.view == view else replace(optics, scene_effects=replace(optics.scene_effects, view=view))


# --- the pieces -----------------------------------------------------------------------------------------------------------------

def _random(seed, kind, count, columns):
    """count x columns numbers in 0 .. 1 (splitmix64): the same on every computer and with every version of numpy, and the
    first rows the same whatever the count."""
    with np.errstate(over='ignore'):
        start_at = np.uint64(seed) * np.uint64(0xD1342543DE82EF95) + np.uint64(kind + 1) * np.uint64(0x2545F4914F6CDD1D)
        z = start_at + np.arange(1, count * columns + 1, dtype=np.uint64) * np.uint64(0x9E3779B97F4A7C15)
        z = (z ^ (z >> np.uint64(30))) * np.uint64(0xBF58476D1CE4E5B9)
        z = (z ^ (z >> np.uint64(27))) * np.uint64(0x94D049BB133111EB)
        z ^= z >> np.uint64(31)
    return ((z >> np.uint64(11)).astype(np.float64) / 2. ** 53).reshape(count, columns)


@dataclass(frozen=True)
class Pieces:
    """What is in the photo, far ones first. x, y: fractions of the frame; lengths: fractions of its long side."""
    x: np.ndarray
    y: np.ndarray
    near: np.ndarray            # 0: as far as the farthest, 1: as the nearest things of the photo, more: in front of all
    radius: np.ndarray          # of the piece itself (petals: half its length)
    blur: np.ndarray            # radius of the circle a point becomes
    trail: np.ndarray           # how long the streak is
    along: np.ndarray           # n x 2: the way it moves, on the frame
    alpha: np.ndarray
    bend: np.ndarray            # of the trail
    turn: np.ndarray            # 0 .. 1
    form: np.ndarray            # 0 .. 1

    def __len__(self):
        return len(self.x)


def pieces(edit, shape, focus=.6, how='depth'):
    """The `Pieces` of an edit on a photo of the proportions `shape`. `focus`: how near what is in focus is."""
    h, w = shape
    side = max(h, w)
    count = round(MOST[edit.kind] * edit.amount ** 1.4 * (w * h) / side ** 2)
    r = _random(edit.seed, KINDS.index(edit.kind), count, 10)
    margin = .05
    x, y = ((-margin + (1 + 2 * margin) * r[:, i]) for i in (0, 1))
    # Far more far ones than near ones, as in any space seen from one corner of it; a few right before the lens.
    skew, front = {'petals': (1.5, .05), 'snow': (2.2, .030), 'sparks': (2.3, .015), 'rain': (1.6, .02)}[edit.kind]
    near = 1.25 * r[:, 2] ** skew
    near = np.where(r[:, 3] < front, 1.3 + .6 * r[:, 2], near)
    if how == 'subject':            # only what is behind and what is before the person is known: most of it behind
        near = np.where(near < 1, .5 * near, near)
    elif how == 'none':
        near = np.maximum(near, .05)
    scale = edit.size * (.22 + near) ** 1.25
    spread = r[:, 4]                # of the pieces themselves: not all are of one size
    out = near - focus
    blur = edit.focus * .016 * np.where(out > 0, 1.5 * np.maximum(out, 0) ** 1.3, .45 * np.maximum(-out, 0) ** 1.3) * (.6 + .4 * edit.size)
    turn = np.deg2rad(edit.angle) + np.deg2rad({'petals': 34., 'snow': 11., 'sparks': 32., 'rain': 2.2}[edit.kind]) * 2 * (r[:, 5] - .5)
    down = -1. if edit.kind == 'sparks' else 1.
    way = np.stack((np.sin(turn), down * np.cos(turn)), 1)
    if edit.view:                   # (from the finished picture back to the frame)
        way = way @ np.array(edit.view).reshape(2, 2)
    faint = .35 + .65 * smoothstep(0., .65, near)
    bend = np.zeros(count)
    if edit.kind == 'petals':
        radius = .0080 * scale * (.7 + .6 * spread)
        blur = blur * .8
        trail = edit.motion * .018 * scale * (.4 + r[:, 6])
        alpha = .97 * faint ** .5
    elif edit.kind == 'snow':
        radius = .0014 * scale * (.5 + 1.1 * spread ** 2.5)
        trail = edit.motion * .013 * scale * (.4 + 1.2 * r[:, 6])
        alpha = .95 * faint
    elif edit.kind == 'sparks':
        radius = .00062 * scale * (.7 + 1.3 * spread ** 3)
        trail = (.0015 + edit.motion * .06 * (.08 + r[:, 6] ** 2.5 * 1.5)) * scale
        alpha = (.6 + .8 * r[:, 7]) * faint ** .5
        bend = (r[:, 8] - .5) * .8
        blur = blur * .32
    else:
        radius = .00036 * scale * (.8 + .5 * spread)
        trail = (.014 + edit.motion * .11) * (.7 + .6 * r[:, 6]) * (.25 + near) * edit.size ** .5
        alpha = (.20 + .22 * r[:, 7]) * faint
        blur = blur * .22
    order = np.argsort(near, kind='stable')
    return Pieces(*(np.asarray(v)[order] for v in (x, y, near, radius, blur, trail, way, alpha, bend, r[:, 8], r[:, 9])))


# --- a petal --------------------------------------------------------------------------------------------------------------------

_FORMS = 28                 # petals, each turned and curled another way
_PETAL = 64                 # px of a petal's length
_petals, _petals_lock = [], Lock()


def _petal(form):
    """(alpha, light, how near the base) of a curled petal turned in space: _PETAL px, premultiplied, float32."""
    r = _random(7, 99, _FORMS, 8)[form]
    fine, room = 4, 1.12
    u, v = np.meshgrid(np.linspace(0, 1, 18), np.linspace(-1, 1, 13), indexing='ij')
    width = .41 * np.sin(np.pi * np.clip(.04 + .86 * u, 0, 1) ** 1.35) ** .75
    end = 1 - .13 * np.exp(-(v / .20) ** 2) - .07 * v * v          # (the notch at its tip)
    cup, curl = .30 + .5 * r[0], -.25 + 1.1 * r[1]
    x, y = u * end - .5, v * width
    z = cup * y * y * 1.6 + curl * (u - .35) ** 2 * .55 + .05 * np.sin(5 * u + 6 * r[2]) * v
    points = np.stack((x, y, z), -1) - np.array((0, 0, z.mean()))
    tilt, roll = (2 * r[3] - 1) * 1.15, (2 * r[4] - 1) * 1.25
    points = points @ np.array(((cos(tilt), 0, -sin(tilt)), (0, 1, 0), (sin(tilt), 0, cos(tilt))))
    points = points @ np.array(((1, 0, 0), (0, cos(roll), -sin(roll)), (0, sin(roll), cos(roll))))
    across, along = points[1:, 1:] - points[:-1, :-1], points[1:, :-1] - points[:-1, 1:]
    normal = np.cross(across, along)
    normal /= np.maximum(np.linalg.norm(normal, axis=-1, keepdims=True), 1e-9)
    towards = np.abs(normal[..., 2])                # a thin leaf: light comes through as well
    shade = .62 + .38 * towards - .10 * (normal[..., 1] * np.sign(normal[..., 2]) < 0)
    size = _PETAL * fine
    canvas = np.zeros((size, size, 3), np.float32)
    flat = np.int32(np.round((points[..., :2] / room + .5) * size * 16))
    depth_of = points[..., 2]
    mean = (depth_of[1:, 1:] + depth_of[:-1, :-1]) / 2
    base = np.clip(1.15 - 1.5 * (u[1:, 1:] + u[:-1, :-1]) / 2, 0, 1)
    for index in np.argsort(mean, axis=None):
        i, j = np.unravel_index(index, mean.shape)
        corners = np.array((flat[i, j], flat[i + 1, j], flat[i + 1, j + 1], flat[i, j + 1]))
        cv2.fillConvexPoly(canvas, corners, (1., float(shade[i, j]), float(base[i, j])), shift=4)
    canvas[..., 1:] *= canvas[..., :1]
    return cv2.resize(canvas, (_PETAL, _PETAL), interpolation=cv2.INTER_AREA)


def _petal_forms():
    with _petals_lock:
        if not _petals:
            _petals.extend(_petal(form) for form in range(_FORMS))
        return _petals


def _disc(radius):
    """The circle a point becomes out of focus, a little brighter at its rim."""
    n = int(ceil(radius))
    y, x = np.mgrid[-n:n + 1, -n:n + 1].astype(np.float32)
    far = np.hypot(x, y)
    disc = np.clip(radius + .5 - far, 0, 1) * (.85 + .15 * (far / max(radius, 1e-3)) ** 4)
    return disc / disc.sum()


def _streak(length, way):
    """The line a point becomes while it moves."""
    n = int(ceil(length / 2)) + 1
    y, x = np.mgrid[-n:n + 1, -n:n + 1].astype(np.float32)
    along, across = np.abs(x * way[0] + y * way[1]), np.abs(x * way[1] - y * way[0])
    line = np.clip(length / 2 + .5 - along, 0, 1) * np.clip(1 - across, 0, 1)
    return line / line.sum()


def _sprite(form, radius, blur, trail, way):
    """(picture, px of it for the petal's length): the petal out of focus and moving, as it lies in `_petal` (`way`: its movement
    there). Made at a size of its own, whatever the size of the photo; the softer, the smaller: with kernels of up to 9 px OpenCV
    takes a hundredth of the time."""
    petal = _petal_forms()[form]
    length = min(_PETAL, 6 * radius / max(blur, 1e-9), 12 * radius / max(trail, 1e-9), 140 * radius / (radius + blur + trail / 2))
    size = _PETAL if length > .75 * _PETAL else max(4, round(length))
    scale = size / (2 * radius)
    room = int(ceil(blur * scale + trail * scale / 2)) + 1
    picture = petal if size == _PETAL else cv2.resize(petal, (size, size), interpolation=cv2.INTER_AREA)
    picture = cv2.copyMakeBorder(picture, room, room, room, room, cv2.BORDER_CONSTANT)
    if trail * scale > .5:
        picture = cv2.filter2D(picture, -1, _streak(trail * scale, way), borderType=cv2.BORDER_CONSTANT)
    if blur * scale > .3:
        picture = cv2.filter2D(picture, -1, _disc(blur * scale), borderType=cv2.BORDER_CONSTANT)
    return picture, float(size)


def _halves(pictures, level):
    """The picture of a petal and its halves down to `level`, as a tuple of its own: the strips of a frame are worked on by several
    threads, and a level added to one list by two of them would shift those after it."""
    found = list(pictures)
    while len(found) <= level:
        last = found[-1]
        size = (last.shape[0] + 1) // 2
        more = 2 * size - last.shape[0]
        found.append(cv2.resize(cv2.copyMakeBorder(last, 0, more, 0, more, cv2.BORDER_CONSTANT), (size, size), interpolation=cv2.INTER_AREA))
    return tuple(found)


# --- where things are in the photo ----------------------------------------------------------------------------------------------

class Scene:
    """How near each place of a photo is, its faces and what is in focus."""

    def __init__(self, shape, near=None, how='none', focus=.6, faces=()):
        self.shape, self.how, self.focus, self.faces = tuple(shape), how, focus, tuple(faces)
        self.near = None if near is None else sky._plane(near)      # 0 far .. 1 near
        self.fitted = None                                          # the same for frames of one small size (a drag)

    def rows(self, shape, y, stop):
        """Rows y..stop of `near` for a frame of `shape`, or None."""
        if self.near is None:
            return None
        if shape[0] * shape[1] > Plan.LAYER:
            return sky._rows(self.near, shape, y, stop, None)
        fitted = self.fitted
        if fitted is None or fitted.shape != tuple(shape):
            fitted = self.fitted = np.concatenate([sky._rows(self.near, shape, a, min(shape[0], a + STRIP), None)
                                                   for a in range(0, shape[0], STRIP)])
        return fitted[y:stop]


def look(image):
    """The `Scene` of a picture (uint16 RGB). With the depth model; without it from the outline of the subject; without that
    everything lies in front."""
    from .retouch import detect_faces
    h, w = image.shape[:2]
    try:
        matte = ai_masks._refine_edges(image, ai_masks._u2net(image, 'subject')).astype(np.float32)
    except Exception as error:                  # noqa: BLE001 - the effect works without it
        ai_masks._LOG.warning('Subject for the scene effects unavailable: %s', error)
        matte = None
    side = max(h, w)
    faces = [((x + fw / 2) * w / side, (y + fh / 2) * h / side, .58 * fw * w / side, .66 * fh * h / side)
             for x, y, fw, fh in (np.asarray(face[:4], float) for face in detect_faces(image))]
    if not depth.ready():
        return Scene((h, w), matte, 'none' if matte is None else 'subject', .75 if matte is not None else .6, faces)
    near = np.array(depth.depth_map(image, gpu=False)[0], np.float32)       # (CPU: the file must be what the window shows)
    near = cv2.resize(near, (w, h), interpolation=cv2.INTER_LINEAR)
    focus = .6
    if matte is not None:
        if matte.shape != (h, w):
            matte = cv2.resize(matte, (w, h), interpolation=cv2.INTER_LINEAR)
        inside, outside = matte > .95, matte < .05
        if .004 < inside.mean() < .9:
            focus = float(np.clip(np.median(near[inside]), .3, .95))
            # The depth is soft at the outline of a person, the matte is not: on each side of it the depth of that side.
            unit = side / WORK
            spread = lambda where: sky._spread(near[..., None].repeat(3, -1), where.astype(np.float32),      # noqa: E731
                                               ((6 * unit, 1.), (25 * unit, 1e-2)))[..., 0]
            rim = cv2.GaussianBlur(((matte > .03) & (matte < .97)).astype(np.float32), (0, 0), 5 * unit)
            rim = smoothstep(.02, .20, rim)
            near = near * (1 - rim) + (spread(inside) * matte + spread(outside) * (1 - matte)) * rim
    elif faces:
        focus = float(np.clip(np.median([near[min(h - 1, int(y * side)), min(w - 1, int(x * side))] for x, y, *_ in faces]), .3, .95))
    return Scene((h, w), near, 'depth', focus, faces)


def on_photo(frame, portrait, strokes, analysis, *, strict=True, progress=None, made=None, own=None):
    """The `Scene` of a photo, kept with it; the arguments as for `sky.on_photo`."""
    name = '_effects depth' if depth.ready() else '_effects'
    if own is not None:
        if name not in own:
            from .imaging import resize_photo
            own[name] = look(resize_photo(made, WORK))
        return own[name]
    from . import light_scene
    return light_scene.found(frame, name, look, portrait, strokes, analysis, strict=strict, progress=progress, made=made, said=LOOKING)


# --- the pixels -----------------------------------------------------------------------------------------------------------------

def _hex(colour):
    return srgb_to_linear(np.array([int(colour[i:i + 2], 16) / 255 for i in (1, 3, 5)], np.float32))


class Light:
    """The light of a photo on what floats in it: what it is like around each place."""

    def __init__(self, frame):
        h, w = frame.shape[:2]
        size = max(8, round(64 * w / max(h, w))), max(8, round(64 * h / max(h, w)))
        small = srgb_to_linear(as_float(cv2.resize(frame, size, interpolation=cv2.INTER_AREA)))
        around = cv2.GaussianBlur(small, (0, 0), 5, borderType=cv2.BORDER_REPLICATE)
        bright = small @ _LUMA
        whole = small[bright >= np.quantile(bright, .6)].mean(0)
        self.map = np.float32(.55 * around + .45 * whole)
        self.air = cv2.GaussianBlur(small, (0, 0), 8, borderType=cv2.BORDER_REPLICATE)

    def at(self, x, y):
        """n x 3: the light on something white at these places."""
        h, w = self.map.shape[:2]
        found = cv2.remap(self.map, np.float32(x * w - .5)[None], np.float32(y * h - .5)[None], cv2.INTER_LINEAR,
                          borderMode=cv2.BORDER_REPLICATE)[0]
        lum = np.maximum(found @ _LUMA, 1e-4)[:, None]
        hue = np.clip(found / lum, 0, 3)
        hue = 1 + .55 * (hue - 1)                                # (white things look whiter than the light on them)
        strength = np.minimum(2.5 * lum ** .8, .97)
        return np.float32(np.minimum(hue * strength, 1.))


class Plan:
    """The effect of one photo with one edit, for whichever frames of it are drawn (the preview, a drag, the 100 % view, the
    file). What is in it is worked out once; `lay` keeps what it made."""
    KEEP = 3                        # frames
    LAYER = 4_500_000               # px: up to here what is laid over the photo is kept as well (16 bytes a pixel)

    def __init__(self, scene, edit, frames=None):
        self.scene, self.edit = scene, edit
        self.frames = sky._Frames() if frames is None else frames
        self.pieces = pieces(edit, scene.shape, scene.focus, scene.how) if edit.active else None
        self.sprites, self.layer = {}, None

    def of(self, edit):
        """The same photo with other settings."""
        return self if edit == self.edit else Plan(self.scene, edit, self.frames)

    def lay(self, frame, progress=None):
        """The frame (uint16 RGB) with the effect; not to be written into."""
        if self.pieces is None or not len(self.pieces):
            return frame
        held = self.frames.of(frame)
        if held.edit == self.edit:
            return held.result
        result = self._lay(frame, progress)
        result.flags.writeable = False
        held.result, held.edit = result, self.edit
        return result

    def _lay(self, frame, progress):
        h, w = shape = frame.shape[:2]
        light = Light(frame)
        small = h * w <= self.LAYER
        kept = self.layer
        if small and (kept is None or kept[0] != shape or np.abs(kept[1] - light.map).max() > 1e-3):
            kept = None
        painter = Painter(self, shape, light) if kept is None else None
        out = np.empty_like(frame)
        layers = []
        tiles = range(0, h, STRIP)

        def strip(y):
            stop = min(h, y + STRIP)
            through, added = painter.rows(y, stop) if kept is None else (kept[2][y:stop], kept[3][y:stop])
            rows, there = out[y:stop], (through != 1) | (added[..., 0] + added[..., 1] + added[..., 2] > 0)
            rows[:] = frame[y:stop]                             # (the rest keeps its very pixels)
            if there.mean() > .5:                               # (rain: its haze is nearly everywhere)
                laid = to_u16(linear_to_srgb(np.minimum(srgb_to_linear(as_float(rows)) * through[..., None] + added, 1.)))
                rows[:] = laid if there.all() else np.where(there[..., None], laid, rows)
            else:
                found = np.nonzero(there)
                light = srgb_to_linear(as_float(rows[found])) * through[found][:, None] + added[found]
                rows[found] = to_u16(linear_to_srgb(np.minimum(light, 1.)))
            return (through, added) if small and kept is None else None

        from concurrent.futures import ThreadPoolExecutor
        import os
        with ThreadPoolExecutor(max_workers=min(4, os.cpu_count() or 1)) as pool:
            for done, layer in enumerate(pool.map(strip, tiles), 1):
                layers.append(layer)
                if progress and not small:
                    progress(done, len(tiles))
        if small and kept is None:
            self.layer = shape, light.map, *(np.concatenate(part) for part in zip(*layers))
        return out


def plan(frame, edit, portrait, strokes, analysis, *, strict=True, progress=None, made=None, own=None):
    """The `Plan` of a photo; the arguments as for `on_photo`."""
    return Plan(on_photo(frame, portrait, strokes, analysis, strict=strict, progress=progress, made=made, own=own), edit)


class Painter:
    """The pieces of a plan on a frame of one size, in rows: (how much of the photo is seen through them, the light they add)."""

    def __init__(self, plan, shape, light):
        self.plan, self.shape, self.light = plan, shape, light
        edit, scene, p = plan.edit, plan.scene, plan.pieces
        h, w = shape
        side = self.side = max(h, w)
        self.colour = _hex(edit.colour or COLOURS[edit.kind])
        self.lit = light.at(p.x, p.y)
        self.cx, self.cy = p.x * w - .5, p.y * h - .5
        # px; what is thinner than a pixel is drawn as wide as one, and paler
        radius, blur, trail = p.radius * side, p.blur * side, p.trail * side
        reach = np.maximum(radius + blur, .7)
        self.radius = reach
        self.edge = {'snow': .75, 'sparks': .5}.get(edit.kind, .4) * radius + {'snow': .38, 'sparks': .55}.get(edit.kind, .75) * blur + .5
        if edit.kind == 'petals':
            half = (p.radius * 1.5 + p.blur) * side + trail / 2 + 3
            self.half = np.stack((half, half), 1)
            alpha = p.alpha
        else:
            self.half_width = (reach + self.edge) * (1.35 if edit.kind == 'snow' else 1.) + np.abs(p.bend) * trail / 4 + 1
            self.half = np.abs(p.along) * (trail / 2)[:, None] + self.half_width[:, None]
            across = np.minimum((np.maximum(radius, 1e-3) / reach), 1)
            # (out of focus and moving, the same light lies on more pixels: a little less thin than it would be)
            spread = across ** {'sparks': 1.6, 'rain': 1.}.get(edit.kind, 1.35)
            alpha = p.alpha * spread * (1. if edit.kind == 'rain' else (2 * reach / (2 * reach + .55 * trail)) ** (.35 if edit.kind == 'sparks' else .7))
        self.tint = self.colour * (np.minimum(1.45 * self.lit + .02, 1.) if edit.kind == 'rain' else self.lit)
        self.trail, self.alpha = trail, alpha * self._beside_faces()
        self.top, self.end = self.cy - self.half[:, 1], self.cy + self.half[:, 1]
        self.haze = .34 * edit.amount if edit.kind == 'rain' else 0.

    def _beside_faces(self):
        """1, or towards 0 for a piece that would lie on a face."""
        edit, scene, p = self.plan.edit, self.plan.scene, self.plan.pieces
        kept = np.ones(len(p))
        if not edit.face:
            return kept
        h, w = self.shape
        x, y = p.x * w / self.side, p.y * h / self.side
        size = p.radius + p.blur + (p.trail / 2 if edit.kind in ('petals', 'snow') else 0)
        for fx, fy, rx, ry in scene.faces:
            far = np.hypot((x - fx) / (rx + size), (y - fy) / (ry + size))
            kept *= smoothstep(.92, 1.12, far)
        return kept

    def _face_rows(self, y, stop):
        """For streaks, that are longer than a face: how much of them is seen at each pixel."""
        scene, (h, w) = self.plan.scene, self.shape
        if not self.plan.edit.face or not scene.faces or self.plan.edit.kind not in ('rain', 'sparks'):
            return None
        kept = np.ones((stop - y, w), np.float32)
        ys, xs = (np.arange(y, stop, dtype=np.float32) + .5) / self.side, (np.arange(w, dtype=np.float32) + .5) / self.side
        for fx, fy, rx, ry in scene.faces:
            if abs(ys - fy).min() < 1.3 * ry:
                kept *= smoothstep(.95, 1.3, np.hypot((xs[None] - fx) / rx, (ys[:, None] - fy) / ry))
        return kept

    def rows(self, y, stop):
        h, w = self.shape
        near = self.plan.scene.rows(self.shape, y, stop)
        through = np.ones((stop - y, w), np.float32)
        added = np.zeros((stop - y, w, 3), np.float32)
        if self.haze:
            veil = self.haze * (1. if near is None else (1 - np.clip(near, 0, 1)) ** 1.4)
            air = cv2.warpAffine(self.light.air, np.float64(((self.light.air.shape[1] / w, 0, .5 * self.light.air.shape[1] / w - .5),
                                                             (0, self.light.air.shape[0] / h, (y + .5) * self.light.air.shape[0] / h - .5))),
                                 (w, stop - y), flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP, borderMode=cv2.BORDER_REPLICATE)
            through -= veil
            added += air * np.float32(1.06) * np.expand_dims(np.broadcast_to(np.float32(veil), through.shape), -1)
        face = self._face_rows(y, stop)
        found = np.nonzero((self.top < stop) & (self.end >= y) & (self.alpha > 1e-3))[0]
        if self.plan.edit.kind != 'petals':
            if len(found):
                self._strokes(found, y, stop, near, face, through, added)
            return through, added
        for index in found:
            self._petal(index, y, stop, near, through, added)
        return through, added

    def _seen(self, index, near):
        """How much of a piece is seen where the photo is as near as `near`."""
        own = self.plan.pieces.near[index]
        if self.plan.scene.how == 'subject':
            return 1. if own >= 1 else 1 - near
        return smoothstep(-.05, .03, own - near)

    def _over(self, at, alpha, colour, through, added):
        """Lay a piece over what is there."""
        rest = 1 - alpha
        through[at] *= rest
        added[at] = added[at] * rest[..., None] + colour * alpha[..., None]

    def _petal(self, index, y, stop, near, through, added):
        p, w = self.plan.pieces, self.shape[1]
        cx, cy, half = self.cx[index], self.cy[index], self.half[index, 0]
        x0, x1 = max(0, int(cx - half)), min(w, int(ceil(cx + half)) + 1)
        y0, y1 = max(y, int(cy - half)), min(stop, int(ceil(cy + half)) + 1)
        if x0 >= x1 or y0 >= y1:
            return
        sprite = self.plan.sprites.get(index)
        if sprite is None:
            c, d = cos(2 * np.pi * p.turn[index]), sin(2 * np.pi * p.turn[index])
            ax, ay = p.along[index]
            picture, length = _sprite(int(p.form[index] * _FORMS), p.radius[index], p.blur[index], p.trail[index],
                                      (c * ax + d * ay, c * ay - d * ax))
            sprite = self.plan.sprites[index] = (picture,), length
        # (a picture of about the size it is drawn at: a warp alone would alias)
        pictures, length = sprite
        level, scale = 0, length / (2 * p.radius[index] * self.side)
        rest = pictures[0].shape[0]
        while scale > 1.6 and rest >= 8:
            level, scale, rest = level + 1, scale / 2, (rest + 1) // 2
        if len(pictures) <= level:
            pictures = _halves(pictures, level)
            self.plan.sprites[index] = pictures, length
        picture = pictures[level]
        middle = (pictures[0].shape[0] / 2) / 2 ** level - .5
        c, d = scale * cos(2 * np.pi * p.turn[index]), scale * sin(2 * np.pi * p.turn[index])
        move = np.float64(((c, d, middle + (x0 - cx) * c + (y0 - cy) * d), (-d, c, middle - (x0 - cx) * d + (y0 - cy) * c)))
        drawn = cv2.warpAffine(picture, move, (x1 - x0, y1 - y0), flags=(cv2.INTER_CUBIC if scale < .5 else cv2.INTER_LINEAR) | cv2.WARP_INVERSE_MAP)
        at = slice(y0 - y, y1 - y), slice(x0, x1)
        whole = np.maximum(drawn[..., 0], 1e-4)
        alpha = np.clip(drawn[..., 0], 0., 1.) * np.float32(self.alpha[index])
        if near is not None:
            alpha = alpha * self._seen(index, near[at])
        shade, base = drawn[..., 1] / whole, drawn[..., 2] / whole
        lit = self.lit[index]
        colour = (1 - (1 - self.colour) * (.62 + .75 * base[..., None])) * (shade[..., None] * lit)
        self._over(at, np.float32(alpha), np.float32(np.maximum(colour, 0)), through, added)

    PIXELS = 400_000            # of strokes worked on at once

    def _strokes(self, found, y, stop, near, face, through, added):
        """Snow, sparks or drops: the pixels round the way each takes, all in one go. (Where they overlap their light is mixed
        whatever the order: they have nearly one colour.)"""
        p, w = self.plan.pieces, self.shape[1]
        wide = self.half_width[found]
        dx, dy = p.along[found].T
        top = np.maximum(np.floor(self.top[found]).astype(int), y)
        rows = np.minimum(np.ceil(self.end[found]).astype(int) + 1, stop) - top
        # Of each row of a piece the part that its line and its two ends leave.
        k = np.repeat(np.arange(len(found)), rows)
        row = np.arange(len(k)) - np.repeat(np.cumsum(rows) - rows, rows) + top[k]
        cx, half = self.cx[found], self.half[found, 0]
        steep = np.maximum(np.abs(dy), 1e-3)
        lean = np.where(np.abs(dy) > 1e-3, dx / np.where(np.abs(dy) > 1e-3, dy, 1), 0)
        middle, beside = (row - self.cy[found][k]) * lean[k], np.where(np.abs(dy) > 1e-3, wide / steep, np.inf)[k]
        first = np.maximum(np.floor(cx[k] + np.maximum(middle - beside, -half[k])), 0).astype(int)
        last = np.minimum(np.ceil(cx[k] + np.minimum(middle + beside, half[k])) + 1, w).astype(int)
        size = np.maximum(last - first, 0)
        ends = np.cumsum(size)
        cuts = [0, *np.nonzero(np.diff(ends // self.PIXELS))[0] + 1, len(size)]
        whole = np.zeros((4 if self.plan.edit.kind != 'sparks' else 3, (stop - y) * w), np.float32)
        for a, b in zip(cuts[:-1], cuts[1:]):
            n = size[a:b]
            if not n.sum():
                continue
            of = np.repeat(np.arange(a, b), n)
            col = np.arange(len(of)) - np.repeat(np.cumsum(n) - n, n) + first[of]
            self._stroke_pixels(found[k[of]], row[of], col, y, near, face, whole)
        if self.plan.edit.kind == 'sparks':                     # (they give light of their own and hide nothing)
            added += whole.T.reshape(added.shape)
            return
        some = np.nonzero(whole[3])[0]
        density, seen, light = whole[3][some], through.reshape(-1), added.reshape(-1, 3)
        rest = np.exp(density)
        seen[some] *= rest
        light[some] = light[some] * rest[:, None] + (whole[:3, some] * ((1 - rest) / np.maximum(-density, 1e-9))).T

    def _stroke_pixels(self, i, row, col, y, near, face, whole):
        """Add what pieces `i` are at the pixels (row, col) to `whole`: colour x optical density, minus the density; or light."""
        p, kind, w = self.plan.pieces, self.plan.edit.kind, self.shape[1]
        ox, oy = np.float32(col - self.cx[i]), np.float32(row - self.cy[i])
        take = lambda values: np.float32(values)[i]                                             # noqa: E731
        dx, dy, trail, radius, edge = take(p.along[:, 0]), take(p.along[:, 1]), take(self.trail), take(self.radius), take(self.edge)
        s, t = ox * dx + oy * dy, oy * dx - ox * dy
        half = trail / 2
        if p.bend.any():
            t -= take(p.bend) / np.maximum(trail, 1e-3) * (s * s - half * half / 3)
        over = np.maximum(np.abs(s) - half, 0)
        far = np.sqrt(over * over + t * t)
        if kind == 'snow':
            # A soft clump, longer where it moved; when it is large and in focus one sees that it is not round.
            clump = np.nonzero((radius > 3) & (take(p.blur) < take(p.radius)))[0]
            if len(clump):
                turn = np.float32(6.28 * p.turn)[i[clump]]
                a, b, sc, tc = np.cos(turn), np.sin(turn), s[clump], t[clump]
                u, v = sc * a + tc * b, tc * a - sc * b
                square = u * u + v * v + 1.
                far[clump] *= 1 + .16 * np.float32(p.form)[i[clump]] * (u * u - v * v) / square + .10 * u * (u * u - 3 * v * v) / square ** 1.5
            alpha = 1 - smoothstep(-1, 1, (far - radius) / edge)
        else:
            # 0: where it was, 1: where it is now
            place = np.clip(s / np.maximum(trail + (1.4 * radius if kind == 'sparks' else 0), 1e-3) + .5, 0, 1)
            if kind == 'sparks':                # (thin where it was; one that is out of focus is as wide everywhere)
                body = radius - .65 * (1 - place) * take(p.radius * self.side)
                alpha = (1 - smoothstep(-1, 1, (far - body) / edge)) * (.06 + .94 * place ** 2)
            else:
                alpha = (1 - smoothstep(-1, 1, (far - radius) / edge)) * smoothstep(0, .25, place) * smoothstep(0, .12, 1 - place)
        there = (row - y) * w + col
        if near is not None:
            own, held = take(p.near), near.ravel()[there]
            alpha *= np.where(own >= 1, 1, 1 - held) if self.plan.scene.how == 'subject' else smoothstep(-.05, .03, own - held)
        if face is not None:
            alpha *= face.ravel()[there]
        alpha *= take(self.alpha)
        count = whole.shape[1]
        if kind == 'sparks':                    # hot in the middle, its colour at the rim
            heat = np.minimum(alpha, 1.5)
            for c in range(3):
                whole[c] += np.bincount(there, heat * (2.4 * self.colour[c] + 3. * (1., .74, .38)[c] * heat ** 4), count)
            return
        density = -np.log1p(-np.minimum(alpha, .995))
        for c in range(3):
            whole[c] += np.bincount(there, density * np.float32(self.tint[:, c])[i], count)
        whole[3] -= np.bincount(there, density, count)
