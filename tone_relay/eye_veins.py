"""眼白血絲 (3.3): the red vessels on the white of the eye are taken out, and nothing else.

A vessel is thin, and it is red because blood takes green and blue out of the light: against the white beside it green
falls much and red little. A lash, a lash's shadow and eyeliner take all three alike. So a vessel is a ridge of red over
green, as thin as vessels are for an eye of this size, on a surface that has the colour of this eye's white; it is
brought to the surface that goes on beneath it, measured beside it. What is broad (the shade that makes the eye round,
a pink corner, the redness 淡眼白紅 is for) is no ridge and stays.

Where the eyes are is found once for a photo, on the shared frame (`skin_steps._found`). The white and the vessels are
measured on the pixels at hand, in what an eye needs of them: a vessel is a hundredth of an eye wide, and the shared
frame does not have it. The 100 % view and the export have the same pixels."""
from math import ceil
from weakref import ref

import cv2
import numpy as np

from .color import as_float, linear_to_srgb, smoothstep, srgb_to_linear
from .portrait_landmarks import EYE_OPENINGS
from .skin_steps import _FINDING, IRIS, _found, _mesh, _spread

SIDE = 96               # an eye is looked at with this many pixels to the radius of its iris at most
LEAST = 12              # with fewer nothing is done: a vessel is then a fraction of a pixel wide
LEAST_GRAIN = .012      # stops of red over green: what an eye without any grain is taken to have
CLEAR, ENDS = 5., 2.2   # how many times the grain a vessel stands out where it is clearest, and where it ends
FLOOR = .004            # of linear light, under the logarithms
GLARE = -.07            # log2 of the least of the three channels: 249 of 255


def find_eyes(frame, analysis):
    """(iris x, y, its radius, the opening) of each eye in fractions of the frame's sides (the radius: of its width)."""
    h, w = frame.shape[:2]
    size, eyes = np.array((w, h), np.float64), []
    for face in analysis.faces:
        points = _mesh(frame, face)
        if points is None:
            continue
        for ring, opening in zip(IRIS, EYE_OPENINGS):
            centre = points[ring[0]].astype(np.float64)
            radius = float(np.linalg.norm(points[list(ring[1:])] - centre, axis=1).mean())
            outline = points[list(opening)].astype(np.float64)
            # (closed or nearly so: there is no white to see)
            span = float(np.linalg.norm(outline[8] - outline[0]))
            if span < 2 or cv2.contourArea(outline.astype(np.float32)) < .11 * span ** 2:
                continue
            eyes.append((tuple((centre + .5) / size), radius / w, tuple(map(tuple, (outline + .5) / size))))
    return tuple(eyes)


def _disc(radius):
    side = 2 * max(1, round(radius)) + 1
    return cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (side, side))


def _outline_depth(outline, shape):
    """How deep a pixel lies inside an outline, in pixels (negative: outside)."""
    mask = np.zeros(shape, np.uint8)
    cv2.fillPoly(mask, [np.round(outline * 16).astype(np.int32)], 1, cv2.LINE_8, 4)
    return cv2.distanceTransform(mask, cv2.DIST_L2, 5) - cv2.distanceTransform(1 - mask, cv2.DIST_L2, 5)


def iris_of(logs, centre, radius, outline):
    """(centre, radius) of the iris, or of the lens on it, as the picture has it: the circle near the one of the contour
    model with the clearest edge on both sides. The model is off by up to a third of the radius, and does not know that
    a lens can be half as wide again."""
    step = max(1., radius / 20)
    size = max(8, round(logs.shape[1] / step)), max(8, round(logs.shape[0] / step))
    scale = np.array((size[0] / logs.shape[1], size[1] / logs.shape[0]))
    small = cv2.GaussianBlur(cv2.resize(logs, size, interpolation=cv2.INTER_AREA), (0, 0), .8)
    middle, own = (np.asarray(centre) + .5) * scale - .5, radius * scale[0]
    across = outline[8] - outline[0]
    tilt = np.arctan2(across[1], across[0])
    angles = np.concatenate([tilt + turn + np.linspace(-.85, .85, 15) for turn in (0., np.pi)])
    shifts = np.arange(-7, 8) * .05 * own
    radii = np.arange(.80, 1.52, .06) * own
    dy, dx, r, a = np.meshgrid(shifts, shifts, radii, angles, indexing='ij')
    x, y = middle[0] + dx, middle[1] + dy
    values = []
    for away in (-.09, .09):
        reach = r + away * own
        at = [np.float32(m.reshape(len(shifts), -1)) for m in (x + reach * np.cos(a), y + reach * np.sin(a))]
        values.append(cv2.remap(small, *at, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE).reshape(*r.shape, 3))
    change = values[1] - values[0]
    # Brighter outside, or of another colour: a pale lens has its colour, a blue one is dark in red.
    edge = np.clip(change[..., 1], -.6, 1.4) + .5 * np.minimum(np.abs(change[..., 0] - change[..., 1])
                                                               + np.abs(change[..., 2] - change[..., 1]), 1.)
    sides = edge.reshape(*r.shape[:3], 2, -1).mean(axis=-1)
    score = sides.mean(axis=-1) + .5 * sides.min(axis=-1)
    score -= 1.2 * (dx ** 2 + dy ** 2)[..., 0] / own ** 2 + .25 * np.square(r[..., 0] / own - 1.)    # (near the model's)
    i, j, k = np.unravel_index(int(np.argmax(score)), score.shape)
    found = np.array((middle[0] + shifts[j], middle[1] + shifts[i]))
    return (found + .5) / scale - .5, float(radii[k] / scale[0])


def _crossed(white, redder, darker, depth, radius):
    """Holes in the white that a strong vessel makes: red, small, with white all around and no lash through them. A
    reflection is not red either; the lid and the pink corner have no white beyond them. `darker`: stops of red light
    below the white, `redder`: of red over green above it."""
    lash = (darker > .5) & (darker > .8 * (darker + redder))
    count, labels, stats, _ = cv2.connectedComponentsWithStats(1 - white, connectivity=4)
    edge = np.unique(np.concatenate((labels[0], labels[-1], labels[:, 0], labels[:, -1])))
    holes = np.zeros(count, bool)
    for k in range(1, count):
        if k not in edge and stats[k, cv2.CC_STAT_AREA] < .15 * radius ** 2:
            part = labels == k
            holes[k] = np.median(redder[part]) > .12 and depth[part].min() > .10 * radius and not lash[part].any()
    return holes[labels] & (white == 0)


def white_of(logs, centre, radius, outline, trace=None):
    """(0..1: how safely a pixel is on the white, where it has its plain colour), or None without a white. `logs`: log2
    of the three channels."""
    h, w = logs.shape[:2]
    model = np.asarray(centre)
    centre, lens = iris_of(logs, centre, radius, outline)
    outline = outline + .7 * (centre - model)          # (the model puts the lids where it puts the iris)
    if trace is not None:
        trace.append((*centre, lens))
    soft = cv2.GaussianBlur(logs, (0, 0), max(.8, .03 * radius))
    red, blue, tone = soft[..., 0] - soft[..., 1], soft[..., 2] - soft[..., 1], soft[..., 1]
    depth = _outline_depth(outline, (h, w))
    y, x = np.mgrid[:h, :w].astype(np.float32)
    # From the edge of the iris or lens; where the model has it is left alone as well.
    away = np.minimum(np.hypot(x - centre[0], y - centre[1]) - lens, np.hypot(x - model[0], y - model[1]) - .95 * radius)
    across = outline[8] - outline[0]
    across = across / max(1e-6, np.linalg.norm(across))
    side = (x - centre[0]) * across[0] + (y - centre[1]) * across[1]
    # Glare has no vessels to show, and what lies between two spots of it only looks like one.
    glare = cv2.dilate(np.uint8(logs.min(axis=-1) > GLARE), _disc(.03 * radius)) > 0
    ring = (depth < -.35 * radius) & (depth > -1.1 * radius)
    if np.count_nonzero(ring) < 20:
        return None
    lit = tone[ring] >= np.median(tone[ring])
    skin = float(np.median(red[ring][lit]))
    white, plain = np.zeros((h, w), np.uint8), np.zeros((h, w), bool)
    for half in (side < 0, side >= 0):
        # (what it looks like is asked beside the iris: at the lid there may be white make-up)
        zone = half & (depth > .05 * radius) & (away > .10 * radius) & (away < .55 * radius)
        if np.count_nonzero(zone) < .06 * radius ** 2:
            continue
        bright = zone & (tone >= np.quantile(tone[zone], .5))
        own_red = float(np.quantile(red[bright], .35))
        good = bright & (red <= own_red + .06)
        own_tone, own_blue = float(np.median(tone[good])), float(np.median(blue[good]))
        if trace is not None:
            trace.append((skin, own_red, own_tone, own_blue))
        # Not less red than the skin (the eye is closed, or the model is beside it), in red light (which shows no
        # vessels), or in the dark.
        if own_red > skin - .12 or own_red > 1.2 or own_tone < -5.5:
            continue
        redder = red - own_red
        pale = half & (away > .04 * radius) & (tone > own_tone - 1.4) & (redder < min(.30, max(.08, .30 * (skin - own_red))))
        like = half & (away > .04 * radius) & (redder > -.25) & (np.abs(blue - own_blue) < .45) & (depth > -.22 * radius) & (
            np.abs(tone - own_tone + .2) < 1.2)
        # The white is what of that colour lies against the iris, and what a vessel cuts off from it towards the
        # corner. More that is pale may lie beyond the red line of the lid (its wet edge, white make-up).
        count, labels, stats, _ = cv2.connectedComponentsWithStats(np.uint8(like & pale), connectivity=4)
        if count < 2:
            continue
        beside = np.bincount(labels[away < .30 * radius], minlength=count)
        area = stats[:, cv2.CC_STAT_AREA]
        deep = np.bincount(labels.ravel(), depth.ravel(), count) / area
        beside[(deep < .08 * radius) | (np.arange(count) == 0)] = 0
        chosen = np.arange(count) == np.argmax(beside)
        if beside.max() < .02 * radius ** 2:
            continue
        place = np.round((side + 5 * radius) / (.05 * radius)).astype(int)
        place = np.maximum(place, 0)
        taken = np.bincount(place[chosen[labels]].ravel(), minlength=place.max() + 1) > 0
        shared = np.bincount(labels.ravel(), taken[place].ravel(), count) / area
        chosen |= (area > .01 * radius ** 2) & (((deep > .05 * radius) & (shared < .5)) | (deep > .20 * radius))
        chosen[0] = False
        own = chosen[labels]
        _, marks, sizes, _ = cv2.connectedComponentsWithStats(np.uint8(pale & ~own), connectivity=4)
        others = (marks > 0) & (sizes[marks, cv2.CC_STAT_AREA] > .05 * radius ** 2)
        near, far = (cv2.distanceTransform(np.uint8(~part), cv2.DIST_L2, 5) for part in (own, others))
        # What is pinker belongs to it as far as it lies close: towards a corner, under a bundle of vessels.
        # (measured beside the vessels, which are thinner than this opening)
        beneath = cv2.morphologyEx(redder, cv2.MORPH_OPEN, _disc(.05 * radius))
        like &= ((beneath < min(.75, max(.10, .72 * (skin - own_red)))) & (near < .5 * far)
                 & ((near < .20 * radius) | ((near < .9 * radius) & (depth > .06 * radius))))
        plain |= cv2.morphologyEx(np.uint8(own | (like & (depth > .14 * radius))), cv2.MORPH_CLOSE, _disc(.07 * radius)) > 0
        like = cv2.morphologyEx(np.uint8(like), cv2.MORPH_CLOSE, _disc(.08 * radius))
        crossed = _crossed(like, redder, own_tone + own_red - soft[..., 0], depth, radius)
        like |= np.uint8(crossed)
        plain |= crossed
        # (what is no wider than the gap between two lashes is not it)
        white |= cv2.morphologyEx(like, cv2.MORPH_OPEN, _disc(.07 * radius))
    if not white.any():
        return None
    white[(depth < -.22 * radius) | (away < .09 * radius)] = 0
    room = cv2.distanceTransform(cv2.copyMakeBorder(white, 1, 1, 1, 1, cv2.BORDER_CONSTANT), cv2.DIST_L2, 5)[1:-1, 1:-1]
    # (the pink corner beside the nose is the last of the opening on that side)
    corner = smoothstep(.30 * radius, .55 * radius, np.hypot(x - outline[8, 0], y - outline[8, 1]))
    return smoothstep(.04 * radius, .12 * radius, room) * corner * ~glare, plain


TURNS = 12              # directions a vessel is looked for in
WIDTHS = .8, 1.3, 2.1, 3.2          # sigma of a vessel's profile in pixels of the view, as far as the eye has them
LINE = .06              # of the iris' radius: a vessel is straight for so long (sigma)


def _bends(field, sigma):
    """The second derivatives (xx, xy, yy) of `field` under a Gaussian of `sigma`, scaled so that a straight vessel with
    that profile answers across its direction with its height, and any slope with nothing."""
    reach = ceil(4 * sigma)
    x = np.arange(-reach, reach + 1, dtype=np.float64)
    plain = np.exp(-.5 * (x / sigma) ** 2)
    slope, bend = x * plain / sigma, (1 - (x / sigma) ** 2) * plain
    bend -= plain * (bend.sum() / plain.sum())
    height, total = float((bend * plain).sum()), float(plain.sum())

    def filtered(across, down):
        return cv2.sepFilter2D(field, cv2.CV_32F, across, down, borderType=cv2.BORDER_REPLICATE)
    return (filtered(bend / height, plain / total), -filtered(slope / height, slope / total),
            filtered(plain / total, bend / height))


def _ridges(fields, sigmas, along, sure):
    """The clearest ridge through each pixel: its height in either field (red over green; green, downwards), how far it
    stands above the grain of the pixels `sure`, the index of its direction and that of its width."""
    shape = fields.shape[:2]
    best = np.full(shape, -np.inf, np.float32)
    high, deep = np.zeros(shape, np.float32), np.zeros(shape, np.float32)
    turn, width = np.zeros(shape, np.uint8), np.zeros(shape, np.uint8)
    for j, sigma in enumerate(sigmas):
        across = [_bends(np.ascontiguousarray(fields[..., c]), sigma) for c in range(2)]
        length = np.sqrt(max(along, 2 * sigma) ** 2 - sigma ** 2)       # (the Gaussian is a line of its own sigma already)
        count = max(1, ceil(2.2 * length / (1.2 * sigma)))
        steps = np.arange(-count, count + 1) * (2.2 * length / count)
        weights = np.exp(-.5 * (steps / length) ** 2)
        weights /= weights.sum()
        answers = []
        for k in range(TURNS):
            c, s = np.cos(k * np.pi / TURNS), np.sin(k * np.pi / TURNS)
            here = cv2.merge([s * s * xx - 2 * c * s * xy + c * c * yy for xx, xy, yy in across])
            total = np.zeros_like(here)
            for step, weight in zip(steps, weights):
                move = np.float32(((1, 0, step * c), (0, 1, step * s)))
                total += float(weight) * cv2.warpAffine(here, move, shape[::-1], flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP,
                                                        borderMode=cv2.BORDER_REPLICATE)
            answers.append(total)
        grain = np.hypot(min(1.4826 * float(np.median(np.abs(a[..., 0][sure]))) for a in answers), LEAST_GRAIN)
        for k, both in enumerate(answers):
            clear = np.minimum(both[..., 0], both[..., 1] * 1.6) / grain
            better = clear > best
            best[better], turn[better], width[better] = clear[better], k, j
            high[better], deep[better] = both[..., 0][better], both[..., 1][better]
    return high, deep, best, turn, width


def _went_on(fields, inside):
    """The fields with, outside the white, what is not above the white beside it (an iris, a blue lens) taken for more
    of the white: the edge of the white is then no ridge on either side."""
    return np.where(inside[..., None], fields, np.maximum(fields, _spread(fields, np.float32(inside))))


def _mean_along(turn, sigma=.45, along=2.):
    """The mean along a line, for the profile of a vessel without the grain."""
    reach = ceil(2.6 * along)
    y, x = np.mgrid[-reach:reach + 1, -reach:reach + 1].astype(np.float32)
    c, s = np.cos(turn), np.sin(turn)
    weight = np.exp(-.5 * (((x * c + y * s) / along) ** 2 + ((y * c - x * s) / sigma) ** 2))
    return weight / weight.sum()


def _between(plain, turn, radius):
    """Which pixels have the plain white on both sides of the line through them, close by. The line between the eye and
    the lid is red and thin too, but has it on one side only."""
    result = np.zeros(plain.shape, bool)
    for k in range(TURNS):
        where = turn == k
        if where.any():
            angle, both = k * np.pi / TURNS, np.ones(plain.shape, bool)
            for side in (-radius, radius):
                near = np.zeros(plain.shape, np.uint8)
                for away in (.07, .11, .15, .19):
                    move = np.float32(((1, 0, -away * side * np.sin(angle)), (0, 1, away * side * np.cos(angle))))
                    near |= cv2.warpAffine(np.uint8(plain), move, plain.shape[::-1],
                                           flags=cv2.INTER_NEAREST | cv2.WARP_INVERSE_MAP)
                both &= near > 0
            result[where] = both[where]
    return result


def vessels_of(logs, white, plain, radius, trace=None):
    """What to add to the logs to take the vessels out at full strength, or None where there are none."""
    inside, sure = white > 0, white > .6
    if np.count_nonzero(sure) < 30:
        return None
    fields = _went_on(cv2.merge((logs[..., 0] - logs[..., 1], -logs[..., 1])), inside)
    sigmas = [s for s in WIDTHS if s <= max(.8, .034 * radius)]
    high, deep, clear, turn, width = _ridges(fields, sigmas, max(1.5, LINE * radius), sure)
    # Blood takes more green than red: along a vessel red over green rises, and green falls by at least as much. (A
    # lash: green falls and nothing rises. A stain in the colour of a JPEG: something rises and green does not fall.)
    near = max(1., .05 * radius)
    weight = np.maximum(high + .5 * deep, 0) * inside + 1e-6
    total = cv2.GaussianBlur(weight, (0, 0), near)
    of_red, of_green = (cv2.GaussianBlur(weight * value, (0, 0), near) / total for value in (high, deep))
    blood = smoothstep(.15, .32, of_red / np.maximum(of_green, 1e-3)) * smoothstep(.35, .75, of_green / np.maximum(of_red, 1e-3))
    clear = np.maximum(clear, 0) * blood * white * _between(plain, turn, radius)
    count, labels, stats, _ = cv2.connectedComponentsWithStats(np.uint8(clear > ENDS), connectivity=8)
    top = np.zeros(count, np.float32)
    np.maximum.at(top, labels.ravel(), clear.ravel())
    keep = (top > CLEAR) & (np.hypot(stats[:, cv2.CC_STAT_WIDTH], stats[:, cv2.CC_STAT_HEIGHT]) > .20 * radius)
    keep[0] = False
    core = keep[labels]
    if trace is not None:
        trace.update(height=clear / 30, found=int(keep.sum()), top=float(clear.max()))
    if not core.any():
        return None
    # Its whole width, by the width of the ridge that answered.
    matte = np.zeros_like(white)
    for j, sigma in enumerate(sigmas):
        part = np.uint8(core & (width == j))
        if part.any():
            matte = np.maximum(matte, np.float32(cv2.dilate(part, _disc(1.7 * sigma + .5))))
    # What goes on beneath, from beside it: from what is neither found nor somewhat like a vessel itself.
    known = (1 - matte) * inside * np.exp(-np.square(np.maximum(high, 0) / .04) - np.square(np.maximum(deep, 0) / .16))
    wide = max(1., .06 * radius)
    beside = cv2.GaussianBlur(logs * known[..., None], (0, 0), wide)
    beside /= np.maximum(cv2.GaussianBlur(known, (0, 0), wide), 1e-4)[..., None]
    surface = _spread(beside, known)
    change = surface - logs
    # What is dark in red as well, and nearly as dark as in green, is a lash. It stays, with its soft edges.
    fall = cv2.GaussianBlur(change, (0, 0), .8)
    dark = smoothstep(.30, .60, fall[..., 0]) * smoothstep(.50, .75, fall[..., 0] / np.maximum(fall[..., 1], .05))
    dark = cv2.dilate(dark, _disc(.03 * radius))
    # Only the vessel's own part: as much green and blue as goes with the red it left, and little red. (A shadow or a
    # lash that crosses it is not red.)
    rise = np.zeros(white.shape, np.float32)
    own = cv2.GaussianBlur(change[..., 1] - change[..., 0], (0, 0), .8)
    for k in range(TURNS):
        where = (turn == k) & (matte > 0)
        if where.any():
            rise[where] = cv2.filter2D(own, -1, _mean_along(k * np.pi / TURNS), borderType=cv2.BORDER_REPLICATE)[where]
    most = np.maximum(rise, 0) * 3.5
    change[..., 1:] = np.clip(change[..., 1:], 0, most[..., None])
    change[..., 0] = np.clip(change[..., 0], -.1 * most, .5 * most)
    soft = cv2.GaussianBlur(matte, (0, 0), .7) * white * (1 - dark)
    if trace is not None:
        trace.update(matte=matte)
    return change * soft[..., None]


# --- on a photo ---------------------------------------------------------------------------------------------------------

def _without(image, eye):
    """((x0, y0, x1, y1), what to add to the pixels there at full strength) for one eye of `image`; None where there is
    nothing to take out."""
    h, w = image.shape[:2]
    (x, y), radius, outline = eye
    size = np.array((w, h), np.float64)
    radius, centre, outline = radius * w, np.array((x, y)) * size - .5, np.array(outline) * size - .5
    if radius < LEAST:
        return None
    reach = np.vstack((outline, centre - radius, centre + radius))
    x0, y0 = np.maximum(np.floor(reach.min(axis=0) - 1.3 * radius), 0).astype(int)
    x1, y1 = np.minimum(np.ceil(reach.max(axis=0) + 1.3 * radius) + 1, size).astype(int)
    if min(x1 - x0, y1 - y0) < LEAST:
        return None
    view = as_float(image[y0:y1, x0:x1])
    scale = np.ones(2)
    if radius > 1.05 * SIDE:
        small = round((x1 - x0) * SIDE / radius), round((y1 - y0) * SIDE / radius)
        scale = np.array(small) / (x1 - x0, y1 - y0)
        view = cv2.resize(view, small, interpolation=cv2.INTER_AREA)
    centre, outline = ((points - (x0, y0) + .5) * scale - .5 for points in (centre, outline))
    radius *= scale[0]
    logs = np.log2(srgb_to_linear(view) + np.float32(FLOOR))
    white = white_of(logs, centre, radius, outline)
    if white is None or not (white[0] > 0).any():
        return None
    sure, plain = white
    rows, columns = (np.flatnonzero((sure > 0).any(axis=axis)) for axis in (1, 0))
    margin = ceil(.15 * radius) + 6
    part = (slice(max(0, rows[0] - margin), rows[-1] + margin + 1), slice(max(0, columns[0] - margin), columns[-1] + margin + 1))
    change = vessels_of(logs[part], sure[part], plain[part], radius)
    if change is None:
        return None
    moved = np.any(change != 0, axis=-1, keepdims=True)
    change = np.where(moved, np.clip(linear_to_srgb(np.exp2(logs[part] + change) - FLOOR), 0, 1) - view[part], 0)
    if scale[0] == 1:
        rows, columns = part
        return (x0 + columns.start, y0 + rows.start, x0 + columns.start + change.shape[1], y0 + rows.start + change.shape[0]), change
    whole = np.zeros(view.shape, np.float32)
    whole[part] = change
    return (x0, y0, x1, y1), cv2.resize(whole, (x1 - x0, y1 - y0), interpolation=cv2.INTER_LINEAR)


def vessels(image, analysis):
    """[(box, what to add there at full strength)] for the eyes of a photo. Kept for the last pictures of it that were
    asked for (a drag's, the preview, the full size): the slider is moved over the same ones."""
    with _FINDING:
        eyes = _found(analysis, 'eyes', image, find_eyes)
        kept = analysis.found.setdefault('vessels', [])
        for source, width, own, found in kept:
            if source() is image and own is eyes:
                return found
        found = [part for part in (_without(image, eye) for eye in eyes) if part is not None]
        kept.insert(0, (ref(image), image.shape[1], eyes, found))
        del kept[3:]
        return found


def paste(rows, top, parts, amount):
    """The rows of a photo that begin at `top` (float, changed in place) with the vessels of `vessels` taken out."""
    for (x0, y0, x1, y1), change in parts:
        a, b = max(y0, top), min(y1, top + len(rows))
        if a < b:
            rows[a - top:b - top, x0:x1] += amount * change[a - y0:b - y0]
    return rows


def note(analysis, shown, full):
    """Why 眼白血絲 does nothing, or nothing to see, on the photo: a sentence for the panel, or '' when it works.
    `shown`, `full`: the width of the picture on screen and of the photo."""
    held = analysis.found.get('eyes')
    if held is None:
        return ''
    radius = max((eye[1] for eye in held[1]), default=0)
    if not radius:
        return '沒有找到張開的眼睛，血絲不會作用。'
    if radius * full < LEAST:
        return '眼睛在照片裡太小，看不到血絲，不會作用。'
    looked = {width: bool(found) for _, width, _, found in reversed(analysis.found.get('vessels', ()))}
    if looked.get(full) is False:
        return '沒有找到血絲，照片不變。'
    if shown < full and not any(looked.values()):
        return '預覽太小，看不到血絲。請放大到 100% 檢查，匯出會處理。'
    return ''
