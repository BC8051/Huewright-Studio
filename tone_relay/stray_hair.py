"""AI stray hair of retouch method 2: find single strands beside the hair, and put the background back.

The step of 3.0.1 (`flyaways`, kept for photos retouched with it) looks for thin lines on a bright or dark ground
along the whole figure. It marks window frames, walls and lettering as well, marks other places on the preview
than on the export, and lets LaMa paint them. Here

  * the hair body is the parsed hair, corrected at the scale of the photo by colour: `towards hair` says how far a
    pixel lies between the local background and the local hair colour (the idea of `portrait_v2.flyaway`, whose own
    detector needs a parser this program may not ship);
  * a strand is a thin line of that quantity which can also be seen as a line in the photo itself, is crisp, and
    leads back to the hair body - touching clothes, skin or a prop does not count;
  * how much a line has to stand out follows the background beside it: the lines the scene has of its own, measured
    where nothing leads to the hair, set the threshold. Leaves, bricks or lettering behind the hair turn the step
    off there by themselves;
  * lines that are straight for longer than hair is are part of the scene (window frames, poles, seams);
  * the background is rebuilt from background only: its colour from around the strand, its grain and texture copied
    from a clean place next to it. No model takes part, so a drag shows what the export will have.

Everything is found once, on a frame with a long side of `SIDE`, and kept in `Analysis.found`: the preview, the
100 % view and the export mark the same strands. The settings only choose from what was found.
"""
from dataclasses import dataclass
from threading import Lock
import zlib

import cv2
import numpy as np

from .color import as_float, smoothstep, to_u16
from .imaging import resize_photo

SIDE = 1560             # px, long side of the frame strands are looked for on: the preview's own size
NAME = 'stray_hair'     # key in Analysis.found
REACH = .055            # of the long side: how far from the hair body a strand may lie (search 0; 1 doubles it)
FAINT = 2.2             # Lab units a strand must stand out from both its sides at amount 1 ...
PLAIN = 5.              # ... and at amount 0
TEXTURE = 2.4           # x the strength of the scene's own lines near the hair body ...
TEXTURE_FAR = 1.8       # ... and as many times more at REACH: the further from the hair, the surer it has to be
TWO_SIDED = .35         # share of the contrast that must be there in the photo itself, not only in the estimate
CRISP = 2.3             # Lab units per px on both flanks at .02 of the long side off the hair, twice that further out
WIDTHS = (.8, 1.3, 2.1, 3.)    # strand half widths, px
STRAIGHT = 42, .95      # half length in px and share of it on one straight line: upright or level, a scene line
LONG = 75, .95          # ... in any direction ...
ALIKE = 20, .92         # ... and in a direction the scene's own straight lines have
LOCK = 7                # px: anything an opening of this radius leaves is a lock of hair, not a stray one
DEPTH = .16, .26, .20   # hair cover up to which strands are taken: at amount 0, added at 1, width of the fade
DOUBTFUL = 4            # flag in StrayHair.width: straight like that, but perhaps a piece of a strand ...
BEND = .045             # ... which may be as long as this, of the long side
OUTER = .12, .3         # of the long side: how wide the scene further out is looked at
FOREIGN = 14.           # Lab units off the way from the background to the hair: another thing
FRAMING = .008          # of the long side: over this distance from the figure the step sets in
INSIDE = .015           # of the long side: this deep inside the person is not background
SKIN = .02              # of the long side: how far around skin nothing is taken
FACE = .07              # of the face's size: how far around it nothing is taken
SPECK = .012            # of the long side: marks smaller than this are no strand
SEEN = .08              # opacity from which a pixel is changed (and shown as marked)
AROUND = .012           # of the long side: how far from a strand its haze and tuft are taken along
RESTLESS = 2.5, 5.      # Lab units the background is off its own estimate: from here on only the strands themselves
DRAWN = .8, 1.6         # ... and the same for the strength of the scene's lines further out
HANGING = .045          # of the long side: how far past the end of a strand its faint tip may reach
BESIDE = .02            # of the long side: how near clean background has to be
KEEP = .5               # of the reach: how far from the hair body strands stay with hair protection 100

_making = Lock()


@dataclass(frozen=True, eq=False)
class StrayHair:
    """What was found on one photo, whatever the settings. Lists and bits instead of pictures: about 1 MB."""
    side: int                       # long side of the frame it was found on
    size: tuple[int, int]           # height, width of that frame
    box: tuple[int, int, int, int]  # x0, y0, x1, y1 of the part looked at, in that frame
    rows: np.ndarray                # one entry per pixel that lies on a line
    columns: np.ndarray
    contrast: np.ndarray            # 1/8 Lab units
    margin: np.ndarray              # contrast over what the scene's own lines ask for, 1/32
    width: np.ndarray               # index into WIDTHS, + DOUBTFUL where it runs as straight as lines of the scene
    body: np.ndarray                # packed bits: the hair body
    core: np.ndarray                # packed bits: its thick parts, never painted over
    barred: np.ndarray              # packed bits: the rest of the figure and lines of the scene
    donors: np.ndarray              # packed bits: background to rebuild from
    traces: np.ndarray              # packed bits: all lines and patches of hair colour, sure to be hair or not
    wisp: bytes                     # packed uint8 picture: how surely a pixel is thin hair before the background
    cover: np.ndarray               # uint8, a quarter of the size: how much hair there is around

    @property
    def nbytes(self):
        return sum(value.nbytes for value in vars(self).values() if isinstance(value, np.ndarray)) + len(self.wisp)

    def raster(self, name):
        shape = self.box[3] - self.box[1], self.box[2] - self.box[0]
        return np.unpackbits(getattr(self, name), count=shape[0] * shape[1]).reshape(shape).astype(bool)


@dataclass(frozen=True, eq=False)
class StrayPlan:
    """What is taken with the present settings, as a small picture that fits every size of the photo."""
    size: tuple[int, int]
    box: tuple[int, int, int, int]
    opacity: np.ndarray             # float32 0..1 on `box`: how far each pixel goes back to the background
    donors: np.ndarray              # bool on `box`

    def bounds(self, shape):
        """`box` in a frame of this shape: x0, y0, x1, y1."""
        sx, sy = shape[1] / self.size[1], shape[0] / self.size[0]
        return (max(0, int(self.box[0] * sx)), max(0, int(self.box[1] * sy)),
                min(shape[1], int(np.ceil(self.box[2] * sx))), min(shape[0], int(np.ceil(self.box[3] * sy))))

    def strips(self, shape, step=256):
        """The marked pixels of a frame of this shape, a few rows at a time: y and x in the frame, where each lies
        on `box`, and its opacity. That is read between the pixels of the small picture, so every size of the photo
        has the same marks."""
        left, top, right, bottom = self.bounds(shape)
        xx = ((np.arange(left, right, dtype=np.float32) + .5) * (self.size[1] / shape[1]) - .5 - self.box[0])
        for first in range(top, bottom, step):
            yy = ((np.arange(first, min(bottom, first + step), dtype=np.float32) + .5) * (self.size[0] / shape[0])
                  - .5 - self.box[1])
            if not self.opacity[max(0, int(yy[0]) - 1):int(yy[-1]) + 3].any():
                continue
            grid = [np.ascontiguousarray(np.broadcast_to(v, (len(yy), len(xx)))) for v in (xx, yy[:, None])]
            opacity = cv2.remap(self.opacity, *grid, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
            rows, columns = np.nonzero(opacity >= SEEN)
            if len(rows):
                yield rows + first, columns + left, xx[columns], yy[rows], opacity[rows, columns]

    def preview_mask(self, shape):
        mask = np.zeros(shape, np.uint8)
        for rows, columns, *_ in self.strips(shape):
            mask[rows, columns] = 1
        return mask


def _disc(radius):
    side = 2 * max(1, int(round(radius))) + 1
    return cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (side, side))


def _grow(mask, radius):
    return cv2.dilate(mask.astype(np.uint8), _disc(radius)).astype(bool)


def _shrink(mask, radius):
    return cv2.erode(mask.astype(np.uint8), _disc(radius)).astype(bool)


def _distance(mask):
    return cv2.distanceTransform((~mask).astype(np.uint8), cv2.DIST_L2, 5)


def _touching(lines, anchor, gap):
    """The connected lines (breaks of up to 2 x gap px do not count) that reach `anchor`."""
    joined = cv2.dilate(lines.astype(np.uint8), _disc(gap))
    count, labels = cv2.connectedComponents(joined, connectivity=8)
    reached = np.bincount(labels[anchor & (joined > 0)], minlength=count) > 0
    reached[0] = False
    return reached[labels] & lines


def _spread(values, weight, sigmas, need=.06):
    """Weighted mean of `values` around every pixel: the narrowest of `sigmas` that finds enough weight, blended
    into the next where it finds little. Large sigmas are worked out on a reduced picture."""
    height, width = weight.shape
    out, have = np.zeros(values.shape, np.float32), np.zeros(weight.shape, np.float32)
    weighted = values * (weight[..., None] if values.ndim == 3 else weight)
    for sigma in sigmas:
        factor = max(1, int(sigma // 3))
        small = max(4, width // factor), max(4, height // factor)

        def blur(plane):
            if factor == 1:
                return cv2.GaussianBlur(plane, (0, 0), sigma)
            reduced = cv2.GaussianBlur(cv2.resize(plane, small, interpolation=cv2.INTER_AREA), (0, 0), sigma / factor)
            return cv2.resize(reduced, (width, height), interpolation=cv2.INTER_LINEAR)
        amount = blur(weight)
        share = smoothstep(.3 * need, 2 * need, amount) * (1 - have)
        gain = share / np.maximum(amount, 1e-4)
        out += blur(weighted) * (gain[..., None] if values.ndim == 3 else gain)
        have += share
    have = np.maximum(have, 1e-4)
    return out / (have[..., None] if values.ndim == 3 else have)


def _lines(plane):
    """Thin bright lines of `plane`: how far they stand out from the nearer of their two sides, the direction
    across them and the index of their width. The edge of an area is higher than one side only and gives nothing."""
    height, width = plane.shape
    x, y = np.meshgrid(np.arange(width, dtype=np.float32), np.arange(height, dtype=np.float32))
    best = np.zeros(plane.shape, np.float32)
    nx, ny, index = np.ones_like(best), np.zeros_like(best), np.zeros(plane.shape, np.uint8)
    for number, sigma in enumerate(WIDTHS):
        smooth = cv2.GaussianBlur(plane, (0, 0), sigma)
        xx = cv2.Sobel(smooth, cv2.CV_32F, 2, 0, ksize=3)
        yy = cv2.Sobel(smooth, cv2.CV_32F, 0, 2, ksize=3)
        xy = cv2.Sobel(smooth, cv2.CV_32F, 1, 1, ksize=3)
        mean, split = (xx + yy) * .5, np.hypot((xx - yy) * .5, xy)
        main, other = mean + np.copysign(split, mean), mean - np.copysign(split, mean)
        angle = .5 * np.arctan2(2 * xy, xx - yy) + (mean < 0) * np.float32(np.pi / 2)
        ux, uy, away = np.cos(angle), np.sin(angle), 1.2 + 1.7 * sigma
        centre = cv2.GaussianBlur(plane, (0, 0), max(.5, .6 * sigma))
        side = cv2.GaussianBlur(plane, (0, 0), max(.6, .7 * sigma))
        one = cv2.remap(side, x + ux * away, y + uy * away, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
        two = cv2.remap(side, x - ux * away, y - uy * away, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
        sign = -np.sign(main)
        narrow = smoothstep(.25, .7, 1 - np.abs(other) / np.maximum(np.abs(main), 1e-5))
        contrast = np.maximum(np.minimum((centre - one) * sign, (centre - two) * sign), 0) * narrow
        better = contrast > np.abs(best)
        best[better] = (contrast * sign)[better]
        nx[better], ny[better], index[better] = ux[better], uy[better], number
    return best, nx, ny, index


def _along(contrast, nx, ny, length=6):
    """Mean of the contrast along each pixel's own line. A neighbour that runs another way counts against it, so
    noise and short pieces of texture lose most of theirs and a strand keeps it."""
    height, width = contrast.shape
    x, y = np.meshgrid(np.arange(width, dtype=np.float32), np.arange(height, dtype=np.float32))
    c2, s2 = nx * nx - ny * ny, 2 * nx * ny
    even, odd, total = contrast * c2, contrast * s2, contrast.copy()
    for step in range(1, length + 1):
        for way in (step, -step):
            xx, yy = x - ny * way, y + nx * way
            total += cv2.remap(even, xx, yy, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE) * c2
            total += cv2.remap(odd, xx, yy, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE) * s2
    return total / (2 * length + 1)


def _at(plane, x, y):
    """`plane` at a list of places (cv2.remap takes at most 32767 rows, so the list is folded)."""
    count, fold = len(x), 256
    if not count:
        return np.zeros((0,) + plane.shape[2:], np.float32)
    padded = -(-count // fold) * fold
    xx, yy = (np.resize(v, padded).astype(np.float32).reshape(-1, fold) for v in (x, y))
    parts = [cv2.remap(plane, xx[i:i + 16384], yy[i:i + 16384], cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
             for i in range(0, len(xx), 16384)]
    return np.concatenate(parts).reshape((padded,) + plane.shape[2:])[:count]


def _straightness(lines, nx, ny, rows, columns, half, turns, step=3):
    """Share of the straight stretch of +-`half` px through each place that lies on lines of the same direction,
    for the best of a few small `turns`, and the direction of that stretch."""
    height, width = lines.shape
    c2, s2 = nx * nx - ny * ny, 2 * nx * ny
    tx, ty = -ny[rows, columns], nx[rows, columns]
    best, bx, by = np.zeros(len(rows), np.float32), tx.copy(), ty.copy()
    places = range(-half, half + 1, step)
    for turn in turns:
        ux, uy = tx * np.cos(turn) - ty * np.sin(turn), tx * np.sin(turn) + ty * np.cos(turn)
        cc, ss, share = uy * uy - ux * ux, -2 * ux * uy, np.zeros(len(rows), np.float32)
        for place in places:
            i, j = np.rint(rows + uy * place).astype(np.intp), np.rint(columns + ux * place).astype(np.intp)
            inside = (i >= 0) & (i < height) & (j >= 0) & (j < width)
            i, j = i.clip(0, height - 1), j.clip(0, width - 1)
            share += inside & lines[i, j] & (c2[i, j] * cc + s2[i, j] * ss > .8)
        share /= len(places)
        better = share > best
        best[better], bx[better], by[better] = share[better], ux[better], uy[better]
    return best, bx, by


def _hair_core(hair):
    core = cv2.morphologyEx((hair > .5).astype(np.uint8), cv2.MORPH_OPEN, _disc(5))
    count, labels, stats, _ = cv2.connectedComponentsWithStats(core, 8)
    if count < 2:
        return None
    area = stats[:, cv2.CC_STAT_AREA].copy()
    area[0] = 0
    keep = area >= max(150, .075 * area.max())
    return keep[labels] if keep.any() else None


def _find(frame, segments, person=None):
    """`StrayHair` of a frame of the fixed size, or None when it has no hair."""
    height, width = frame.shape[:2]
    side = max(height, width)
    scaled = cv2.resize(segments.hair, (width, height), interpolation=cv2.INTER_LINEAR)
    core = _hair_core(scaled)
    if core is None:
        return None
    x, y, w, h = cv2.boundingRect(core.astype(np.uint8))
    pad = int(2.6 * REACH * side)
    box = max(0, x - pad), max(0, y - pad), min(width, x + w + pad), min(height, y + h + pad)
    part = np.s_[box[1]:box[3], box[0]:box[2]]
    core, hair = core[part], scaled[part]
    background, skin, protected = (cv2.resize(layer, (width, height), interpolation=cv2.INTER_LINEAR)[part]
                                   for layer in (segments.background, segments.skin, segments.protected))
    figure = np.maximum(skin, protected)
    if person is not None:
        # The other person model sees less of an outline, but it knows a neck the hair parser took for background.
        inside = cv2.resize(person, (width, height), interpolation=cv2.INTER_LINEAR)[part] > .9
        figure = np.maximum(figure, (_distance(~inside) > INSIDE * side) & (hair < .3))
    face = (None if segments.face_skin is None else
            cv2.resize(segments.face_skin, (width, height), interpolation=cv2.INTER_LINEAR)[part] > .5)
    lab = cv2.cvtColor(as_float(frame[part]), cv2.COLOR_RGB2LAB)

    # The hair body. The parser works on 256 px and is several px off here, so its outline is only a start: from a
    # first estimate of both colours, what is nearer to the hair than to the background and not thin is body.
    inner = _shrink(core, 7)
    inner = inner if np.count_nonzero(inner) >= 200 else core
    sure = (background > .9) & (_distance(core) > .012 * side) & (_distance(figure > .5) > .008 * side)
    behind = _spread(lab, sure.astype(np.float32), (8., 20., 60., 200.))
    colour = _spread(lab, (inner & (hair > .8)).astype(np.float32), (12., 40., 120., 400.))
    axis = colour - behind
    length = np.linalg.norm(axis, axis=2)
    towards = ((lab - behind) * axis).sum(2) / np.maximum(length * length, 1e-3)
    solid = np.where(length > 14, (towards > .5) & (hair > .15), core) | _shrink(core, .008 * side)
    body = cv2.morphologyEx(solid.astype(np.uint8), cv2.MORPH_OPEN, _disc(5))
    count, labels = cv2.connectedComponents(body)
    keep = np.bincount(labels[core], minlength=count) > 50
    keep[0] = False
    body = keep[labels]
    if not body.any():
        return None

    # The background once more, now from right beside the hair and without anything that looks like hair.
    other = _grow(figure > .4, 6)
    donors = ~_grow(towards > .25, 3) & ~_grow(body, 4) & ~other & (background > .35)
    behind = _spread(lab, np.maximum(donors, .15 * sure).astype(np.float32), (7., 16., 45., 150.))
    inner = _shrink(body, 5)
    inner = inner if np.count_nonzero(inner) >= 200 else body
    colour = _spread(lab, (inner & (hair > .5)).astype(np.float32), (12., 40., 120., 400.))
    axis = colour - behind
    length = np.linalg.norm(axis, axis=2)
    axis /= np.maximum(length, 1e-3)[..., None]
    towards = ((lab - behind) * axis).sum(2)            # Lab units from the background towards the hair colour
    contrast, nx, ny, index = _lines(towards)
    contrast = _along(contrast, nx, ny)

    distance = _distance(body)
    # Never touched: skin, clothes and props as parsed, and whatever has a colour that lies neither at the background
    # nor on the way from there to the hair - skin, a horn, a ribbon the parser took for hair or background.
    beside = np.linalg.norm(lab - behind - towards[..., None] * axis, axis=2)
    foreign = np.uint8(cv2.GaussianBlur(beside, (0, 0), 1.) > FOREIGN)
    foreign = cv2.morphologyEx(foreign, cv2.MORPH_OPEN, _disc(3)) > 0
    barred = _grow(figure > np.maximum(background, hair), .004 * side) | _grow(foreign & ~body, 3)
    # Strands right beside skin frame the face or are lashes and brows in profile, and there is hardly background to
    # put in their place.
    margins = [(skin > .5, SKIN * side)]
    if face is not None:
        margins.append((face, FACE * np.sqrt(np.count_nonzero(face))))
    for shown, margin in margins:
        if shown.any():
            barred |= _distance(shown) < margin
    donors &= ~barred
    open_ = ~body & ~barred & (length > 9) & (distance < 2.5 * REACH * side)

    # The scene's own lines: whatever does not lead to the hair body, some way off it.
    lines = (contrast > .55 * FAINT) & ~body
    mine = _touching(lines & (distance < 1.4 * REACH * side), distance < 3.5, 3)
    scene = (background > .6) & (distance > .02 * side) & ~barred & ~_grow(mine, 5)
    ring = scene & (distance > .05 * side)
    around = .018 * side, .04 * side, .12 * side
    near, wide = (np.sqrt(np.sqrt(np.maximum(_spread(contrast ** 4, where.astype(np.float32), sigmas, need=.12), 0)))
                  for where, sigmas in ((scene, around), (ring, tuple(v * side for v in OUTER))))
    # Ends of strands that lie apart also land in `scene`: they raise the threshold less where it is calm further
    # out. And lines of the scene that meet the hair do not: where it is full of lines further out, that counts.
    level = np.maximum(np.where(near > wide, np.sqrt(near * np.maximum(wide, .2)), near), wide)
    far = np.clip(distance / (REACH * side), 0, 2)
    asked = np.maximum(level * TEXTURE * (1 + (TEXTURE_FAR - 1) * np.minimum(far, 1)), .1)

    traces = open_ & (contrast > .5 * np.maximum(FAINT, asked)) & (towards > .11 * np.maximum(length, 4))
    rows, columns = np.nonzero(traces)
    if not len(rows):
        return None
    off = distance[rows, columns]
    good = _seen_in_photo(lab, axis, nx, ny, index, rows, columns, contrast, off)
    good &= _crisp(towards, nx, ny, index, rows, columns) >= (CRISP * np.minimum(off / (.02 * side), 2)
                                                                * np.clip(wide[rows, columns], .35, 1))
    drawn = np.abs(contrast) > .5 * np.maximum(FAINT, 2 * level)
    long_, short = _scene_lines(drawn, _scene_directions(drawn, scene, nx, ny), nx, ny, rows, columns, off,
                                wide[rows, columns] > .8)
    good &= ~long_[rows, columns]
    rows, columns = rows[good], columns[good]
    doubtful = short[rows, columns]
    if not len(rows):
        return None
    strength, over = contrast[rows, columns], contrast[rows, columns] / asked[rows, columns]
    over[towards[rows, columns] < .18 * length[rows, columns]] *= .5      # hardly like hair: no strand starts there
    # Everything thin and hair-coloured, line or not: haze, tufts, the tips of strands. Beside a strand that is taken
    # it goes too, else its remains hang in the air. It has to leave the background by more than the background
    # leaves its own estimate there, so on a restless ground only the strands themselves are left.
    noise = 1.25 * np.maximum(_spread(np.abs(towards), scene.astype(np.float32), around, need=.12), 0)
    wisp = smoothstep(1. + noise, 3. + 2.5 * noise, cv2.GaussianBlur(towards, (0, 0), .7))
    wisp *= (1 - smoothstep(*RESTLESS, noise)) * (1 - smoothstep(*DRAWN, wide))
    # What the background is rebuilt from: hair is fine structure or solid. A dark, soft part of the scene behind dark
    # hair is neither and has to stay in, or the fill is made of the bright parts alone and shows as pale smears.
    fine = towards - cv2.morphologyEx(towards, cv2.MORPH_OPEN, _disc(7))
    hairy = _grow((fine > 2.5 + 2 * noise) | (contrast > .55 * FAINT), 2)
    donors = (~hairy & ~_grow(towards > .6 * np.maximum(length, 20), 3) & ~_grow(body, 4) & ~other & ~barred
              & (background > .35))
    share = np.clip(towards / np.maximum(length, 4), 0, 1)
    wide = cv2.GaussianBlur(cv2.morphologyEx(share, cv2.MORPH_OPEN, _disc(LOCK)), (0, 0), 3.)
    wisp *= (1 - smoothstep(.25, .7, wide)) * (length > 9) * ~(barred | short)
    size = float(np.clip(.04 * np.sqrt(np.count_nonzero(body)), 4, 24))
    cover = _spread(np.maximum(share * ~barred, body), np.ones(body.shape, np.float32), (size,))
    # The blunt ends an opening gives to thin locks are not outline: only what is wider than the look-around is kept
    # at any price, the rest by how much hair there is around it.
    core = cv2.morphologyEx(body.astype(np.uint8), cv2.MORPH_OPEN, _disc(max(5, .5 * size)))
    quarter = max(1, body.shape[1] // 4), max(1, body.shape[0] // 4)
    return StrayHair(side, (height, width), box, rows.astype(np.uint16), columns.astype(np.uint16),
                     np.minimum(strength * 8, 255).astype(np.uint8), np.minimum(over * 32, 255).astype(np.uint8),
                     index[rows, columns] | (doubtful * DOUBTFUL).astype(np.uint8),
                     np.packbits(body), np.packbits(core), np.packbits(barred | long_), np.packbits(donors),
                     np.packbits(traces | ((share > .35) & (length > 14) & ~body)),
                     zlib.compress(np.rint(wisp * 255).astype(np.uint8).tobytes(), 1),
                     np.rint(cv2.resize(cover, quarter, interpolation=cv2.INTER_AREA) * 255).astype(np.uint8))


def _seen_in_photo(lab, axis, nx, ny, index, rows, columns, contrast, off):
    """Whether the line is there in the photo. Where a bright and a dark part of the background meet, the estimate
    of the background lies between them and the dark side looks like a line of dark hair (blurred leaves)."""
    x, y = columns.astype(np.float32), rows.astype(np.float32)
    ux, uy, along = nx[rows, columns], ny[rows, columns], axis[rows, columns]
    width = np.take(np.array(WIDTHS, np.float32), index[rows, columns])
    found = np.zeros(len(rows), np.float32)
    for sharp, sigma in ((True, .8), (False, 1.6)):
        these = (width < 2) == sharp
        if not these.any():
            continue
        smooth, away = cv2.GaussianBlur(lab, (0, 0), sigma), 1.2 + 1.7 * width[these]
        px, py, vx, vy, u = x[these], y[these], ux[these], uy[these], along[these]
        level = [sum((_at(smooth, px + vx * d - vy * q, py + vy * d + vx * q) * u).sum(1) for q in (-4, 0, 4)) / 3
                 for d in (0 * away, away, -away)]
        found[these] = level[0] - np.maximum(level[1], level[2])
    return found >= TWO_SIDED * contrast[rows, columns] * np.minimum(off / 15, 1)


def _crisp(towards, nx, ny, index, rows, columns):
    """How steep the flatter flank is, Lab units per px. Strands are in focus with the head; what lies behind it
    seldom is."""
    x, y = columns.astype(np.float32), rows.astype(np.float32)
    ux, uy = nx[rows, columns], ny[rows, columns]
    smooth, places = cv2.GaussianBlur(towards, (0, 0), .7), np.arange(-8, 9)
    profile = np.stack([sum(_at(smooth, x + ux * d - uy * q, y + uy * d + ux * q) for q in (-6, -3, 0, 3, 6)) / 5
                        for d in places], axis=1)
    slope, reach = np.abs(np.diff(profile, axis=1)), np.rint(np.take(WIDTHS, index[rows, columns]) * 1.7 + 2)
    from_line = np.abs(places[:-1] + .5)
    slope = np.where(from_line[None] < reach[:, None], slope, 0)
    return np.minimum(slope[:, :8].max(1), slope[:, 8:].max(1))


def _scene_directions(lines, scene, nx, ny):
    """Which of 60 directions (3 degrees each) the straight lines of the scene run in: window bars, seams, walls."""
    rows, columns = np.nonzero(lines & scene)
    if len(rows) < 200:
        return np.zeros(60, bool)
    some = np.linspace(0, len(rows) - 1, min(len(rows), 6000)).astype(np.intp)
    straight, ux, uy = _straightness(lines, nx, ny, rows[some], columns[some], 36, np.arange(-2, 3) * .04)
    straight = straight >= .92
    if np.count_nonzero(straight) < 25:
        return np.zeros(60, bool)
    count = np.bincount(_direction(ux[straight], uy[straight]), minlength=60)
    count = count + np.roll(count, 1) + np.roll(count, -1)
    return count >= max(15, .15 * np.count_nonzero(straight))


def _direction(ux, uy):
    return np.floor(np.arctan2(uy, ux) % np.pi * (60 / np.pi)).astype(np.intp) % 60


def _scene_lines(lines, directions, nx, ny, rows, columns, off, drawn):
    """Straight lines of the scene that run behind or into the hair, drawn a little wider and longer. A short one
    counts when it runs like other lines of the scene, or is upright or level where the scene has lines (`drawn`):
    a strand blown out on a plain ground can be as straight. Returns the long and the short ones."""
    marks = np.zeros((2,) + lines.shape, np.uint8)
    away = off > 10
    rows, columns, drawn = rows[away], columns[away], drawn[away]
    if not len(rows):
        return marks.astype(bool)
    straight, ux, uy = _straightness(lines, nx, ny, rows, columns, STRAIGHT[0], np.arange(-3, 4) * .03)
    certain = np.zeros(len(rows), bool)
    rail = drawn & (straight >= STRAIGHT[1]) & (np.minimum(np.abs(ux), np.abs(uy)) < .07)
    for half, share, turns, wanted in ((LONG[0], LONG[1], np.arange(-2, 3) * .025, None),
                                       (ALIKE[0], ALIKE[1], np.arange(-2, 3) * .04, directions)):
        if wanted is not None and not wanted.any():
            continue
        straight, vx, vy = _straightness(lines, nx, ny, rows, columns, half, turns)
        more = ~rail & (straight >= share)
        if wanted is not None:
            more &= drawn & wanted[_direction(vx, vy)]
        else:
            certain = straight >= share
        ux[more], uy[more], rail = vx[more], vy[more], rail | more
    for i in np.flatnonzero(rail):
        dx, dy = ux[i] * (STRAIGHT[0] + 3), uy[i] * (STRAIGHT[0] + 3)
        ends = [(round(columns[i] + way * dx), round(rows[i] + way * dy)) for way in (-1, 1)]
        cv2.line(marks[0 if certain[i] else 1], *ends, 1, 7)
    return marks.astype(bool)


def find_stray_hair(image, analysis):
    """What is on this photo, found once and kept in `analysis.found`. Preview and export may ask at the same
    moment: the second one waits and gets the first one's. A drag frame is smaller than the preview; what was
    found on it is replaced as soon as a larger frame asks."""
    side = min(SIDE, max(image.shape[:2]))
    held = analysis.found.get(NAME)
    if held is None or held[0] < side:
        with _making:
            held = analysis.found.get(NAME)
            if held is None or held[0] < side:
                held = side, _find(resize_photo(image, SIDE), analysis.segments, analysis.person)
                analysis.found[NAME] = held
    return held[1]


def plan_stray_hair(image, analysis, amount, *, search=0., protect=0., exclusions=()):
    """The strands to take with these settings (`StrayPlan`), or None."""
    if not amount > 0 or analysis.segments is None:
        return None
    found = find_stray_hair(image, analysis)
    if found is None:
        return None
    body = found.raster('body')
    contrast, margin = np.zeros(body.shape, np.float32), np.zeros(body.shape, np.float32)
    contrast[found.rows, found.columns] = found.contrast / np.float32(8)
    margin[found.rows, found.columns] = found.margin / np.float32(32)
    doubtful = np.zeros(body.shape, bool)
    doubtful[found.rows, found.columns] = found.width >= DOUBTFUL
    floor, reach = FAINT + (PLAIN - FAINT) * (1 - min(1., amount)), REACH * (1 + search) * found.side
    distance = _distance(body)
    # A strand that starts within reach is followed to its end.
    weak = (contrast > .5 * floor) & (margin > .5) & (distance < 1.6 * reach)
    sure = weak & ~doubtful
    strands = _touching(sure, sure & (contrast > floor) & (margin > 1) & (distance < reach), 1)
    strands = _touching(strands, distance < 3.5, 1)
    if not strands.any():
        return None
    strands |= _bends_of(strands, weak & doubtful, distance, found.side)
    index = np.zeros(body.shape, np.uint8)
    index[found.rows, found.columns] = found.width
    index &= DOUBTFUL - 1
    # The strand with its soft edge and the outline cameras draw beside it ...
    lines = np.zeros(body.shape, bool)
    for number, width in enumerate(WIDTHS):
        lines |= _grow(strands & (index == number), .7 * width + 1.2)
    # ... and what else is thin and hair-coloured around it, up to where the hair closes. Only where there is clean
    # background close by to put in its place: not in front of the face, the neck or clothes.
    donors = found.raster('donors')
    barred = found.raster('barred')
    free = ~found.raster('core') & ~barred & (_distance(donors) < BESIDE * found.side)
    wisp = np.frombuffer(zlib.decompress(found.wisp), np.uint8).reshape(body.shape) / np.float32(255)
    cover = cv2.resize(found.cover, body.shape[::-1], interpolation=cv2.INTER_LINEAR) / np.float32(255)
    limit = DEPTH[0] + DEPTH[1] * min(1., amount)
    outside = 1 - smoothstep(limit, limit + DEPTH[2], cover)
    near = 1 - smoothstep(.5, 1, _distance(strands) / (AROUND * found.side))
    opacity = np.maximum(cv2.GaussianBlur(lines.astype(np.float32), (0, 0), .8) * lines,
                         cv2.dilate(np.maximum(wisp, body), _disc(1)) * near) * outside * free
    # Softly, and not right beside skin and clothes: strands that frame the face belong to the hair style.
    opacity *= smoothstep(0, FRAMING * found.side, _distance(barred))
    opacity *= 1 - smoothstep(.6 * BESIDE, BESIDE, _distance(donors) / found.side)
    opacity = _nothing_left_hanging(opacity, wisp * free, strands, body, distance, found.side)
    opacity = _all_or_nothing(opacity, found.raster('traces'), free, body, found.side)
    if protect > 0:
        # Hair that belongs to the outline stays: only what leads further away is taken, and only out there.
        margin = KEEP * min(1., protect) * REACH * found.side
        opacity *= smoothstep(margin, 1.25 * margin, distance)
    height, width = found.size
    for stroke in exclusions:
        if stroke.points:
            points = np.rint(np.asarray(stroke.points) * [width - 1, height - 1] - found.box[:2]).astype(np.int32)
            radius = max(1, round(stroke.radius * min(height, width)))
            cv2.polylines(opacity, [points], False, 0, 2 * radius)
            for point in (points[0], points[-1]):
                cv2.circle(opacity, tuple(int(v) for v in point), radius, 0, -1)
    opacity[opacity < SEEN] = 0
    if not opacity.any():
        return None
    return StrayPlan(found.size, found.box, opacity, donors & ~_grow(opacity > 0, 1))


def _all_or_nothing(opacity, traces, free, body, side):
    """Nothing may hang in mid-air that hangs on the hair body now. A little of it - the bit between two crossings, a
    tip - is taken as well. Where it is much, or something that must stay (the thick end of a lock), the strand that
    held it is given up: half a tangle looks worse than the tangle. Specks go too."""
    root = _grow(body, 3)
    for _ in range(4):
        taken = opacity > .3
        count, pieces = cv2.connectedComponents(np.uint8(taken & ~body), connectivity=8)
        if count < 2:
            break
        lost = _touching(traces | body, root, 1) & ~taken & ~body
        lost &= ~_touching((traces | body) & ~taken, root & ~taken, 1)
        parts, lots, stats, _ = cv2.connectedComponentsWithStats(lost.astype(np.uint8), connectivity=8)
        if parts < 2:
            break
        # Which piece cut off which lot: they meet within 2 px.
        around = cv2.dilate(pieces.astype(np.float32), _disc(2)).astype(np.intp)
        meet, area = lost & (around > 0), stats[:, cv2.CC_STAT_AREA]
        spoilt = np.zeros(count, bool)
        cut = np.unique(np.stack((around[meet], lots[meet])), axis=1)
        stays = np.bincount(lots[lost & ~free], minlength=parts) > .3 * area
        long_ = np.hypot(stats[:, cv2.CC_STAT_WIDTH], stats[:, cv2.CC_STAT_HEIGHT]) > HANGING * side
        much = (stays | long_)[cut[1]] & (area[cut[1]] > 12)
        spoilt[cut[0][much]] = True
        if spoilt.any():
            opacity = np.where(_distance(spoilt[pieces]) < 4, 0, opacity)
            continue
        small = np.zeros(parts, bool)
        small[cut[1]] = True
        small[0] = False
        more = small[lots] & free
        if not more.any():
            break
        opacity = np.maximum(opacity, cv2.GaussianBlur(_grow(more, 1.5).astype(np.float32), (0, 0), .8) * free)
    count, pieces, stats, _ = cv2.connectedComponentsWithStats((opacity >= SEEN).astype(np.uint8), connectivity=8)
    speck = np.hypot(stats[:, cv2.CC_STAT_WIDTH], stats[:, cv2.CC_STAT_HEIGHT]) < SPECK * side
    return np.where(speck[pieces], 0, opacity)


def _bends_of(strands, pieces, distance, side):
    """Short pieces of the strands that happen to run like a line of the scene: they leave a strand, not the hair."""
    joined = cv2.dilate(pieces.astype(np.uint8), _disc(1))
    count, labels, stats, _ = cv2.connectedComponentsWithStats(joined, connectivity=8)
    met = np.bincount(labels[_grow(strands, 3)], minlength=count) > 0
    rooted = np.bincount(labels[distance < 3.5], minlength=count) > 0
    short = np.hypot(stats[:, cv2.CC_STAT_WIDTH], stats[:, cv2.CC_STAT_HEIGHT]) < BEND * side
    part = met & ~rooted & short
    part[0] = False
    return part[labels] & pieces


def _nothing_left_hanging(opacity, wisp, lines, body, distance, side):
    """Take the pieces of hair as well that would no longer be joined to the hair body: the faint tip of a strand,
    the bit between two crossings. Only pieces that are small and thin themselves: a horizon or a light in the
    background that a strand happens to run into is neither."""
    for _ in range(2):
        left = (wisp * (1 - opacity) > .3) & (distance < 2.4 * REACH * side)
        joined = cv2.dilate((left | body).astype(np.uint8), _disc(1))
        count, labels = cv2.connectedComponents(joined, connectivity=8)
        labels[~left] = 0
        size = np.bincount(labels.ravel(), minlength=count)
        held = np.bincount(labels[_grow(body, 2)], minlength=count) > 0
        beside = np.bincount(labels[_grow(opacity > .5, 3)], minlength=count) > 0
        thick = cv2.morphologyEx(left.astype(np.uint8), cv2.MORPH_OPEN, _disc(3)) > 0
        broad = np.bincount(labels[thick], minlength=count)
        gone = np.bincount(labels[_distance(lines) > HANGING * side], minlength=count) > 0
        loose = beside & ~held & ~gone & (broad < .25 * size)
        loose[0] = False
        if not loose.any():
            break
        more = np.where(loose[labels], wisp, 0).astype(np.float32)
        opacity = np.maximum(opacity, cv2.dilate(more, _disc(1)) * (wisp > 0))
    return opacity


# Where the grain of a repaired pixel is copied from: the nearest of these places that is clean background.
_OFFSETS = [(round(r * np.cos(a)), round(r * np.sin(a)))
            for r in (8, 13, 20, 30, 44) for a in np.arange(8) * np.pi / 4]


def clear_stray_hair(image, plan, amount, *, feathering=0., grain=0.):
    """Put background in the place of the strands of `plan`, in `image` itself. Pixels off the marks stay as they
    are. The colour comes from a frame of the plan's size whatever the size of `image`, so preview and export are
    given the same one; the grain and fine texture are the photo's own, copied from clean background beside it."""
    if plan is None or amount <= 0:
        return
    shape = image.shape[:2]
    left, top, right, bottom = plan.bounds(shape)
    height, width = plan.opacity.shape
    small = as_float(cv2.resize(image[top:bottom, left:right], (width, height), interpolation=cv2.INTER_AREA))
    ground, known = _ground(small, plan.donors.astype(np.float32))
    source = _grain_source(plan)
    softened = plan.opacity * smoothstep(0, .6, amount) * known
    if feathering > 0:
        softened = np.minimum(softened, cv2.GaussianBlur(softened, (0, 0), .5 + 3 * feathering))
    sx, sy = shape[1] / plan.size[1], shape[0] / plan.size[0]
    for rows, columns, x, y, _ in plan.strips(shape):
        fill = _at(ground, x, y)
        offset = source[np.rint(y).astype(np.intp).clip(0, height - 1), np.rint(x).astype(np.intp).clip(0, width - 1)]
        clean = offset.any(axis=1)
        i = np.rint(rows + offset[:, 1] * sy).astype(np.intp).clip(0, shape[0] - 1)
        j = np.rint(columns + offset[:, 0] * sx).astype(np.intp).clip(0, shape[1] - 1)
        texture = as_float(image[i, j]) - _at(ground, x + offset[:, 0], y + offset[:, 1])
        fill += np.where(clean[:, None], texture, 0) * (1 + grain)
        before = as_float(image[rows, columns])
        image[rows, columns] = to_u16(before + (fill - before) * _at(softened, x, y)[:, None])


def _ground(small, donors):
    """The background put in the place of the strands, and where there is one (0 or 1). A dense tangle can have none
    close by, for its own surroundings are no donors: there it comes from further away, and where that finds
    nothing either the photo stays as it is (a mean of nothing is black)."""
    def mean(sigmas):
        both = _spread(np.dstack((small, np.ones(donors.shape, np.float32))), donors, sigmas, need=.1)
        return both[..., :3], both[..., 3:] > .99
    ground, near = mean((2.5, 6., 16., 48.))
    if near.all():
        return ground, np.ones(donors.shape, np.float32)
    wide, far = mean((150.,))
    return np.where(near, ground, wide), (near | far)[..., 0].astype(np.float32)


def _grain_source(plan):
    """For every marked pixel the offset to clean background its grain is copied from; (0, 0) where there is none."""
    height, width = plan.opacity.shape
    clean = _shrink(plan.donors, 1)
    rows, columns = np.nonzero(plan.opacity)
    source = np.zeros((height, width, 2), np.float32)
    open_ = np.ones(len(rows), bool)
    for dx, dy in _OFFSETS:
        i, j = rows + dy, columns + dx
        good = open_ & (i >= 0) & (i < height) & (j >= 0) & (j < width)
        good[good] = clean[i[good], j[good]]
        source[rows[good], columns[good]] = dx, dy
        open_ &= ~good
    return source
