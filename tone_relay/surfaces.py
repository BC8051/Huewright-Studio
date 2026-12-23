"""背景平整 and 衣服平整 (2.5, owner 2026-12-24): even out a plain studio backdrop and soften creases in clothes.

Both work on the reduced frame `retouch` analyses (1250 px) and return what to add to it, a smooth map that is
enlarged onto the photo. Film grain, the weave of cloth and everything finer than a few pixels of that frame is
therefore never touched. The masks are the bundled MediaPipe and PPHumanSeg models' (Apache-2.0).

* The backdrop: folds and uneven light are the difference between the background and a smooth surface fitted to it.
  Differences too large for a fold (a prop, the line of the floor, a cast shadow) are left alone, and so is a
  background that is not a plain surface at all.
* Clothes: the band step of Portrait V2's skin smoothing (`portrait_v2.skin.correction`), which leaves strong edges
  such as seams, hems and deep folds; ribbons, buttons and dark pleats are kept by size. It softens creases; it cannot tell an unwanted crease from a designed fold of
  the same strength.
"""
from zlib import crc32

import cv2
import numpy as np

from .color import smoothstep
from .portrait_segments import _segment_rgb as segment_rgb
from .portrait_v2 import skin

FOLD = .055, .13                # sRGB difference from the smooth surface: evened fully up to the first, not at all past the second
PLAIN = .05, .10                # median difference over (brightness + DIM) of a background that is a plain surface / is not one
DIM = .04
MARGIN = .012                   # of the long side: distance kept from the person
NEAR = .07                      # and how far around a person the second model's doubts count
FINE, WIDE = .0022, .055        # of the long side: detail left alone, and the light pattern a low amount keeps
FIT = 150                       # long side of the grid the surface is fitted on
CLOTH_WIDE = .85                # share of the wide band step in 衣服平整
CREASE = .10, .22               # change over (brightness + .08): a crease up to the first, a ribbon, button or pleat past the second


def _blur(planes, weight, sigma):
    """Mean of `planes` around each pixel over `weight` only, and how much weight there was."""
    k = min(1., 4. / sigma)
    height, width = weight.shape
    size = max(8, round(width * k)), max(8, round(height * k))
    small = cv2.resize(weight, size, interpolation=cv2.INTER_AREA) if k < 1 else weight
    total = cv2.GaussianBlur(small, (0, 0), sigma * k)
    source = planes * weight[..., None]
    source = cv2.resize(source, size, interpolation=cv2.INTER_AREA) if k < 1 else source
    mean = cv2.GaussianBlur(source, (0, 0), sigma * k) / np.maximum(total, 1e-3)[..., None]
    if k < 1:
        mean = cv2.resize(mean, (width, height), interpolation=cv2.INTER_CUBIC)
        total = cv2.resize(total, (width, height), interpolation=cv2.INTER_LINEAR)
    return mean, total


def _surface(rgb, weight):
    """A smooth surface (4th order in x and y) through the weighted pixels, folds and props counting little, and
    the median distance of those pixels from it relative to their brightness (a night scene is dark, not plain)."""
    height, width = weight.shape
    k = min(1., FIT / max(height, width))
    size = max(4, round(width * k)), max(4, round(height * k))
    grid = cv2.resize(rgb * weight[..., None], size, interpolation=cv2.INTER_AREA)
    share = cv2.resize(weight, size, interpolation=cv2.INTER_AREA)
    y, x = np.mgrid[:size[1], :size[0]]
    x, y = (x + .5) / size[0] * 2 - 1, (y + .5) / size[1] * 2 - 1
    terms = [(i, j) for i in range(5) for j in range(5 - i)]
    use = share > .9
    if np.count_nonzero(use) < 8 * len(terms):
        return None, None
    design = np.stack([x**i * y**j for i, j in terms], -1)[use]
    values = grid[use] / share[use][:, None]
    trust = np.ones(len(values))
    for _ in range(10):
        root = np.sqrt(trust)[:, None]
        # a little ridge: where the person hides the backdrop the surface must not run away
        lhs = np.concatenate((design * root, np.eye(len(terms)) * .02 * np.sqrt(len(values))))
        rhs = np.concatenate((values * root, np.zeros((len(terms), 3))))
        rhs[len(values)] = np.average(values, axis=0, weights=trust) * .02 * np.sqrt(len(values))
        factors = np.linalg.lstsq(lhs, rhs, rcond=None)[0]
        distance = np.abs(values - design @ factors).max(1)
        trust = 1 / (1 + (distance / .015) ** 2)
    fitted = (np.stack([x**i * y**j for i, j in terms], -1) @ factors).astype(np.float32)
    fitted = cv2.resize(fitted, (width, height), interpolation=cv2.INTER_CUBIC)
    return fitted, float(np.median(distance / (values.mean(1) + DIM)))


def backdrop_mask(shape, segments, person):
    """0 to 1: background well away from every person, from both segmentation models."""
    height, width = shape
    background = cv2.resize(segments.background, (width, height), interpolation=cv2.INTER_LINEAR)
    if person is not None:
        people = cv2.resize(person, (width, height), interpolation=cv2.INTER_LINEAR)
        # Near a person both models have to agree; far from everyone a fold the general model took for "something"
        # is still the backdrop.
        reach = 2 * round(NEAR * max(shape)) + 1
        near = cv2.dilate((people > .3).astype(np.uint8), np.ones((reach, reach), np.uint8)) > 0
        background = np.where(near, np.minimum(background, 1 - people), 1 - people)
    margin = max(2, round(MARGIN * max(shape)))
    solid = cv2.erode((background > .6).astype(np.uint8), np.ones((2 * margin + 1,) * 2, np.uint8),
                      borderValue=1)
    return cv2.GaussianBlur(solid.astype(np.float32), (0, 0), margin * .5) * smoothstep(.5, .85, background)


def _remember(segments, name, rgb, work):
    """`work()` for this frame, kept with the segments: a slider asks for it again with every step, and only the
    strength differs. The frame is told apart by its size and a sample of its pixels."""
    key = rgb.shape, crc32(np.ascontiguousarray(rgb[3::29, ::7])), crc32(np.ascontiguousarray(rgb[::7, 3::29]))
    kept = getattr(segments, name, None)
    if kept is None or kept[0] != key:
        kept = key, work()
        object.__setattr__(segments, name, kept)
    return kept[1]


def _backdrop(rgb, segments, person):
    """The parts of `even_backdrop` that do not depend on the amount, or None where there is no plain backdrop."""
    weight = backdrop_mask(rgb.shape[:2], segments, person)
    if float(weight.mean()) < .04:
        return None
    fitted, typical = _surface(rgb, (weight > .95).astype(np.float32))
    if fitted is None:
        return None
    plain = 1 - float(smoothstep(PLAIN[0], PLAIN[1], np.float32(typical)))
    if plain <= 0:
        return None
    side = max(rgb.shape[:2])
    now, _ = _blur(rgb, weight, max(1.2, FINE * side))
    light, around = _blur(rgb, weight, WIDE * side)
    return light - now, fitted - light, weight * smoothstep(.02, .15, around) * plain


def even_backdrop(rgb, segments, person, amount):
    """What to add to `rgb` (float sRGB) so that a plain backdrop is even; zeros when the background is not one."""
    parts = (_remember(segments, 'backdrop_parts', rgb, lambda: _backdrop(rgb, segments, person))
             if amount > 0 and segments is not None else None)
    if parts is None:
        return np.zeros_like(rgb)
    side = max(rgb.shape[:2])
    fine, broad, weight = parts
    change = cv2.addWeighted(fine, 1., broad, float(amount), 0.)    # a low amount keeps the light pattern
    gate = 1 - smoothstep(FOLD[0], FOLD[1], np.abs(change).max(-1))
    gate = cv2.GaussianBlur(cv2.erode(gate, np.ones((3, 3), np.uint8)), (0, 0), max(1.5, FINE * side))
    return change * (gate * weight * min(1., amount * 1.4))[..., None]


def _unit(shape, faces):
    """The distance between the eyes in pixels, the length the skin steps measure by; estimated without a face."""
    height, width = shape
    if faces is not None and len(faces):
        face = max(faces, key=lambda item: item[2] * item[3])
        gap = np.hypot((face[6] - face[4]) * width, (face[7] - face[5]) * height)
        return float(np.clip(max(gap, .36 * face[2] * width), 6, .2 * max(shape)))
    return .045 * max(shape)


def _dressed(rgb, segments, person):
    """Probability of clothes. The bundled model sees the whole frame at 256 px, where a standing person's clothes
    come out in pieces, so it is asked again about the person alone, in overlapping squares down the body. What it
    calls neither skin, hair nor background inside the person counts: aprons and sleeves often come out as
    "accessories". Kept with the segments, because a slider asks for it many times."""
    kept = getattr(segments, 'dressed', None)
    if kept is not None and kept.shape == rgb.shape[:2]:
        return kept
    height, width = rgb.shape[:2]
    at = lambda mask: cv2.resize(mask, (width, height), interpolation=cv2.INTER_LINEAR)  # noqa: E731
    result = at(segments.protected)
    inside = at(person) if person is not None else 1 - at(segments.background)
    ys, xs = np.nonzero(inside > .5)
    if len(ys) > 400:
        x0, x1, y0, y1 = xs.min(), xs.max() + 1, ys.min(), ys.max() + 1
        side = int(min(max(1.15 * (x1 - x0), .45 * (y1 - y0), 64), height, width))
        left = int(np.clip((x0 + x1 - side) // 2, 0, width - side))
        count = max(1, int(np.ceil((y1 - y0 - side) / (.6 * side))) + 1)
        total, share = np.zeros((height, width), np.float32), np.zeros((height, width), np.float32)
        ramp = np.minimum(np.arange(side) + 1, np.arange(side, 0, -1)).astype(np.float32) / side + .02
        for top in np.unique(np.linspace(y0, max(y0, y1 - side), count).round().astype(int).clip(0, height - side)):
            part = np.s_[top:top + side, left:left + side]
            seen = cv2.resize(segment_rgb(rgb[part]), (side, side), interpolation=cv2.INTER_LINEAR)
            window = np.minimum(ramp[:, None], ramp[None])
            total[part] += (seen[..., 4] + seen[..., 5]) * window
            share[part] += window
        result = np.where(share > 0, total / np.maximum(share, 1e-6), result)
    result = (result * smoothstep(.25, .6, inside)).astype(np.float32)
    object.__setattr__(segments, 'dressed', result)
    return result


def cloth_mask(rgb, segments, person):
    shape = rgb.shape[:2]
    cloth = _dressed(rgb, segments, person)
    radius = max(1, round(.004 * max(shape)))
    solid = cv2.erode((cloth > .6).astype(np.uint8), np.ones((2 * radius + 1,) * 2, np.uint8), borderValue=1)
    return cv2.GaussianBlur(solid.astype(np.float32), (0, 0), radius)


def smooth_cloth(rgb, segments, person, faces, amount):
    """What to add to `rgb` (float sRGB) so that creases in clothes are softer."""
    if amount <= 0 or segments is None or segments.clothes is None:
        return np.zeros_like(rgb)

    def work():
        weight = cloth_mask(rgb, segments, person)
        if float(weight.max()) < .5:
            return np.zeros_like(rgb)
        change = skin.correction(rgb, weight, _unit(rgb.shape[:2], faces), 1., CLOTH_WIDE)
        # A trim, a button or a dark pleat differs from the cloth around it by much more than a crease does, and
        # evening it out would turn it grey: such places keep what they are, with a little room around them.
        size = np.abs(change).max(-1) / (rgb.mean(-1) + .08)
        keep = cv2.dilate(smoothstep(CREASE[0], CREASE[1], size), np.ones((3, 3), np.uint8))
        return change * (1 - cv2.GaussianBlur(keep, (0, 0), 1.2))[..., None]
    # The step is proportional to its strength, so it is computed once at full strength.
    return _remember(segments, 'cloth_change', rgb, work) * np.float32(min(amount, 1.))
