"""Render camera RAW with as-shot colour and a camera-preview tone reference."""
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
import os
import threading
from time import perf_counter

import cv2
import numpy as np
from PIL import Image, ImageCms
import rawpy

from .libraw_threads import demosaic_options, deterministic
from .color import channel_max, channel_min, linear_to_srgb, srgb_to_linear, to_u16
from .buffers import owned_rgb16
from . import adaptive_tone, cameras, lens_profile, raw_clean, raw_denoise
from .raw_engine import LOOKS, SCENE_LOOKS      # 'standard', 'adaptive', the scene looks, 'camera'

# Inverse of LibRaw's linear sRGB-to-ProPhoto (D65) output matrix.
PROPHOTO_TO_SRGB = np.array([
    [2.03419261, -0.72741982, -0.30676554],
    [-0.22881076, 1.23172923, -0.00292162],
    [-0.00856493, -0.15327259, 1.16183896],
], dtype=np.float32)
LUMINANCE = np.array([[0.2126729, 0.7151522, 0.0721750]], dtype=np.float32)
# The luminance `_tone_stripe` works on, as weights of the linear ProPhoto frame, and LibRaw's own output matrix.
PROPHOTO_LUMINANCE = (LUMINANCE @ PROPHOTO_TO_SRGB)[0]
SRGB_TO_PROPHOTO = np.linalg.inv(PROPHOTO_TO_SRGB.astype(np.float64))
ANALYSIS_SIDE = 416
QUANTILES = [.005, .02, .05, .10, .18, .28, .39, .50, .61, .72, .82, .90, .96, .985, .997]
SRGB = ImageCms.createProfile('sRGB')

# --- the looks (2.5, owner 2026-12-23: closer to Lightroom's default result, the earlier look kept as a choice)
# 'camera': the look up to 2.5.0-dev.1. The curve is fitted on averaged cells and applied to luminance; colour
#           ratios are kept; nothing above the last fitted quantile but a straight line to white.
# 'standard': the same camera reference, with
#   - the curve fitted to what it gives when applied pixel by pixel (a concave curve applied to noisy or textured
#     pixels gives less than applied to their average: the 'camera' look came out 2 to 13 % darker than the
#     camera JPEG in the upper half);
#   - a shoulder above the last fitted quantile that keeps the curve's slope (low-key photos: the few bright
#     tones were far short of the camera's);
#   - deeper shadows (TOE: display-linear values below its upper end are pulled down, to its depth below its
#     lower end), where Lightroom's default sits 2 L below the camera JPEG;
#   - colour that keeps more of itself where the curve darkens a tone relative to mid grey, and a base
#     saturation (with luminance-only mapping, dark colours lose chroma with their lightness; on the
#     ColorChecker the 'camera' look had 0.79 to 0.88 of the reference chroma, lowest in the dark patches).
TOE = .65, .004, .032
SATURATION = 1.15
FOLLOW_DARK, FOLLOW_BRIGHT = .5, .9     # share of a tone's relative gain its colour follows, below and above mid grey
SATURATION_RANGE = .8, 1.6
SHADOW_COLOUR = .003, .03               # display-linear: no extra colour below, all of it above (noise lives there)
MID_GREY = .18
REFIT_PIXELS = 3_000_000                # pixels looked at when the curve is fitted to its own per-pixel result
# Steps the second fit leaves under an even area (3.0.1, owner 2026-12-27; `_calm_steps`). A slope here is
# d log(display) / d log(scene): 1 is a plain gain, and the noise of a tone is multiplied by it.
STEP_EXCESS = .75, 1.25                 # slope the second fit adds to the first between two knots: no step below, a whole one above
STEP_GRAIN = .10, .20                   # L* it adds to the grain of a cell of the analysis image: not to be seen below
STEP_SLOPE = 3.                         # the first fit, where the curve goes back to it, is held to this
STEP_EVEN = .05                         # even: a cell of the analysis image and its eight neighbours within 5 %
STEP_SHARE = .004, .01                  # of the frame, even and between two knots: none of it counts below, all above
STEP_WIDE = .5                          # knots further apart than this (log of the tone) are looked at in parts
STEP_LEAST = .3                         # L*: a change that moves 99.5 % of the frame by less, and is less than half of the whole, is not made
# Capture sharpening: an unsharp mask of the finished luminance, less the detail within the frame's own noise.
# Radius and gain were set on three of the owner's full-size files against Lightroom's default (40, radius 1.0,
# detail 25): at the default amount 0.4 the detail of 0.7 / 1.4 / 2.8 pixels comes within 0.99 / 1.04 / 1.03 of
# Lightroom's on average (1.25 / 1.22 / 1.11 unsharpened; one of the three photos ends above Lightroom).
SHARPEN_RADIUS, SHARPEN_GAIN, SHARPEN_LIMIT = 1.25, .85, .12
# --- the 'scene' look (2.8, owner 2026-12-24: the brightness against Lightroom differed from photo to photo)
# The two looks above take the tone curve from the camera's JPEG, photo by photo, by matching luminance ranks. The
# camera does not render luminance alone (a film simulation makes some colours lighter and others darker), so the
# same scene exposure came out at a different lightness from one photo to the next: against Lightroom's default
# (Adobe Color) of nine photos, -6.0 to +5.2 L at our L 50. Lightroom's own rendering of them is one fixed curve
# of the sensor's exposure times what the file states it was held back by (a RAF's 'raw exposure bias',
# `raw_exposure.lift`: 0.72 stops at DR100, 1.72 at DR200), within 0.05 stops from photo to photo. 'scene' does
# the same:
#   - the frame's luminance is lifted by the file's stated stops and by LibRaw's own white-balance scale
#     (`_balance_stops`); a file that states nothing gets the lift read from where the camera's JPEG shows the
#     frame's mid tones (`_preview_exposure`), and a frame with no JPEG either is rendered as in 'standard';
#   - one curve, SCENE_CURVE: CIE L* at every quarter stop of the lifted luminance from SCENE_FIRST on, fitted to
#     the nine exports (leave-one-out: -0.8 to +1.1 L at our L 50); below the first point the display luminance is
#     proportional to the scene's;
#   - a photo with much bright content gets a softer shoulder, as Lightroom's highlight recovery gives it: from
#     SCENE_JOIN stops up L* = 100 - a (end - stops)^2 (SCENE_SHOULDER), by the share of the frame above
#     SCENE_BRIGHT[0] stops (none of it below a share of SCENE_BRIGHT[1], all above SCENE_BRIGHT[2]), with white at
#     the frame's own top (its SCENE_TOP quantile);
#   - colour as in the 'standard' look (`_look_tables` without the toe: the curve has Lightroom's shadows).
SCENE_FIRST, SCENE_STEP = -8., .25
SCENE_CURVE = (.91, 1.11, 1.34, 1.63, 2.00, 2.43, 2.94, 3.60, 4.53, 5.84, 7.69, 10.08, 12.77, 15.75, 19.07, 22.67,
               26.51, 30.37, 34.20, 38.45, 43.28, 48.37, 53.41, 58.45, 63.54, 68.54, 73.50, 78.36, 82.73, 86.57,
               90.19, 93.28, 95.51, 97.11, 98.19, 98.79, 99.19, 99.60, 99.90, 100.)
SCENE_JOIN, SCENE_SHOULDER = -2.25, (1.78, 2.40)
SCENE_BRIGHT, SCENE_TOP = (.5, .002, .02), .999
SCENE_MID = 22., 60.            # L* of the camera's JPEG between which a file's exposure is read from it
SCENE_AGREE = 1.                # stops: a stated exposure further than this from the JPEG's is not believed
# --- the variants with protected highlights (owner 2026-12-24: 'scene' takes more of some photos' highlights to
# the display's limit than 'standard' does; he tries the variants and chooses)
# 'scene' ends its colours where 'standard' does: a colour too strong for its lightness is pulled toward grey
# until its largest channel is exactly at the display's limit, so whole areas of a light, strong colour lie with
# one channel at 255, and what is lighter still turns white. The variants (`_scene_stripe`):
#   - white is SCENE_WHITE of the display's range (253 of 255, where 'standard' holds its whites): the curve's top
#     from SCENE_CAP_FROM on is laid under it;
#   - a colour comes near the room its lightness leaves without reaching it: of what it asks (r times the room) it
#     gets r / (1 + r^3)^(1/3);
#   - a share SCENE_KEEP of the way there is gone by making the pixel darker with its channels in proportion
#     (the colour stays), the rest by paling it at its lightness. Only where the sensor's data are whole: from the
#     luminance at which a channel reaches the sensor's limit (2^-`_balance_stops` of the frame's range) to half a
#     stop above it the share falls to none, because what LibRaw blends in there is not the scene's colour.
# 'scene_wide' also takes the softer shoulder for every frame, with white where the sensor is saturated (half a
# stop above that luminance, or the frame's own top if that is higher) instead of at the frame's top.
SCENE_WHITE, SCENE_CAP_FROM = .98, .90
SCENE_KEEP = {'scene_soft': .25, 'scene_wide': .5}
SCENE_UNKNOWN = .90, .97        # display luminance over which the share falls when the sensor's limit is not known
_times = threading.local()
# The 'standard' stripe's arithmetic: 16-bit ProPhoto straight to linear sRGB, its luminance as a table index,
# and the display encode as a table over the square root of the linear value (within one 16-bit step of the
# formula: the encode is steepest, 1.4 steps an entry, just above its linear part).
_TO_LINEAR = (PROPHOTO_TO_SRGB / 65535).astype(np.float32)
_TO_INDEX = (LUMINANCE * 65535).astype(np.float32)
_ROOT = (np.arange(65536, dtype=np.float64) / 65535.) ** 2
_ENCODE = np.rint(np.where(_ROOT <= .0031308, 12.92 * _ROOT, 1.055 * _ROOT ** (1 / 2.4) - .055) * 65535).astype(np.uint16)
del _ROOT


def stage_times():
    """Seconds the stages of this thread's last `develop_camera_raw` took (for the session's timing log), and
    'threads'. Read once: empty until the next develop on this thread."""
    last, _times.last = getattr(_times, 'last', None) or {}, None
    return dict(last)


def note_time(name, seconds):
    """A step before the develop on this thread (the file's unpack), to appear among its stages."""
    before = getattr(_times, 'before', None) or {}
    before[name] = before.get(name, 0.) + seconds
    _times.before = before


def last_fringes():
    """The lateral chromatic aberration this thread's last `develop_camera_raw` measured and took out
    (`lens_profile.Fringes`), or None when it took none out."""
    return getattr(_times, 'fringes', None)


def _analysis_crop(image, aspect=None):
    """The part of the frame the tone analysis looks at (landscape, the preview's shape, 2 % in from the edges)."""
    if image.shape[0] > image.shape[1]:
        image = image.swapaxes(0, 1)
    height, width = image.shape[:2]
    if aspect is not None:
        if width / height > aspect:
            inner = max(1, round(height * aspect))
            left = (width - inner) // 2
            image = image[:, left:left + inner]
        else:
            inner = max(1, round(width / aspect))
            top = (height - inner) // 2
            image = image[top:top + inner]
    height, width = image.shape[:2]
    left, top = int(width * .02), int(height * .02)
    return image[top:height - top, left:width - left]


def _analysis_image(image, aspect=None, in_place=False):
    """The analysis crop at ANALYSIS_SIDE. An upright frame is a turned view here, which OpenCV copies whole
    before it resizes it (most of the tone fit's time at full size); `in_place` resizes it as it lies in memory
    and turns the small result instead. The two differ by one step of 65535 in a few values of 100 000, so the
    'camera' look keeps the first way and its pixels."""
    turned = in_place and image.shape[0] > image.shape[1]
    image = _analysis_crop(image, aspect)
    height, width = image.shape[:2]
    scale = min(1., ANALYSIS_SIDE / width)
    size = max(1, round(width * scale)), max(1, round(height * scale))
    if turned:
        return cv2.resize(image.swapaxes(0, 1), size[::-1], interpolation=cv2.INTER_AREA).swapaxes(0, 1)
    return cv2.resize(image, size, interpolation=cv2.INTER_AREA)


def _embedded_preview(raw):
    try:
        thumb = raw.extract_thumb()
        if thumb.format == rawpy.ThumbFormat.BITMAP:
            return np.array(thumb.data, copy=True, order="C") if thumb.data.size >= 19200 * 3 else None
        if thumb.format != rawpy.ThumbFormat.JPEG:
            return None
        with Image.open(BytesIO(thumb.data)) as jpeg:
            if jpeg.width * jpeg.height < 19200:
                return None
            profile = jpeg.info.get('icc_profile')
            jpeg.draft('RGB', (ANALYSIS_SIDE, ANALYSIS_SIDE))
            jpeg.thumbnail((ANALYSIS_SIDE * 2, ANALYSIS_SIDE * 2), Image.Resampling.BOX)
            preview = jpeg.convert('RGB')
            if profile:
                preview = ImageCms.profileToProfile(preview, ImageCms.getOpenProfile(BytesIO(profile)),
                                                    SRGB, outputMode='RGB')
            return np.asarray(preview)
    except (rawpy.LibRawError, OSError, ValueError, ImageCms.PyCMSError, Image.DecompressionBombError):
        return None


def _to_srgb_linear(prophoto):
    return cv2.transform(prophoto.astype(np.float32) * (1 / 65535), PROPHOTO_TO_SRGB)


def _luminance(rgb):
    return cv2.transform(rgb, LUMINANCE)


def _refit(x, y, crop, reference):
    """The inner values of the curve (x, y), fitted again so that the frame toned pixel by pixel and then averaged
    over the analysis cells has the reference's luminance, cell for cell by rank.

    The curve is piecewise linear, so a cell's toned average is linear in the curve's values: one small
    least-squares problem (relative error, every span of QUANTILES weighing the same, held near the first fit)."""
    height, width = crop.shape[:2]
    side = max(1, round(width / ANALYSIS_SIDE))
    if side < 2 or len(x) < 4:
        return y                                    # no finer than the analysis image: nothing to correct
    rows, cols = height // side, width // side
    step = max(2, int(np.ceil(np.sqrt(rows * cols * side * side / REFIT_PIXELS))))
    cells = np.ascontiguousarray(crop[:rows * side, :cols * side].reshape(rows, side, cols, side, 3)[::step, :, ::step])
    rows, cols = cells.shape[0], cells.shape[2]
    if rows * cols < 200:
        return y
    light = _luminance(_to_srgb_linear(cells.reshape(rows * side, cols * side, 3))).clip(0, 1)
    light = light.reshape(rows, side, cols, side)
    means = light.mean((1, 3)).ravel()
    rank = np.empty(means.size)
    rank[np.argsort(means, kind='stable')] = (np.arange(means.size) + .5) / means.size
    grid = np.linspace(0, 1, 513)
    target = np.interp(rank, grid, np.quantile(reference, grid))
    # what share of each cell's pixels every knot holds
    knots = len(x)
    values = light.ravel()
    lower = np.clip(np.searchsorted(x, values, side='right') - 1, 0, knots - 2)
    share = np.clip((values - x[lower]) / np.maximum(x[lower + 1] - x[lower], 1.e-12), 0, 1)
    cell = (np.arange(rows)[:, None, None, None] * cols + np.arange(cols)[None, None, :, None])
    cell = np.broadcast_to(cell, light.shape).ravel() * knots
    basis = (np.bincount(cell + lower, 1 - share, rows * cols * knots)
             + np.bincount(cell + lower + 1, share, rows * cols * knots)).reshape(rows * cols, knots) / (side * side)
    # every span between the fitted quantiles weighs the same, and errors count relative to the tone
    spans = np.searchsorted(QUANTILES, rank)
    weight = 1 / np.bincount(spans, minlength=len(QUANTILES) + 1)[spans]
    weight = np.sqrt(weight / weight.sum()) / (target + .002)
    inner = slice(1, knots - 1)
    hold = .05 / (y[inner] + .002) / np.sqrt(knots - 2)            # near the first fit where few cells speak
    lhs = np.vstack([basis[:, inner] * weight[:, None], np.diag(hold)])
    rhs = np.r_[(target - basis[:, -1]) * weight, hold * y[inner]]
    fitted = np.linalg.lstsq(lhs, rhs, rcond=None)[0]
    if not np.all(np.isfinite(fitted)):
        return y
    fitted = np.clip(fitted, y[inner] * .7, y[inner] * 1.6)
    fitted = np.clip(fitted, x[inner] * .25, np.minimum(.985, x[inner] * 40))
    fitted = .985 * np.maximum.accumulate(fitted) + .015 * x[inner]
    return np.r_[0., fitted, 1.]


def _calm_steps(x, first, y, sample):
    """The curve (x, y) that `_refit` gave, without a step under an even area: noise becomes white dots there.

    An even sky lies on several of QUANTILES at nearly the same scene luminance. The spread of its pixels is noise,
    and the refit, which works on pixels, can meet the camera's tones there with a plateau and a jump (Z5 II: from
    display 0.478 to 0.771 within 2.4 % of scene luminance, slope 20, where the camera's JPEG has 0.510), which
    `_shoulder` then carries on to white. The `first` fit works on averaged cells and is not misled; what the refit's
    slope has above it is grain the look 'camera' does not have. Where that is more than STEP_EXCESS under an even
    area, and with that area's own noise enough to be seen (STEP_GRAIN), all knots even areas lie on go back to the
    first fit; the other knots keep what the refit gave them.

    Even areas and their noise are read from `sample`, the analysis image, whose cells hold the same part of the sensor
    in the preview and in the export: the noise of the pixels is twice as large in the export. A step without an even
    area does no harm and stays (dark trees, GFX100S).

    The very same x and y are returned when there is nothing to do, or nothing that could be seen (STEP_LEAST). The three
    ranges are wide on purpose: the preview and the export each fit a curve of their own and must not be corrected
    differently. 5 % more or less of any of the three moves no tone of 204 files, at either size, by more than 0.4 L*
    (at limits just around 0.20 L* of grain it was 4.2).
    Of these files, looked at at 100 %, those with dots or grain to be seen have 0.21 L* and 1.06 % or more.
    TONERELAY_TONE_STEPS=0 turns it off."""
    if len(x) < 4 or os.environ.get('TONERELAY_TONE_STEPS', '1') == '0':
        return x, y
    # Between knots far apart the even area may lie at one end only, and the other end is not to go with it.
    tone = np.log(x[1:-1])
    between = [np.linspace(low, high, int(np.ceil((high - low) / STEP_WIDE)) + 1)[1:-1]
               for low, high in zip(tone[:-1], tone[1:])]
    knots = np.sort(np.r_[x, np.exp(np.concatenate(between))])
    tone, light, calm = (np.log(np.interp(knots, x, values)[1:-1]) for values in (x, y, first))
    run = np.maximum(np.diff(tone), .002)       # knots nearer than that (a clipped area): a height below .1 L* is no step
    excess = np.diff(light) / run - np.minimum(np.diff(calm) / run, STEP_SLOPE)
    step = np.clip((excess - STEP_EXCESS[0]) / (STEP_EXCESS[1] - STEP_EXCESS[0]), 0, 1)
    if not step.any():
        return x, y
    level = np.log(np.maximum(sample, 1.e-6)).astype(np.float32)
    around = np.ones((3, 3), np.uint8)
    spread = cv2.dilate(level, around) - cv2.erode(level, around)
    level, spread = level[spread < STEP_EVEN], spread[spread < STEP_EVEN]
    order = np.argsort(level, kind='stable')
    level, spread = level[order], spread[order]
    # What noise carries across the ends of an interval counts there too, but not at the ends of a wide one.
    beside = STEP_EVEN * np.clip((.3 - run) / .1, 0, 1)
    start, stop = np.searchsorted(level, tone[:-1] - beside), np.searchsorted(level, tone[1:] + beside)
    lies = np.clip(((stop - start) / sample.size - STEP_SHARE[0]) / (STEP_SHARE[1] - STEP_SHARE[0]), 0, 1)
    step *= lies
    for at in np.flatnonzero(step):
        # Nine cells with noise only span two of its standard deviations or more in nine cases of ten; what spans more
        # has structure too. L* changes by 116 / 3 * cbrt(display) for a relative change of the display luminance.
        noise = np.percentile(spread[start[at]:stop[at]], 10) / 2
        grain = excess[at] * noise * 116 / 3 * np.exp((light[at] + light[at + 1]) / 6)
        step[at] *= np.clip((grain - STEP_GRAIN[0]) / (STEP_GRAIN[1] - STEP_GRAIN[0]), 0, 1)
    amount = float(step.max())
    if amount == 0:
        return x, y
    # the first fit no steeper than STEP_SLOPE: halfway from the highest such curve below it to the lowest above it
    calm -= STEP_SLOPE * tone
    calm = (np.minimum.accumulate(calm) + np.maximum.accumulate(calm[::-1])[::-1]) / 2 + STEP_SLOPE * tone
    back = amount * np.maximum(np.r_[lies, 0.], np.r_[0., lies])            # a knot belongs to the intervals on both sides
    calm = np.r_[y[0], np.maximum.accumulate(np.exp(light + back * (calm - light))), y[-1]]
    if amount < .5:
        seen = sample.ravel()[::8]
        moved = _lightness(np.interp(seen, *_shoulder(knots, calm))) - _lightness(np.interp(seen, *_shoulder(x, y)))
        if np.quantile(np.abs(moved), .995) < STEP_LEAST:
            return x, y
    return knots, calm


def _shoulder(x, y):
    """Above the last fitted point the curve keeps its slope there and bends to white, instead of a straight line
    to (1, 1): in a low-key photo that line left the brightest tones far below the camera's."""
    if len(x) < 4:
        return x, y
    x0, y0, x1, y1 = x[-3], y[-3], x[-2], y[-2]
    straight = (1 - y1) / max(1 - x1, 1.e-9)
    slope = max((y1 - y0) / max(x1 - x0, 1.e-9), straight)
    more = np.linspace(x1, 1., 65)[1:]
    bent = 1 - (1 - y1) * np.exp(-slope / max(1 - y1, 1.e-6) * (more - x1))
    return np.r_[x[:-1], more], np.r_[y[:-1], np.maximum(bent, y1 + (more - x1) * straight)]


def _tone_curve(prophoto, preview, baseline_ev, look='camera'):
    """The curve (x, y) from scene luminance to display luminance, and whether it follows the camera's preview."""
    aspect = None if preview is None else max(preview.shape[:2]) / min(preview.shape[:2])
    sample = _luminance(_to_srgb_linear(_analysis_image(prophoto, aspect, look == 'standard'))).clip(0, 1)
    if preview is not None:
        reference = srgb_to_linear(_analysis_image(preview).astype(np.float32) / 255)
        source = np.quantile(sample, QUANTILES)
        target = np.quantile(_luminance(reference), QUANTILES)
        if source[-1] - source[0] > 0.0004 and target[-1] - target[0] > 0.008:
            source, indexes = np.unique(source, return_index=True)
            inside = (source > 0) & (source < 1)
            x = source[inside]
            y = np.clip(target[indexes][inside], x * .25, np.minimum(.985, x * 40))
            # A small linear contribution retains separation in JPEG-clipped tones.
            y = .985 * np.maximum.accumulate(y) + .015 * x
            x, y = np.r_[0., x, 1.], np.r_[0., y, 1.]
            if look == 'standard':
                fitted = _refit(x, y, _analysis_crop(prophoto, aspect), _luminance(reference).ravel())
                x, y = _calm_steps(x, y, fitted, sample)
                x, y = _shoulder(x, y)
            return x, y
    if baseline_ev is None:
        gain = np.clip(.70 / max(.10, float(np.quantile(sample, .99))), 1., 2.25)
    else:
        gain = 2. ** np.clip(baseline_ev, -2., 3.)
    x = np.linspace(0, 1, 257, dtype=np.float64)
    return x, gain * x / (1 + (gain - 1) * x)


def _lightness(luminance):
    """CIE L* of a relative luminance."""
    luminance = np.asarray(luminance, np.float64)
    return np.where(luminance > 216 / 24389, 116 * np.cbrt(np.maximum(luminance, 0)) - 16, 24389 / 27 * luminance)


def _luminance_of(lightness):
    lightness = np.asarray(lightness, np.float64)
    return np.where(lightness > 8, ((lightness + 16) / 116) ** 3, lightness * 27 / 24389)


def _scene_stops():
    return SCENE_FIRST + SCENE_STEP * np.arange(len(SCENE_CURVE))


def _balance_stops(raw, wb_gains):
    """The stops LibRaw's white balance leaves the frame below the sensor's data: with a highlight mode other than
    clipping it scales the channels so that the largest multiplier is 1, where a renderer that counts exposure
    from the sensor leaves the smallest (green, in most light) at 1. 1.07 to 1.09 stops for an X-T5 in daylight,
    1.59 under tungsten: without it the same exposure comes out half a stop darker there. None when the
    multipliers are not known."""
    if cameras.one_colour(raw):
        return 0.
    try:
        gains = np.asarray(raw.camera_whitebalance if wb_gains is None else wb_gains, np.float64).ravel()[:3]
    except (AttributeError, TypeError, ValueError, rawpy.LibRawError):
        return None
    if gains.size < 3 or not np.all(np.isfinite(gains)) or not np.all(gains > 0):
        return None
    return float(np.log2(gains.max() / gains.min()))


def _preview_exposure(small, preview):
    """The stops a frame lies below the rendering its camera meant, read from the camera's own JPEG: the lift that
    puts SCENE_CURVE where the JPEG shows the frame's mid tones. `small`: the analysis image of the frame in linear
    sRGB. None when the two pictures cannot be laid on each other or have no mid tones in common.

    Tile by tile, on the root mean square of the three channels: of the measures tried it follows the camera's
    colour rendering least (a film simulation moves the luminance of a coloured tile by up to a third of a stop).
    On nine X-T5 photos it is within -0.18 to +0.14 stops of what their files state."""
    rows, cols = small.shape[0] // 4, small.shape[1] // 4
    if rows < 8 or cols < 8:
        return None
    shown = srgb_to_linear(_analysis_image(preview).astype(np.float32) / 255)

    def tiles(picture):
        picture = cv2.resize(np.ascontiguousarray(picture), (cols, rows), interpolation=cv2.INTER_AREA)
        return np.sqrt(np.square(np.maximum(picture, 0).astype(np.float64)).mean(-1))

    scene, camera = tiles(small), tiles(shown)
    if float(scene.std()) < 1.e-6 or float(camera.std()) < 1.e-6:
        return None
    # An upright frame lies turned in its analysis image, and which way is the file's business: the JPEG is laid
    # on it the way the two agree best.
    ways = [camera, camera[::-1, ::-1], camera[:, ::-1], camera[::-1]]
    agreement = [float(np.corrcoef(scene.ravel(), way.ravel())[0, 1]) for way in ways]
    best = int(np.argmax(agreement))
    if not agreement[best] > .5:
        return None
    camera = ways[best]
    lightness = _lightness(camera)
    stops = _scene_stops()
    for low, high in (SCENE_MID, (10., 80.)):
        pick = (lightness > low) & (lightness < high) & (scene > 1.e-4)
        if pick.sum() >= 50:
            lift = np.interp(lightness[pick], SCENE_CURVE, stops) - np.log2(scene[pick])
            return float(np.clip(np.median(lift), -2., 5.))
    return None


def _scene_curve(prophoto, preview, exposure=None, look='scene', balance=None):
    """The curve (x, y) of a scene look from scene luminance to display luminance, in 65536 steps, or None when
    neither the file (`exposure`: its stated stops and the white-balance scale together) nor a camera JPEG says
    how far the frame is to be lifted. `balance`: `_balance_stops` of the frame or None ('scene_wide' puts white
    where the sensor is saturated)."""
    aspect = None if preview is None else max(preview.shape[:2]) / min(preview.shape[:2])
    small = _to_srgb_linear(_analysis_image(prophoto, aspect, True))
    seen = None if preview is None else _preview_exposure(small, preview)
    if exposure is None or (seen is not None and abs(exposure - seen) > SCENE_AGREE):
        exposure = seen
    if exposure is None or not np.isfinite(exposure):
        return None
    scene = np.arange(65536, dtype=np.float64) / 65535.
    stops = np.log2(np.maximum(scene, 1.e-12)) + exposure
    knots = _scene_stops()
    plain = np.interp(stops, knots, SCENE_CURVE)
    below = stops < knots[0]
    plain[below] = _lightness(_luminance_of(SCENE_CURVE[0]) * 2. ** (stops[below] - knots[0]))
    # How much of the frame is bright: that much of Lightroom's softer shoulder.
    sample = np.log2(np.maximum(_luminance(small), 1.e-12)) + exposure
    at, none, full = SCENE_BRIGHT
    weight = float(np.clip((float((sample > at).mean()) - none) / (full - none), 0, 1))
    weight = weight * weight * (3 - 2 * weight)
    if look == 'scene_wide':
        weight = 1.
    light = plain
    if weight > 0:
        strength, end = SCENE_SHOULDER
        soft = np.where(stops >= SCENE_JOIN, np.minimum(plain, 100 - strength * np.maximum(end - stops, 0) ** 2), plain)
        top = float(np.quantile(sample, SCENE_TOP))
        if look == 'scene_wide' and balance is not None:
            top = max(top, exposure - balance + .5)
        reach = np.clip(stops - (top - 1.), 0, 1)
        soft = np.minimum(100., soft + (100 - float(np.interp(top, stops, soft))) * reach * reach)
        light = np.maximum.accumulate(plain + weight * (soft - plain))
    display = np.clip(_luminance_of(light), 0, 1)
    if look != 'scene':
        # the top of the curve under SCENE_WHITE: the same slope where it leaves the curve, monotone to the end
        reach = np.clip((display - SCENE_CAP_FROM) / (1 - SCENE_CAP_FROM), 0, 1)
        bend = 1 - (SCENE_WHITE - SCENE_CAP_FROM) / (1 - SCENE_CAP_FROM)
        display = np.where(display > SCENE_CAP_FROM, SCENE_CAP_FROM + (1 - SCENE_CAP_FROM) * (reach - bend * reach * reach),
                           display)
    display[0] = 0.
    return scene, display


def _scene_keep(look, balance, display):
    """By scene luminance in 65536 steps: the share of a colour's way into the display's range that is gone by
    making the pixel darker instead of paler (`_scene_stripe`). None for 'scene', which has no such step."""
    if look not in SCENE_KEEP:
        return None
    if balance is None:
        low, high = SCENE_UNKNOWN
        t = np.clip((display - low) / (high - low), 0, 1)
    else:
        scene = np.arange(65536, dtype=np.float64) / 65535.
        t = np.clip((np.log2(np.maximum(scene, 1.e-12)) + balance) / .5, 0, 1)
    return (SCENE_KEEP[look] * (1 - t * t * (3 - 2 * t))).astype(np.float32)


def three_channels(image, halve=False):
    """The one channel LibRaw gives for a sensor without colour filters as three equal ones. `halve`: at half size, which
    LibRaw makes only of a mosaic."""
    grey = image[..., 0]
    if halve:
        grey = raw_clean._halve(grey)
    return cv2.merge([grey] * 3)


def develop_camera_raw(raw, half_size, baseline_ev=None, *, wb_gains=None, colour_noise=raw_clean.DEFAULT_AMOUNT,
                       luma_noise=0., hot_pixels=raw_clean.DEFAULT_AMOUNT, look='camera', sharpen=0., false_colour=0.,
                       lens=None, ai_denoise=0., ai_key=None, progress=None, exposure=None, adaptive=1.):
    """`colour_noise`, `luma_noise`: 0 to 1, how much colour and luminance noise the develop removes
    (`raw_clean.finish`); `hot_pixels`: 0 to 1, how readily single hot photosites are repaired first
    (`raw_clean.repair_outliers`); `look`: one of LOOKS; `sharpen`: 0 to 1.5, capture sharpening (0.4 is the
    default of the Detail panel); `false_colour`: 0 to 1, how much of the colour the interpolation invents on fine
    texture is taken out (`raw_clean.suppress_false_colour`; 0.5 is the Detail panel's default); `lens`: the
    lens tables of the file (`lens_profile.read`) whose vignetting and distortion are taken out, or None;
    `exposure`: the stops the file says its data lie below the camera's rendering (`raw_exposure.lift`), which
    the 'scene' look lifts the frame by, or None when it does not say; `adaptive`: 0 to 2, the strength of the
    look of that name (`adaptive_tone`);
    `ai_denoise`: 0 to 1, how much of the interpolated frame is replaced by the RawNIND network's
    (`raw_denoise`), `ai_key`: names that frame in its cache, `progress`: told about the network's tiles. The
    stages' seconds are kept for `stage_times()`."""
    times, mark = dict(getattr(_times, 'before', None) or {}), perf_counter()
    _times.before = None

    def lap(name):
        nonlocal mark
        now = perf_counter()
        times[name] = times.get(name, 0.) + now - mark
        mark = now

    mono = cameras.one_colour(raw)
    if mono:                # no colour filters: no balance, no colour noise, no invented colour and no fringes
        wb_gains, colour_noise, false_colour = (1., 1., 1., 1.), 0., 0.     # (LibRaw multiplies by the camera's, which has none)
    preview = _embedded_preview(raw)
    wb = dict(use_camera_wb=True) if wb_gains is None else dict(use_camera_wb=False, user_wb=[float(v) for v in wb_gains])
    clean = raw_clean.enabled()
    floor = None
    lap('preview')
    if clean:
        raw_clean.repair_outliers(raw, hot_pixels)      # the first use of the mosaic: LibRaw unpacks the file here
        lap('hot pixels')                                # with the unpack, when the caller has not unpacked
        floor = raw_clean.lift_darks(raw, wb_gains, SRGB_TO_PROPHOTO)
        lap('darks')
    # (Before the develop: LibRaw changes its sizes with a half-size one.)
    full = (raw.sizes.width, raw.sizes.height) if lens and lens.reference else None
    with deterministic(raw, half_size=half_size):   # RAW Lab K1: X-Trans OpenMP race
        image = raw.postprocess(no_auto_bright=True, **wb,
                                highlight_mode=rawpy.HighlightMode.Blend,
                                output_bps=16, half_size=half_size,
                                gamma=(1., 1.), output_color=rawpy.ColorSpace.ProPhoto,
                                **demosaic_options(raw, half_size=half_size))
    # Do not keep a decoder-owned allocation in the long-lived detail cache.
    image = owned_rgb16(three_channels(image, half_size) if mono else image, force=True)
    lap('LibRaw')
    if full is not None:
        lens = lens_profile.placed(lens, full, image.shape[1], image.shape[0])
    fringes = None
    if lens and lens.fringes and not mono:
        # Lateral chromatic aberration is measured on the frame itself (the file's own table does not describe
        # it) and taken out in the lens step, which then moves the colour and leaves the luminance; nothing is
        # done where the frame does not support the measurement. On the frame as LibRaw gave it: no setting of
        # a later step then changes what is measured.
        fringes = lens_profile.find_fringes(image, raw_clean.to_camera(raw, SRGB_TO_PROPHOTO),
                                            raw_clean.workers(image.shape[0] * image.shape[1]), half_size,
                                            PROPHOTO_LUMINANCE)
        lap('fringes')
    _times.fringes = fringes
    if ai_denoise > 0:
        # The network wants the frame as it was interpolated: only the margin under the black level comes off first.
        # The steps below then work on the mixture and on what noise it still has.
        if floor is not None:
            raw_clean.finish(image, floor, 0., luma=PROPHOTO_LUMINANCE)
            floor = None
        cleaned = raw_denoise.clean(image, luma=PROPHOTO_LUMINANCE, half_size=half_size, key=ai_key, progress=progress)
        if mono:            # (the network was taught on colours and gives greys some)
            cleaned = three_channels(np.rint(cleaned @ np.asarray(PROPHOTO_LUMINANCE, np.float32)).astype(np.uint16)[..., None])
        raw_denoise.mix(image, cleaned, ai_denoise)
        del cleaned
        lap('AI denoise')
    if fringes and full is not None:
        # The cameras of `lens_makers` (3.1): red and blue go to their places before the colour is cleaned. The cleaning
        # gives their fine detail the place green has, and the whole displacement, taken out after it, came back on the
        # other side (colour along the radius, preview of an LX100: a* -0.7 without this step, +1.7 after, -0.1 here).
        # A RAF keeps the order it has had since 2.8, and with it every pixel.
        image = lens_profile.apply(image, None, raw_clean.workers(image.shape[0] * image.shape[1]), fringes)
        fringes = None
        lap('fringes')
    if clean and false_colour > 0:
        raw_clean.suppress_false_colour(image, false_colour, luma=PROPHOTO_LUMINANCE, half_size=half_size)
        lap('false colour')
    if clean:
        raw_clean.finish(image, floor, colour_noise, luma=PROPHOTO_LUMINANCE, coarse=3 if half_size else 4,
                         luminance=luma_noise)
        lap('noise')
    if lens:
        # After the cleaning steps, which take the frame as the sensor recorded it, and before the tone is fitted
        # to the camera's preview, which the camera has corrected in the same way.
        image = lens_profile.apply(image, lens, raw_clean.workers(image.shape[0] * image.shape[1]), fringes)
        lap('lens')
    # The 'scene' look has its own curve; a frame it cannot place (no stated exposure, no JPEG) and the other
    # looks take theirs from the camera's preview.
    curve = keep = None
    if look in SCENE_LOOKS:
        balance = None if exposure is None and look == 'scene' else _balance_stops(raw, wb_gains)
        curve = _scene_curve(image, preview, None if exposure is None or balance is None else exposure + balance,
                             look, balance)
        keep = None if curve is None else _scene_keep(look, balance, curve[1])
    x, y = curve or _tone_curve(image, preview, baseline_ev, 'camera' if look == 'camera' else 'standard')
    lap('tone fit')
    standard = look != 'camera'
    # The standard look's toe: only under a curve the camera's preview gave (not the plain gain curve of 257
    # points, nor the scene curve, which has its shadows from Lightroom).
    tables = _look_tables(x, y, deep=curve is None and len(x) != 257) if standard else None
    lift = _adaptive_plan(image, tables, raw, wb_gains, adaptive) if look == 'adaptive' and adaptive > 0 else None
    if lift is not None:
        lap('adaptive')
    starts = range(0, len(image), STANDARD_ROWS if standard else 96)
    # The stripes do not depend on each other and NumPy leaves the interpreter lock inside each step, so a
    # full-size frame is toned on several threads: the same stripes, the same arithmetic, the same pixels.
    count = raw_clean.workers(image.shape[0] * image.shape[1])

    def tone(start):
        if keep is not None:
            _scene_stripe(image[start:start + STANDARD_ROWS], tables, keep)
        elif standard:
            _standard_stripe(image[start:start + STANDARD_ROWS], tables, lift, start)
        else:
            _tone_stripe(image[start:start + 96], x, y)

    def run(step, positions):
        if count > 1:
            with ThreadPoolExecutor(count, thread_name_prefix='tonerelay-tone') as pool:
                for _ in pool.map(step, positions):
                    pass
        else:
            for position in positions:
                step(position)

    run(tone, starts)
    lap('tone')
    if sharpen > 0:
        # At half size the same detail is half as wide.
        radius = SHARPEN_RADIUS * (.6 if half_size else 1.)
        floor_noise = _detail_noise(image, radius)
        reach = _blur_reach(radius)
        spans = [(start, min(start + 192, len(image))) for start in range(0, len(image), 192)]
        # A stripe reads a few rows of its neighbours as they were before any stripe was sharpened: those rows
        # are set aside first (a copy of the whole frame would be 240 MB at 40 megapixels).
        edges = {start: (image[max(start - reach, 0):start].copy(), image[stop:stop + reach].copy())
                 for start, stop in spans}
        run(lambda span: _sharpen_stripe(image, span, edges[span[0]], sharpen * SHARPEN_GAIN, radius, floor_noise),
            spans)
        lap('sharpen')
    if mono:                # (to the last code: each step rounds the channels for itself)
        image[..., 0] = image[..., 2] = image[..., 1]
    times['threads'] = count
    _times.last = times
    return image


def _look_tables(x, y, deep=True):
    """For the 'standard' look, by scene luminance in 1/65535 steps: the display luminance, what linear RGB is
    multiplied by and what is added, so that `linear * scale + offset` is the toned pixel with its colour scaled."""
    scene = np.arange(65536, dtype=np.float64) / 65535.
    light = np.interp(scene, x, y)
    if deep:
        depth, low, high = TOE
        t = np.clip((light - low) / (high - low), 0, 1)
        light = light * (depth + (1 - depth) * t * t * (3 - 2 * t))
    gain = light / np.maximum(scene, 1 / 65535.)
    gain[0] = gain[1]
    middle = int(np.clip(np.searchsorted(light, MID_GREY), 1, 65535))        # the scene tone shown as mid grey
    relative = np.maximum(gain / max(gain[middle], 1.e-9), 1.e-6)
    follow = np.where(np.arange(65536) < middle, FOLLOW_DARK, FOLLOW_BRIGHT)
    colour = np.clip(SATURATION * relative ** (follow - 1.), *SATURATION_RANGE)
    t = np.clip((light - SHADOW_COLOUR[0]) / (SHADOW_COLOUR[1] - SHADOW_COLOUR[0]), 0, 1)
    colour = 1 + (colour - 1) * t * t * (3 - 2 * t)        # the deepest shadows keep their colour as it is
    return (light.astype(np.float32), (gain * colour).astype(np.float32), (-light * colour).astype(np.float32))


STANDARD_ROWS = 32      # rows a stripe of the 'standard' tone step: its planes stay in the processor's cache


def _adaptive_plan(image, tables, raw, wb_gains, amount):
    """What the look 'adaptive' does to this frame (`adaptive_tone.Rows`), from a small image of the whole of it."""
    height, width = image.shape[:2]
    scale = min(1., adaptive_tone.SIDE / max(height, width))
    small = cv2.resize(image, (max(1, round(width * scale)), max(1, round(height * scale))), interpolation=cv2.INTER_AREA)
    picture = np.ascontiguousarray(small).copy()
    _standard_stripe(picture, tables)
    balance = _balance_stops(raw, wb_gains)
    try:
        iso = float(raw.other.iso_speed)
        iso = iso if np.isfinite(iso) and iso > 0 else None
    except (AttributeError, TypeError, ValueError):
        iso = None
    plan = adaptive_tone.plan(_to_srgb_linear(small).clip(0, 1), (picture >> 8).astype(np.uint8), tables,
                              -1. if balance is None else -balance, iso, amount)
    return None if plan is None else adaptive_tone.Rows(plan, (height, width))


def _colour_shown(linear, index, tables):
    """How far apart the look 'standard' shows the channels of some pixels (display-linear), after its gamut step."""
    light, scale, shift = (np.take(table, index) for table in tables)
    channels = linear * scale[:, None] + shift[:, None]
    low, high = channels.min(1), channels.max(1)
    keep = np.minimum(light / np.maximum(-low, 1.e-8), (1 - light) / np.maximum(high, 1.e-8))
    return (high - low) * np.minimum(keep, 1.)


def _standard_stripe(stripe, tables, lift=None, start=0):
    """`stripe` (16-bit linear ProPhoto rows) toned in place. With the tables' light L, scale s and shift t at the
    pixel's scene luminance: colour = linear * s + t (the pixel around its new luminance, its colour scaled),
    pulled toward grey only where it leaves the display gamut, then L + colour, display-encoded.

    Plane by plane and by table, about twice as fast as the same sums on the interleaved pixels.

    `lift`: the look 'adaptive' (`adaptive_tone.Rows`) for a stripe that begins at row `start`: the light is changed
    before the curve and the colour after it."""
    light_of, scale_of, shift_of = tables
    linear = cv2.transform(stripe.astype(np.float32), _TO_LINEAR)
    index = cv2.transform(linear, _TO_INDEX)
    np.clip(index, 0, 65535, out=index)
    index += .5
    index = index.astype(np.uint16)
    if lift is not None:
        # Where the sensor clipped, a pixel gets no more colour than 'standard' shows (`adaptive_tone.Plan.clipped`).
        clipped = np.take(lift.plan.clipped, index)
        blown = clipped > 0
        clipped = clipped[blown] if blown.any() else None
        if clipped is not None:
            most = _colour_shown(linear[blown], index[blown], tables)
        colour = adaptive_tone.apply(linear, index, lift, start)
        index = cv2.transform(linear, _TO_INDEX)
        np.clip(index, 0, 65535, out=index)
        index += .5
        index = index.astype(np.uint16)
    light, scale, shift = np.take(light_of, index), np.take(scale_of, index), np.take(shift_of, index)
    if lift is not None:
        scale *= colour             # (around its own luminance: the light stays)
        shift *= colour
    planes = [linear[..., channel] * scale for channel in range(3)]
    for plane in planes:
        plane += shift
    # Compress only colours outside the display gamut, along their hue direction.
    low = np.minimum(planes[0], planes[1])
    np.minimum(low, planes[2], out=low)
    high = np.maximum(planes[0], planes[1])
    np.maximum(high, planes[2], out=high)
    np.negative(low, out=low)
    np.maximum(low, 1.e-8, out=low)
    np.divide(light, low, out=low)
    np.maximum(high, 1.e-8, out=high)
    np.subtract(1, light, out=scale)
    np.divide(scale, high, out=high)
    np.minimum(low, high, out=low)
    np.minimum(low, 1., out=low)
    if lift is not None and clipped is not None:
        channels = np.stack([plane[blown] for plane in planes])
        shown = (channels.max(0) - channels.min(0)) * low[blown]
        low[blown] *= 1 + clipped * (np.minimum(most / np.maximum(shown, 1.e-6), 1.) - 1)
    encoded = []
    for plane in planes:
        plane *= low
        plane += light
        np.clip(plane, 0, 1, out=plane)
        np.sqrt(plane, out=plane)
        plane *= 65535
        plane += .5
        encoded.append(np.take(_ENCODE, plane.astype(np.uint16)))
    stripe[:] = cv2.merge(encoded)


def _scene_stripe(stripe, tables, keep_of):
    """`stripe` toned in place as `_standard_stripe` tones it, with the bright end of the scene looks' variants:
    a colour too strong for its lightness comes near the room under SCENE_WHITE without reaching it, by the share
    `keep_of` (at the pixel's scene luminance) through a darker pixel of the same colour and for the rest through
    a paler one of the same lightness. Toward black as in `_standard_stripe`."""
    light_of, scale_of, shift_of = tables
    linear = cv2.transform(stripe.astype(np.float32), _TO_LINEAR)
    index = cv2.transform(linear, _TO_INDEX)
    np.clip(index, 0, 65535, out=index)
    index += .5
    index = index.astype(np.uint16)
    light, scale, shift = np.take(light_of, index), np.take(scale_of, index), np.take(shift_of, index)
    keep = np.take(keep_of, index)
    planes = [linear[..., channel] * scale for channel in range(3)]
    for plane in planes:
        plane += shift
    low = np.minimum(planes[0], planes[1])
    np.minimum(low, planes[2], out=low)
    high = np.maximum(planes[0], planes[1])
    np.maximum(high, planes[2], out=high)
    np.negative(low, out=low)
    np.maximum(low, 1.e-8, out=low)
    np.divide(light, low, out=low)
    np.minimum(low, 1., out=low)                     # toward black: as far as the colour may go
    high *= low
    np.maximum(high, 1.e-8, out=high)                # what the colour asks above its lightness
    room = np.subtract(SCENE_WHITE, light, out=scale)
    np.maximum(room, 1.e-6, out=room)
    ratio = np.divide(high, room, out=shift)
    np.minimum(ratio, 1.e3, out=ratio)
    pale = ratio * ratio
    pale *= ratio
    pale += 1.
    np.cbrt(pale, out=pale)
    np.divide(1., pale, out=pale)                    # of what it asks, the colour gets this share
    # the darker pixel of the same colour that has the same largest channel: (light + high * pale) / (light + high)
    dark = high * pale
    dark += light
    high += light
    np.maximum(high, 1.e-8, out=high)
    dark /= high
    pale *= low
    low *= dark
    encoded = []
    for plane in planes:
        kept = plane * low                           # darker, the colour whole
        kept += light * dark
        plane *= pale                                # paler, the lightness whole
        plane += light
        kept -= plane
        kept *= keep
        plane += kept
        np.clip(plane, 0, 1, out=plane)
        np.sqrt(plane, out=plane)
        plane *= 65535
        plane += .5
        encoded.append(np.take(_ENCODE, plane.astype(np.uint16)))
    stripe[:] = cv2.merge(encoded)


def _blur_reach(radius):
    """How many rows either side OpenCV's Gaussian blur of this radius reads (its kernel is four radii wide)."""
    return (int(round(radius * 8 + 1)) | 1) // 2


def _detail(rows, radius):
    """What a Gaussian blur of `radius` takes away from the rows' luminance: their fine detail, in 16-bit steps."""
    grey = cv2.cvtColor(rows, cv2.COLOR_RGB2GRAY).astype(np.float32)
    return cv2.subtract(grey, cv2.GaussianBlur(grey, (0, 0), radius))


def _detail_noise(image, radius):
    """How large the fine detail of the flat parts of the finished frame is (its noise), in 16-bit steps: the
    sharpening leaves detail below this alone. The lowest tenth of the root-mean-square detail of 16 x 16 tiles."""
    height = image.shape[0]
    every = max(64, (height // 24) // 64 * 64)              # about two dozen bands of 64 rows down the frame
    bands = [image[top:top + 64] for top in range(0, height - 63, every)]
    if not bands or image.shape[1] < 64:
        return 0.
    detail = _detail(np.concatenate(bands), radius)
    rows, cols = detail.shape[0] // 16, detail.shape[1] // 16
    tiles = detail[:rows * 16, :cols * 16].reshape(rows, 16, cols, 16)
    return float(np.percentile(np.sqrt((tiles * tiles).mean((1, 3))), 10))


def _sharpen_stripe(image, span, edges, amount, radius, noise):
    """Rows span[0] to span[1] of `image` sharpened in place: the luminance's detail at `radius`, less what is
    within the noise, times `amount`, added to the three channels alike. `edges`: the rows just above and below
    the span as they were before any sharpening."""
    start, stop = span
    above, below = edges
    rows = np.concatenate((above, image[start:stop], below))
    detail = _detail(rows, radius)[len(above):len(above) + stop - start]
    if noise > 0:
        detail -= np.clip(detail, -noise, noise)
    detail *= amount
    np.clip(detail, -SHARPEN_LIMIT * 65535, SHARPEN_LIMIT * 65535, out=detail)
    image[start:stop] = cv2.add(rows[len(above):len(above) + stop - start], cv2.merge((detail, detail, detail)),
                                dtype=cv2.CV_16U)


def _tone_stripe(stripe, x, y):
    linear = _to_srgb_linear(stripe)
    old_y = _luminance(linear).clip(0, 1)
    light = np.interp(old_y, x, y).astype(np.float32)
    chroma = linear * (light / np.maximum(old_y, 1.e-8))[..., None] - light[..., None]
    # Compress only colours outside the display gamut, along their hue direction.
    low = light / np.maximum(-channel_min(chroma), 1.e-8)
    high = (1 - light) / np.maximum(channel_max(chroma), 1.e-8)
    saturation = np.minimum(1., np.minimum(low, high))
    stripe[:] = to_u16(linear_to_srgb(light[..., None] + saturation[..., None] * chroma))
