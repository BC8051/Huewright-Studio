"""Studio 2.8: the picture frame of a film scan, found in the scan itself.

Owner 2026-12-24: he photographs his own film (135 and 120) and wants the scan cut to the picture alone - holder,
rebate, sprocket holes and neighbouring frames gone - by a function of its own beside the crop, as precisely as it
can be done, with the usual frame sizes of both films to choose from.

What a frame is taken to be: a rectangle whose four sides are long straight edges of one polarity (the picture
is darker than what surrounds it on every side, or brighter on every side: rebate against picture, never mixed),
with something even just outside each side (rebate, holder), in the proportions of a film frame. The scan may be
turned by a few degrees; the frame's own sides say by how much.

Steps (`find`): the lean of the long lines of the scan (`_lean`) -> the scan turned upright at a working size
-> candidate columns and rows where an edge runs (`_lines`) -> every rectangle of them, and every one with a
fourth side put where the film's proportions place it (a side against dark picture has no edge) (`_search`) ->
each side measured again in the scan at a fraction of a pixel, which also corrects the lean (`_measure`). The
search runs twice: the second time with the corrected lean and a narrow tolerance.

Positions are fractions of the scan; the angle is in degrees, positive when the frame leans to the right
(clockwise on screen).
"""
from dataclasses import dataclass, replace
from math import atan, cos, degrees, exp, hypot, log, radians, sin

import cv2
import numpy as np

from . import geometry as geo

WORK = 1200                 # the search works on a copy this long
FINE = 2600                 # the sides are measured on a copy at most this long
LEAN_MOST = 12.             # degrees a scan may be turned
# (id, name shown, long side over short side of the picture on the film; None: whichever fits)
FORMATS = (('auto', '自動判斷', None),
           ('135', '135 全片幅 36×24', 36 / 24),
           ('135half', '135 半格 18×24', 24 / 18),
           ('135pan', '135 寬幅 65×24', 65 / 24),
           ('645', '120 6×4.5', 56 / 41.5),
           ('66', '120 6×6', 1.),
           ('67', '120 6×7', 69.5 / 56),
           ('68', '120 6×8', 76 / 56),
           ('69', '120 6×9', 84 / 56),
           ('612', '120 6×12', 112 / 56),
           ('617', '120 6×17', 168 / 56))
RATIOS = {key: ratio for key, _, ratio in FORMATS}
NEAR = .028                 # how closely a frame keeps its format's proportions (deviation of the logarithm, one sigma)
FAR = .085                  # and the most a chosen format lets it differ (cameras differ: 6x7 is 67 to 70 mm long)
LEAST = .2                  # a frame is at least this share of the scan's width and of its height
CANDIDATES = 18             # columns and rows looked at
GUESSED = .88               # what a rectangle with a placed (not found) fourth side counts for
GAP = .08                   # of the frame's size: how far beyond a placed side the next line usually lies
RING = .09                  # how far the levels just outside a frame's sides may lie apart (perceptual scale, one sigma)
OPENING = .5                # of the best score: a rectangle of the other polarity inside the best one that reaches it is the frame
INNER = .93                 # ... and one of the same polarity just inside it that reaches this
ACCEPT = .3                 # the least score of a frame (rectangles in ordinary photos reach .2 to .5, frames .5 to 1)
INSET = .004                # of the frame's short side: the cut lies this far inside the measured edge by default


@dataclass(frozen=True)
class Frame:
    corners: tuple          # the frame's corners in fractions of the scan: top left, top right, bottom right, bottom left
    angle: float            # degrees the frame leans to the right
    ratio: float            # long side over short side, as measured
    kind: str               # the id of the nearest format of FORMATS (the chosen one, when one was chosen)
    score: float            # 0 to 1: how well the sides are supported
    sides: tuple            # per side (left, top, right, bottom): share of its length where its edge was measured
    placed: str = ''        # a side that has no edge of its own and was placed by the proportions ('l', 't', 'r', 'b')


def nearest(ratio, kinds=None):
    """(id, deviation of the logarithm) of the format whose proportions are nearest to `ratio` (long over short)."""
    best = min(((key, abs(log(ratio / value))) for key, _, value in FORMATS
                if value is not None and (kinds is None or key in kinds)), key=lambda item: item[1])
    return best


def _luminance(image, side):
    """The scan as float32 luminance in a perceptual scale (0 to 1), its longest side at most `side`, and the
    factor it was made smaller by."""
    height, width = image.shape[:2]
    scale = min(1., side / max(height, width))
    if scale < 1:
        image = cv2.resize(image, (max(8, round(width * scale)), max(8, round(height * scale))), interpolation=cv2.INTER_AREA)
    grey = image if image.ndim == 2 else cv2.transform(image[..., :3], np.full((1, 3), 1 / 3, np.float32))
    white = {np.dtype(np.uint8): 255., np.dtype(np.uint16): 65535.}.get(image.dtype, 1.)
    grey = np.clip(grey.astype(np.float32) / white, 0., 1.)
    return np.sqrt(grey, out=grey), image.shape[1] / width


def _lean(grey):
    """Degrees the long straight lines of the scan lean from upright and level (their most common lean, by length);
    0 when there are too few to say."""
    found = cv2.createLineSegmentDetector(cv2.LSD_REFINE_STD).detect(np.round(grey * 255).astype(np.uint8))[0]
    if found is None:
        return 0.
    lines = found.reshape(-1, 4).astype(float)
    length = np.hypot(lines[:, 2] - lines[:, 0], lines[:, 3] - lines[:, 1])
    keep = length >= .05 * max(grey.shape)
    if not keep.any():
        return 0.
    lines, length = lines[keep], length[keep]
    angle = np.degrees(np.arctan2(lines[:, 3] - lines[:, 1], lines[:, 2] - lines[:, 0]))
    lean = (angle + 45.) % 90. - 45.
    keep = np.abs(lean) <= LEAN_MOST
    if length[keep].sum() < .5 * max(grey.shape):
        return 0.
    lean, weight = lean[keep], length[keep] ** 1.5
    step = .1
    bins = np.round((lean + LEAN_MOST) / step).astype(int)
    count = np.bincount(bins, weight, minlength=round(2 * LEAN_MOST / step) + 1)
    count = np.convolve(count, (1., 2., 3., 2., 1.), 'same')
    peak = np.argmax(count) * step - LEAN_MOST
    near = np.abs(lean - peak) <= .35
    return float(np.average(lean[near], weights=weight[near])) if near.any() else float(peak)


def _turn(points, angle, centre):
    """Points (n, 2) turned by `angle` degrees to the right about `centre` (y points down)."""
    c, s = cos(radians(angle)), sin(radians(angle))
    return (np.asarray(points, float) - centre) @ np.array([[c, s], [-s, c]]) + centre


def _upright(grey, angle):
    """The scan turned by `angle` degrees to the left about its middle, so that a frame leaning by it stands
    upright; what falls outside repeats the border."""
    if abs(angle) < 1e-4:
        return grey
    height, width = grey.shape
    centre = np.array([(width - 1) / 2, (height - 1) / 2])
    c, s = cos(radians(-angle)), sin(radians(-angle))
    matrix = np.array([[c, -s, 0.], [s, c, 0.]])
    matrix[:, 2] = centre - matrix[:, :2] @ centre
    return cv2.warpAffine(grey, matrix, (width, height), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)


def _noise(grey):
    """The scan's fine noise (one sigma of the luminance)."""
    fine = grey - cv2.GaussianBlur(grey, (0, 0), 1.2)
    return float(1.4826 * np.median(np.abs(fine - np.median(fine)))) * 1.6


class _Maps:
    """What the search reads of an upright scan: where an edge of either polarity runs along a column or a row,
    and where the scan is even, each summed along the columns and the rows so that any stretch is two look-ups."""

    def __init__(self, grey, reach):
        self.height, self.width = grey.shape
        soft = cv2.GaussianBlur(grey, (0, 0), 1.1)
        gx = cv2.Sobel(soft, cv2.CV_32F, 1, 0, ksize=3) / 8
        gy = cv2.Sobel(soft, cv2.CV_32F, 0, 1, ksize=3) / 8
        sigma = _noise(grey)
        level = max(.012, 2.2 * sigma)
        wide_x = np.ones((1, 2 * reach + 1), np.uint8)         # an edge counts `reach` pixels to either side of its line
        wide_y = wide_x.T
        zero_x, zero_y = np.zeros((1, self.width), np.int32), np.zeros((self.height, 1), np.int32)
        self.columns, self.rows = [], []                        # per polarity (rising, falling): sums along y; along x
        thin_x, thin_y = np.ones((1, 7), np.uint8), np.ones((7, 1), np.uint8)
        for sign in (1, -1):
            # An edge is where the slope is steepest across it (a bright picture runs out into a dark rebate over
            # many pixels of this scale; only its steepest column is the line).
            sx, sy = sign * gx, sign * gy
            on_x = cv2.dilate(((sx > level) & (sx >= cv2.dilate(sx, thin_x))).astype(np.uint8), wide_x)
            on_y = cv2.dilate(((sy > level) & (sy >= cv2.dilate(sy, thin_y))).astype(np.uint8), wide_y)
            self.columns.append(np.vstack((zero_x, np.cumsum(on_x, axis=0, dtype=np.int32))))
            self.rows.append(np.hstack((zero_y, np.cumsum(on_y, axis=1, dtype=np.int32))))
        # Where a line may run: the share of a column (row) with an edge, with one top in the middle of a widened edge.
        tent = np.concatenate((np.arange(1., reach + 2), np.arange(reach, 0., -1.)))
        tent /= tent.sum()
        self.reach = reach
        self.column_profile = np.convolve(np.maximum(self.columns[0][-1], self.columns[1][-1]) / self.height, tent, 'same')
        self.row_profile = np.convolve(np.maximum(self.rows[0][:, -1], self.rows[1][:, -1]) / self.width, tent, 'same')
        # Even: the luminance within a small square varies no more than noise does.
        self.band = band = max(5, round(.008 * min(grey.shape)) | 1)
        mean = cv2.blur(grey, (band, band))
        spread = np.sqrt(np.maximum(cv2.blur(grey * grey, (band, band)) - mean * mean, 0.))
        even = (spread < max(.02, 3.2 * sigma)).astype(np.uint8)
        self.even_columns = np.vstack((zero_x, np.cumsum(even, axis=0, dtype=np.int32)))
        self.even_rows = np.hstack((zero_y, np.cumsum(even, axis=1, dtype=np.int32)))
        # The luminance of the even places, summed the same way: what lies just outside a side, as one level.
        level_of = (mean * even).astype(np.float64)
        self.level_columns = np.vstack((np.zeros((1, self.width)), np.cumsum(level_of, axis=0)))
        self.level_rows = np.hstack((np.zeros((self.height, 1)), np.cumsum(level_of, axis=1)))

    def _along_column(self, table, x, y0, y1):
        x = np.clip(np.round(x).astype(int), 0, self.width - 1)
        return (table[y1, x] - table[y0, x]) / np.maximum(y1 - y0, 1)

    def _along_row(self, table, y, x0, x1):
        y = np.clip(np.round(y).astype(int), 0, self.height - 1)
        return (table[y, x1] - table[y, x0]) / np.maximum(x1 - x0, 1)

    def run(self, line, start, stop, upright):
        """The share of the stretch `start` to `stop` (arrays) along which an edge of either polarity runs on the
        column (`upright`) or row `line`."""
        most = self.height if upright else self.width
        a = np.clip(np.round(start + .05 * (stop - start)).astype(int), 0, most)
        b = np.clip(np.round(stop - .05 * (stop - start)).astype(int), 0, most)
        line = int(round(line))
        tables = self.columns if upright else self.rows
        if upright:
            found = [table[b, line] - table[a, line] for table in tables]
        else:
            found = [table[line, b] - table[line, a] for table in tables]
        return np.maximum(*found) / np.maximum(b - a, 1)

    def sides(self, left, top, right, bottom, sign):
        """Per side (left, top, right, bottom) of rectangles given as arrays: the share of the side with an edge of
        polarity `sign` (1: the inside is brighter), weighted by how even the scan is just outside it."""
        index = 0 if sign > 0 else 1
        trim_y, trim_x = .05 * (bottom - top), .05 * (right - left)             # the corners are left out
        y0 = np.clip(np.round(top + trim_y).astype(int), 0, self.height)
        y1 = np.clip(np.round(bottom - trim_y).astype(int), 0, self.height)
        x0 = np.clip(np.round(left + trim_x).astype(int), 0, self.width)
        x1 = np.clip(np.round(right - trim_x).astype(int), 0, self.width)
        out = 2 + self.band // 2 + 1
        edge = (self._along_column(self.columns[index], left, y0, y1),          # inside brighter: rising to the right
                self._along_row(self.rows[index], top, x0, x1),
                self._along_column(self.columns[1 - index], right, y0, y1),     # falling to the right
                self._along_row(self.rows[1 - index], bottom, x0, x1))
        even = (self._along_column(self.even_columns, left - out, y0, y1),
                self._along_row(self.even_rows, top - out, x0, x1),
                self._along_column(self.even_columns, right + out, y0, y1),
                self._along_row(self.even_rows, bottom + out, x0, x1))
        # The level just outside each side (the mean of its even places; none: not a number).
        column = lambda table, x, a, b: table[b, np.clip(np.round(x).astype(int), 0, self.width - 1)] \
            - table[a, np.clip(np.round(x).astype(int), 0, self.width - 1)]
        row = lambda table, y, a, b: table[np.clip(np.round(y).astype(int), 0, self.height - 1), b] \
            - table[np.clip(np.round(y).astype(int), 0, self.height - 1), a]
        with np.errstate(invalid='ignore', divide='ignore'):
            outside = (column(self.level_columns, left - out, y0, y1) / column(self.even_columns, left - out, y0, y1),
                       row(self.level_rows, top - out, x0, x1) / row(self.even_rows, top - out, x0, x1),
                       column(self.level_columns, right + out, y0, y1) / column(self.even_columns, right + out, y0, y1),
                       row(self.level_rows, bottom + out, x0, x1) / row(self.even_rows, bottom + out, x0, x1))
        return [e * (.45 + .55 * f) for e, f in zip(edge, even)], even, outside


def _peaks(profile, least, apart, most):
    """Positions of the highest local maxima of a profile that reach `least`, at most `most`, `apart` from one another."""
    order = np.argsort(profile)[::-1]
    taken = []
    for position in order:
        if profile[position] < least or len(taken) >= most:
            break
        if all(abs(position - other) > apart for other in taken):
            taken.append(int(position))
    return np.array(sorted(taken), float)


def _fit(ratio, kind):
    """How well a rectangle's proportions (long over short, array) suit film: 0 to 1, and 0 where a chosen format
    excludes them."""
    ratio = np.maximum(ratio, 1e-6)
    if kind != 'auto':
        off = np.abs(np.log(ratio / RATIOS[kind]))
        return np.where(off <= FAR, np.exp(-.5 * (off / NEAR) ** 2) * .5 + .5, 0.)
    off = np.min([np.abs(np.log(ratio / value)) for value in RATIOS.values() if value is not None], axis=0)
    return .72 + .28 * np.exp(-.5 * (off / NEAR) ** 2)


def _search(maps, kind):
    """The best rectangle of an upright scan: (left, top, right, bottom, score, placed side or '', polarity), or None."""
    height, width = maps.height, maps.width
    apart = 2 * maps.reach + 3
    columns = _peaks(maps.column_profile, .08, apart, CANDIDATES)
    rows = _peaks(maps.row_profile, .08, apart, CANDIDATES)
    if len(columns) < 2 and len(rows) < 2:
        return None
    pair = lambda lines, least: np.array([(a, b) for i, a in enumerate(lines) for b in lines[i + 1:] if b - a >= least]).reshape(-1, 2)
    across, down = pair(columns, LEAST * width), pair(rows, LEAST * height)
    wanted = [value for key, value in RATIOS.items() if value is not None and kind in ('auto', key)]
    shapes = sorted({round(r, 5) for value in wanted for r in (value, 1 / value)})     # width over height, both ways
    sets = []                                                                           # (left, top, right, bottom, placed)
    if len(across) and len(down):
        a, d = np.repeat(across, len(down), axis=0), np.tile(down, (len(across), 1))
        sets.append((a[:, 0], d[:, 0], a[:, 1], d[:, 1], ''))
    for shape in shapes:
        if len(across) and len(rows):               # left and right found, and one of top and bottom
            a, y = np.repeat(across, len(rows), axis=0), np.tile(rows, len(across))
            tall = (a[:, 1] - a[:, 0]) / shape
            sets.append((a[:, 0], y, a[:, 1], y + tall, 'b'))
            sets.append((a[:, 0], y - tall, a[:, 1], y, 't'))
        if len(down) and len(columns):
            d, x = np.repeat(down, len(columns), axis=0), np.tile(columns, len(down))
            wide = (d[:, 1] - d[:, 0]) * shape
            sets.append((x, d[:, 0], x + wide, d[:, 1], 'r'))
            sets.append((x - wide, d[:, 0], x, d[:, 1], 'l'))
    best = []
    for left, top, right, bottom, placed in sets:
        inside = (left >= 0) & (top >= 0) & (right <= width - 1) & (bottom <= height - 1) \
            & (right - left >= LEAST * width) & (bottom - top >= LEAST * height)
        if not inside.any():
            continue
        left, top, right, bottom = left[inside], top[inside], right[inside], bottom[inside]
        span_x, span_y = right - left, bottom - top
        suits = _fit(np.maximum(span_x, span_y) / np.minimum(span_x, span_y), kind)
        for sign in (1, -1):
            weighed, even, outside = maps.sides(left, top, right, bottom, sign)
            if placed:
                real = [value for name, value in zip('ltrb', weighed) if name != placed]
                score = GUESSED * (.6 * np.mean(real, axis=0) + .4 * np.min(real, axis=0))
                score = score * (.4 + .6 * even['ltrb'.index(placed)])      # a placed side has rebate outside it too
                # ... and a narrow one: the next line outwards that runs the frame's whole length (the neighbouring
                # frame, the holder, the film's edge) is near. Between formats that fit the three found sides alike
                # - a shorter frame always fits them better - this says which.
                upright = placed in 'lr'
                at = {'l': left, 'r': right, 't': top, 'b': bottom}[placed]
                size, limit = (span_x, width - 1.) if upright else (span_y, height - 1.)
                gap = at.copy() if placed in 'lt' else limit - at
                for line in (columns if upright else rows):
                    runs = maps.run(line, top, bottom, upright) if upright else maps.run(line, left, right, upright)
                    beyond = (line < at - 2.) if placed in 'lt' else (line > at + 2.)
                    gap = np.where(beyond & (runs >= .6), np.minimum(gap, np.abs(at - line)), gap)
                score = score * (.7 + .3 * np.exp(-gap / (GAP * size)))
            else:
                score = .6 * np.mean(weighed, axis=0) + .4 * np.min(weighed, axis=0)
            # One film base (or one holder) lies around a frame: the levels outside its sides agree.
            levels = np.array(outside)
            known = np.isfinite(levels)
            spread = np.where(known, levels, -np.inf).max(axis=0) - np.where(known, levels, np.inf).min(axis=0)
            around = np.where(known.sum(axis=0) >= 2, np.exp(-.5 * (spread / RING) ** 2), .6)
            score = score * suits * (.55 + .45 * around)
            for index in np.argsort(score)[::-1][:12]:
                if score[index] > 0:
                    best.append((float(score[index]), float(left[index]), float(top[index]), float(right[index]),
                                 float(bottom[index]), placed, sign))
    if not best:
        return None
    best.sort(reverse=True)
    area = lambda item: (item[3] - item[1]) * (item[4] - item[2])
    within = lambda item, other: (item[1] >= other[1] - 3 and item[2] >= other[2] - 3 and item[3] <= other[3] + 3
                                  and item[4] <= other[4] + 3 and area(item) < .97 * area(other))
    chosen = best[0]
    # What encloses a frame has the other polarity: a holder is dark around bright film base, the base bright around
    # the (negative) picture; a light table bright around the film, a slide's rebate dark around its picture. So a
    # well supported rectangle of the other polarity inside the best one, filling most of it, is the frame, and the
    # best one was the holder's opening.
    for _ in range(2):
        inner = [item for item in best if item[6] != chosen[6] and within(item, chosen)
                 and item[0] >= OPENING * chosen[0] and area(item) >= .45 * area(chosen)]
        if not inner:
            break
        chosen = inner[0]
    # A rectangle of the same polarity just inside it that is as good is the frame too (the outer one took a line of
    # the rebate for a side).
    chosen = min((item for item in best if item is chosen or (item[6] == chosen[6] and within(item, chosen)
                                                               and item[0] >= INNER * chosen[0]
                                                               and area(item) >= .7 * area(chosen))), key=area)
    score, left, top, right, bottom, placed, sign = chosen
    return left, top, right, bottom, score, placed, sign


def _measure(fine, box, angle, sign, placed, kind, hold=False):
    """The sides of a frame measured in the scan `fine` at a fraction of a pixel.

    `box`: (left, top, right, bottom) in the coordinates of the scan turned upright by `angle` about its middle.
    Returns (box, change of the angle in degrees, share of each side measured, placed side) with the box in the
    coordinates of the scan turned upright by the corrected angle (`hold`: the angle is not corrected)."""
    height, width = fine.shape
    centre = np.array([(width - 1) / 2, (height - 1) / 2])
    left, top, right, bottom = box
    reach = max(5., .014 * min(right - left, bottom - top))
    offsets = np.arange(-reach, reach + .25, .5)
    count = 160
    soft = cv2.GaussianBlur(fine, (0, 0), 1.)
    level = max(.004, .35 * _noise(fine))             # (the profiles are smoothed: their noise is a sixth of the scan's)
    found = {}
    for name in 'ltrb':
        upright = name in 'lr'
        start, stop = (top, bottom) if upright else (left, right)
        along = start + (stop - start) * np.linspace(.07, .93, count)
        base = {'l': left, 'r': right, 't': top, 'b': bottom}[name]
        inward = 1. if name in 'lt' else -1.
        # (points of the profiles in upright coordinates: the profile runs from outside to inside)
        across = np.broadcast_to(base + inward * offsets[None, :], (count, len(offsets)))
        beside = np.broadcast_to(along[:, None], (count, len(offsets)))
        points = np.stack((across, beside) if upright else (beside, across), axis=-1)
        scan = _turn(points.reshape(-1, 2), angle, centre).astype(np.float32).reshape(count, len(offsets), 2)
        profile = cv2.remap(soft, scan[..., 0], scan[..., 1], cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
        profile = cv2.blur(profile, (1, 7), borderType=cv2.BORDER_REPLICATE)   # along the side: the edge is straight, grain is not
        seen = sign * (profile[:, 2:] - profile[:, :-2])           # rising towards the inside, for the frame's polarity
        rows = np.arange(count)
        first = np.argmax(seen, axis=1)
        strong = seen[rows, first] > level                         # an edge the eye would see
        # Its place is read in linear light: a lens blurs light, so the steepest point there is the edge itself
        # (in the perceptual scale the steepest point of a bright picture against a black rebate lies a pixel out).
        light = profile * profile
        slope = sign * (light[:, 2:] - light[:, :-2])
        nearby = np.abs(np.arange(slope.shape[1])[None, :] - first[:, None]) <= 8      # the same edge: within 4 pixels
        peak = np.argmax(np.where(nearby, slope, -np.inf), axis=1)
        value = slope[rows, peak]
        good = strong & (value > 0) & (peak > 0) & (peak < slope.shape[1] - 1)
        before, after = slope[rows, np.maximum(peak - 1, 0)], slope[rows, np.minimum(peak + 1, slope.shape[1] - 1)]
        bend = before - 2 * value + after
        shift = np.where(np.abs(bend) > 1e-9, .5 * (before - after) / np.where(np.abs(bend) > 1e-9, bend, 1.), 0.)
        position = base + inward * (offsets[1:-1][peak] + np.clip(shift, -1, 1) * .5)
        found[name] = (along[good], position[good], value[good])
    # The lean the sides themselves have (each side: position = a + b * along; Theil-Sen, then the points near it).
    lines, tilts, weights = {}, [], []
    for name, (along, position, value) in found.items():
        if len(along) < .2 * count:
            continue
        i, j = np.triu_indices(len(along), 1)
        far = np.abs(along[j] - along[i]) > .2 * (along.max() - along.min() + 1e-9)
        if not far.any():
            continue
        b = float(np.median((position[j] - position[i])[far] / (along[j] - along[i])[far]))
        a = float(np.median(position - b * along))
        near = np.abs(position - a - b * along) <= 1.2
        if near.sum() < .2 * count:
            continue
        b, a = np.polyfit(along[near], position[near], 1)
        lines[name] = (float(a), float(b), int(near.sum()))
        tilts.append(degrees(atan(b)) * (1. if name in 'tb' else -1.))
        weights.append(near.sum() * ((right - left) if name in 'tb' else (bottom - top)))
    change = float(np.average(tilts, weights=weights)) if tilts else 0.
    change = 0. if hold else min(max(change, -1.5), 1.5)
    # Positions in the coordinates turned by the corrected angle: each side's points, turned, and their middle.
    measured, shares = {}, []
    for name in 'ltrb':
        if name not in lines:
            shares.append(0.)
            continue
        along, position, _ = found[name]
        a, b, _ = lines[name]
        near = np.abs(position - a - b * along) <= 1.2
        points = np.stack((position[near], along[near]) if name in 'lr' else (along[near], position[near]), axis=-1)
        turned = _turn(_turn(points, angle, centre), -(angle + change), centre)
        measured[name] = float(np.median(turned[:, 0 if name in 'lr' else 1]))
        shares.append(float(near.sum() / count))
    # A side without an edge of its own: where the opposite side and the proportions put it.
    middle = _turn(_turn([[(left + right) / 2, (top + bottom) / 2]], angle, centre), -(angle + change), centre)[0]
    rough = {'l': middle[0] - (right - left) / 2, 'r': middle[0] + (right - left) / 2,
             't': middle[1] - (bottom - top) / 2, 'b': middle[1] + (bottom - top) / 2}
    missing = [name for name in 'ltrb' if name not in measured]
    opposite = {'l': 'r', 'r': 'l', 't': 'b', 'b': 't'}
    if len(missing) == 1 and all(name in measured for name in 'ltrb' if name != missing[0]):
        name = missing[0]
        if name in 'lr':
            span, other = measured['b'] - measured['t'], rough['r'] - rough['l']
        else:
            span, other = measured['r'] - measured['l'], rough['b'] - rough['t']
        rough_ratio = max(span, other) / min(span, other)
        key = kind if kind != 'auto' else nearest(rough_ratio)[0]
        long_side = RATIOS[key]
        size = span * long_side if other > span else span / long_side
        if abs(log(size / other)) <= FAR:
            direction = 1. if name in 'rb' else -1.
            measured[name] = measured[opposite[name]] + direction * size
            placed = name
    for name in 'ltrb':
        measured.setdefault(name, rough[name])
    if placed and placed in lines:
        placed = ''
    return (measured['l'], measured['t'], measured['r'], measured['b']), change, tuple(shares), placed


def find(image, kind='auto', lean=None):
    """The picture frame of a film scan (a finished frame: rows, columns[, channels]; 8 or 16 bit or float), or
    None when no rectangle of the scan is supported well enough. `kind`: an id of FORMATS. `lean`: the scan's lean
    in degrees if it is known (0 for a scan that must not be turned)."""
    if kind not in RATIOS:
        raise ValueError(kind)
    height, width = image.shape[:2]
    if min(height, width) < 64:
        return None
    work, small = _luminance(image, WORK)
    fine, large = _luminance(image, FINE)
    angle = float(_lean(work) if lean is None else lean)
    fixed = lean is not None
    to_fine = lambda values: [(value + .5) * large / small - .5 for value in values]
    box = shares = placed = sign = score = None
    for reach in (3, 1):                # the second time with the lean the frame's own sides gave
        result = _search(_Maps(_upright(work, angle), reach), kind)
        if result is None:
            return None
        *box, score, placed, sign = result
        box, change, shares, placed = _measure(fine, to_fine(box), angle, sign, placed, kind, hold=lean is not None)
        if lean is not None:
            break
        angle += change
    if lean is None:                    # once more at the angle reached: these positions are the result
        box, change, shares, placed = _measure(fine, box, angle, sign, placed, kind)
        angle += change
    left, top, right, bottom = box
    if right - left < 8 or bottom - top < 8 or score < ACCEPT or sum(share >= .2 for share in shares) < 3:
        return None
    centre = np.array([(fine.shape[1] - 1) / 2, (fine.shape[0] - 1) / 2])
    corners = _turn([[left, top], [right, top], [right, bottom], [left, bottom]], angle, centre)
    corners = (corners + .5) / np.array([fine.shape[1], fine.shape[0]], float)
    ratio = max(right - left, bottom - top) / min(right - left, bottom - top)
    return Frame(tuple(map(tuple, corners.tolist())), float(angle), float(ratio),
                 kind if kind != 'auto' else nearest(ratio)[0], float(min(1., score)), shares, placed)


def inset(corners, amount=INSET):
    """A frame's corners (4, 2) in pixels, each side moved inwards by `amount` of the frame's short side."""
    corners = np.asarray(corners, float)
    across, down = corners[1] - corners[0], corners[3] - corners[0]
    wide, tall = np.hypot(*across), np.hypot(*down)
    step = amount * min(wide, tall)
    ax, ay = across / wide * step, down / tall * step
    return np.array([corners[0] + ax + ay, corners[1] - ax + ay, corners[2] - ax - ay, corners[3] + ax - ay])


def cut(frame, g, width, height, margin=INSET, straighten=True):
    """(geometry, crop) that cut a photo of `width` x `height` to a found frame.

    `g`: the photo's geometry; its turns and its mirror are kept, everything that resamples the picture is set
    back, and with `straighten` the straighten angle becomes the one that makes the frame upright. The crop is a
    window on that geometry's output (fractions), `margin` of the frame's short side inside the measured edges.
    Without `straighten` the picture is not turned and the crop is the upright rectangle inside the leaning frame."""
    plain = replace(g, angle=0., vertical=0., horizontal=0., rotate=0., aspect=0., scale=100., x=0., y=0.,
                    upright='off', guides=())
    corners = inset(np.asarray(frame.corners, float) * (width, height), margin)
    best = None
    for angle in ((-frame.angle, frame.angle) if straighten and abs(frame.angle) >= .005 else (0.,)):
        turned = replace(plain, angle=float(min(max(angle, -45.), 45.)))
        matrix, (out_width, out_height) = geo.matrix(turned, width, height)
        points = np.column_stack((corners, np.ones(4))) @ matrix.T
        points = points[:, :2] / points[:, 2:]
        xs, ys = np.sort(points[:, 0]), np.sort(points[:, 1])
        skew = (xs[1] - xs[0]) + (xs[3] - xs[2]) + (ys[1] - ys[0]) + (ys[3] - ys[2])
        if straighten and abs(frame.angle) >= .005:
            box = (xs[:2].mean(), ys[:2].mean(), xs[2:].mean(), ys[2:].mean())
        else:
            box = (xs[1], ys[1], xs[2], ys[2])              # the upright rectangle inside the leaning frame
        if best is None or skew < best[0]:
            best = skew, turned, (box[0] / out_width, box[1] / out_height, box[2] / out_width, box[3] / out_height)
    _, turned, crop = best
    return turned, tuple(float(min(max(value, 0.), 1.)) for value in crop)
