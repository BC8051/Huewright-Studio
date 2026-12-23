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
OUTLIER_BATCH = 1 << 16         # hot-site candidates judged at a time (bounds the memory)
APART = 6                       # sites this far apart in a row or a column have one colour (Bayer and X-Trans)
XYZ_FROM_SRGB = np.array([[0.4124564, 0.3575761, 0.1804375],
                          [0.2126729, 0.7151522, 0.0721750],
                          [0.0193339, 0.1191920, 0.9503041]])


def enabled():
    return os.environ.get('TONERELAY_RAW_CLEAN', '1') != '0'


def workers(pixels):
    """Threads for the stripe-wise steps of a frame of this many pixels: every processor up to four, all but two
    of more up to eight (to 2.5.0-dev.1 never more than four; the owner's M4 has ten), one for a small frame."""
    count = os.cpu_count() or 1
    return max(1, min(8, count if count <= 4 else count - 2)) if pixels >= 4_000_000 else 1


# ---- hot pixels -----------------------------------------------------------------------------------------------------

def _sensitivity(strength):
    """What a hot site must exceed, by strength (0.25 is the default, 0 turns the repair off): standard deviations
    above its own colour in a dark area (8, 6.5 at 0.5, 5 at 1), and times its neighbours elsewhere (4, 3, 2.5)."""
    return (float(np.interp(strength, (0., .25, .5, 1.), (30., 8., 6.5, 5.))),
            float(np.interp(strength, (0., .25, .5, 1.), (16., 4., 3., 2.5))))


def _medians(values, keep):
    """Row by row, the median of the values `keep` marks (NaN for a row with none)."""
    kept = np.where(keep, values, np.inf)
    kept.sort(1)
    count = keep.sum(1)
    row = np.arange(len(kept))
    middle = (kept[row, np.maximum(count - 1, 0) // 2] + kept[row, np.minimum(count // 2, kept.shape[1] - 1)]) / 2
    return np.where(count > 0, middle, np.nan).astype(np.float32)


def repair_outliers(raw, strength=DEFAULT_AMOUNT):
    """Replace isolated photosites that stand far above their neighbours (hot pixels), in the decoder's own
    buffer; return how many.

    Each of the 24 sites around a candidate is measured against the median of the sites of its own colour among
    them; the spread of those differences (robust) is the noise there, whatever the colours' levels. Nowhere may
    one of the candidate's eight neighbours stand out from its own colour by more than a small part of the
    candidate's excess plus the noise: light that came through the lens also raises the neighbours, a faulty
    site leaves them alone. Then
    - anywhere: it counts when it is `_sensitivity` times (black level taken off, plus 1/256 of the range) above
      the brightest of its eight neighbours, the brightest same-colour site within two pixels, and the darkest of
      the four sites six away along its row and column (the same colour on a Bayer and on an X-Trans sensor: in
      an area of one strong colour every site of that colour is far above its neighbours, and none is a fault).
      A weaker hot site in a lit area cannot be told from detail and is left alone.
    - in a dark area (the sites around it within 1/64 of the sensor's range of black), on a frame where warm
      sites are to be expected (ISO 800 and up, or a quarter of a second and longer, as far as the file says) or
      whenever the strength is raised above its default: it also counts when it is above its own colour by
      `_sensitivity` standard deviations plus 1/1024 of the range, the brightest other site of its colour is
      less than half as far out, and it is above twice the mean of its eight neighbours and twice the darkest of
      those four sites six away. On a short low-ISO exposure the few sites this would find are more likely
      glints than faults, so the default leaves them (Capture One sets its own control by ISO and time too).
    The site takes the value of its brightest same-colour neighbour.
    Not handled: clusters, dead (dark) sites. A point of light sharper than a lens can make it (about a sixtieth
    of it or less in each neighbour) cannot be told from a fault."""
    if strength <= 0:
        return 0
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
    frame = np.ascontiguousarray(values)
    sigmas, times = _sensitivity(strength)
    try:
        speed, seconds = float(raw.other.iso_speed), float(raw.other.shutter_speed)
    except Exception:       # noqa: BLE001 - not said: taken as a short low-ISO exposure
        speed = seconds = 0.
    warm = speed >= 800 or seconds >= .25 or strength > DEFAULT_AMOUNT + 1.e-6
    least, margin, shade = max(2., span / 1024), max(8., span / 256), span / 64
    # The noise of the dark part of the frame, for the cheap first pass only (half the rule's own demand there):
    # from differences of sites six apart in a row, which have the same colour on a Bayer and on an X-Trans sensor.
    rows = frame[::16].astype(np.int32)
    pairs = (rows[:, 6:] < base + shade) & (rows[:, :-6] < base + shade)
    steps = (rows[:, 6:] - rows[:, :-6])[pairs]
    noise = 1.4826 * float(np.median(np.abs(steps))) / np.sqrt(2) if steps.size >= 500 else 0.
    gate = max(least, sigmas * noise / 2) + least

    height, width = frame.shape

    def apart(rows, cols):
        """The darkest of the four sites six away along the row and the column, above black; past the frame's
        edge, the one on the other side counts in its place."""
        up, left = np.where(rows >= APART, rows - APART, rows + APART), np.where(cols >= APART, cols - APART, cols + APART)
        low = np.where(rows < height - APART, rows + APART, rows - APART)
        right = np.where(cols < width - APART, cols + APART, cols - APART)
        return np.minimum(np.minimum(frame[up, cols], frame[low, cols]),
                          np.minimum(frame[rows, left], frame[rows, right])).astype(np.float32) - base

    def candidates(first):
        """Cheaply, in a band of rows, with the mean of the eight neighbours in place of the exact measures (a
        site that passes a rule passes its line here). Anywhere: v - base > times (mean - base) + margin. In the
        dark: v - base > 2 (mean - base) + gate where the neighbours are within 1.5 shades of black. Then, for
        the sites found, the rules' own demand on the sites six away."""
        last = min(first + band, height)
        top, bottom = max(first - 1, 0), min(last + 1, height)
        part = frame[top:bottom]
        inner = slice(first - top, last - top)
        total = cv2.boxFilter(part, cv2.CV_32F, (3, 3), normalize=False, borderType=cv2.BORDER_REPLICATE)
        lit = cv2.addWeighted(part, 1 + times / 8, total, -times / 8, base * (times - 1) - margin, dtype=cv2.CV_32F)
        found = [(cv2.findNonZero(cv2.compare(lit[inner], 0, cv2.CMP_GT)), times, margin)]
        if warm:
            dark = cv2.addWeighted(part, 1 + 2 / 8, total, -2 / 8, base - gate, dtype=cv2.CV_32F)[inner]
            around = cv2.addWeighted(part, -1., total, 1., 0., dtype=cv2.CV_32F)[inner]   # the eight neighbours' sum
            found.append((cv2.findNonZero(cv2.bitwise_and(
                cv2.compare(dark, 0, cv2.CMP_GT), cv2.compare(around, 8 * (base + 1.5 * shade), cv2.CMP_LT))), 2., gate))
        sites = []
        for places, factor, above in found:
            if places is None:
                sites.append(np.empty((0, 2), np.int32))
                continue
            places = places[:, 0] + (0, first)
            rows, cols = places[:, 1], places[:, 0]
            sites.append(places[frame[rows, cols] - np.float32(base) > factor * np.maximum(apart(rows, cols), 0) + above])
        return sites

    threads = workers(frame.size)
    band = -(-frame.shape[0] // threads)
    firsts = range(0, frame.shape[0], band)
    if threads > 1:
        with ThreadPoolExecutor(threads, thread_name_prefix='tonerelay-clean') as pool:
            found = list(pool.map(candidates, firsts))
    else:
        found = [candidates(first) for first in firsts]
    # So many candidates are not single faulty sites: a line that finds that many is not followed (the dark-area
    # one in a frame with much dark texture; the other only in a frame full of spikes).
    lines = [np.concatenate([bands[i] for bands in found]) for i in range(len(found[0]))]
    most = values.size // 50, values.size // 100
    shadows = len(lines) > 1 and len(lines[1]) <= most[1]
    lines = [line for line, limit in zip(lines, most) if len(line) <= limit]
    if not lines or not sum(map(len, lines)):
        return 0
    found = np.unique(np.concatenate(lines), axis=0).astype(np.int32)
    inside = ((found[:, 1] >= 2) & (found[:, 1] < values.shape[0] - 2)
              & (found[:, 0] >= 2) & (found[:, 0] < values.shape[1] - 2))
    found = found[inside]
    step = np.arange(-2, 3)
    reach = np.repeat(step, 5) * frame.shape[1] + np.tile(step, 5)      # the 5 x 5 window in the flattened frame
    flat, flat_colours = frame.reshape(-1), np.ascontiguousarray(colours).reshape(-1)
    others = np.arange(25) != 12

    def verify(sites):
        """The exact rules for some candidates: (rows, columns, the values they take) of the hot ones."""
        rows, cols = sites[:, 1], sites[:, 0]
        index = (rows.astype(np.int64) * frame.shape[1] + cols)[:, None] + reach
        window = flat[index].astype(np.float32)
        kind = flat_colours[index]
        kind[kind == 3] = 1                                 # the second green of a Bayer sensor
        same = kind == kind[:, 12:13]
        same[:, 12] = False
        signal = window[:, 12] - base
        brightest = np.where(same, window, -np.inf).max(1)
        near = window[:, INNER]
        beyond = np.maximum(apart(rows, cols), 0)
        ratio = ((signal > times * np.maximum(brightest - base, 0) + margin)
                 & (signal > times * np.maximum(near.max(1) - base, 0) + margin)
                 & (signal > times * beyond + margin))
        if shadows:
            mean = near.mean(1) - base
            shadow = ((signal > 2 * mean + gate) & (signal > 2 * beyond + gate) & (mean < 1.5 * shade)
                      & (window[:, 12] > brightest + least / 2))
        else:
            shadow = np.zeros(len(sites), bool)
        keep = (same.sum(1) >= 3) & (ratio | shadow)        # the rest needs medians: only for these
        if not keep.any():
            return rows[:0], cols[:0], brightest[:0]
        rows, cols, window, kind, same = rows[keep], cols[keep], window[keep], kind[keep], same[keep]
        brightest, ratio, shadow = brightest[keep], ratio[keep], shadow[keep]
        out = np.empty_like(window)                         # every site against the median of its own colour
        for colour in (0, 1, 2):
            mine = kind == colour
            mine[:, 12] = False
            with np.errstate(invalid='ignore'):
                np.copyto(out, window - _medians(window, mine)[:, None], where=kind == colour)
        excess = out[:, 12]
        spread = 1.4826 * np.median(np.abs(out[:, others]), 1)
        lit = out[:, INNER].max(1)
        hot = ratio & (lit <= excess / 32 + 2.5 * spread + 2)
        if shadows:
            beside = np.where(same, out, -np.inf).max(1)
            around = np.median(window[:, others], 1) - base
            hot |= (shadow & (around < shade) & (excess > sigmas * spread + least) & (beside < .5 * excess)
                    & (lit <= excess / 64 + 2.5 * spread + 2))
        return rows[hot], cols[hot], brightest[hot]

    repairs = [verify(found[start:start + OUTLIER_BATCH]) for start in range(0, len(found), OUTLIER_BATCH)]
    rows, cols, level = (np.concatenate(part) for part in zip(*repairs)) if repairs else ((), (), ())
    if len(rows):
        values[rows, cols] = level.astype(np.uint16)        # after every candidate was judged on the frame as it came
    return int(len(rows))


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
    threads = workers(height * width)

    def run(job):
        if threads > 1:
            with ThreadPoolExecutor(threads, thread_name_prefix='tonerelay-clean') as pool:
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
        # The two colour planes one at a time: OpenCV has a fast path from three channels to one and none to two
        # (15 ns against 3.5 ns a pixel here; the values agree to the last bit of a 32-bit float or the one before).
        light = cv2.transform(part, to_luminance)
        colour = cv2.merge([cv2.transform(part, to_colour[:1]), cv2.transform(part, to_colour[1:])])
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
