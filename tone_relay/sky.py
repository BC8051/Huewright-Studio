"""換天空 (3.2): another sky in place of the photo's own, and the foreground brought a little towards its light.

    edit        `SkyEdit`, in `Optics.sky`: which sky (sky_store.py keeps the pictures) and how it lies on the photo
    where       `on_photo`: an `Area`, found once per photo on the frame that preview, 100 % view and export share
    the pixels  `Area.lay(frame, picture, edit)`: any size of the photo, in rows

How a pixel at the edge is made. Half of a hair and half of the old sky is one pixel, old = share x sky + rest. Fading
the new sky in over it (feathering) leaves the old sky's light in the hair: the white fringe. Here the share is measured
from the pixel's own colour, on the line between the sky beside it and the foreground beside it; the old sky is taken out
with that share, what is left is the hair's own light, and the new sky comes in with the same share. All of it in linear light.

Where the order matters (docs/studio/SKY-3.2.md): after the retouch and the noise reduction, before everything else. So
beams, lens blur, glow, masks, the colours and the film see the new sky. What the networks find (masks, depth, people) is
found on the photo with the sky it was taken with: a selection does not move when the sky does."""
from dataclasses import dataclass, replace
from math import cos, radians, sin
from threading import Lock
from weakref import ref

import cv2
import numpy as np
from PIL import Image

from . import ai_masks, scene
from .color import as_float, exposure_luminance, linear_to_srgb, smoothstep, srgb_to_linear, to_u16

WORK = 1560                 # px of the long side on which the sky is found (light_scene.SIDE)
LEAST = .004                # of the frame: with less sky than this there is none to change
LOW, HIGH = .10, .90        # where the outline of the selection begins and is full
ROOM = 1.15                 # the sky is a little larger than it has to be, so that it can be moved
STRIP = 192                 # rows worked on at once
LOOKING = '尋找天空…'
NO_MODEL = '換天空需要場景模型 EoMT Small。請在模型庫下載。'
NO_SKY = '這張照片找不到天空，所以沒有換。'
_LUMA = np.array([.2126, .7152, .0722], np.float32)


@dataclass(frozen=True)
class SkyEdit:
    photo: str = ''             # the sky picture: SHA-256 of its file, the name sky_store keeps it under. '': the photo's own sky
    name: str = ''              # that file's name, for the panel and for messages
    horizon: float = 1.         # the height at which the sky ends on that picture, as a fraction of it (land below is hidden)
    height: float = 0.          # -1 .. 1: down .. up
    across: float = 0.          # -1 .. 1: left .. right
    zoom: float = 1.            # 1 .. 3
    mirrored: bool = False
    light: float = 0.           # stops
    edge: float = 0.            # -1 .. 1: the sky ends earlier .. reaches further into the foreground
    follow: float = .5          # how far the foreground follows the light of the new sky
    view: tuple = ()            # how the finished picture is turned (`facing`). Never in a record: it follows from the geometry

    @property
    def active(self):
        return bool(self.photo)


LIMITS = {'horizon': (.05, 1.), 'height': (-1., 1.), 'across': (-1., 1.), 'zoom': (1., 3.), 'light': (-2., 2.),
          'edge': (-1., 1.), 'follow': (0., 1.)}


class SkyError(ValueError):
    """The sky cannot be changed; the text says why, for the user."""


def decode(data):
    """A stored edit, every value made safe."""
    if not isinstance(data, dict) or not isinstance(data.get('photo'), str):
        return SkyEdit()
    photo = data['photo'].lower()
    if len(photo) != 64 or any(c not in '0123456789abcdef' for c in photo):
        return SkyEdit()
    values = {}
    for name, (low, high) in LIMITS.items():
        value = data.get(name, getattr(SkyEdit, name))
        if isinstance(value, (int, float)) and not isinstance(value, bool) and np.isfinite(value):
            values[name] = float(min(max(value, low), high))
    name = data.get('name')
    return SkyEdit(photo, name[:200] if isinstance(name, str) else '', mirrored=data.get('mirrored') is True, **values)


def encode(edit):
    return {item: getattr(edit, item) for item in ('photo', 'name', 'mirrored', *LIMITS)}


def facing(optics, geometry):
    """`optics` whose sky stands upright in the finished picture: quarter turns, the mirror and the straightening of the photo
    are made after everything here, and would turn the sky with it."""
    if not optics.sky.active or (geometry.turns == 0 and not geometry.flip and not geometry.angle + geometry.rotate):
        return optics if not optics.sky.view else replace(optics, sky=replace(optics.sky, view=()))
    turn = radians(90 * geometry.turns + geometry.angle + geometry.rotate)
    side = -1. if geometry.flip else 1.
    # (right, down) of the finished picture for a step to the right and one down on the frame: the mirror, then the turn
    view = (side * cos(turn), -sin(turn), side * sin(turn), cos(turn))
    view = tuple(round(value, 6) + 0. for value in view)
    return optics if optics.sky.view == view else replace(optics, sky=replace(optics.sky, view=view))


# --- where the sky is -------------------------------------------------------------------------------------------------------

def _spread(values, weight, sigmas):
    """At each place the mean of `values` where `weight` is, near ones counting most; far away, all of them."""
    total = np.full(weight.shape, 1e-6, np.float32)
    whole = (values * weight[..., None]).sum((0, 1)) / max(float(weight.sum()), 1e-6)
    result = np.broadcast_to(whole.astype(np.float32) * np.float32(1e-6), values.shape).copy()
    h, w = weight.shape
    for sigma, share in sigmas:
        step = max(1, int(sigma / 3))
        size = max(1, round(w / step)), max(1, round(h / step))
        part = cv2.resize(np.dstack((values * weight[..., None], weight)), size, interpolation=cv2.INTER_AREA) if step > 1 \
            else np.dstack((values * weight[..., None], weight))
        part = cv2.GaussianBlur(part, (0, 0), sigmaX=sigma * size[0] / w, sigmaY=sigma * size[1] / h)
        if step > 1:
            part = cv2.resize(part, (w, h), interpolation=cv2.INTER_LINEAR)
        result += share * part[..., :3]
        total += share * part[..., 3]
    return result / total[..., None]


def _plane(values):
    return Image.fromarray(np.ascontiguousarray(values, np.float32))


def _rows(plane, shape, y, stop, cols):
    """Rows y..stop of a kept plane for a frame of `shape` (as imaging.scale_map, which cannot be imported here)."""
    step = plane.height / shape[0]
    if (plane.height, plane.width) == tuple(shape):
        rows = np.asarray(plane)[y:stop]
    else:
        rows = np.asarray(plane.resize((shape[1], stop - y), Image.Resampling.BILINEAR,
                                       box=(0, step * y, plane.width, min(plane.height, step * stop))))
    return rows if cols is None else rows[:, cols]


def _project(linear, sky, front):
    """The share of the sky in each pixel: its place on the line from the foreground beside it to the sky beside it. And how
    far that is to be believed: a pixel that lies beside the line is no mixture of those two (a red trunk among grey twigs)."""
    line = sky - front
    share = ((linear - front) * line).sum(-1) / np.maximum((line * line).sum(-1), 1e-5)
    off = np.linalg.norm(linear - front - np.clip(share, 0, 1)[..., None] * line, axis=-1) / (np.linalg.norm(linear, axis=-1) + .06)
    share = np.clip((share - .03) / .88, 0., 1.)
    # What is left of the pixel cannot be darker than black: with more sky than this it would be.
    most = np.min((linear + .004) / np.maximum(sky, .02), axis=-1)
    return np.minimum(share, np.clip(most, 0., 1.)), 1 - smoothstep(.10, .28, off)


class Area:
    """The sky of one photo, for a frame of any size of it."""

    def __init__(self, image, matte, through=None):
        """`image`: the photo at WORK (uint16 RGB); `matte`: the network's selection of the sky, of any size; `through`: how far
        each place is something the sky shows through (trees, fences), of any size."""
        h, w = image.shape[:2]
        self.shape = h, w
        colours = as_float(image)
        linear = srgb_to_linear(colours)
        coarse = cv2.resize(matte, (w, h), interpolation=cv2.INTER_LINEAR) if matte.shape != (h, w) else matte
        side = max(h, w)
        unit = side / WORK
        self.share = float((coarse > .5).mean())
        disc = lambda r: cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * max(1, round(r * unit)) + 1,) * 2)     # noqa: E731
        far = lambda mask: cv2.distanceTransform(mask.astype(np.uint8), cv2.DIST_L2, 5) / unit                    # noqa: E731
        gray = cv2.cvtColor(colours, cv2.COLOR_RGB2GRAY)
        # Lines in front of the sky that the network's cells are too coarse for: twigs, wires, hair in the wind. A line is
        # what a closing (dark on a bright sky) or an opening (bright on a dark one) takes away.
        kernel = disc(7)
        dark = cv2.morphologyEx(gray, cv2.MORPH_CLOSE, kernel) - gray
        pale = gray - cv2.morphologyEx(gray, cv2.MORPH_OPEN, kernel)
        inner = cv2.erode((coarse > .96).astype(np.uint8), disc(3), borderValue=1) > 0
        grain = float(np.quantile(dark[inner], .75)) if inner.any() else 0.
        clear = inner & (dark < .03 + 2 * grain) & (pale < .06 + 2 * grain)
        old = _spread(linear, clear.astype(np.float32), ((2 * unit, 1.), (5 * unit, .15), (18 * unit, 5e-3), (90 * unit, 5e-5)))
        alike = np.abs(colours - linear_to_srgb(old)).max(-1) < .05 + grain

        # Sky that the selection left with the foreground (its cells are 10 px wide): a rim beside the edge, gaps between the
        # hair. It has the sky's own colour and is narrow. A white dress has that colour too, but it is broad: there the
        # selection's edge is all there is.
        ground = (coarse < .5).astype(np.float32)
        beside = (ground > 0) & alike
        away = far(ground)
        wide = cv2.morphologyEx(beside.astype(np.uint8), cv2.MORPH_OPEN, disc(16))
        much = cv2.GaussianBlur(beside.astype(np.float32), (0, 0), 25 * unit) / np.maximum(cv2.GaussianBlur(ground, (0, 0), 25 * unit), .02)
        narrow = beside & ~(cv2.dilate(wide, disc(8)) > 0)
        rim = narrow & (away <= 24 + 60 * (1 - smoothstep(.25, .50, much)))
        rim = cv2.morphologyEx(rim.astype(np.uint8), cv2.MORPH_OPEN, disc(1)) > 0
        _, pieces = cv2.connectedComponents((rim | (coarse >= .5)).astype(np.uint8), connectivity=4)
        whole = np.unique(pieces[coarse >= .5])
        rim &= np.isin(pieces, whole[whole > 0])
        # Trees the sky is seen through: where the network says so, the plant reaches into the sky, and sky is seen in it all
        # around the place. (Bushes on the ground are plants as well, and grey ones lie on the line from a pale sky to the dark.)
        leafy = np.zeros((h, w), np.float32) if through is None else smoothstep(.45, .7, cv2.resize(through, (w, h), interpolation=cv2.INTER_LINEAR))
        _, pieces = cv2.connectedComponents((leafy > .3).astype(np.uint8), connectivity=4)
        whole = np.unique(pieces[(coarse >= .5) & (leafy > .3)])
        leafy = leafy * np.isin(pieces, whole[whole > 0])
        seen = cv2.GaussianBlur(((coarse >= .5) | alike).astype(np.float32), (0, 0), 16 * unit)
        leafy = (leafy * smoothstep(.03, .12, seen) * (1 - smoothstep(160, 260, away))).astype(np.float32)
        rim |= narrow & (leafy > .5)                            # (between leaves it need not hang together with the rest)
        coarse = np.maximum(coarse, cv2.GaussianBlur(rim.astype(np.float32), (0, 0), .8 * unit))

        # The foreground beside each place: what is solid there, and among twigs, where nothing is, the colour of the pixel
        # nearby that is least like the sky.
        outer = (cv2.erode((coarse < .04).astype(np.uint8), disc(3), borderValue=1) > 0) & ~alike
        solid = outer.astype(np.float32)
        near = _spread(linear, solid, ((5 * unit, 1.), (18 * unit, .05), (90 * unit, 3e-4)))
        # (what is solid there is not to be told among twigs, where every pixel has some sky in it)
        gap = lambda v: np.abs(linear_to_srgb(v) - linear_to_srgb(old)).max(-1)                   # noqa: E731
        part = max(1, w // 4), max(1, h // 4)                   # (of 28 px around: a faint twig is of the wood beside it)
        low, high = (cv2.resize(op(cv2.resize(op(linear, disc(2)), part, interpolation=cv2.INTER_NEAREST), disc(7)), (w, h),
                                interpolation=cv2.INTER_LINEAR) for op in (cv2.erode, cv2.dilate))
        least = np.where((gap(low) >= gap(high))[..., None], low, high)
        # (a twig is narrower than a pixel or two: its darkest pixel still has some of the sky in it)
        least = np.clip(old + 1.4 * (cv2.GaussianBlur(least, (0, 0), 4 * unit) - old), 0., 1.)
        least += .7 * ((least @ _LUMA)[..., None] - least)
        held = cv2.GaussianBlur(solid, (0, 0), 9 * unit)
        mixed = leafy * narrow + .4 * leafy * ground * smoothstep(.05, .13, np.maximum(dark, pale))
        mixed = cv2.GaussianBlur(mixed.astype(np.float32), (0, 0), 14 * unit) / np.maximum(cv2.GaussianBlur(ground, (0, 0), 14 * unit), .02)
        held = (held / (held + .06) * (1 - smoothstep(.03, .15, mixed)))[..., None]
        near = near * held + least * (1 - held)
        # A trunk or a thick branch is broader and calmer than leaves with sky between them: it has its own colour, however
        # pale, and is no mixture of sky and shade.
        if leafy.any():
            smooth = cv2.GaussianBlur(gray, (0, 0), 3.5 * unit)
            rough = np.sqrt(np.maximum(cv2.GaussianBlur(gray * gray, (0, 0), 3.5 * unit) - smooth * smooth, 0))
            like_sky = cv2.GaussianBlur(_project(linear, old, near)[0], (0, 0), 2.5 * unit)
            sky_seen = cv2.GaussianBlur((np.abs(colours - linear_to_srgb(old)).max(-1) < .10 + grain).astype(np.float32), (0, 0), 4 * unit)
            body = ((coarse < .5) & (like_sky < .7) & (sky_seen < .04) & (rough < .12 + grain)).astype(np.uint8)    # (no sky in it)
            body = cv2.morphologyEx(cv2.morphologyEx(body, cv2.MORPH_CLOSE, disc(3)), cv2.MORPH_OPEN, disc(6))
            _, pieces, boxes, _ = cv2.connectedComponentsWithStats(cv2.morphologyEx(body, cv2.MORPH_CLOSE, disc(9)))
            # (calm spots in a haze of twigs are small, 80 px at most, and pale; a pale trunk is far longer)
            pale_one = np.bincount(pieces.ravel(), (like_sky * body).ravel()) > .15 * np.bincount(pieces.ravel(), body.ravel())
            long = np.hypot(boxes[:, 2], boxes[:, 3]) > np.where(pale_one, 120, 45) * unit
            long[0] = False
            body = cv2.morphologyEx(body * long[pieces].astype(np.uint8), cv2.MORPH_CLOSE, disc(16))      # (over its knots)
            body = (body * ((coarse < .5) & (like_sky < .75) & (sky_seen < .04))).astype(np.float32)
            wood = _spread(linear, body, ((4 * unit, 1.), (12 * unit, .02)))
            at = (smoothstep(.08, .35, cv2.GaussianBlur(body, (0, 0), 5 * unit)) * smoothstep(0., .1, leafy))[..., None]
            near = near * (1 - at) + wood * at
        # The brightest the foreground gets nearby: what is left of a pixel when its sky is out is not brighter.
        most = cv2.dilate(np.where(outer[..., None], linear, 0), disc(9))
        most = np.maximum(cv2.GaussianBlur(most, (0, 0), 4 * unit) * held, near) * 1.15 + .01
        told = smoothstep(.07, .22, gap(near))                  # (where the two look alike the colour says nothing)
        share, _ = _project(linear, old, near)
        # (more than the noise of this sky, and more than its stars)
        stars = float(np.quantile(pale[inner], .9)) if inner.any() else 0.
        lines = (np.maximum(smoothstep(.05 + 2 * grain, .13 + 2 * grain, dark), smoothstep(.10 + 2 * stars, .22 + 2 * stars, pale))
                 * smoothstep(.10, .35, 1 - share))
        lines = cv2.dilate((lines * (coarse > .5)).astype(np.float32), disc(2))
        # A twig hangs together with the tree, a wire comes from the edge of the photo. Birds and the edges of clouds do
        # not: they go with the old sky.
        front = cv2.dilate((coarse < .5).astype(np.uint8), disc(3)) > 0
        count, pieces, boxes, _ = cv2.connectedComponentsWithStats(((lines > .25) | front).astype(np.uint8))
        kept = np.zeros(count, bool)
        kept[np.unique(pieces[front])] = True
        x, y, bw, bh = boxes[:, 0], boxes[:, 1], boxes[:, 2], boxes[:, 3]
        kept |= ((x == 0) | (y == 0) | (x + bw == w) | (y + bh == h)) & (np.hypot(bw, bh) > .08 * side)
        kept[0] = False
        lines *= kept[pieces]
        away, within = far(coarse < .5), far(coarse >= .5)
        # Into the foreground: a little way everywhere. Where the foreground itself has the colour of this sky (a white
        # collar, a pale wall) the way is shorter, or the sky would eat into it.
        inside = cv2.erode((coarse < .04).astype(np.uint8), disc(3), borderValue=1).astype(np.float32)
        same = _spread(np.repeat((share > .6).astype(np.float32)[..., None], 3, -1), inside,
                       ((14 * unit, 1.), (60 * unit, 1e-3)))[..., 0]
        # (among leaves it is the sky itself that is seen everywhere: there the colour decides, as far as the tree goes)
        reach = 5 + 17 * (1 - smoothstep(.04, .20, same) * (1 - leafy))
        band = np.where(coarse >= .5, 1 - smoothstep(5, 12, within), np.maximum(1 - smoothstep(.55 * reach, reach, away), leafy))
        trust = np.maximum(band, lines) * told
        from .match_region import _Guide
        guide = _Guide(image)
        self.guided = tuple(map(_plane, guide.planes(np.clip(coarse, 0., 1.).astype(np.float32))))
        # Far from any edge the selection is all or nothing, whatever the colour there.
        self.sure = _plane(np.where(within > 22, 1., np.where(away > 22, -1., 0.)))
        self.trust = _plane(trust)
        self.solid = _plane(smoothstep(0., .1, leafy) * (1 - lines) * (coarse < .5))    # a tree, not its twigs: the wood has colours of its own
        half = max(1, w // 2), max(1, h // 2)                   # (smooth as they are: a quarter of the memory)
        self.old, self.near, self.most = (tuple(map(_plane, cv2.split(cv2.resize(part.astype(np.float32), half, interpolation=cv2.INTER_AREA))))
                                          for part in (old, near, most))
        size = max(1, round(w * 256 / side)), max(1, round(h * 256 / side))
        small = cv2.resize(np.clip(coarse, 0, 1).astype(np.float32), size, interpolation=cv2.INTER_AREA)
        self.small = small                                      # where the sky is, coarsely: for the placing and the light
        self.light = (cv2.resize(linear, size, interpolation=cv2.INTER_AREA) * small[..., None]).sum((0, 1)) / max(small.sum(), 1e-6)

    @property
    def found(self):
        return self.share >= LEAST

    def rows(self, frame, y, stop, shape=None, cols=None):
        """(share of the sky, linear light of the rest) of rows y..stop. `frame`: those rows (sRGB); `cols`: a slice, when
        they are only those columns of a frame of `shape`."""
        shape = frame.shape[:2] if shape is None else shape
        take = lambda plane: _rows(plane, shape, y, stop, cols)                                     # noqa: E731
        colours = as_float(frame)
        linear = srgb_to_linear(colours)
        a, b, c, d = map(take, self.guided)
        share = smoothstep(LOW, HIGH, a * colours[..., 0] + b * colours[..., 1] + c * colours[..., 2] + d)
        sure = take(self.sure)
        share = np.where(sure > .5, 1., np.where(sure < -.5, 0., share)).astype(np.float32)
        trust = take(self.trust)
        rest = np.zeros_like(linear)
        rest[share <= 0] = linear[share <= 0]
        at = (trust > .003) | (share > 0) & (share < 1)
        if at.any():
            own, old, near, most = linear[at], *(np.stack([take(plane)[at] for plane in planes], -1)
                                                 for planes in (self.old, self.near, self.most))
            mixed, believed = _project(own, old, near)
            t = trust[at] * (1 - (1 - believed) * take(self.solid)[at])
            mixed = share[at] * (1 - t) + mixed * t
            share[at] = mixed
            left = np.clip(own - mixed[..., None] * old, 0., None)
            # (as far as there was sky in it: a bright leaf with next to none keeps its light)
            left += smoothstep(0., .12, mixed)[..., None] * (np.minimum(left, (1 - mixed[..., None]) * most) - left)
            # (what is left of nearly pure sky is the small difference of two large numbers: its brightness is of use, its
            # colour is not)
            tint = (near + .01) / ((near @ _LUMA)[..., None] + .01)
            left += mixed[..., None] * ((left @ _LUMA)[..., None] * tint - left)
            rest[at] = np.where(mixed[..., None] <= 0, own, left)
        return share, rest


def _shifted(share, rest, edge, size):
    """The share with the edge moved outwards (> 0, over the foreground) or inwards, by up to 2.5 px of a 1560 px frame."""
    radius = max(1, round(2.5 * size / WORK * abs(edge)))
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * radius + 1,) * 2)
    moved = (cv2.dilate if edge > 0 else cv2.erode)(share, kernel)
    moved = share + (moved - share) * min(1., abs(edge) * 2)
    if edge > 0:
        rest = rest * ((1 - moved) / np.maximum(1 - share, 1e-3))[..., None]
    return moved, rest


# --- finding it ---------------------------------------------------------------------------------------------------------------

def look(image, known=None, progress=None):
    """The `Area` of a picture (uint16 RGB). Raises SkyError without the scene model."""
    if scene.model_file() is None:
        raise SkyError(NO_MODEL)
    known = {} if known is None else known
    mattes = ai_masks.resolve_ai_mattes(image, (_REQUEST,), known, progress=progress, gpu=False)
    if 'sky' not in mattes or 'sky' in mattes.get('_coarse', ()):
        raise SkyError(mattes.get('_failed', {}).get('sky') or ai_masks.SCENE_FAILED)
    from .imaging import resize_photo
    scores = known['_scene']
    through = np.minimum(scores[list(scene.SEE_THROUGH)].sum(0) + scene.share(scores, 'sky'), 1.).astype(np.float32)
    return Area(resize_photo(image, WORK), mattes['sky'], through)


@dataclass(frozen=True)
class _Request:
    kind: str = 'sky'


_REQUEST = _Request()


def on_photo(frame, portrait, strokes, analysis, *, strict=True, progress=None, made=None, known=None, own=None):
    """The sky of a photo: on the frame and with the retouching that decide where things are (light_scene.py), so that the
    preview, the 100 % view and the export have the same. `made`: the caller's own retouched frame, with `known`, the AI
    selections found on it. `own` (a dictionary): with 人像 V2, whose frame is not the shared one, the caller's frame is
    looked at instead and the answer kept there."""
    if own is not None:
        if '_sky' not in own:
            from .imaging import resize_photo
            own['_sky'] = look(resize_photo(made, WORK), progress=progress)
        return own['_sky']
    from . import light_scene
    return light_scene.found(frame, '_sky', lambda image: look(image, known if image is made else None, progress),
                             portrait, strokes, analysis, strict=strict, progress=progress, made=made, said=LOOKING)


# --- the new sky --------------------------------------------------------------------------------------------------------------

def _placing(area, picture, edit):
    """2 x 3: from the frame (in units of its long side, from its centre) to the sky picture's pixels."""
    h, w = area.shape
    side = max(h, w)
    view = np.array(edit.view or (1., 0., 0., 1.)).reshape(2, 2)
    corners = np.array(((-w, -h), (w, -h), (-w, h), (w, h))) / (2 * side) @ view.T
    left, right, top = corners[:, 0].min(), corners[:, 0].max(), corners[:, 1].min()
    # Where the sky ends towards the ground, as the finished picture stands.
    small = area.small
    ys, xs = np.nonzero(small > .5)
    if len(ys):
        n, m = small.shape
        at = np.stack(((xs + .5) / m - .5, (ys + .5) / n - .5), 1) * (w / side, h / side) @ view.T
        ground = float(np.quantile(at[:, 1], .99))
    else:
        ground = corners[:, 1].max()
    tall = max(ground - top, 1e-3)
    ph, pw = picture.shape[:2]
    scale = max((right - left) / pw, ROOM * tall / (edit.horizon * ph)) * edit.zoom         # frame units per picture pixel
    # The end of the sky lies on the end of the photo's sky. From there it goes down until its top is at the top of the
    # photo and up until its lower edge is where the photo's sky ends: never a gap.
    spare = ph * scale - tall
    below = min(max((1 - edit.horizon) * ph * scale, spare / 3), spare)                     # of the picture, under `ground`
    below += -edit.height * (spare - below) if edit.height < 0 else -edit.height * below
    start = ground + below - ph * scale
    wide = pw * scale - (right - left)
    begin = left - wide * (.5 - .5 * edit.across)
    move = np.column_stack((view / scale, (-begin / scale, -start / scale)))
    if edit.mirrored:
        move[0] = -move[0]
        move[0, 2] += pw
    return move


class Painter:
    """One sky picture laid on one photo: its rows for a frame of any size, and what it does to the foreground."""

    def __init__(self, area, picture, edit):
        self.area, self.picture, self.edit = area, picture, edit
        self.move = _placing(area, picture, edit)
        self.kept = {}
        small = area.small
        new = self.rows(small.shape, 0, small.shape[0])
        weight = small[..., None]
        self.gain = _following(area.light, (new * weight).sum((0, 1)) / max(small.sum(), 1e-6), edit.follow)

    def _source(self, fine):
        """The picture reduced to about the size it is drawn at (a warp alone would alias)."""
        level = 0
        while fine >= 2. * 2 ** level and min(self.picture.shape[:2]) >> (level + 1) >= 8:
            level += 1
        if level not in self.kept:
            source = self.picture if level == 0 else self._source(2. ** (level - 1) * 1.01)[0]
            self.kept[level] = source if level == 0 else cv2.resize(
                source, (max(1, source.shape[1] // 2), max(1, source.shape[0] // 2)), interpolation=cv2.INTER_AREA)
        return self.kept[level], level

    def rows(self, shape, y, stop, cols=None):
        """Rows y..stop of the new sky for a frame of `shape`, in linear light."""
        h, w = shape
        side = max(h, w)
        x0, x1 = (0, w) if cols is None else (cols.start, cols.stop)
        fine = float(np.sqrt(abs(np.linalg.det(self.move[:, :2])))) / side
        source, _ = self._source(fine)
        k = np.array((source.shape[1] / self.picture.shape[1], source.shape[0] / self.picture.shape[0]))
        turn = self.move[:, :2] / side * k[:, None]
        shift = (self.move[:, 2] + self.move[:, :2] @ ((x0 + .5 - w / 2) / side, (y + .5 - h / 2) / side)) * k - .5
        # Only the part of the picture that is drawn, in 16 bit: what lies between two of its 256 steps stays between them.
        corners = np.array(((0, 0), (x1 - x0, 0), (0, stop - y), (x1 - x0, stop - y))) @ turn.T + shift
        low = np.maximum(np.floor(corners.min(0)).astype(int) - 2, 0)
        high = np.minimum(np.ceil(corners.max(0)).astype(int) + 3, source.shape[1::-1])
        low = np.minimum(low, np.array(source.shape[1::-1]) - 1)
        high = np.maximum(high, low + 1)
        part = source[low[1]:high[1], low[0]:high[0]].astype(np.uint16) * np.uint16(257)
        rows = cv2.warpAffine(part, np.column_stack((turn, shift - low)), (x1 - x0, stop - y),
                              flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP, borderMode=cv2.BORDER_REPLICATE)
        linear = srgb_to_linear(as_float(rows))
        if self.edit.light:
            linear = _lit(linear, np.float32(2. ** self.edit.light))
        return linear

    def mix(self, share, rest, y, stop, shape, cols=None):
        """sRGB rows from what `Area.rows` gave. The foreground takes some of the new light with it."""
        if np.any(self.gain != 1):
            rest = _lit(rest, self.gain)
        if not share.any():
            return linear_to_srgb(rest)
        return linear_to_srgb(rest + share[..., None] * self.rows(shape, y, stop, cols))


def _lit(linear, gain):
    """Light times `gain` (one or three numbers), rolled off below white."""
    gain = np.asarray(gain, np.float32)
    if np.all(gain <= 1):
        return linear * gain
    result = linear * gain
    peak = result.max(-1)
    before = peak / gain.max()
    mapped = exposure_luminance(np.clip(before, 0, 1), gain.max())
    return result * np.divide(mapped, peak, out=np.ones_like(peak), where=peak > 1e-6)[..., None]


def _following(old, new, amount):
    """The factor on the foreground's three channels: part of the way from the light of the old sky to that of the new."""
    if amount <= 0:
        return np.ones(3, np.float32)
    old, new = np.maximum(old, .004), np.maximum(new, .004)
    brighter = float(np.log2((new @ _LUMA) / (old @ _LUMA)))
    colour = np.log2(new / (new @ _LUMA)) - np.log2(old / (old @ _LUMA))
    colour = np.clip(colour * .5, -.7, .7)
    stops = np.clip(brighter * .5, -1.6, .5) + colour - float(np.log2(np.exp2(colour) @ _LUMA))
    return np.exp2(stops * amount).astype(np.float32)


class Plan:
    """The new sky of one photo with one edit, for whichever frames of it are drawn (the preview, a drag, the 100 % view, the
    file). `lay` keeps what it made: a drag of another slider does not lay the sky again, and one of the sky's own sliders
    does not measure the edges again."""
    KEEP = 3                        # frames
    MEASURED = 4_500_000            # px: up to here the shares of a frame are kept as well (16 bytes a pixel)

    def __init__(self, area, picture, edit, frames=None):
        self.area, self.picture, self.edit = area, picture, edit
        self.frames = _Frames() if frames is None else frames

    def of(self, edit):
        """The same photo and sky picture with other settings; None when it is another picture."""
        if edit == self.edit:
            return self
        return Plan(self.area, self.picture, edit, self.frames) if edit.photo == self.edit.photo else None

    def lay(self, frame, progress=None):
        """The frame (uint16 RGB) with the new sky; the frame itself where the photo has none. Not to be written into."""
        if not self.area.found:
            return frame
        held = self.frames.of(frame)
        if held.edit == self.edit:
            return held.result
        if held.edit is not None and held.work is None and frame.shape[0] * frame.shape[1] <= self.MEASURED:
            held.work = Work(self.area, frame)
        result = lay(self.area, frame, self.picture, self.edit, work=held.work, progress=progress)
        result.flags.writeable = False
        held.result, held.edit = result, self.edit
        return result


class _Held:
    def __init__(self, frame):
        self.frame, self.work, self.result, self.edit = ref(frame), None, None, None


class _Frames:
    def __init__(self):
        self.items, self.lock = [], Lock()

    def of(self, frame):
        with self.lock:
            self.items = [item for item in self.items if item.frame() is not None]
            for index, item in enumerate(self.items):
                if item.frame() is frame:
                    self.items.insert(0, self.items.pop(index))
                    return item
            item = _Held(frame)
            self.items = [item, *self.items[:Plan.KEEP - 1]]
            return item


def plan(frame, edit, portrait, strokes, analysis, *, strict=True, progress=None, made=None, known=None, own=None):
    """The `Plan` of a photo; the arguments as for `on_photo`. Raises SkyError when the picture or the model is not there."""
    from . import sky_store
    picture = sky_store.load(edit)          # (first: without it nothing has to be looked for)
    return Plan(on_photo(frame, portrait, strokes, analysis, strict=strict, progress=progress, made=made, known=known, own=own),
                picture, edit)


class Work:
    """The shares of one frame, kept while only the sky is moved over it (a drag of a slider)."""

    def __init__(self, area, frame):
        self.area, self.frame = area, frame
        parts = [area.rows(frame[y:y + STRIP], y, min(len(frame), y + STRIP), frame.shape[:2]) for y in range(0, len(frame), STRIP)]
        self.share, self.rest = (np.concatenate([part[i] for part in parts]) for i in range(2))


def sky_progress(report):
    """`Plan.lay`'s progress for a reporter that takes a sentence (an export) or (stage, done, total) (the preview)."""
    return None if report is None else lambda done, total: report('換天空…') if done in (1, total) else None


def lay(area, frame, picture, edit, *, work=None, progress=None):
    """The photo (uint16 RGB, any size) with the new sky, uint16. `picture`: from sky_store.load."""
    painter = Painter(area, picture, edit)
    shape = frame.shape[:2]
    h = shape[0]
    out = np.empty_like(frame)
    plain = not np.any(painter.gain != 1)
    margin = int(np.ceil(2.5 * max(shape) / WORK * abs(edit.edge))) + 1 if edit.edge else 0

    def strip(y):
        stop = min(h, y + STRIP)
        start, end = max(0, y - margin), min(h, stop + margin)
        share, rest = ((work.share[start:end], work.rest[start:end]) if work is not None
                       else area.rows(frame[start:end], start, end, shape))
        if edit.edge:
            share, rest = _shifted(share, rest, edit.edge, max(shape))
        share, rest = share[y - start:stop - start], rest[y - start:stop - start]
        rows = to_u16(painter.mix(share, rest, y, stop, shape))
        if plain:                                               # (the foreground itself keeps its very pixels)
            rows = np.where((share <= 0)[..., None], frame[y:stop], rows)
        out[y:stop] = rows

    painter.rows(shape, 0, 1)                                   # (the reduced pictures are made once, not by every thread)
    tiles = range(0, h, STRIP)
    if shape[0] * shape[1] > 1_500_000:
        from concurrent.futures import ThreadPoolExecutor
        import os
        with ThreadPoolExecutor(max_workers=min(4, os.cpu_count() or 1)) as pool:
            for done, _ in enumerate(pool.map(strip, tiles), 1):
                if progress:
                    progress(done, len(tiles))
    else:
        for y in tiles:
            strip(y)
    return out
