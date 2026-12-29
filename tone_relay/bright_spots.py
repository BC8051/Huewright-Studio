"""The nearest place in a photo that looks like a source of light: a lamp, the sun, a window, a gap of sky between leaves.

For the buttons 吸附到最近的亮處 of Creative Rays and of the lamps. The user has put his light somewhere near what he means, so
that distance counts most; nothing is ever moved by itself. No network runs: what the caller knows of the photo already (the
depth, the subject matte) is used when it is there.

What counts as a source, on a copy of `SIDE` pixels:

  * it is as good as clipped in its BRIGHTEST channel, so that a red or blue lamp is one as well as a white one. In a picture
    whose white was lowered (a faded look) its own white counts, unless much of the picture is that bright: a white house;
  * it stands out: what lies around it is darker (`STEP`). White cloth on white cloth is no source;
  * the panes of a window, the letters of a sign and the holes in a crown of leaves are one area (`JOIN`), as long as they
    are at about the same depth (`DEEP`): the wall in the sun beside a window is not a part of the window;
  * it does not lie on the subject (white clothes), unless that "subject" is itself much brighter than the picture: the
    subject networks take windows and neon signs for the subject too;
  * it does not lie on the ground or a table, where the depth comes toward the camera from top to bottom: a reflection.

Of these the one with the least cost is taken: the distance to it, and something added for a tiny area (a glint) and for a
large one that is close to the camera in daylight (a sunlit wall is nearer than the window that lights it). The answer is the middle of
the area; of one that branches through half the picture, the middle of its brightest part around the place that was nearest."""
from dataclasses import dataclass
import math

import cv2
import numpy as np

SIDE = 640          # long side of the copy that is searched
LEVEL = .98         # encoded value of the brightest channel from which on a pixel is as good as clipped
WHITE = .95         # encoded luminance of white, as opposed to one full channel
FADED = .90         # the lowest white a picture may have that has lost its own
STEP = .085         # by how much an area is brighter than what is around it
JOIN = .03          # gaps up to this share of the long side are closed
DEEP = .2           # difference of nearness between two parts of one area
LEAST = .00012      # smallest area, as a share of the picture
GLINT = .22         # added to the distance (in diagonals) for the smallest area; none from 100 times that size on
NEAR = .2, .8       # added for what is closest to the camera: a small area, or any at night (a lamp may stand anywhere); one of
                    # .5 % and more in a bright picture
GROUND = .12, .8    # fall of the depth from which on an area is the ground or a table: over its own height, over the picture's
FILLED = .5         # an area that fills less of its box branches: its middle is looked for around the nearest place


@dataclass(frozen=True)
class Spot:
    x: float            # the middle, in fractions of the frame
    y: float
    share: float        # its area, of the picture
    cost: float


def _small(plane, size):
    return cv2.resize(np.asarray(plane, np.float32), size, interpolation=cv2.INTER_AREA)


def _level(peak):
    white = float(np.percentile(peak, 99.7))
    if white >= LEVEL:
        return LEVEL
    return max(FADED, white - .02) if np.percentile(peak, 90) < white - .1 else 1.1


def _ground(depth, where, height):
    """Whether an area lies: a plane laid through its depth comes toward the camera from top to bottom, more than it changes
    from side to side (a wall seen at an angle is no table)."""
    ys, xs = np.nonzero(where)
    if len(ys) < 12 or np.ptp(ys) < 3:
        return False
    plane = np.stack([xs - xs.mean(), ys - ys.mean(), np.ones(len(xs))], 1)
    across, down, _ = np.linalg.lstsq(plane, depth[ys, xs], rcond=None)[0]
    return bool(down > abs(across) and (down * np.ptp(ys) > GROUND[0] or down * height > GROUND[1]))


def _middle(lit, start, reach):
    """The middle (x, y) of the pixels around `start` (row, column), moved until it stays: mean shift with a disc of radius
    `reach`."""
    ys, xs = np.nonzero(lit)
    y, x = start
    for _ in range(60):
        inside = (xs - x) ** 2 + (ys - y) ** 2 <= reach * reach
        if not inside.any():
            break
        nx, ny = float(xs[inside].mean()), float(ys[inside].mean())
        still = math.hypot(nx - x, ny - y) < .1
        x, y = nx, ny
        if still:
            break
    return x, y


def _in_crop(size, geometry, crop, frame):
    """Which pixels of the copy are in the picture as it is shown: through the photo's geometry, inside its crop."""
    from .geometry import unit_matrix
    y, x = np.mgrid[:size[1], :size[0]].astype(np.float32)
    m = unit_matrix(geometry, *frame)
    x, y = (x + .5) / size[0], (y + .5) / size[1]
    depth = m[2, 0] * x + m[2, 1] * y + m[2, 2]
    behind = depth <= 1e-6
    depth = np.where(behind, 1., depth)
    u, v = (m[0, 0] * x + m[0, 1] * y + m[0, 2]) / depth, (m[1, 0] * x + m[1, 1] * y + m[1, 2]) / depth
    return ~behind & (u >= crop[0]) & (u <= crop[2]) & (v >= crop[1]) & (v <= crop[3])


def spots(image, at, *, depth=None, subject=None, geometry=None, crop=(0., 0., 1., 1.)):
    """Every area of `image` (H x W x 3, 8 or 16 bit sRGB) that looks like a source of light, the best for a light at `at`
    (x, y in fractions, may lie outside the frame) first. `depth`: nearness 0..1; `subject`: matte 0..1; any size. With the
    `geometry` and the `crop` of the photo only what is in the picture as it is shown; all positions are the frame's."""
    h, w = image.shape[:2]
    scale = min(1., SIDE / max(h, w))
    size = max(8, round(w * scale)), max(8, round(h * scale))
    small = _small(image, size) / np.float32(np.iinfo(image.dtype).max if image.dtype.kind == 'u' else 1.)
    peak = small.max(-1)
    core = (peak >= _level(peak)).astype(np.uint8)
    if geometry is not None:
        core &= _in_crop(size, geometry, crop, (w, h))
    if not core.any():
        return []
    white = small @ np.array([.2126, .7152, .0722], np.float32) >= WHITE
    width = max(3, round(JOIN * max(size)) | 1)
    disc = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (width, width))
    joined = cv2.morphologyEx(cv2.copyMakeBorder(core, *[width] * 4, cv2.BORDER_CONSTANT), cv2.MORPH_CLOSE,
                              disc)[width:-width, width:-width]
    if depth is None:
        depth = np.zeros_like(peak)
    else:       # smoothed over the bright pixels alone: the depth of a sky behind leaves jumps, and bars are not the window's
        weight, sigma = core + np.float32(1e-6), .015 * max(size)
        depth = (cv2.GaussianBlur(_small(depth, size) * weight, (0, 0), sigma) / cv2.GaussianBlur(weight, (0, 0), sigma)).clip(0, 1)
    big = NEAR[0] + (NEAR[1] - NEAR[0]) * float(np.clip((np.median(peak) - .15) / .25, 0., 1.))
    parts = usual = None
    if subject is not None:
        matte = (_small(subject, size) > .5).astype(np.uint8)
        _, parts = cv2.connectedComponents(matte, connectivity=8)
        usual = float(np.median(peak))
    diagonal = math.hypot(*size)
    rows, columns = np.mgrid[:size[1], :size[0]]
    away = np.hypot(columns + .5 - at[0] * size[0], rows + .5 - at[1] * size[1]) / diagonal
    found = []
    left_over = joined.copy()
    for _ in range(200):                                    # (a sky seen through leaves has hundreds of holes)
        count, labels, stats, _ = cv2.connectedComponentsWithStats(left_over, connectivity=8)
        again = False
        for i in range(1, count):
            left, upper, wide, high = (int(v) for v in stats[i, :4])
            window = slice(upper, upper + high), slice(left, left + wide)
            area = labels[window] == i
            near = NEAR[0] + (big - NEAR[0]) * min(1., float((core[window] * area).sum()) / core.size / .005)
            lit = area & (core[window] > 0)
            if lit.sum() < LEAST * core.size:
                continue
            price = np.where(lit, away[window] + near * depth[window], np.inf)
            start = np.unravel_index(int(price.argmin()), price.shape)
            # Only what is at the depth of the cheapest place; the rest is looked at again as an area of its own.
            level = (np.abs(depth[window] - depth[window][start]) < DEEP) | (core[window] == 0)
            if not level[area].all():
                _, pieces = cv2.connectedComponents((area & level).astype(np.uint8), connectivity=8)
                own = pieces == pieces[start]
                rest = left_over[window]
                rest[area] = 0
                rest[area & ~own] = 1
                again = True
                area, lit = own, own & lit
            else:
                left_over[window][area] = 0
            share = float(lit.sum()) / core.size
            if share < LEAST:
                continue
            whole = np.zeros_like(core)
            whole[window][area] = 1
            around = (cv2.dilate(whole, disc, iterations=2) > 0) & (joined == 0)
            if around.any() and np.median(peak[around]) > peak[window][lit].mean() - STEP:
                continue
            if parts is not None and (parts[window][lit] > 0).mean() > .5:
                part = np.isin(parts, np.unique(parts[window][lit & (parts[window] > 0)]))
                if peak[part].mean() < max(.65, usual + .3):
                    continue                                # white clothes, skin in the sun
            if _ground(depth[window], lit, size[1]):
                continue
            cost = float(price[start]) + GLINT * max(0., 1. - math.log(share / LEAST) / math.log(100.))
            hot, reach = lit & white[window], .07 * diagonal if area.mean() < FILLED else 2. * diagonal
            if hot.sum() >= LEAST * core.size:              # (the sun is the white part of an orange haze)
                far = np.where(hot, away[window], np.inf)
                x, y = _middle(hot, np.unravel_index(int(far.argmin()), far.shape), reach)
            else:
                x, y = _middle(lit, start, reach)
            found.append(Spot((x + left + .5) / size[0], (y + upper + .5) / size[1], share, cost))
        if not again:
            break
    return sorted(found, key=lambda spot: spot.cost)


def nearest(image, at, **known):
    """The middle (x, y) of the area for a light at `at`, or None when nothing in the photo looks like a source."""
    found = spots(image, at, **known)
    return (found[0].x, found[0].y) if found else None
