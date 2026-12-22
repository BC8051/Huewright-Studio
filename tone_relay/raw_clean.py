"""What the camera-RAW develop does about noise before its tone curve (2.5).

Three steps around LibRaw's interpolation:

* `repair_outliers(raw)`: a photosite far above every neighbour (a hot pixel) takes the value of its brightest
  same-colour neighbour before the interpolation spreads it into a coloured dot.
* `lift_darks(raw, wb_gains, output)`: LibRaw cuts values below the black level to zero before it interpolates.
  Near black that removes the lower half of the noise, more of it in the channels the white balance amplifies
  most, and the deepest blacks come out with more red and blue than they have. The values near black are raised
  by a small margin in the decoder's buffer instead (brighter values are not touched, so highlights go through
  LibRaw exactly as before); `finish` takes the margin off again once the colour noise is gone.
* `finish(image, floor, amount, luma=...)`: colour differences smaller than the frame's own noise are removed at
  five scales (1 to 16 px). Luminance, as the tone curve measures it, is not changed.

The noise level is measured on each frame (flat areas, per brightness), so a low-ISO photo is left almost alone
and a high-ISO one is cleaned more: no table per camera, nothing fitted to somebody else's files.

`TONERELAY_RAW_CLEAN=0` turns all three off (the develop of 2.5.0-dev.1), for comparisons.
"""
import os
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

import cv2
import numpy as np

DEFAULT_AMOUNT = .25            # the develop's default, where Lightroom's is 25 of 100
STRIPE = 128                    # rows a worker handles at a time (even: the half-size frame is cut on pairs of rows)
OUTLIER_RATIO = 4               # a hot site is this many times above its neighbours, after the black level...
OUTLIER_SHARE = 256             # ...plus this share of the sensor's range (60 of 15361 for a 14-bit X-T5)
MARGIN_SHARE = 64               # the range kept below black, as a share of the sensor's range
# Threshold in noise standard deviations at each scale, finest first (1, 2, 4, 8, 16 px). Fine colour detail is
# what the eye misses least and where single outliers survive a low threshold; the coarse scales are the blotches.
STRENGTH = (3.8, 3.4, 3.2, 3.0, 3.0)
FULL = 1.6                      # a colour difference this many thresholds high is kept whole
# Colour is handled as (channel - luminance) / (luminance + EASE): light and shade scale every channel alike, so
# the shading of a coloured surface is not a colour difference in this form (as channel - luminance alone it is, and
# removing it there leaves the colour following the brightness). EASE, in 16-bit units, keeps the division calm
# near black, where the form turns into the plain difference.
EASE = 256.
# Luminance noise (off by default): thresholds in standard deviations per scale, less at the coarse scales, where
# what is removed is no longer grain but the modelling of surfaces; a difference `LUMA_FULL` thresholds high is kept
# whole. The amount then sets how much of the cleaned luminance replaces the original.
LUMA_STRENGTH = (3.0, 2.8, 2.4, 2.0, 1.6)
LUMA_FULL = 2.
# LibRaw's linear sRGB (D65) to XYZ, as its cam_xyz_coeff uses it.
INNER = (6, 7, 8, 11, 13, 16, 17, 18)                # the eight neighbours in a 5 x 5 window read row by row
OUTER = tuple(i for i in range(25) if i not in INNER and i != 12)
XYZ_FROM_SRGB = np.array([[0.4124564, 0.3575761, 0.1804375],
                          [0.2126729, 0.7151522, 0.0721750],
                          [0.0193339, 0.1191920, 0.9503041]])


def enabled():
    return os.environ.get('TONERELAY_RAW_CLEAN', '1') != '0'


# ---- hot pixels -----------------------------------------------------------------------------------------------------

def repair_outliers(raw):
    """Replace isolated photosites far above all their neighbours, in the decoder's own buffer; return how many.

    A site counts only when it is `OUTLIER_RATIO` times above (black level taken off, plus a margin) both the
    brightest of its eight neighbours of any colour and the brightest same-colour site within two pixels, and
    when those eight neighbours are no brighter than the ring around them. A point of light that went through the
    lens also raises its neighbours and is left alone; so is a hot site inside a bright area, where it cannot be
    told from detail."""
    try:
        values = raw.raw_image_visible
        colours = np.asarray(raw.raw_colors_visible)
        base = max(int(v) for v in raw.black_level_per_channel[:3])
        span = int(raw.white_level) - base
    except Exception:       # noqa: BLE001 - no mosaic (linear DNG, Foveon): nothing to repair
        return 0
    if (values is None or values.ndim != 2 or values.dtype != np.uint16 or values.shape != colours.shape
            or min(values.shape) < 16 or span < 256):
        return 0
    margin = max(8, span // OUTLIER_SHARE)
    frame = np.ascontiguousarray(values)
    share = OUTLIER_RATIO / 8

    def candidates(first):
        """Cheaply, in a band of rows: the rule with the mean of the eight neighbours in place of their brightest
        (a site that passes the rule passes this): v - base > RATIO ((sum - v) / 8 - base) + margin."""
        last = min(first + band, frame.shape[0])
        top, bottom = max(first - 1, 0), min(last + 1, frame.shape[0])
        part = frame[top:bottom]
        total = cv2.boxFilter(part, cv2.CV_32F, (3, 3), normalize=False, borderType=cv2.BORDER_REPLICATE)
        score = cv2.addWeighted(part, 1 + share, total, -share, base * (OUTLIER_RATIO - 1) - margin, dtype=cv2.CV_32F)
        found = cv2.findNonZero(cv2.compare(score[first - top:last - top], 0, cv2.CMP_GT))
        return None if found is None else found[:, 0] + (0, first)

    workers = min(4, os.cpu_count() or 1) if frame.size >= 4_000_000 else 1
    band = -(-frame.shape[0] // workers)
    firsts = range(0, frame.shape[0], band)
    if workers > 1:
        with ThreadPoolExecutor(workers, thread_name_prefix='tonerelay-clean') as pool:
            found = list(pool.map(candidates, firsts))
    else:
        found = [candidates(first) for first in firsts]
    found = [f for f in found if f is not None]
    if not found or sum(map(len, found)) > values.size // 50:      # that many are not single faulty sites
        return 0
    found = np.concatenate(found)[:, None, :]
    cols, rows = found[:, 0, 0], found[:, 0, 1]
    inside = (rows >= 2) & (rows < values.shape[0] - 2) & (cols >= 2) & (cols < values.shape[1] - 2)
    rows, cols = rows[inside], cols[inside]
    if not rows.size:
        return 0
    step = np.arange(-2, 3)
    y = (rows[:, None, None] + step[None, :, None]).repeat(5, 2).reshape(rows.size, 25)
    x = (cols[:, None, None] + step[None, None, :]).repeat(5, 1).reshape(rows.size, 25)
    window = frame[y, x].astype(np.int32)
    kind = colours[y, x]
    kind = np.where(kind == 3, 1, kind)                     # the second green of a Bayer sensor
    same = kind == kind[:, 12:13]
    same[:, 12] = False
    brightest = np.where(same, window, -1).max(1)
    around = window[:, INNER].max(1)
    outer = window[:, OUTER]
    level = np.median(outer, 1)
    noise = np.median(np.abs(outer - level[:, None]), 1)
    signal = window[:, 12] - base
    hot = ((same.sum(1) >= 2) & (signal > OUTLIER_RATIO * np.maximum(brightest - base, 0) + margin)
           & (signal > OUTLIER_RATIO * np.maximum(around - base, 0) + margin)
           # light that came through the lens also raises the sites next to it; a faulty site leaves them alone
           & (around - level <= signal / 24 + 4 * noise + 2))
    if hot.any():
        values[rows[hot], cols[hot]] = brightest[hot].astype(np.uint16)
    return int(hot.sum())


# ---- values below black ----------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class Floor:
    """The margin `lift_darks` put under the darkest values and how `finish` finds it in the developed frame:
    `to_sites` takes the frame (16-bit output units) back to camera channels in sensor units above black,
    `from_sites` is its inverse; a site that read s was stored as s + margin x clip((top - s) / run, 0, 1)."""
    margin: int
    top: int
    run: int
    to_sites: tuple
    from_sites: tuple


def lift_darks(raw, wb_gains, output):
    """Raise the values near black in the decoder's buffer; a `Floor` to undo it, or None when nothing was done.

    `output`: the 3 x 3 matrix from linear sRGB to the develop's output space, as LibRaw applies it.

    Nothing is done where the arithmetic is not known to hold (a sensor with four colours, a colour matrix stored
    in the file, unequal black levels, no usable white balance) or when hardly any site reads below black.
    The margin is 1.25 times how far the lowest 0.05 % of the sites reach below black; sites up to twice the margin
    above black are raised by all of it, the raise then runs out linearly, and from 34 margins up (an eighth of
    the sensor's range at most) the data is untouched. The long run keeps the one inexactness small: a pixel that
    LibRaw interpolates from a site near black and a bright one comes back up to half a margin too bright, which
    over that run is at most about 1.5 % of its value.

    To undo it the frame is taken back to camera channels: LibRaw scales (value - black) by the white-balance
    multipliers (largest = 1 in the highlight modes other than clip) and 65535 / maximum, then applies `output` x
    its camera matrix. The maximum follows LibRaw's rule (the brightest value, if that lies between 75 and 100 %
    of the white level)."""
    try:
        if raw.num_colors != 3 or np.any(np.asarray(raw.color_matrix)):
            return None                 # a matrix stored in the file: which one LibRaw applies cannot be read here
        blacks = [int(v) for v in raw.black_level_per_channel]
        white = int(raw.white_level)
        camera = np.asarray(raw.rgb_xyz_matrix, np.float64)[:3]
        gains = np.asarray(raw.camera_whitebalance if wb_gains is None else wb_gains, np.float64)[:3]
        values = raw.raw_image_visible
    except Exception:       # noqa: BLE001
        return None
    if len(blacks) < 4 or values is None or values.ndim != 2 or values.dtype != np.uint16:
        return None
    if blacks[3] <= 0:
        blacks[3] = blacks[1]
    base = min(blacks)
    span = white - base
    if base < 16 or span < 1024 or max(blacks) != base:
        return None
    if gains.shape != (3,) or not np.all(np.isfinite(gains)) or gains.min() <= 0:
        return None
    mixed = camera @ XYZ_FROM_SRGB
    sums = mixed.sum(1, keepdims=True)
    if not np.all(np.isfinite(mixed)) or np.any(sums < 1.e-5) or abs(np.linalg.det(mixed)) < 1.e-9:
        return None
    sample = np.ascontiguousarray(values[::7, ::7]).ravel()
    low = int(sample.size * .0005)
    depth = base - int(np.partition(sample, low)[low])
    if depth < 2:
        return None
    margin = min(int(depth * 1.25) + 2, span // MARGIN_SHARE, base)
    top = min(34 * margin, max(span // 8, 8 * margin))
    run = top - 2 * margin
    peak = int(values.max()) - base
    maximum = peak if span * .75 < peak < span else span        # LibRaw's adjust_maximum, threshold 0.75
    per_site = gains / gains.max() * 65535. / maximum             # output units of one sensor unit, per channel
    from_sites = (np.asarray(output, np.float64) @ np.linalg.inv(mixed / sums)) * per_site[None, :]
    signal = np.arange(65536, dtype=np.float64) - base
    table = np.clip(np.arange(65536) + np.rint(margin * np.clip((top - signal) / run, 0., 1.)), 0, 65535).astype(np.uint16)
    for start in range(0, values.shape[0], 512):
        values[start:start + 512] = table[values[start:start + 512]]
    return Floor(margin, top, run, tuple(map(tuple, np.linalg.inv(from_sites))), tuple(map(tuple, from_sites)))


# ---- colour noise ----------------------------------------------------------------------------------------------------

def _halve(part):
    """Mean of each 2 x 2 block; an odd edge repeats its last row or column."""
    h, w = part.shape[:2]
    if h % 2 or w % 2:
        part = cv2.copyMakeBorder(part, 0, h % 2, 0, w % 2, cv2.BORDER_REPLICATE)
    return cv2.resize(part, (part.shape[1] // 2, part.shape[0] // 2), interpolation=cv2.INTER_AREA)


def _double(part):
    return cv2.resize(part, (part.shape[1] * 2, part.shape[0] * 2), interpolation=cv2.INTER_LINEAR)


def _spread(luminance, detail, activity, ratio=True):
    """Robust variance of one plane of detail in 16 brightness ranges: (mean luminance, variance) arrays, the
    variance in the units of a plain difference (`ratio`: the detail is a colour plane and is multiplied by
    luminance + EASE; otherwise it is luminance detail and already is one).

    In each range the half of the samples with the least luminance activity around them, and there the median of
    |detail| (a median is not moved by the few real colour edges left)."""
    if luminance.size < 4000:
        return None
    order = np.argsort(luminance, kind='stable')
    points = []
    for part in np.array_split(order, 16):
        calm = part[activity[part] <= np.median(activity[part])]
        if calm.size >= 100:
            level = max(float(luminance[calm].mean()), 0.)
            points.append((level, (float(np.median(np.abs(detail[calm]))) / .6745
                                   * ((level + EASE) if ratio else 1.)) ** 2))
    if len(points) < 6:
        return None
    return np.array(points).T


def _fit(points):
    """(floor, slope) of variance = floor + slope x luminance along the LOWER run of the points.

    Real colour texture can only raise a range's spread above its noise, and a photo may be mostly texture, so
    the line is put through the quiet ranges: the floor from the least of the four darkest, the slope the lower
    quartile of what the other ranges would need. Where that underestimates, some noise stays; the opposite
    mistake would flatten real colour."""
    if points is None:
        return None
    x, v = points
    dark = np.argsort(x)[:4]
    floor = float(v[dark].min())
    rest = x > x[dark].max() + 1.e-6
    slope = float(max(np.percentile((v[rest] - floor) / x[rest], 25), 0.)) if rest.any() else 0.
    floor = float(max(np.percentile(v[dark] - slope * x[dark], 25), 0.))
    return (floor, slope) if floor + slope > 0 else None


def _scaled(points, curve):
    """The curve of the finest scale for a coarser one: times the lower quartile, over the brightness ranges, of
    this scale's spread to the finest scale's. Noise keeps one ratio between scales over the whole frame; a range
    with real colour structure at this scale has a larger one and is not followed."""
    if points is None or curve is None:
        return None
    x, v = points
    ratio = float(np.clip(np.percentile(v / np.maximum(curve[0] + curve[1] * x, 1.e-12), 25), .01, 9.))
    return curve[0] * ratio, curve[1] * ratio


def _shrink(detail, luminance, curves, strength):
    """What is left of two planes of colour detail once the part below the noise is removed: nothing of a
    difference below the threshold t = strength x sigma(luminance), all of one above `FULL` x t, and a smooth
    share between (so an edge well above the noise keeps its whole height)."""
    if curves[0] is None and curves[1] is None:
        return detail
    bright = np.maximum(luminance, 0.)
    scale = bright + EASE
    scale *= scale
    k = strength * strength
    # no curve for a plane: a threshold of zero keeps all of it
    limit = cv2.transform(bright, np.array([[c[1] * k, c[0] * k + 1.e-12] if c is not None else [0., 1.e-30]
                                            for c in curves], np.float32))
    share = cv2.multiply(cv2.multiply(detail, detail), cv2.merge([scale, scale]))
    share = cv2.divide(share, limit)                                                # (d / t)^2
    share -= 1.
    share *= 1. / (FULL * FULL - 1.)
    np.clip(share, 0., 1., out=share)
    return cv2.multiply(detail, share)


def _shrink_plain(detail, luminance, curve, strength):
    """The same for one plane of luminance detail (a plain difference)."""
    if curve is None:
        return detail
    k = strength * strength
    limit = np.maximum(luminance, 0.)
    limit *= curve[1] * k
    limit += curve[0] * k + 1.e-12
    share = cv2.divide(cv2.multiply(detail, detail), limit)
    share -= 1.
    share *= 1. / (LUMA_FULL * LUMA_FULL - 1.)
    np.clip(share, 0., 1., out=share)
    return cv2.multiply(detail, share)


def _samples(luminance, detail, colour, budget):
    """About `budget` evenly spaced samples: luminance, the two planes of colour detail, and the luminance
    activity around each (a few hundred thousand samples place the medians of `_spread` well enough).
    `detail`: the luminance detail at this scale."""
    activity = cv2.blur(np.abs(detail), (5, 5))
    step = max(1, int(np.ceil(np.sqrt(luminance.size / budget))))
    cut = (slice(2, -2, step), slice(2, None, step))
    return (luminance[cut].ravel(), colour[..., 0][cut].ravel(), colour[..., 1][cut].ravel(), activity[cut].ravel(),
            detail[cut].ravel())


def _points(samples, light=False):
    """The spread of the two colour planes (and, with `light`, of the luminance detail) over brightness."""
    if not samples:
        return (None, None, None) if light else (None, None)
    luminance, first, second, activity, own = (np.concatenate(group) for group in zip(*samples))
    points = _spread(luminance, first, activity), _spread(luminance, second, activity)
    return points + (_spread(luminance, own, activity, ratio=False),) if light else points


def finish(image, floor=None, amount=DEFAULT_AMOUNT, *, luma, coarse=4, luminance=0.):
    """Take the margin of `lift_darks` off `image` (16-bit RGB, linear, changed in place) and remove its colour
    noise and, when asked, luminance noise.

    `luma`: the three weights that give the luminance the tone curve works on; the colour noise step leaves that
    luminance the same, pixel for pixel (to rounding, and except where a channel would leave 0..65535).
    `coarse`: scales above the finest one (4 for a full-size frame: 2, 4, 8 and 16 px; 3 for a half-size one).
    `amount`: colour noise; 0 removes nothing, `DEFAULT_AMOUNT` is the develop's default, 1 the strongest.
    `luminance`: 0 (the default) leaves luminance alone; up to 1, more of the cleaned luminance replaces it. The
    colour of a pixel then follows its new luminance."""
    height, width = image.shape[:2]
    scale = amount / DEFAULT_AMOUNT
    scale = scale if scale <= 1 else 1 + (scale - 1) * .5
    large = min(height, width) >= 64
    mix = (1. - (1. - min(max(float(luminance), 0.), 1.)) ** 2.2) if large else 0.
    scale = scale if large else 0.
    denoise = scale > 0 or mix > 0
    if floor is None and not denoise:
        return image
    starts = range(0, height, STRIPE)
    workers = min(4, os.cpu_count() or 1) if height * width >= 4_000_000 else 1

    def run(job):
        if workers > 1:
            with ThreadPoolExecutor(workers, thread_name_prefix='tonerelay-clean') as pool:
                return list(pool.map(job, starts))
        return [job(start) for start in starts]

    w = np.asarray(luma, np.float64).reshape(3)
    w = w / w.sum()
    split = np.array([w, [1 - w[0], -w[1], -w[2]], [-w[0], -w[1], 1 - w[2]]])           # luminance, R - Y, B - Y
    back = np.array([[1, 1, 0], [1, -w[0] / w[1], -w[2] / w[1]], [1, 0, 1]], np.float32)
    if floor is None:
        to_sites = None
    else:
        to_sites = np.asarray(floor.to_sites, np.float32)
        split = split @ np.asarray(floor.from_sites, np.float64)
        slope = 1. / (floor.run - floor.margin)
    to_luminance, to_colour = split[:1].astype(np.float32), split[1:].astype(np.float32)

    def parts(start):
        """Luminance and the two colour planes of a stripe, the margin taken off; with the noise step the
        colour planes are the differences over luminance + EASE."""
        part = image[start:start + STRIPE].astype(np.float32)
        if to_sites is not None:
            part = cv2.transform(part, to_sites)
            lift = floor.top - part
            lift *= slope
            np.clip(lift, 0., 1., out=lift)
            lift *= floor.margin
            part -= lift
        light, colour = cv2.transform(part, to_luminance), cv2.transform(part, to_colour)
        if denoise:
            ease = np.maximum(light, 0.)
            ease += EASE
            colour = cv2.divide(colour, cv2.merge([ease, ease]))
        return light, colour

    def store(start, light, colour):
        if denoise:                         # `light` may be the cleaned luminance: the colour follows it
            ease = np.maximum(light, 0.)
            ease += EASE
            colour = cv2.multiply(colour, cv2.merge([ease, ease]))
        rgb = cv2.transform(cv2.merge([light, colour]), back)
        # to 16 bit: rounds to nearest and saturates at 0 and 65535
        image[start:start + STRIPE] = cv2.addWeighted(rgb, 1., rgb, 0., 0., dtype=cv2.CV_16U)

    if not denoise:
        run(lambda start: store(start, *parts(start)))
        return image

    half_light = np.empty(((height + 1) // 2, (width + 1) // 2), np.float32)
    half_colour = np.empty((*half_light.shape, 2), np.float32)
    every = max(1, len(starts) // 24)

    def analyse(start):
        light, colour = parts(start)
        small_light, small_colour = _halve(light), _halve(colour)
        rows = slice(start // 2, start // 2 + small_light.shape[0])
        half_light[rows], half_colour[rows] = small_light, small_colour
        if (start // STRIPE) % every or light.shape[0] < 16:
            return None
        cut = (slice(0, light.shape[0]), slice(0, width))
        smooth = _double(small_light)[cut]
        return _samples(smooth, light - smooth, colour - _double(small_colour)[cut], 12_000)

    fine = tuple(_fit(points) for points in _points([s for s in run(analyse) if s is not None], light=True))
    fine, fine_light = fine[:2], (fine[2] if mix > 0 else None)
    if scale <= 0:
        fine = (None, None)

    # Scales 2 px and up: a Laplacian pyramid of the half-size frame, colour detail shrunk at each level.
    lights, colours = [half_light], [half_colour]
    while len(lights) <= coarse and min(lights[-1].shape[:2]) >= 48:
        lights.append(cv2.pyrDown(lights[-1]))
        colours.append(cv2.pyrDown(colours[-1]))

    def refine(index):
        """The cleaned colour planes of a level, and its cleaned luminance (None: luminance is left alone)."""
        if index == len(lights) - 1:
            return colours[index], (lights[index] if fine_light is not None else None)
        size = lights[index].shape[1], lights[index].shape[0]
        smooth = cv2.pyrUp(lights[index + 1], dstsize=size)
        detail = colours[index] - cv2.pyrUp(colours[index + 1], dstsize=size)
        own = lights[index] - smooth
        points = _points([_samples(smooth, own, detail, 250_000)], light=True)
        curves = tuple(_scaled(p, curve) for p, curve in zip(points[:2], fine))
        level = min(index + 1, len(STRENGTH) - 1)
        detail = _shrink(detail, smooth, curves, STRENGTH[level] * scale)
        colour, light = refine(index + 1)
        colour = cv2.add(detail, cv2.pyrUp(colour, dstsize=size))
        if light is not None:
            own = _shrink_plain(own, smooth, _scaled(points[2], fine_light), LUMA_STRENGTH[level])
            light = cv2.add(own, cv2.pyrUp(light, dstsize=size))
        return colour, light

    better, better_light = refine(0)

    def apply(start):
        stop = min(start + STRIPE, height)
        light, colour = parts(start)
        first, last = max(start // 2 - 1, 0), min((stop + 1) // 2 + 1, half_light.shape[0])
        cut = (slice(start - 2 * first, stop - 2 * first), slice(0, width))
        smooth = np.ascontiguousarray(_double(half_light[first:last])[cut])
        detail = cv2.subtract(colour, np.ascontiguousarray(_double(half_colour[first:last])[cut]))
        detail = _shrink(detail, smooth, fine, STRENGTH[0] * scale)
        colour = cv2.add(detail, np.ascontiguousarray(_double(better[first:last])[cut]))
        if better_light is not None:
            own = _shrink_plain(cv2.subtract(light, smooth), smooth, fine_light, LUMA_STRENGTH[0])
            cleaned = cv2.add(own, np.ascontiguousarray(_double(better_light[first:last])[cut]))
            light = cv2.addWeighted(light, 1. - mix, cleaned, mix, 0.)
        store(start, light, colour)

    run(apply)
    return image
