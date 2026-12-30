"""The skin steps of `Retouch.method` 2 (3.3): blemishes, red eyes, local dodge and burn, the skin of small faces.

The steps of 3.0.1 stay in `retouch.py`; a photo with method 1 never comes here. What is found on a photo (spots,
red eyes, the skin of small faces) is found once on a frame of `WORK` px and kept in `Analysis.found`, so that the
preview, the 100 % view and the export retouch the same places."""
from dataclasses import replace
from math import ceil, floor
from threading import RLock

import cv2
import numpy as np

from .background import classical_fill
from .color import as_float, linear_to_srgb, smoothstep, srgb_to_linear, to_u16
from .imaging import LUMA, resize_photo
from .portrait_landmarks import EYE_OPENINGS, OUTER_LIP, _landmarker, _predict_mesh, _window, face_axes
from .portrait_segments import at_shape

WORK = 1560             # long side of the frame on which things are found and holes are filled: the editor's preview
_FINDING = RLock()      # a preview and an export may ask at once: the second waits for what the first finds


# --- between the working frame and the full size -----------------------------------------------------------------

def _reducing(first, last, start, stop, scale):
    """The area reduction of `resize_photo` along an axis: full-size pixels start..stop to working ones first..last."""
    edges, pixels = np.arange(first, last + 1) * scale, np.arange(start, stop)
    cover = np.clip(np.minimum(edges[1:, None], pixels + 1) - np.maximum(edges[:-1, None], pixels), 0, 1)
    return cover / cover.sum(axis=1, keepdims=True)


def _raising(start, stop, full, count):
    """(first working pixel, matrix) that takes working pixels to the full-size pixels start..stop of an axis.

    Plain interpolation is not the inverse of the area reduction `resize_photo` makes: a small spot loses up to a
    quarter of its height on the way back. The matrix undoes that loss, so reducing the result gives the working
    pixels again, and what the preview shows is what the export shows."""
    scale = full / count
    first = max(0, floor((start + .5) / scale - .5) - 5)
    last = min(count, floor((stop - .5) / scale - .5) + 7)
    size = last - first

    def interpolation(a, b):
        at = (np.arange(a, b, dtype=np.float64) + .5) / scale - .5
        low = np.floor(at).astype(int)
        rows, upper, at = np.zeros((b - a, size)), at - low, np.arange(b - a)
        np.add.at(rows, (at, np.clip(low - first, 0, size - 1)), 1 - upper)
        np.add.at(rows, (at, np.clip(low + 1 - first, 0, size - 1)), upper)
        return rows

    a, b = floor(first * scale), min(full, ceil(last * scale))
    reduced = _reducing(first, last, a, b, scale) @ interpolation(a, b)
    return first, (interpolation(start, stop) @ np.linalg.inv(reduced)).astype(np.float32)


def _raise(low, origin, count, box, shape):
    """Working pixels at the full-size pixels `box` = (x0, y0, x1, y1) of a photo of `shape`. `low` holds the part
    of the working frame (of `count` = height, width) that begins at `origin` = (x, y)."""
    x0, y0, x1, y1 = box
    left, across = _raising(x0, x1, shape[1], count[1])
    top, down = _raising(y0, y1, shape[0], count[0])
    left, top = left - origin[0], top - origin[1]
    return _both(down, as_float(low[top:top + down.shape[1], left:left + across.shape[1]]), across)


def _both(down, part, across):
    rows = np.tensordot(down, part, axes=(1, 0))
    return np.moveaxis(np.tensordot(rows, across, axes=(1, 1)), -1, 1)


# --- filling a hole with skin from beside it ----------------------------------------------------------------------

def _spread(values, weight):
    """`values` where `weight` is 1, smoothly continued to where it is 0 (coarser and coarser averages)."""
    h, w = weight.shape
    if weight.min() > 0 or max(h, w) <= 2:
        total = max(float(weight.sum()), 1e-6)
        mean = (values * weight[..., None]).sum(axis=(0, 1)) / total
        return np.where(weight[..., None] > 0, values, mean).astype(np.float32)
    half = ((w + 1) // 2, (h + 1) // 2)
    amount = cv2.resize(weight, half, interpolation=cv2.INTER_AREA)
    total = cv2.resize(values * weight[..., None], half, interpolation=cv2.INTER_AREA)
    coarse = _spread(total / np.maximum(amount, 1e-6)[..., None], np.minimum(1, amount * 4))
    raised = cv2.resize(coarse, (w, h), interpolation=cv2.INTER_LINEAR)
    return raised + (values - raised) * weight[..., None]


def _membrane(values, known, rounds):
    """The smooth surface through `values` where `known`: what a stretched skin over the hole would do."""
    surface = _spread(values, known.astype(np.float32))
    hole = ~known
    cross = np.array(((0, 1, 0), (1, 0, 1), (0, 1, 0)), np.float32) / 4
    for _ in range(rounds):
        surface[hole] = cv2.filter2D(surface, -1, cross, borderType=cv2.BORDER_REPLICATE)[hole]
    return surface


def _outside(points, radius, box):
    """Distance of the pixels of `box` to the line through `points`, less `radius`: negative under the stroke."""
    x0, y0, x1, y1 = box
    result = np.full((y1 - y0, x1 - x0), np.float32(1e6))
    reach = radius + 12.
    pairs = list(zip(points[:-1], points[1:])) or [(points[0], points[0])]
    for a, b in pairs:
        left, top = np.maximum(np.floor(np.minimum(a, b) - reach).astype(int), (x0, y0))
        right, bottom = np.minimum(np.ceil(np.maximum(a, b) + reach).astype(int) + 1, (x1, y1))
        if left >= right or top >= bottom:
            continue
        x = np.arange(left, right, dtype=np.float32)[None, :] - a[0]
        y = np.arange(top, bottom, dtype=np.float32)[:, None] - a[1]
        along = b - a
        length = float(along @ along)
        t = np.clip((x * along[0] + y * along[1]) / length, 0, 1) if length > 0 else np.float32(0)
        part = result[top - y0:bottom - y0, left - x0:right - x0]
        np.minimum(part, np.hypot(x - t * along[0], y - t * along[1]), out=part)
    return result - radius


def _thinned(mask, limit):
    ys, xs = np.nonzero(mask)
    step = max(1, len(ys) // limit)
    return ys[::step], xs[::step]


def _donor(low, box, outside, blocked=None):
    """How far (dx, dy) to go from the hole for skin (or wall, or cloth) that continues what surrounds it, or None.

    Compared is the ring around the hole with the ring around the donor, without their mean colour, which the
    membrane corrects; a donor that holds more structure than its ring (a mole, a strand of hair) is worse.
    `blocked`: other holes, which are neither surroundings nor donor."""
    h, w = low.shape[:2]
    x0, y0, x1, y1 = box
    ys, xs = np.nonzero(outside < 0)
    radius = -float(outside.min())
    around = (outside >= .5) & (outside < max(3., min(7., .6 * radius)))
    if blocked is not None:
        around &= ~blocked[y0:y1, x0:x1]
    ring_y, ring_x = _thinned(around, 400)
    if len(ring_y) < 12:
        return None
    in_y, in_x = _thinned(outside < 1, 500)
    ring_y, ring_x, in_y, in_x = ring_y + y0, ring_x + x0, in_y + y0, in_x + x0
    nearest = 2 * radius + 2.5
    farthest = max(5 * radius + 14, .5 * float(max(np.ptp(xs), np.ptp(ys))) + 3 * radius)
    distance = np.repeat(np.geomspace(nearest, farthest, 5), 16)
    angle = np.pi * (np.arange(80) % 16 + .5 * (np.arange(80) // 16 % 2)) / 8
    dx, dy = np.rint(distance * np.cos(angle)).astype(int), np.rint(distance * np.sin(angle)).astype(int)
    fits = ((ring_x.min() + dx >= 1) & (ring_y.min() + dy >= 1) & (ring_x.max() + dx < w - 1)
            & (ring_y.max() + dy < h - 1) & (in_x.min() + dx >= 0) & (in_y.min() + dy >= 0)
            & (in_x.max() + dx < w) & (in_y.max() + dy < h))
    dx, dy, distance = dx[fits, None], dy[fits, None], distance[fits]
    if not len(dx):
        return None
    to_y, to_x = in_y[None] + dy, in_x[None] + dx
    here = (to_y >= y0) & (to_y < y1) & (to_x >= x0) & (to_x < x1)
    own = here & (outside[np.clip(to_y - y0, 0, y1 - y0 - 1), np.clip(to_x - x0, 0, x1 - x0 - 1)] < 0)
    fits = ~own.any(axis=1)                                     # (else the donor would hold a part of the hole)
    if blocked is not None:
        fits &= blocked[to_y, to_x].mean(axis=1) <= .02
    if not fits.any():
        return None
    dx, dy, distance, to_y, to_x = dx[fits], dy[fits], distance[fits], to_y[fits], to_x[fits]
    ring = as_float(low[ring_y, ring_x])
    other = as_float(low[ring_y[None] + dy, ring_x[None] + dx])
    offset = np.median(ring[None] - other, axis=1, keepdims=True)
    mismatch = np.sqrt(np.mean((ring[None] - other - offset) ** 2, axis=(1, 2)))
    inside = as_float(low[to_y, to_x]) - np.median(other, axis=1, keepdims=True)
    structure = np.sqrt(np.mean(inside ** 2, axis=(1, 2)))
    structure -= np.sqrt(np.mean((ring - ring.mean(axis=0)) ** 2))
    cost = (mismatch + .35 * np.abs(offset).max(axis=(1, 2)) + .8 * np.maximum(structure, 0)
            + .0004 * distance / max(radius, 1.))
    best = int(np.argmin(cost))
    return (int(dx[best, 0]), int(dy[best, 0])) if mismatch[best] <= .16 else None


def _hole(stroke, w, h):
    """(box, distance outside the stroke, radius) of a stroke on the working frame; None where it misses it."""
    points = (np.asarray(stroke.points, np.float32).reshape(-1, 2) * (w - 1, h - 1)).astype(np.float32)
    radius = max(1.5, stroke.radius * min(w, h))
    margin = ceil(radius + max(8., min(14., radius)))
    x0, y0 = np.maximum(np.floor(points.min(axis=0)).astype(int) - margin, 0)
    x1, y1 = np.minimum(np.ceil(points.max(axis=0)).astype(int) + margin + 1, (w, h))
    if x0 >= x1 or y0 >= y1:
        return None
    box = int(x0), int(y0), int(x1), int(y1)
    outside = _outside(points, radius, box)
    return (box, outside, radius) if 0 < np.count_nonzero(outside < 0) < outside.size else None


class Healer:
    """Heals the strokes of one photo. The colour of a fill is worked out on a frame of `WORK` px whatever the size
    of the photo; the full size adds the finer texture of the same donor. (3.0.1 filled at each size anew: the
    export showed other spots than the preview, and smooth discs at 100 %.)"""

    def __init__(self, image):
        self.image = image
        self.low = None

    def changed(self):
        """Something else was painted on the photo."""
        self.low = None

    def frame(self):
        if self.low is None:
            reduced = resize_photo(self.image, WORK)
            self.low = self.image if reduced is self.image else as_float(reduced)
        return self.low

    def heal_all(self, strokes):
        """Strokes that belong together (found spots): none is filled from or towards one that is still to come."""
        if not strokes:
            return
        h, w = self.frame().shape[:2]
        last = np.full((h, w), -1, np.int32)
        holes = [_hole(stroke, w, h) for stroke in strokes]
        for index, hole in enumerate(holes):
            if hole is not None:
                x0, y0, x1, y1 = hole[0]
                last[y0:y1, x0:x1][hole[1] < 1] = index
        for index, (stroke, hole) in enumerate(zip(strokes, holes)):
            if hole is not None:
                self.heal(stroke, last > index, found=True)

    def heal(self, stroke, blocked=None, found=False):
        """`found`: a spot of `_with_donors`, whose `source` is where its skin comes from."""
        low, image = self.frame(), self.image
        h, w = low.shape[:2]
        hole = _hole(stroke, w, h)
        if hole is None:
            return
        box, outside, radius = hole
        x0, y0, x1, y1 = box
        hole = outside < 0
        known = ~hole if blocked is None else ~(hole | blocked[y0:y1, x0:x1])
        near = known & (outside < max(4., min(9., .8 * radius)))
        known = near if np.count_nonzero(near) >= 8 else known if np.count_nonzero(known) >= 8 else ~hole
        if found and stroke.source is not None:
            donor = tuple(round((to - at) * (size - 1))
                          for to, at, size in zip(stroke.source, stroke.points[0], (w, h)))
        else:
            donor = _donor(low, box, outside, blocked)
        rgb = as_float(low[y0:y1, x0:x1])
        if donor is None:
            fill = cv2.GaussianBlur(classical_fill(rgb, np.uint8(hole)), (0, 0), 1.2)      # (it ends in hard edges)
        else:
            rows, cols = (np.clip(np.arange(a, b) + shift, 0, size - 1)
                          for a, b, shift, size in ((y0, y1, donor[1], h), (x0, x1, donor[0], w)))
            fill = as_float(low[rows[:, None], cols[None, :]])
            weight = cv2.GaussianBlur(known.astype(np.float32), (0, 0), 1.5)[..., None]
            shift = cv2.GaussianBlur((rgb - fill) * known[..., None], (0, 0), 1.5) / np.maximum(weight, 1e-4)
            fill = fill + _membrane(shift, known, int(min(60, 6 + 2 * radius)))
        amount = smoothstep(0, max(1.6, min(9., radius * .36)), -outside) * stroke.strength
        # Two textures blended half and half are softer than either: the donor's grain goes in by its power, so a
        # blemish that is only partly taken out does not leave a smooth disc.
        grain = np.sqrt(amount * (2 - amount))
        fine = fill - cv2.GaussianBlur(fill, (0, 0), 1.2)
        delta = (fill - rgb) * amount[..., None] + fine * (grain - amount)[..., None]
        if low is image:
            image[y0:y1, x0:x1][hole] = to_u16(rgb + delta)[hole]
            return
        self._full_size(box, hole, amount, delta, donor)
        low[y0:y1, x0:x1] += delta

    def _full_size(self, box, hole, amount, delta, donor):
        """The change of the working frame on the full size; under it the fine texture of the donor for the old one."""
        image, low = self.image, self.low
        size = low.shape[:2]
        x0, y0, x1, y1 = box
        sx, sy = image.shape[1] / size[1], image.shape[0] / size[0]
        touched = cv2.dilate(np.uint8(hole), np.ones((3, 3), np.uint8))
        change = np.zeros((y1 - y0 + 16, x1 - x0 + 16, 4), np.float32)              # (room for the interpolation)
        change[8:-8, 8:-8, :3], change[8:-8, 8:-8, 3] = delta, amount
        ys, xs = np.nonzero(touched)
        left, top, right, bottom = xs.min(), ys.min(), xs.max() + 1, ys.max() + 1
        done = []
        for v in range(top, bottom, 128):
            for u in range(left, right, 128):
                u1, v1 = min(right, u + 128), min(bottom, v + 128)
                if not touched[v:v1, u:u1].any():
                    continue
                part = (round((x0 + u) * sx), round((y0 + v) * sy), round((x0 + u1) * sx), round((y0 + v1) * sy))
                # (whole working pixels, and some around, for what the texture adds up to on the working frame)
                cells = (max(0, x0 + u - 4), max(0, y0 + v - 4), min(size[1], x0 + u1 + 4), min(size[0], y0 + v1 + 4))
                wide = floor(cells[0] * sx), floor(cells[1] * sy), ceil(cells[2] * sx), ceil(cells[3] * sy)
                wide = wide[0], wide[1], min(image.shape[1], wide[2]), min(image.shape[0], wide[3])
                raised = _raise(change, (x0 - 8, y0 - 8), size, wide, image.shape)
                alpha = np.clip(raised[..., 3:], 0, 1)
                own, base = self._texture(wide)
                if donor is None:
                    around = own[alpha[..., 0] == 0]
                    spread = min(.03, 1.4826 * float(np.median(np.abs(around)))) if len(around) else 0.
                    other = np.random.default_rng(9137).normal(0, spread, (*own.shape[:2], 1)).astype(np.float32)
                else:
                    dx, dy = round(donor[0] * sx), round(donor[1] * sy)
                    other, there = self._texture((wide[0] + dx, wide[1] + dy, wide[2] + dx, wide[3] + dy))
                    # (the glints of the donor need room below white on this skin too)
                    other *= np.where(other > 0, np.clip((1 - base - raised[..., :3]) / np.maximum(1 - there, .02), 0, 1), 1)
                texture = np.sqrt(alpha * (2 - alpha)) * other - alpha * own
                rows = _reducing(cells[1], cells[3], wide[1], wide[3], sy).astype(np.float32)
                cols = _reducing(cells[0], cells[2], wide[0], wide[2], sx).astype(np.float32)

                def shown(plane):
                    """What `plane` adds up to on the working frame, back at the full size."""
                    mean = cv2.copyMakeBorder(_both(rows, plane, cols), 8, 8, 8, 8, cv2.BORDER_CONSTANT, value=(0, 0, 0))
                    return _raise(mean, (cells[0] - 8, cells[1] - 8), size, wide, image.shape)
                # Its mean over each working pixel is taken out: the preview does not show what it cannot know of.
                whole = own + base + raised[..., :3] + texture - shown(texture)
                for _ in range(4):                      # what white and black cut off goes to the pixels beside
                    cut = whole - np.clip(whole, 0, 1)
                    if np.abs(cut).max() < .002:
                        break
                    whole += shown(cut) - cut
                inner = np.s_[part[1] - wide[1]:part[3] - wide[1], part[0] - wide[0]:part[2] - wide[0]]
                target = image[part[1]:part[3], part[0]:part[2]]
                result = to_u16(whole[inner])
                rows = np.minimum(((np.arange(part[1], part[3]) + .5) / sy).astype(int) - y0, touched.shape[0] - 1)
                cols = np.minimum(((np.arange(part[0], part[2]) + .5) / sx).astype(int) - x0, touched.shape[1] - 1)
                inside = touched[rows[:, None], cols[None, :]] > 0
                done.append((target, inside, result[inside]))
        for target, inside, result in done:                     # (at the end: the parts read what is beside them)
            target[inside] = result

    def _texture(self, part):
        """(what the full size has beyond the working frame at `part`, the working frame there); 0 outside the photo."""
        image, low = self.image, self.low
        height, width = image.shape[:2]
        x0, y0, x1, y1 = part
        a, b, c, d = max(0, x0), max(0, y0), min(width, x1), min(height, y1)
        fine, base = np.zeros((y1 - y0, x1 - x0, 3), np.float32), np.zeros((y1 - y0, x1 - x0, 3), np.float32)
        if a < c and b < d:
            inner = np.s_[b - y0:d - y0, a - x0:c - x0]
            base[inner] = _raise(low, (0, 0), low.shape[:2], (a, b, c, d), image.shape)
            fine[inner] = as_float(image[b:d, a:c]) - base[inner]
        return fine, base


# --- blemishes ------------------------------------------------------------------------------------------------------

FACE_SIDE = 480         # a face is searched at this width at most: a spot of 1 % of it is still 5 px wide
LEAST = .11             # how much redder than its surroundings a spot is at least, in stops of red over green
SPOTS = 160             # in one photo at most, the clearest first
# Face Mesh points of what is no skin, beside the eyes and the lips: the eyebrows, the wings and base of the nose.
BROWS = ((70, 63, 105, 66, 107, 55, 65, 52, 53, 46), (300, 293, 334, 296, 336, 285, 295, 282, 283, 276))
NOSTRILS = ((98, 97, 2, 94, 141, 242, 240, 64), (327, 326, 2, 94, 370, 462, 460, 294))


def _mesh(frame, face):
    """The 478 contour points of a face in pixels of `frame`, or None where the model does not see one."""
    h, w = frame.shape[:2]
    if min(face[2] * w, face[3] * h) < 22:
        return None
    try:
        center, angle, side, _, _ = _window(face, w, h)
        points, score = _predict_mesh(frame, _landmarker(), center, angle, side)
    except (cv2.error, OSError):
        return None
    return points if score >= .85 else None


def _found(analysis, name, image, find):
    """What `find(frame, analysis)` finds on the photo, kept in the analysis under `name`. It is looked for again
    only when a larger frame is at hand (a drag on a small copy may be the first to ask)."""
    with _FINDING:
        side = min(WORK, max(image.shape[:2]))
        held = analysis.found.get(name)
        if held is None or held[0] < side:
            held = side, find(resize_photo(image, WORK), analysis)
            analysis.found[name] = held
        return held[1]


def _over(values, weight, sigma):
    """Gaussian mean of `values` over the pixels of `weight` only (a wide one on a reduced copy)."""
    h, w = weight.shape
    step = int(sigma / 3)
    if step < 2 or min(h, w) < 8 * step:
        total = cv2.GaussianBlur(weight, (0, 0), sigma)
        return cv2.GaussianBlur(values * weight, (0, 0), sigma) / np.maximum(total, 1e-4)
    size = ceil(w / step), ceil(h / step)
    part = cv2.resize(cv2.merge((values * weight, weight)), size, interpolation=cv2.INTER_AREA)
    part = cv2.GaussianBlur(part, (0, 0), sigmaX=sigma * size[0] / w, sigmaY=sigma * size[1] / h)
    return cv2.resize(part[..., 0] / np.maximum(part[..., 1], 1e-4), (w, h), interpolation=cv2.INTER_LINEAR)


def _logs(rgb):
    """(redness, tone) in stops: log2 of red over green, and of red alone. Shade and exposure cancel out in the
    first; in the second a pimple (which takes away green and blue) hardly shows, while hair and moles do."""
    linear = srgb_to_linear(rgb) + np.float32(.004)
    red = np.log2(linear[..., 0])
    return red - np.log2(linear[..., 1]), red


def _blobs(rgb, skin, allowed, width):
    """Red spots on `skin` (0..1) of a face `width` px wide: rows of (x, y, radius, score), the clearest first.
    They lie in `allowed` with their whole disc. A score of 1 is what `LEAST` and the grain of this skin ask for."""
    weight = np.float32(skin > .5)
    if np.count_nonzero(weight) < 200 or not allowed.any():
        return []
    red, tone = _logs(rgb)
    # The skin beside the spots, not the mean of skin and spots: where many stand together the mean is red too.
    ground = _over(red, weight, .055 * width)
    calm = weight * np.exp(-np.square(np.maximum(red - ground, 0) / .10))
    excess = np.where(weight > 0, red - _over(red, calm, .055 * width), 0)
    fine = max(.7, .0030 * width)
    level, smooth = _over(tone, weight, fine), _over(excess, weight, fine)
    relief = (level - _over(tone, calm, .020 * width)) * weight
    # Beard and brows are dark without being red (what a pimple darkens is taken off first), pores in shiny skin
    # stand between glints: where there is much of either, a spot must be that much clearer.
    hair = np.sqrt(_over(np.square(np.minimum(relief + .8 * np.maximum(smooth, 0), 0)), weight, .035 * width))
    gloss = np.sqrt(_over(np.square(np.maximum(relief, 0)), weight, .035 * width))
    speckle = red - _over(red, weight, max(.7, .0040 * width))
    speckle = np.sqrt(_over(speckle * speckle, weight, .035 * width))
    place = allowed & (hair < .11)
    room = cv2.distanceTransform(cv2.copyMakeBorder(np.uint8(place), 1, 1, 1, 1, cv2.BORDER_CONSTANT), cv2.DIST_L2, 5)
    room = room[1:-1, 1:-1]
    height, across = weight.shape
    turn = np.arange(16) * np.pi / 8

    def peaks(response, limit, smooth, s):
        side, step, found = 2 * max(1, round(1.5 * s)) + 1, max(1, round(.8 * s)), []
        peak = (response > limit) & (room > 1) & (response >= cv2.dilate(response, np.ones((side, side), np.uint8)))
        for y, x in zip(*np.nonzero(peak)):
            rows = np.clip((y - step, y, y + step), 0, height - 1)
            cols = np.clip((x - step, x, x + step), 0, across - 1)
            a = response[rows][:, cols]
            xx, yy = a[1, 0] + a[1, 2] - 2 * a[1, 1], a[0, 1] + a[2, 1] - 2 * a[1, 1]
            xy = (a[2, 2] + a[0, 0] - a[0, 2] - a[2, 0]) / 4
            if (xx + yy) ** 2 >= 8 * (xx * yy - xy * xy):
                continue                                                        # a ridge: a fold, the edge of a shadow
            ring = smooth[np.clip(np.round(y + 3 * s * np.sin(turn)).astype(int), 0, height - 1),
                          np.clip(np.round(x + 3 * s * np.cos(turn)).astype(int), 0, across - 1)]
            if np.sort(ring)[12] >= .75 * smooth[y, x]:
                continue                                                        # as red beside it as in it
            found.append((float(response[y, x] / limit[y, x]), int(x), int(y), s))
        return found

    found = []
    for size in (.0045, .0068, .0102, .0153):
        s = max(.8, size * width)
        response = (_over(excess, weight, s) - _over(excess, weight, 2.2 * s)) * weight
        grain = np.sqrt(_over(np.minimum(response * response, .04), weight, .07 * width))
        limit = max(LEAST * max(1., size / .0068) ** .4, 3.2 * float(np.percentile(grain[weight > 0], 25)))
        limit = np.maximum(np.maximum(limit, 1.9 * speckle), np.maximum(1.3 * gloss, 2 * hair))
        red_spots, pale_spots = peaks(response, limit, smooth, s), peaks(-response, limit, -smooth, s)
        # Mottled skin and noise go both ways, pimples only one: above the limit asked for, red spots must
        # outnumber pale ones.
        least, pale = 1., np.sort([score for score, *_ in pale_spots])[::-1]
        for k, score in enumerate(pale, 1):
            if k >= 3 and 2.5 * k > sum(spot[0] >= score for spot in red_spots):
                least = max(least, score)
        found += [spot for spot in red_spots if spot[0] > least]
    found.sort(reverse=True)
    around = _over(tone, calm, .03 * width)
    spots = []
    for score, x, y, s in found:
        if any(np.hypot(x - a, y - b) < .8 * r + .5 * s for a, b, r, _ in spots):
            continue
        top = float(smooth[y, x])
        if not .05 < top < 1.4 or around[y, x] - level[y, x] > .06 + 1.1 * top:
            continue                                # paint, or dark rather than red: a mole takes red away as well
        reach = ceil(4 * s) + 2
        x0, y0 = max(0, x - reach), max(0, y - reach)
        part = np.uint8(smooth[y0:y + reach + 1, x0:x + reach + 1] > .34 * top)
        _, labels = cv2.connectedComponents(part, connectivity=4)
        ys, xs = np.nonzero(labels == labels[y - y0, x - x0])
        if len(ys) >= 6:
            spread = np.linalg.eigvalsh(np.cov(np.stack((xs, ys)).astype(float)) + np.eye(2) / 12)
            if spread[1] > 9 * spread[0]:
                continue                                                        # a line: a scratch, a strand
        radius = min(2.8 * s, max(1.3 * s, 1.25 * float(np.sqrt(len(ys) / np.pi))))
        if len(ys) >= 6 and xs.min() > 0 and ys.min() > 0 and xs.max() < part.shape[1] - 1 and ys.max() < part.shape[0] - 1:
            # It stands alone: its own middle and all of it, for a rim that is left looks like a ring.
            x, y = round(float(xs.mean()) + x0), round(float(ys.mean()) + y0)
            radius = max(radius, 1.1 * float(np.percentile(np.hypot(xs + x0 - x, ys + y0 - y), 95)))
        radius += .004 * width
        if room[y, x] < .75 * radius:
            continue
        spots.append((x, y, min(radius, float(room[y, x])), score))
    return spots


def _polygon(mask, points, shift=(0., 0.)):
    cv2.fillPoly(mask, [np.round((np.asarray(points) - shift) * 16).astype(np.int32)], 1, shift=4)


def _face_zone(shape, face, points, origin, scale, size):
    """(where spots of this face may lie, what of it is no skin) on the crop of `size` = (h, w) at `origin`."""
    height, width = shape
    _, along, down, fw, fh = face_axes(face, width, height)
    local = lambda p: (np.asarray(p, np.float32) - origin) * scale                              # noqa: E731
    zone, guard = np.zeros(size, np.uint8), np.zeros(size, np.uint8)
    frame = np.array((width, height), np.float32)
    if points is not None:
        top = points[[10, 338, 297, 332, 284, 109, 67, 103, 54]] - down * (.09 * fh)
        _polygon(zone, cv2.convexHull(np.concatenate((local(points), local(top))).astype(np.float32))[:, 0])
        for ring in (*BROWS, *EYE_OPENINGS, *NOSTRILS, OUTER_LIP):
            _polygon(guard, cv2.convexHull(local(points[list(ring)]).astype(np.float32))[:, 0])
        side = 2 * max(1, round(.022 * fw * scale)) + 1
        guard = cv2.dilate(guard, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (side, side)))
    else:
        x, y, w, h = face[:4] * np.tile(frame, 2)
        _polygon(zone, local(((x, y), (x + w, y), (x + w, y + h), (x, y + h))))
        eyes = face[4:8].reshape(2, 2) * frame
        apart = max(1., float(np.linalg.norm(eyes[1] - eyes[0])))
        mouth = face[10:14].reshape(2, 2) * frame
        angle = float(np.degrees(np.arctan2(along[1], along[0])))
        places = [(eye, .40, .24) for eye in eyes] + [(eye - down * (.33 * apart), .50, .17) for eye in eyes]
        places += [(face[8:10] * frame + down * (.10 * apart), .33, .13),
                   (mouth.mean(axis=0), .30 + .5 * float(np.linalg.norm(mouth[1] - mouth[0])) / apart, .27)]
        for centre, a, b in places:
            centre, sides = local(centre), (max(1, round(a * apart * scale)), max(1, round(b * apart * scale)))
            cv2.ellipse(guard, (round(float(centre[0])), round(float(centre[1]))), sides, angle, 0, 360, 1, -1)
    return zone, guard


def find_spots(frame, analysis):
    """Rows of (x, y, radius) in fractions (of width, height, short side) and the score; the clearest first."""
    from .retouch import skin_selection
    if analysis.segments is None or not len(analysis.faces):
        return []
    shape = height, width = frame.shape[:2]
    small = max(1, round(width / 2)), max(1, round(height / 2))
    small_faces(frame, analysis)
    skin = cv2.resize(skin_selection(small[::-1], analysis, 2), (width, height), interpolation=cv2.INTER_LINEAR)
    hair = at_shape(analysis.segments.hair, shape)
    faces = sorted(analysis.faces, key=lambda face: face[2] * face[3], reverse=True)[:12]
    result = []
    for face in faces:
        _, along, down, fw, fh = face_axes(face, width, height)
        if fw < 70:
            continue
        scale = min(1., FACE_SIDE / fw)
        x, y, w, h = face[:4] * (width, height, width, height)
        x0, y0 = max(0, floor(x - .22 * w)), max(0, floor(y - .22 * h))
        x1, y1 = min(width, ceil(x + 1.22 * w)), min(height, ceil(y + 1.22 * h))
        if x1 - x0 < 40 or y1 - y0 < 40:
            continue
        size = max(1, round((x1 - x0) * scale)), max(1, round((y1 - y0) * scale))
        reduce = lambda part: cv2.resize(part, size, interpolation=cv2.INTER_AREA)               # noqa: E731
        rgb, own, strands = (reduce(image[y0:y1, x0:x1]) for image in (frame, skin, hair))
        points = _mesh(frame, face)
        if points is None and face[14] < .82 and fw < .4 * min(shape):
            continue                    # no contour, an unsure detector, no close-up: the back of a head, a shoulder
        zone, guard = _face_zone(shape, face, points, (x0, y0), scale, own.shape)
        side = 2 * max(1, round(.03 * fw * scale)) + 1
        guard |= cv2.dilate(np.uint8(strands > .30), np.ones((side, side), np.uint8))
        allowed = (zone > 0) & (guard == 0) & (own > .6)
        for a, b, r, score in _blobs(as_float(rgb), own, allowed, fw * scale):
            result.append((((a + .5) / scale + x0 - .5) / (width - 1), ((b + .5) / scale + y0 - .5) / (height - 1),
                           r / scale / min(shape), score))
    result.sort(key=lambda spot: spot[3], reverse=True)
    return result[:SPOTS]


def _with_donors(frame, strokes):
    """The strokes with the place each takes its skin from (`Stroke.source`), chosen on the untouched frame."""
    h, w = frame.shape[:2]
    blocked = np.zeros((h, w), bool)
    holes = [_hole(stroke, w, h) for stroke in strokes]
    for hole in holes:
        if hole is not None:
            x0, y0, x1, y1 = hole[0]
            blocked[y0:y1, x0:x1] |= hole[1] < 1
    result = []
    for stroke, hole in zip(strokes, holes):
        donor = None if hole is None else _donor(frame, *hole[:2], blocked)
        if donor is not None:
            x, y = stroke.points[0]
            stroke = replace(stroke, source=(x + donor[0] / (w - 1), y + donor[1] / (h - 1)))
        result.append(stroke)
    return tuple(result)


def _spots(frame, analysis):
    from .retouch import Stroke
    found = find_spots(frame, analysis)
    return tuple(zip(_with_donors(frame, [Stroke('heal', ((x, y),), r, 1.) for x, y, r, _ in found]),
                     (score for *_, score in found)))


def blemishes(image, analysis, amount):
    """The heal strokes for 修痘 at `amount`: a stronger setting also takes the less clear spots."""
    least = 1 + .35 * (1 - amount)
    return [replace(stroke, strength=amount) for stroke, score in _found(analysis, 'spots', image, _spots)
            if score >= least]


def specks(image, analysis, amount):
    """The heal strokes for 棚拍清斑 at `amount`: the specks of 3.0.1, found on one frame for every size."""
    from .retouch import backdrop_specks
    name = 'specks', float(amount)
    with _FINDING:
        for old in [key for key in analysis.found if key[0] == 'specks' and key != name][:-3]:
            del analysis.found[old]                             # (the slider passes many values)
    return _found(analysis, name, image, lambda frame, analysis: _with_donors(
        frame, backdrop_specks(resize_photo(frame, 1250), analysis, amount)))


# --- red eyes ---------------------------------------------------------------------------------------------------------

IRIS = ((468, 469, 470, 471, 472), (473, 474, 475, 476, 477))       # Face Mesh: the centre and four points of the rim
GLOW, BRIGHT = .65, .22  # a red pupil: stops of red over the skin beside the eye, and its red light against the skin's
IRIS_SIDE = 12          # an eye is looked at with this many pixels to the radius of its iris


def _irises(frame, face):
    """((x, y), radius) of both irises in pixels: the contour model's, else what the detector's eyes suggest."""
    h, w = frame.shape[:2]
    points = _mesh(frame, face)
    if points is not None:
        rings = [points[list(ring)] for ring in IRIS]
        return [(ring[0], float(np.linalg.norm(ring[1:] - ring[0], axis=1).mean())) for ring in rings]
    eyes = face[4:8].reshape(2, 2) * (w, h)
    return [(eye, .095 * float(np.linalg.norm(eyes[1] - eyes[0]))) for eye in eyes]


def _glow(frame, centre, radius, along, trace=None):
    """The disc (x, y, radius) of a pupil that flash light turned red, or None.

    Such a pupil is a filled disc, smaller than the iris, that shines red far beyond the skin beside this very eye;
    a coloured lens is as wide as the iris and has the dark pupil in its middle. Red is measured in stops over the
    skin, so warm light, which reddens both, does not count."""
    if radius < 2.4:                    # an eye this small is a few pixels: a red lens and a red eye look alike
        return None
    side = 10 * IRIS_SIDE + 1                                       # five radii to each side
    step = radius / IRIS_SIDE                                       # frame pixels to one pixel of the view
    turn = np.array(((along[0], -along[1]), (along[1], along[0])), np.float64)
    offset = np.asarray(centre, np.float64) - turn @ np.array((side // 2, side // 2)) * step
    x0, y0 = np.maximum(np.floor(centre - 7.5 * radius).astype(int), 0)
    x1, y1 = np.maximum(np.ceil(centre + 7.5 * radius).astype(int) + 1, 0)
    part = frame[y0:y1, x0:x1]
    if min(part.shape[:2]) < 8:
        return None
    if step > 1.5:                                                  # (a large eye: reduced first, against aliasing)
        part = cv2.resize(part, (max(1, round(part.shape[1] / step)), max(1, round(part.shape[0] / step))),
                          interpolation=cv2.INTER_AREA)
    scale = np.array((min(x1, frame.shape[1]) - x0, min(y1, frame.shape[0]) - y0)) / part.shape[1::-1]
    matrix = np.column_stack((turn * step / scale[:, None], (offset - (x0, y0) + .5) / scale - .5))
    view = cv2.warpAffine(as_float(part), matrix, (side, side), flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP,
                          borderMode=cv2.BORDER_REPLICATE)
    linear = srgb_to_linear(view)
    v, u = (np.mgrid[:side, :side] - side // 2) / IRIS_SIDE
    away = np.hypot(u, v)
    # The skin around the eye, from outside the lids; its median does not mind lashes, brow or a strand of hair.
    skin = np.median(linear[(np.abs(u) < 3.2) & (np.abs(v) > 1.9) & (np.abs(v) < 4)], axis=0)
    floor_ = .06 * float(skin.mean()) + 1e-4
    red = np.log2((linear[..., 0] + floor_) / (np.maximum(linear[..., 1], linear[..., 2] * .8) + floor_))
    usual = float(np.log2((skin[0] + floor_) / (max(skin[1], .8 * skin[2]) + floor_)))
    glowing = (red > usual + GLOW) & (linear[..., 0] > BRIGHT * skin[0])
    count, labels, stats, centres = cv2.connectedComponentsWithStats(np.uint8(glowing & (away < 1.9)), connectivity=4)
    best = None
    for k in range(1, count):
        middle = (centres[k] - side // 2) / IRIS_SIDE
        area = stats[k, cv2.CC_STAT_AREA] / IRIS_SIDE ** 2
        if np.hypot(*middle) < 1 and (best is None or area > best[0]):
            best = area, k, middle
    if best is None:
        return None
    _, k, middle = best
    spot = labels == k
    wide, high = stats[k, cv2.CC_STAT_WIDTH] / IRIS_SIDE, stats[k, cv2.CC_STAT_HEIGHT] / IRIS_SIDE
    size = max(wide, high) / 2
    if not .15 <= size <= .92 or size * radius < .9:                # (.9 frame pixels: too little to tell)
        return None
    if trace is not None:
        trace.update(size=size, usual=usual)
    centre_x, centre_y = stats[k, 0] + (stats[k, 2] - 1) / 2, stats[k, 1] + (stats[k, 3] - 1) / 2
    own = np.hypot(np.arange(side)[None] - centre_x, np.arange(side)[:, None] - centre_y) / (size * IRIS_SIDE)
    core, rim = own < .45, (own > .6) & (own < .95) & spot
    # (the catch-light of the flash is white and lies in the pupil: only what is dark makes a hole)
    bright = float(np.median(linear[..., 0][spot]))
    hollow = float(np.mean(linear[..., 0][core] < .5 * bright)) + max(0., .5 - float(np.mean(spot[core])))
    inner = float(np.median(linear[..., 0][core]) / max(1e-4, np.median(linear[..., 0][rim]))) if rim.any() else 1.
    beside = (own > 1.35) & (own < 1.9) & (np.abs(v - middle[1]) < .6 * size + .15)
    fall = float(np.median(red[spot]) - np.median(red[beside])) if beside.any() else 0.
    whole = float(np.count_nonzero(spot) / max(1, np.count_nonzero(glowing & (away < 1.3) | spot)))
    aside = float(np.hypot(centre_x - side // 2, centre_y - side // 2)) / IRIS_SIDE
    if trace is not None:
        trace.update(whole=whole, aside=aside, hollow=hollow, inner=inner, fall=fall)
    if not (hollow < .13 and inner > .8 and fall > .7 and whole > .85 and aside < .5):
        return None
    at = np.asarray(centre) + turn @ (np.array((centre_x, centre_y)) - side // 2) * step
    return float(at[0]), float(at[1]), float(size * radius)


def find_red_eyes(frame, analysis, trace=None):
    h, w = frame.shape[:2]
    result = []
    for index, face in enumerate(analysis.faces):
        along = face_axes(face, w, h)[1]
        for eye, (centre, radius) in enumerate(_irises(frame, face)):
            own = {} if trace is not None else None
            disc = _glow(frame, centre, radius, along, own)
            if trace is not None:
                trace.append((index, eye, radius, disc is not None, own))
            if disc is not None:
                result.append((disc[0] / w, disc[1] / h, disc[2] / min(w, h)))
    return tuple(result)


def red_eye_gate(image, analysis, rgb):
    """0..1 on the frame `rgb`: how far 去紅瞳 takes the red out: of the pupils found red, without their catch-light."""
    h, w = rgb.shape[:2]
    gate = np.zeros((h, w), np.float32)
    for x, y, radius in _found(analysis, 'red eyes', image, find_red_eyes):
        x, y, radius = x * w - .5, y * h - .5, max(1., radius * min(w, h))
        reach = 1.25 * radius + 1.
        x0, y0 = max(0, floor(x - reach)), max(0, floor(y - reach))
        x1, y1 = min(w, ceil(x + reach) + 1), min(h, ceil(y + reach) + 1)
        if x0 >= x1 or y0 >= y1:
            continue
        away = np.hypot(np.arange(x0, x1, dtype=np.float32)[None] - x, np.arange(y0, y1, dtype=np.float32)[:, None] - y)
        part = rgb[y0:y1, x0:x1]
        redness = part[..., 0] - np.maximum(part[..., 1], part[..., 2])
        disc = 1 - smoothstep(radius, reach, away)
        # (against the red of the pupil: the lids are red as well, but less)
        glow = max(.08, float(np.median(redness[away <= max(1., .6 * radius)])))
        np.maximum(gate[y0:y1, x0:x1], disc * smoothstep(.2 * glow, .5 * glow, redness), out=gate[y0:y1, x0:x1])
    return gate


def pupil_shade(rgb, gate):
    """What to add so that a pupil without its red is as dark as a pupil: green and blue of the glow alone are a
    milky grey (they are what `retouch._auto_adjust` puts in place of the red)."""
    level = np.minimum(rgb @ LUMA, (rgb[..., 1] + rgb[..., 2]) * .44)
    return (-gate * np.maximum(0, .65 * level - .03))[..., None].repeat(3, axis=-1)


# --- local dodge and burn --------------------------------------------------------------------------------------------

STOPS = .25             # the most it does
SLOPE = .28, .60        # stops of change over the size of a patch: up to the first uneven light, past the second form
DEPTH = .6, 2.4         # patch sizes from the edge of the skin: no effect up to the first, all of it from the second


def _level(values, weight, sigma):
    """What `values` would be here if they went on as they do around: a plane fitted to the pixels of `weight`
    within `sigma`. (A mean is too bright at the edge of a face, where only the light side has pixels.)"""
    h, w = weight.shape
    step = max(1., sigma / 4)
    size = max(4, ceil(w / step)), max(4, ceil(h / step))
    part = cv2.resize(cv2.merge((weight, weight * values)), size, interpolation=cv2.INTER_AREA).astype(np.float64)
    x, y = np.arange(size[0]) * (w / size[0] / sigma), np.arange(size[1])[:, None] * (h / size[1] / sigma)
    blur = lambda m: cv2.GaussianBlur(m, (0, 0), sigmaX=sigma * size[0] / w, sigmaY=sigma * size[1] / h)    # noqa: E731
    share, value = part[..., 0], part[..., 1]
    n, nx, ny, nxx, nxy, nyy = (blur(share * m) for m in (1, x, y, x * x, x * y, y * y))
    v, vx, vy = (blur(value * m) for m in (1, x, y))
    nxx, nxy, nyy = nxx - 2 * x * nx + x * x * n, nxy - x * ny - y * nx + x * y * n, nyy - 2 * y * ny + y * y * n
    nx, ny, vx, vy = nx - x * n, ny - y * n, vx - x * v, vy - y * v
    n = n + 1e-6
    nxx, nyy = nxx + .15 * n, nyy + .15 * n                         # (a mean where there is too little to fit)
    top = v * (nxx * nyy - nxy ** 2) - vx * (nx * nyy - nxy * ny) + vy * (nx * nxy - nxx * ny)
    down = n * (nxx * nyy - nxy ** 2) - nx * (nx * nyy - nxy * ny) + ny * (nx * nxy - nxx * ny)
    return cv2.resize((top / np.maximum(down, 1e-9)).astype(np.float32), (w, h), interpolation=cv2.INTER_LINEAR)


def local_light(rgb, skin, safe, analysis, dodge, burn, scale):
    """(exposure in stops, colour to add before it) of AI 局部加亮 / 局部壓暗 on the frame `rgb`.

    3.0.1 measured the light of a place against a mean that ends at the edge of the skin. The skin there curves
    away and is darker, so the outline of the face, the eye sockets and the wings of the nose got a bright rim.
    Here the effect fades out towards that edge and where the form of the face, not uneven light, makes the
    difference. Burning a shiny place by exposure alone leaves its missing colour behind, a grey patch: it takes on
    the colour of the skin around it.
    `dodge`, `burn`: a number each, or one for every pixel (one_person.Amounts)."""
    if not (np.any(dodge) or np.any(burn)) or not np.any(safe > .1):
        return np.zeros_like(skin), None
    width = max((float(face[2]) * skin.shape[1] for face in analysis.faces), default=120 * scale)
    sigma = float(np.clip(width * .029, 2 * scale, 11 * scale))
    linear = srgb_to_linear(rgb)
    tone = np.log2(np.maximum(linear @ LUMA, np.float32(.006)))
    depth = cv2.distanceTransform(np.uint8(skin > .5), cv2.DIST_L2, 5) / sigma
    weight = skin * smoothstep(0, 1.2, depth)
    local = _over(tone, weight, sigma)
    around = _level(local, weight, 3.1 * sigma)
    delta = around - local
    slope = sigma / 8 * np.hypot(cv2.Sobel(local, cv2.CV_32F, 1, 0), cv2.Sobel(local, cv2.CV_32F, 0, 1))
    gate = smoothstep(.03, .09, np.abs(delta)) * (1 - smoothstep(.35, .70, np.abs(delta)))
    gate *= (1 - smoothstep(*SLOPE, slope)) * smoothstep(*DEPTH, depth) * smoothstep(.43, .91, skin) * safe
    size = np.array(skin.shape[::-1], np.float32)
    ys, xs = np.ogrid[:skin.shape[0], :skin.shape[1]]
    for face in analysis.faces:                                     # the wings of the nose: their shade is form
        eyes = face[4:8].reshape(2, 2) * size
        apart = max(1., float(np.linalg.norm(eyes[1] - eyes[0])))
        nose = face[8:10] * size
        axis = (eyes[1] - eyes[0]) / apart
        u, v = (xs - nose[0]) * axis[0] + (ys - nose[1]) * axis[1], (ys - nose[1]) * axis[0] - (xs - nose[0]) * axis[1]
        gate *= smoothstep(.55, 1.3, np.square(u / (.46 * apart)) + np.square(v / (.34 * apart)))
    stops = STOPS * np.tanh(delta / STOPS) * gate
    stops = cv2.GaussianBlur(stops, (0, 0), .5 * sigma)
    stops *= np.where(stops >= 0, dodge, burn)
    if not np.any(burn):
        return stops.astype(np.float32), None
    share = np.clip(-stops / np.maximum(-delta, .03), 0, 1)                      # how far a bright place is taken back
    linear = np.log2(np.maximum(linear, np.float32(.004)))
    colour = np.empty_like(rgb)
    for channel in range(3):
        value = _over(linear[..., channel], weight, sigma)
        colour[..., channel] = np.clip(_level(value, weight, 3.1 * sigma) - value - delta, -.30, .30) * share
    return stops.astype(np.float32), linear_to_srgb(np.exp2(linear + colour)) - linear_to_srgb(np.exp2(linear))


# --- the skin of small faces ------------------------------------------------------------------------------------------

SMALL = 32              # px on the working frame: the least width of a face that gets skin from here
PATCH = 96              # a face is looked at with this many pixels to its width at most
FACE_OVAL = (10, 338, 297, 332, 284, 251, 389, 356, 454, 323, 361, 288, 397, 365, 379, 378, 400, 377, 152, 148, 176,
             149, 150, 136, 172, 58, 132, 93, 234, 127, 162, 21, 54, 103, 67, 109)


def _covered(skin, face):
    """How much of the middle of a face (nose and cheeks) is skin on a mask."""
    h, w = skin.shape
    fw = face_axes(face, w, h)[3]
    eyes, mouth = (face[a:a + 4].reshape(2, 2).mean(axis=0) * (w, h) for a in (4, 10))
    x, y = (eyes + mouth) / 2
    reach = max(1., .22 * fw)
    part = skin[max(0, floor(y - reach)):max(0, ceil(y + reach)), max(0, floor(x - reach)):max(0, ceil(x + reach))]
    return float(np.mean(part > .5)) if part.size else 0.


def _tint(linear):
    """Skin colour without its brightness: stops of red over green and of green over blue."""
    logs = np.log2(linear + np.float32(.002))
    return np.stack((logs[..., 0] - logs[..., 1], logs[..., 1] - logs[..., 2]), axis=-1)


def _face_patch(frame, face, others=(), trace=None):
    """The skin of one face from its landmarks and its own colour: ((x0, y0, x1, y1) in fractions, mask), or None
    where the middle of the face is not skin: a mask, a camera, hair, the back of a head. `others`: the tints of the
    faces of this photo that have skin (coloured light is the same for all of them)."""
    height, width = frame.shape[:2]
    size = np.array((width, height), np.float32)
    _, along, down, fw, fh = face_axes(face, width, height)
    x, y, w, h = face[:4] * np.tile(size, 2)
    x0, y0 = max(0, floor(x - .3 * w)), max(0, floor(y - .3 * h))
    x1, y1 = min(width, ceil(x + 1.3 * w)), min(height, ceil(y + 1.3 * h))
    if min(x1 - x0, y1 - y0) < 16:
        return None
    scale = min(1., PATCH / fw)
    shape = max(8, round((y1 - y0) * scale)), max(8, round((x1 - x0) * scale))
    rgb = as_float(cv2.resize(frame[y0:y1, x0:x1], shape[::-1], interpolation=cv2.INTER_AREA))
    unit = fw * scale
    local = lambda p: ((np.asarray(p, np.float32) - (x0, y0)) * scale).astype(np.float32)          # noqa: E731
    points = _mesh(frame, face)
    if points is not None:                              # (on a face of a few pixels it may miss by half a face)
        middle = points[[33, 133, 263, 362]].mean(axis=0) - face[4:8].reshape(2, 2).mean(axis=0) * size
        across = float(np.ptp(points[list(FACE_OVAL)] @ along))
        if np.linalg.norm(middle) > .2 * fw or not .65 * fw < across < 1.6 * fw:
            points = None
    zone, keep_out, sample = (np.zeros(shape, np.uint8) for _ in range(3))
    eyes, mouth = (face[a:a + 4].reshape(2, 2) * size for a in (4, 10))
    angle = float(np.degrees(np.arctan2(along[1], along[0])))
    oval = lambda mask, at, a, b: cv2.ellipse(mask, (local(at) * 16).round().astype(int).tolist(),      # noqa: E731
                                              (max(16, round(a * unit * 16)), max(16, round(b * unit * 16))),
                                              angle, 0, 360, 1, -1, shift=4)
    if points is not None:
        ring = points[list(FACE_OVAL)]
        up = points[[10, 338, 297, 332, 109, 67, 103]] - down * (.10 * fh)
        _polygon(zone, cv2.convexHull(np.concatenate((local(ring), local(up))))[:, 0])
        for outline in (*EYE_OPENINGS, OUTER_LIP):
            _polygon(keep_out, cv2.convexHull(local(points[list(outline)]))[:, 0])
        middle = points[[1, 4, 5, 50, 280, 205, 425, 36, 266]]                              # nose and cheeks
        _polygon(sample, cv2.convexHull(local(middle))[:, 0])
    else:
        centre = eyes.mean(axis=0) * .5 + mouth.mean(axis=0) * .5
        oval(zone, centre - down * (.06 * fh), .47, .47 * fh / fw)
        for eye in eyes:
            oval(keep_out, eye, .13, .055)
        oval(keep_out, mouth.mean(axis=0), .19, .07)
        oval(sample, centre, .24, .13)
    sample[keep_out > 0] = 0
    if np.count_nonzero(sample) < 12:
        return None
    linear = cv2.GaussianBlur(srgb_to_linear(rgb), (0, 0), max(.6, .012 * unit))
    values = np.concatenate((_tint(linear), np.log2(linear @ LUMA + np.float32(.002))[..., None]), axis=-1)
    own = values[sample > 0]
    skin = np.median(own, axis=0)
    spread = 1.4826 * np.median(np.abs(own - skin), axis=0)
    usual = np.median(others, axis=0) if len(others) else np.array((1.2, .75))
    apart = skin[:2] - usual
    if points is not None:                                  # (a face for sure: only grey, as a mask is, is refused)
        plausible = np.all(apart > -.95) and np.all(apart < 2.)
    else:                                                   # (a blurred face, or none: then it must look like one)
        plausible = face[14] >= .835 and np.all(np.abs(apart) < ((.7, .8) if len(others) else (.95, 1.05)))
    if trace is not None:
        trace.update(mesh=points is not None, skin=skin, spread=spread, plausible=bool(plausible))
    if not plausible or np.any(spread > ((.55, .50, 1.8) if points is not None else (.30, .30, .85))):
        return None
    apart = (values - skin) / np.maximum((.20, .26, .55), np.minimum(2.2 * spread, (.40, .50, 1.1)))
    apart[..., 2] = np.where(apart[..., 2] > 0, .75 * apart[..., 2], apart[..., 2])     # (a gloss is still skin)
    like = 1 - smoothstep(1.6, 3.2, np.sqrt(np.sum(np.square(apart), axis=-1)))
    k = 2 * max(1, round(.03 * unit)) + 1
    disc = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k))
    like = cv2.morphologyEx(cv2.morphologyEx(like, cv2.MORPH_CLOSE, disc), cv2.MORPH_OPEN, disc)
    soft = max(.8, .02 * unit)
    mask = like * cv2.GaussianBlur(zone.astype(np.float32), (0, 0), soft)
    mask *= 1 - cv2.GaussianBlur(cv2.dilate(keep_out, np.ones((3, 3), np.uint8)).astype(np.float32), (0, 0), .7)
    mask = cv2.GaussianBlur(mask, (0, 0), .5 * soft)
    return (x0 / width, y0 / height, x1 / width, y1 / height), mask.astype(np.float32)


def find_small_faces(frame, analysis):
    """Skin for faces that have none on the masks of 3.0.1: ((box, mask), ...) and how many are still without."""
    from .retouch import skin_selection
    if analysis.segments is None or not len(analysis.faces):
        return (), 0
    height, width = frame.shape[:2]
    shape = max(1, round(height / 2)), max(1, round(width / 2))
    skin = skin_selection(shape, analysis, 1)
    bare = [face for face in analysis.faces if _covered(skin, face) < .5]
    if not bare:
        return (), 0
    others = []
    for face in analysis.faces:
        if _covered(skin, face) >= .5:
            x, y = (np.concatenate((face[4:8], face[10:14])).reshape(4, 2).mean(axis=0) * (width, height)).astype(int)
            reach = max(2, int(.15 * min(face[2] * width, face[3] * height)))
            part = frame[max(0, y - reach):y + reach + 1, max(0, x - reach):x + reach + 1]
            if part.size:
                            others.append(np.median(_tint(srgb_to_linear(as_float(part))).reshape(-1, 2), axis=0))
    without, patches = 0, []
    for face in bare:
        found = _face_patch(frame, face, others) if min(face[2] * width, face[3] * height) >= SMALL else None
        if found is None:
            without += 1
            continue
        (x0, y0, x1, y1), mask = found
        for other in analysis.faces:                                # (a face with skin keeps the mask it has)
            if other is not face and _covered(skin, other) >= .5:
                a, b = (np.clip((v - x0) / (x1 - x0), 0, 1) * mask.shape[1] for v in (other[0], other[0] + other[2]))
                c, d = (np.clip((v - y0) / (y1 - y0), 0, 1) * mask.shape[0] for v in (other[1], other[1] + other[3]))
                mask[round(float(c)):round(float(d)), round(float(a)):round(float(b))] = 0
        patches.append(found)
    return tuple(patches), without


def small_faces(image, analysis):
    return _found(analysis, 'small faces', image, find_small_faces)


def with_small_faces(skin, analysis):
    """`skin` with what `small_faces` found on this photo, where a face had no skin."""
    held = analysis.found.get('small faces')
    if held is None or not held[1][0]:
        return skin
    h, w = skin.shape
    skin = skin.copy()
    for (x0, y0, x1, y1), mask in held[1][0]:
        a, b, c, d = max(0, floor(x0 * w)), max(0, floor(y0 * h)), min(w, ceil(x1 * w)), min(h, ceil(y1 * h))
        if a >= c or b >= d:
            continue
        sx, sy = mask.shape[1] / ((x1 - x0) * w), mask.shape[0] / ((y1 - y0) * h)
        matrix = np.array(((sx, 0, (a + .5 - x0 * w) * sx - .5), (0, sy, (b + .5 - y0 * h) * sy - .5)))
        part = cv2.warpAffine(mask, matrix, (c - a, d - b), flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP)
        np.maximum(skin[b:d, a:c], part, out=skin[b:d, a:c])
    return skin


def faces_without_skin(analysis):
    """How many faces of the photo have no skin mask (too small, covered, or no face at all), so that no skin step
    does anything there. 0 before the photo was looked at."""
    held = analysis.found.get('small faces')
    return held[1][1] if held is not None else 0
