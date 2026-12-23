"""Lens corrections a camera stores in its RAW file, and their use on a developed frame.

Fujifilm RAF: the raw part's FujiIFD carries tables by image radius for the lens that took the picture, also for
lenses of other makers that report them through the mount (Sigma): 0xF00B distortion, 0xF010 vignetting (and
0xF00F lateral chromatic aberration, which is not used: see docs/studio/LENS-CORRECTION-2.5.md). Each table is
one leading number, then n radii and n values. The radii are fractions of half the diagonal of the camera's own
picture and are evenly spaced in the square of the radius.

  distortion   percent by which a point drawn at that radius on the sensor lies nearer to (negative, barrel) or
               farther from (positive) the centre than a distortion-free lens would have drawn it
  vignetting   percent of the light that reaches that radius

What these numbers mean was checked on the owner's X-T5 files against Lightroom's rendering of the same files,
which uses the same tables (its metadata names the profile 'Camera Settings', embedded): see the document above.
"""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
import os
import struct

import cv2
import numpy as np

MODES = 'embedded', 'vignetting', 'off'     # everything the file gives; its vignetting only (no pixel moves); nothing
FORMER = 'off'                               # what every develop up to 2.5.0-dev.1 did
DISTORTION, ABERRATION, VIGNETTING = 0xF00B, 0xF00F, 0xF010
# The camera's own picture is a little smaller than the frame LibRaw gives (X-T5: 7728 x 5152 of 7752 x 5178);
# the tables' radius 1 is the corner of the camera's picture.
CAMERA_FRAME = 7728 / 7752
LIMIT_DISTORTION = 30.          # percent, either way: beyond this the table is taken to be something else
LIMIT_LIGHT = 12.5              # percent: the darkest corner that is still corrected fully (three stops)
STEPS = 65536                   # table positions over the squared radius: a step moves a pixel by under 0.01 px
ROWS = 128                      # rows a stripe of the correction
GAIN_ONE = 8192                 # the vignetting gain's fixed point; LIMIT_LIGHT keeps the gain within 16 bits


def enabled():
    return os.environ.get('TONERELAY_LENS_CORR', '1') != '0'


@dataclass(frozen=True)
class LensTables:
    """`knots`: radii, as fractions of half the diagonal of the camera's picture; `distortion`: percent at each
    knot, or None when the picture's geometry is to stay; `vignetting`: percent of light at each knot, or None."""
    knots: tuple
    distortion: tuple | None
    vignetting: tuple | None

    def __bool__(self):
        return self.distortion is not None or self.vignetting is not None


def _fuji_tables(path):
    """{tag: values} of the rational tables in a RAF's FujiIFD; empty for anything else."""
    with open(path, 'rb') as file:
        head = file.read(108)
        if len(head) < 108 or head[:15] != b'FUJIFILMCCD-RAW':
            return {}
        start, length = struct.unpack('>2I', head[100:108])
        file.seek(start)
        base = file.read(8)
        order = {b'II': '<', b'MM': '>'}.get(base[:2])
        if order is None or struct.unpack(order + 'H', base[2:4])[0] != 42:
            return {}

        def entries(position):
            if not 8 <= position < length:
                return []
            file.seek(start + position)
            count = struct.unpack(order + 'H', file.read(2))[0]
            return [file.read(12) for _ in range(min(count, 512))]

        found = {}
        for entry in entries(struct.unpack(order + 'I', base[4:8])[0]):
            if len(entry) == 12 and struct.unpack(order + 'H', entry[:2])[0] == 0xF000:
                for item in entries(struct.unpack(order + 'I', entry[8:12])[0]):
                    if len(item) < 12:
                        continue
                    tag, kind, count = struct.unpack(order + 'HHI', item[:8])
                    if tag in (DISTORTION, ABERRATION, VIGNETTING) and kind in (5, 10) and 9 <= count <= 64:
                        offset = struct.unpack(order + 'I', item[8:12])[0]
                        if offset + count * 8 > length:
                            continue
                        file.seek(start + offset)
                        data = file.read(count * 8)
                        if len(data) == count * 8:
                            pairs = struct.unpack(order + ('II' if kind == 5 else 'ii') * count, data)
                            found[tag] = [pairs[i] / pairs[i + 1] if pairs[i + 1] else float('nan')
                                          for i in range(0, 2 * count, 2)]
        return found


def _table(values):
    """(knots, numbers) of one table, or None when it is not of the known shape."""
    if values is None or len(values) % 2 == 0:
        return None
    count = len(values) // 2
    knots, numbers = np.array(values[1:1 + count]), np.array(values[1 + count:1 + 2 * count])
    if count < 4 or not (np.all(np.isfinite(knots)) and np.all(np.isfinite(numbers))):
        return None
    if knots[0] <= 0 or knots[-1] > 2 or np.any(np.diff(knots) <= 0):
        return None
    return knots, numbers


def read(path, mode='embedded'):
    """The lens tables of the RAW file at `path` for the correction `mode` (one of MODES), or None when the mode
    is 'off', the file carries none, or what it carries is not understood. Never raises for a damaged file."""
    if mode not in MODES:
        raise ValueError('未辨識的鏡頭校正方式')
    if mode == 'off' or not enabled():
        return None
    try:
        found = _fuji_tables(path)
    except (OSError, struct.error, ValueError):
        return None
    distortion, light = _table(found.get(DISTORTION)), _table(found.get(VIGNETTING))
    if distortion is not None and np.any(np.abs(distortion[1]) > LIMIT_DISTORTION):
        distortion = None
    if light is not None and (np.any(light[1] <= 0) or np.any(light[1] > 105)):
        light = None
    if distortion is not None and light is not None and not np.allclose(distortion[0], light[0], atol=1e-4):
        light = None
    if mode == 'vignetting':
        distortion = None
    if distortion is None and light is None:
        return None
    knots = (distortion or light)[0]
    flat = lambda numbers, at_rest: bool(np.allclose(numbers, at_rest, atol=1e-3))
    tables = LensTables(tuple(float(v) for v in knots),
                        None if distortion is None or flat(distortion[1], 0.) else tuple(float(v) for v in distortion[1]),
                        None if light is None or flat(light[1], 100.) else tuple(float(v) for v in light[1]))
    return tables or None


def _by_square(tables, numbers, at_centre, squares):
    """The table's numbers at these squared radii: straight lines between the knots over the squared radius
    (in which the knots are evenly spaced), the centre's value at 0, the last knot's beyond it."""
    return np.interp(squares, np.r_[0., np.square(tables.knots)], np.r_[at_centre, numbers])


def _reference(width, height):
    """Half the diagonal of the camera's picture inside a frame of this size, in pixels: the tables' radius 1."""
    return float(np.hypot(width, height)) / 2 * CAMERA_FRAME


def _drawn(tables, true):
    """Where on the sensor the lens draws points whose distortion-free radii are `true` (both as fractions of
    the tables' radius 1). The table gives, by the radius on the sensor, how much nearer or farther that is
    than the distortion-free radius: true = drawn / (1 + percent / 100)."""
    drawn = np.linspace(0., max(2., float(np.max(true)) * 1.5), 8193)
    straight = drawn / (1 + _by_square(tables, tables.distortion, 0., np.square(drawn)) / 100)
    return np.interp(true, np.maximum.accumulate(straight), drawn)


def scale(tables, width, height):
    """How much the picture is drawn smaller about its centre so that the corrected frame has no empty edge: for
    a barrel lens the centre of the short sides stays where it is, as in the camera and in Lightroom."""
    if tables.distortion is None:
        return 1.
    radius = _reference(width, height)
    xs, ys = np.linspace(0, width / 2, 33), np.linspace(0, height / 2, 33)
    edge = np.r_[np.hypot(width / 2, ys), np.hypot(xs, height / 2)] / radius     # a quarter of the border
    low, high = .5, 2.
    for _ in range(48):
        value = (low + high) / 2
        if np.max(_drawn(tables, edge / value) / edge) > 1:      # some border point would read outside the frame
            low = value
        else:
            high = value
    return high


def source_factor(tables, width, height, squares):
    """For points of the corrected frame at these squared distances from the centre (pixels): the factor on
    their offset from the centre that gives where the lens drew them."""
    radius, smaller = _reference(width, height), scale(tables, width, height)
    out = np.sqrt(np.maximum(np.asarray(squares, np.float64), 1e-12)) / radius
    return _drawn(tables, out / smaller) / out


def _lookups(tables, width, height):
    """(factor table or None, gain table or None, positions per squared pixel): by the squared distance from the
    centre of the corrected frame, where the lens drew the point (a factor on its offset) and the gain that
    makes up for the light it lost there (in 1/GAIN_ONE)."""
    most = (width / 2) ** 2 + (height / 2) ** 2
    squares = np.linspace(0., most, STEPS)
    radius = _reference(width, height)
    factor = source_factor(tables, width, height, squares) if tables.distortion is not None else None
    gain = None
    if tables.vignetting is not None:
        drawn = squares * (1. if factor is None else factor * factor) / radius ** 2      # where the light fell
        light = np.maximum(_by_square(tables, tables.vignetting, 100., drawn), LIMIT_LIGHT)
        # In 1/8192 steps, so the multiplication stays in 16-bit integers (a float gain is a hundred times slower
        # in OpenCV); the step is 1/16384 of a value at most, four of 65535 at white.
        gain = np.minimum(np.rint(100. / light * GAIN_ONE), 65535).astype(np.uint16)
    return (None if factor is None else factor.astype(np.float32)), gain, (STEPS - 1) / most


def apply(image, tables, workers=1):
    """The 16-bit linear frame with the lens's vignetting taken out and, when the tables give its distortion, its
    geometry made straight (bicubic). Vignetting alone is done in place; otherwise a new frame is returned and
    `image` is left as it was. Values that the gain takes past white stay at white."""
    if not tables:
        return image
    height, width = image.shape[:2]
    factor, gain, per_square = _lookups(tables, width, height)
    cx, cy = (width - 1) / 2, (height - 1) / 2
    xs = np.arange(width, dtype=np.float32) - np.float32(cx)
    xs2 = xs * xs
    result = image if factor is None else np.empty_like(image)

    def stripe(start):
        stop = min(start + ROWS, height)
        ys = np.arange(start, stop, dtype=np.float32) - np.float32(cy)
        index = ((ys * ys)[:, None] + xs2[None, :]) * np.float32(per_square)
        index = index.astype(np.int32)
        if factor is None:
            rows = image[start:stop]
        else:
            move = np.take(factor, index)
            rows = cv2.remap(image, move * xs[None, :] + np.float32(cx), move * ys[:, None] + np.float32(cy),
                             cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE)
        if gain is not None:
            more = np.take(gain, index)
            rows = cv2.multiply(rows, cv2.merge((more, more, more)), scale=1 / GAIN_ONE, dtype=cv2.CV_16U)
        result[start:stop] = rows

    starts = range(0, height, ROWS)
    if workers > 1:
        with ThreadPoolExecutor(workers, thread_name_prefix='tonerelay-lens') as pool:
            for _ in pool.map(stripe, starts):
                pass
    else:
        for start in starts:
            stripe(start)
    return result
