"""Lens corrections a camera stores in its RAW file, and their use on a developed frame.

Fujifilm RAF: the raw part's FujiIFD carries tables by image radius for the lens that took the picture, also for
lenses of other makers that report them through the mount (Sigma): 0xF00B distortion, 0xF010 vignetting (and
0xF00F lateral chromatic aberration, which is not used: see docs/studio/LENS-CORRECTION-2.5.md). Each table is
one leading number, then n radii and n values. The radii are fractions of half the diagonal of the camera's own
picture and are evenly spaced in the square of the radius.

Lateral chromatic aberration (2.8) is measured on the developed frame instead (`fringes`): how far the camera's
red and blue lie from its green along the radius. `apply` then reads those two planes where the lens drew them,
in the same resampling that straightens the picture. Only with the mode 'embedded', and only when the frame
supports the measurement; `TONERELAY_LENS_CA=0` turns it off.

  distortion   percent by which a point drawn at that radius on the sensor lies nearer to (negative, barrel) or
               farther from (positive) the centre than a distortion-free lens would have drawn it
  vignetting   percent of the light that reaches that radius

What these numbers mean was checked on the owner's X-T5 files against Lightroom's rendering of the same files,
which uses the same tables (its metadata names the profile 'Camera Settings', embedded): see the document above.
"""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
import os
import struct

import cv2
import numpy as np

# everything the file gives, save what was switched off in the camera (3.1); that as well; the vignetting only (no
# pixel moves); nothing
MODES = 'embedded', 'always', 'vignetting', 'off'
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
# Lateral chromatic aberration, measured on the frame (`fringes`). Pixels are those of the frame at hand.
FRINGE_WINDOWS = 7, 11          # windows along the short and the long side
FRINGE_BAND = 1.5, 8.           # the detail compared, as two blurs (pixels of a 256-pixel window)
FRINGE_RESPONSE = .25           # the least sharpness of a window's correlation peak
FRINGE_TEXTURE = .01            # the least deviation of a window's green detail (in logarithms)
FRINGE_CENTRE = .12             # windows nearer to the centre than this share of the half diagonal say nothing
FRINGE_COUNT = 30, 8, 4         # windows needed: in all, beyond FRINGE_FAR, and in each of three quarters at least
FRINGE_FAR = .6
FRINGE_WORTH = .3               # pixels (of a 256-pixel window): a smaller displacement is left as it is
FRINGE_LIMIT = 3.               # pixels (of a 256-pixel window): the largest displacement that is taken out
FRINGE_SPREAD = .4              # pixels: the largest spread of the windows around the fitted line
FRINGE_ACROSS = .25             # pixels: the largest median displacement across the radius
FRINGE_HALVES = .3              # two halves of the windows must agree within this share (or FRINGE_SPREAD / 2 pixels)
FRINGE_SETTLED = .1             # pixels: what may be left of a line before it is corrected once more
FRINGE_LEFT = .5                # the share of the displacement that may be left when the windows are measured again
# How much of the measured line is taken out, in a full-size and in a half-size develop. The interpolation of a
# full-size frame takes red and blue detail from green, more of it the finer the detail: what the windows read
# there is the displacement of the finest detail, and coarser detail shows less (measured on two lenses: 0.8 px
# in the band of FRINGE_BAND, 0.6 px at 2.5 to 12 px, 0.4 px at 4 to 16 px). Taking out all of it left the outer
# half of the frame displaced the other way by up to 0.44 px; with this share nothing measured was left further
# out than 0.23 px, either way, in any of the three bands. A half-size frame shows one displacement in all of them.
FRINGE_SHARE = .7, 1.


def enabled():
    return os.environ.get('TONERELAY_LENS_CORR', '1') != '0'


def fringes_enabled():
    return os.environ.get('TONERELAY_LENS_CA', '1') != '0'


@dataclass(frozen=True)
class LensTables:
    """`knots`: radii, as fractions of half the diagonal of the camera's picture; `distortion`: percent at each
    knot, or None when the picture's geometry is to stay; `vignetting`: percent of light at each knot, or None;
    `fringes`: whether the frame's lateral chromatic aberration may be measured and taken out as well (the modes
    'embedded' and 'always': 'vignetting' moves no pixel).

    Two more for the cameras of `lens_makers` (3.1); 0 is how a RAF has them. `reference`: the radius 1 in pixels, of
    the full-size frame until `placed` has made it the frame's at hand; 0: the corner of Fujifilm's picture
    (`CAMERA_FRAME`). `drawn`: how much smaller the camera draws the corrected picture (`scale`), as a factor; 0: as
    much as leaves no empty edge."""
    knots: tuple
    distortion: tuple | None
    vignetting: tuple | None
    fringes: bool = False
    reference: float = 0.
    drawn: float = 0.

    def __bool__(self):
        return self.distortion is not None or self.vignetting is not None


def _fuji_tables(path):
    """{tag: values} of the rational tables in a RAF's FujiIFD; None for a file that is no RAF."""
    with open(path, 'rb') as file:
        head = file.read(108)
        if head[:15] != b'FUJIFILMCCD-RAW':
            return None
        if len(head) < 108:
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


def _understood(found):
    """(distortion, vignetting) of a RAF's tables, each as (knots, numbers), or None where the table is missing, is not
    one a lens can have, or asks for nothing."""
    distortion, light = _table(found.get(DISTORTION)), _table(found.get(VIGNETTING))
    if distortion is not None and np.any(np.abs(distortion[1]) > LIMIT_DISTORTION):
        distortion = None
    if light is not None and (np.any(light[1] <= 0) or np.any(light[1] > 105)):
        light = None
    if distortion is not None and light is not None and not np.allclose(distortion[0], light[0], atol=1e-4):
        light = None
    if distortion is not None and np.allclose(distortion[1], 0., atol=1e-3):
        distortion = None
    if light is not None and np.allclose(light[1], 100., atol=1e-3):
        light = None
    return distortion, light


def read(path, mode='embedded', known=None):
    """The lens tables of the RAW file at `path` for the correction `mode` (one of MODES), or None when the mode
    is 'off', the file carries none, or what it carries is not understood. Never raises for a damaged file. `known`: the list of
    checked lenses that counts (`RawOptions.lens_known`), None: the newest."""
    if mode not in MODES:
        raise ValueError('未辨識的鏡頭校正方式')
    if mode == 'off' or not enabled():
        return None
    try:
        found = _fuji_tables(path)
    except (OSError, struct.error, ValueError):
        return None
    if found is None:
        from . import lens_makers
        return lens_makers.read(path, mode) if known is None else lens_makers.read(path, mode, known)
    distortion, light = _understood(found)
    if mode == 'vignetting':
        distortion = None
    if distortion is None and light is None:
        return None
    tables = LensTables(tuple(float(v) for v in (distortion or light)[0]),
                        None if distortion is None else tuple(float(v) for v in distortion[1]),
                        None if light is None else tuple(float(v) for v in light[1]),
                        mode in ('embedded', 'always') and fringes_enabled())
    return tables or None


def _by_square(tables, numbers, at_centre, squares):
    """The table's numbers at these squared radii: straight lines between the knots over the squared radius
    (in which the knots are evenly spaced), the centre's value at 0, the last knot's beyond it."""
    return np.interp(squares, np.r_[0., np.square(tables.knots)], np.r_[at_centre, numbers])


def placed(tables, full, width, height):
    """The tables for a frame of this size that was developed from a sensor area of `full` (width, height) pixels, upright
    or turned: their `reference` in the frame's pixels. None when the picture the file speaks of cannot be the one in this
    frame (the radius 1 may lie outside a frame that has only a part of the picture, a square one for example). Tables
    without a reference (RAF) fit every frame and come back as they are; one below 0 stands for the corner of the camera's picture
    in whatever frame it is."""
    if not tables or not tables.reference:
        return tables
    if tables.reference < 0:
        return replace(tables, reference=float(np.hypot(width, height)) / 2 * CAMERA_FRAME)
    diagonal = float(np.hypot(*full)) / 2
    if not diagonal > 0 or not .9 < tables.reference / diagonal < 1.35:
        return None
    return replace(tables, reference=tables.reference / diagonal * float(np.hypot(width, height)) / 2)


def _reference(tables, width, height):
    """The tables' radius 1 in pixels of a frame of this size: half the diagonal of the camera's picture inside it."""
    return tables.reference or float(np.hypot(width, height)) / 2 * CAMERA_FRAME


def _drawn(tables, true):
    """Where on the sensor the lens draws points whose distortion-free radii are `true` (both as fractions of
    the tables' radius 1). The table gives, by the radius on the sensor, how much nearer or farther that is
    than the distortion-free radius: true = drawn / (1 + percent / 100)."""
    drawn = np.linspace(0., max(2., float(np.max(true)) * 1.5), 8193)
    straight = drawn / (1 + _by_square(tables, tables.distortion, 0., np.square(drawn)) / 100)
    return np.interp(true, np.maximum.accumulate(straight), drawn)


def scale(tables, width, height):
    """How much the picture is drawn smaller about its centre so that the corrected frame has no empty edge: for
    a barrel lens the centre of the short sides stays where it is, as in the camera and in Lightroom. Where it is known
    how much smaller the camera draws it (`LensTables.drawn`), as much as that, unless an edge would be empty."""
    if tables.distortion is None:
        return 1.
    radius = _reference(tables, width, height)
    xs, ys = np.linspace(0, width / 2, 33), np.linspace(0, height / 2, 33)
    edge = np.r_[np.hypot(width / 2, ys), np.hypot(xs, height / 2)] / radius     # a quarter of the border
    low, high = .5, 2.
    for _ in range(48):
        value = (low + high) / 2
        if np.max(_drawn(tables, edge / value) / edge) > 1:      # some border point would read outside the frame
            low = value
        else:
            high = value
    return max(high, tables.drawn)


def source_factor(tables, width, height, squares):
    """For points of the corrected frame at these squared distances from the centre (pixels): the factor on
    their offset from the centre that gives where the lens drew them."""
    radius, smaller = _reference(tables, width, height), scale(tables, width, height)
    out = np.sqrt(np.maximum(np.asarray(squares, np.float64), 1e-12)) / radius
    return _drawn(tables, out / smaller) / out


def _lookups(tables, width, height):
    """(factor table or None, gain table or None, positions per squared pixel): by the squared distance from the
    centre of the corrected frame, where the lens drew the point (a factor on its offset) and the gain that
    makes up for the light it lost there (in 1/GAIN_ONE)."""
    most = (width / 2) ** 2 + (height / 2) ** 2
    squares = np.linspace(0., most, STEPS)
    radius = _reference(tables, width, height)
    factor = source_factor(tables, width, height, squares) if tables.distortion is not None else None
    gain = None
    if tables.vignetting is not None:
        drawn = squares * (1. if factor is None else factor * factor) / radius ** 2      # where the light fell
        light = np.maximum(_by_square(tables, tables.vignetting, 100., drawn), LIMIT_LIGHT)
        # In 1/8192 steps, so the multiplication stays in 16-bit integers (a float gain is a hundred times slower
        # in OpenCV); the step is 1/16384 of a value at most, four of 65535 at white.
        gain = np.minimum(np.rint(100. / light * GAIN_ONE), 65535).astype(np.uint16)
    return (None if factor is None else factor.astype(np.float32)), gain, (STEPS - 1) / most


# ---- lateral chromatic aberration ------------------------------------------------------------------------------

@dataclass(frozen=True)
class Fringes:
    """Lateral chromatic aberration measured on a frame: red and blue are drawn at (1 + a + b x rho^2) times the
    radius at which green is drawn, rho being the radius as a share of half the frame's diagonal. `red`, `blue`:
    (a, b), or None for a plane that stays; `to_camera`: the 3 x 3 matrix from the frame's colours to the
    camera's three, in which the planes are displaced; `luma`: the three weights of the luminance that `apply`
    leaves as it is, pixel for pixel (only the colour moves), or None when the two planes are simply replaced."""
    red: tuple | None
    blue: tuple | None
    to_camera: tuple
    luma: tuple | None = None

    def __bool__(self):
        return self.red is not None or self.blue is not None


def _fringe_window(width, height):
    """The side of the windows the displacement is measured in, or 0 for a frame too small to measure."""
    longest = max(width, height)
    size = 256 if longest >= 5000 else 128 if longest >= 2000 else 0
    return size if min(width, height) >= 4 * size else 0


def _fringe_places(width, height, size):
    """The centres (x, y) of the windows, clear of the frame's edge by the margin a resampling needs."""
    short, long = FRINGE_WINDOWS
    across, down = (long, short) if width >= height else (short, long)
    margin = size // 2 + 12
    half = float(np.hypot(width, height)) / 2
    places = []
    for cy in np.linspace(margin, height - margin, down).astype(int):
        for cx in np.linspace(margin, width - margin, across).astype(int):
            if np.hypot(cx - (width - 1) / 2, cy - (height - 1) / 2) >= FRINGE_CENTRE * half:
                places.append((int(cx), int(cy)))
    return places


def _fringe_measure(image, to_camera, size, places, models=(None, None), workers=1):
    """For every window: (rho, then for red and for blue: displacement along the radius, across it, sharpness of
    the correlation; green's texture, x, y from the centre). `models`: (a, b) per plane by which the plane is
    resampled first (what `apply` would do), to see what a correction leaves."""
    height, width = image.shape[:2]
    half = float(np.hypot(width, height)) / 2
    pad = 8
    window = cv2.createHanningWindow((size, size), cv2.CV_32F)
    matrix = np.asarray(to_camera, np.float32)
    fine, coarse = (value * size / 256 for value in FRINGE_BAND)

    def band(plane):
        return cv2.GaussianBlur(plane, (0, 0), fine) - cv2.GaussianBlur(plane, (0, 0), coarse)

    def one(place):
        cx, cy = place
        px, py = cx - (width - 1) / 2, cy - (height - 1) / 2
        radius = float(np.hypot(px, py))
        x0, y0 = cx - size // 2 - pad, cy - size // 2 - pad
        part = cv2.transform(image[y0:y0 + size + 2 * pad, x0:x0 + size + 2 * pad].astype(np.float32), matrix)
        if any(model is not None for model in models):
            xs = np.arange(part.shape[1], dtype=np.float32)[None, :] + np.float32(x0 - (width - 1) / 2)
            ys = np.arange(part.shape[0], dtype=np.float32)[:, None] + np.float32(y0 - (height - 1) / 2)
            square = (xs * xs + ys * ys) * np.float32(1 / (half * half))
            for channel, model in zip((0, 2), models):
                if model is not None:
                    factor = 1 + model[0] + model[1] * square
                    part[..., channel] = cv2.remap(
                        np.ascontiguousarray(part[..., channel]), factor * xs - np.float32(x0 - (width - 1) / 2),
                        factor * ys - np.float32(y0 - (height - 1) / 2), cv2.INTER_CUBIC,
                        borderMode=cv2.BORDER_REPLICATE)
        part = np.maximum(part[pad:-pad, pad:-pad], 0.)
        part = np.log1p(part * (1 / 64.))
        green = band(np.ascontiguousarray(part[..., 1]))
        row = [radius / half]
        for channel in (0, 2):
            (sx, sy), sharp = cv2.phaseCorrelate(green, band(np.ascontiguousarray(part[..., channel])), window)
            row += [(sx * px + sy * py) / radius, (sy * px - sx * py) / radius, sharp]
        return row + [float(green.std()), px, py]

    if workers > 1:
        with ThreadPoolExecutor(workers, thread_name_prefix='tonerelay-lens') as pool:
            rows = list(pool.map(one, places))
    else:
        rows = [one(place) for place in places]
    return np.array(rows, np.float64).reshape(-1, 10)


def _fringe_fit(rho, moved, weight):
    """(a, b) of moved = a x rho + b x rho^3 (pixels), fitted so that a few stray windows do not count, and the
    spread of the windows around it."""
    basis = np.stack([rho, rho ** 3], 1)
    share = np.asarray(weight, np.float64).copy()
    spread = 0.
    line = np.zeros(2)
    for _ in range(8):
        root = np.sqrt(share)
        line = np.linalg.lstsq(basis * root[:, None], moved * root, rcond=None)[0]
        rest = moved - basis @ line
        spread = max(1.4826 * float(np.median(np.abs(rest))), .03)
        far = np.clip(rest / (3. * spread), -1., 1.)
        share = weight * (1 - far * far) ** 2
    return line, spread


def _fringe_limited(line, size):
    """The line (a, b in pixels) scaled down so that it nowhere asks for more than `FRINGE_LIMIT`."""
    grid = np.linspace(0., 1., 21)
    most = float(np.abs(line[0] * grid + line[1] * grid ** 3).max())
    limit = FRINGE_LIMIT * size / 256
    return line * (limit / most) if most > limit else line


def _fringe_line(rows, first, size):
    """For one plane (`first`: its column in the rows): the fitted (a, b) in pixels, or None when the windows do
    not support one (too few, in one half of the frame only, scattered, moving across the radius, disagreeing
    between two halves of them, or showing less than is worth a resampling); and which windows counted."""
    good = (rows[:, first + 2] > FRINGE_RESPONSE) & (rows[:, 7] > FRINGE_TEXTURE) & np.isfinite(rows[:, first])
    rho, moved, across, weight = rows[good, 0], rows[good, first], rows[good, first + 1], rows[good, first + 2]
    right, low = rows[good, 8] >= 0, rows[good, 9] >= 0
    quarters = sorted(int(((right == a) & (low == b)).sum()) for a in (False, True) for b in (False, True))
    if good.sum() < FRINGE_COUNT[0] or (rho >= FRINGE_FAR).sum() < FRINGE_COUNT[1] or quarters[1] < FRINGE_COUNT[2]:
        return None, good
    line, spread = _fringe_fit(rho, moved, weight)
    grid = np.linspace(0., 1., 21)
    curve = line[0] * grid + line[1] * grid ** 3
    if np.abs(curve[grid <= float(rho.max())]).max() < FRINGE_WORTH * size / 256:
        return None, good
    if spread > FRINGE_SPREAD or float(np.median(np.abs(across))) > FRINGE_ACROSS:
        return None, good
    order = np.argsort(rho, kind='stable')
    for part in (order[::2], order[1::2]):
        other = _fringe_fit(rho[part], moved[part], weight[part])[0]
        for at in (.5, .8):
            whole, half = line[0] * at + line[1] * at ** 3, other[0] * at + other[1] * at ** 3
            if abs(whole - half) > max(FRINGE_HALVES * abs(whole), FRINGE_SPREAD / 2):
                return None, good
    return _fringe_limited(line, size), good


def find_fringes(image, to_camera, workers=1, half_size=False, luma=None):
    """The lateral chromatic aberration of a frame (16-bit linear RGB), measured on the frame itself: a `Fringes`,
    or None when there is none worth taking out or the frame does not let it be measured safely.

    `to_camera`: the 3 x 3 matrix from the frame's colours to the camera's three channels (None: nothing is done).
    `half_size`: the frame is a half-size develop (`FRINGE_SHARE`). `luma`: handed on in the result (`Fringes`).

    In windows over the frame the fine detail of the camera's red and of its blue is laid over green's (phase
    correlation); how far each lies from green along the radius is fitted with (a + b x rho^2) times the radius.
    A plane is corrected only when enough windows, in three quarters of the frame at least and out to its edge,
    agree on that line, when it shows no displacement across the radius, when two halves of the windows give the
    same line, and when measuring the windows again with the plane resampled as `apply` does it leaves less than
    `FRINGE_LEFT` of what was there. Otherwise the plane stays as it is: a frame with little texture, a noisy
    one, or one whose fringes are not of this kind is not touched.

    What is measured is the displacement in this frame. The half-size develop of an X-Trans file shows about
    1.6 to 2 times the displacement (as a share of the frame) that the full-size one does, whose interpolation
    takes red and blue detail from green: each is corrected by what it shows, the full-size one by
    `FRINGE_SHARE` of it."""
    if to_camera is None:
        return None
    height, width = image.shape[:2]
    size = _fringe_window(width, height)
    if not size:
        return None
    places = _fringe_places(width, height, size)
    half = float(np.hypot(width, height)) / 2
    rows = _fringe_measure(image, to_camera, size, places, workers=workers)
    found = [_fringe_line(rows, first, size) for first in (1, 4)]
    lines = [line for line, _ in found]

    def models():
        return [None if line is None else (float(line[0] / half), float(line[1] / half)) for line in lines]

    for last in (False, True):
        if all(line is None for line in lines):
            return None
        # Measured again with the planes resampled: what is left corrects the line once (the correlation reads a
        # displacement between two whole pixels a little towards the nearer one), and decides in the end
        # whether the plane is touched at all.
        again = _fringe_measure(image, to_camera, size, places, models(), workers)
        settled = True
        for index, (first, (_, good)) in enumerate(zip((1, 4), found)):
            if lines[index] is None:
                continue
            good = good & (again[:, first + 2] > FRINGE_RESPONSE) & np.isfinite(again[:, first])
            if good.sum() < FRINGE_COUNT[0] // 2 or not (
                    np.median(np.abs(again[good, first])) <= FRINGE_LEFT * np.median(np.abs(rows[good, first]))):
                lines[index] = None
                continue
            rest = _fringe_fit(again[good, 0], again[good, first], again[good, first + 2])[0]
            grid = np.linspace(0., 1., 21)
            if not last and np.abs(rest[0] * grid + rest[1] * grid ** 3).max() >= FRINGE_SETTLED:
                lines[index] = _fringe_limited(lines[index] + rest, size)
                settled = False
        if settled:
            break
    share = FRINGE_SHARE[1 if half_size else 0]
    red, blue = (None if model is None else (model[0] * share, model[1] * share) for model in models())
    if red is None and blue is None:
        return None
    return Fringes(red, blue, tuple(tuple(float(value) for value in row) for row in np.asarray(to_camera)),
                   None if luma is None else tuple(float(value) for value in np.asarray(luma).reshape(3)))


def apply(image, tables, workers=1, fringes=None):
    """The 16-bit linear frame with the lens's vignetting taken out and, when the tables give its distortion, its
    geometry made straight (bicubic). Vignetting alone is done in place; otherwise a new frame is returned and
    `image` is left as it was. Values that the gain takes past white stay at white.

    `fringes` (from `find_fringes`, measured on this frame): the camera's red and blue are read where the lens
    drew them. The frame is resampled as without (every channel at green's place, in 16-bit integers); what the
    two planes read at their own places differs from that is then added, in the frame's colours. With
    `fringes.luma` the same amount is taken off all three channels that this adds to the luminance: the
    luminance stays the one of the frame without, pixel for pixel, and only the colour moves."""
    if not tables and not fringes:
        return image
    height, width = image.shape[:2]
    factor, gain, per_square = _lookups(tables, width, height) if tables else (None, None, 0.)
    cx, cy = (width - 1) / 2, (height - 1) / 2
    xs = np.arange(width, dtype=np.float32) - np.float32(cx)
    xs2 = xs * xs
    result = image if factor is None and not fringes else np.empty_like(image)
    if fringes:
        to_camera = np.asarray(fringes.to_camera, np.float64)
        back = np.linalg.inv(to_camera)
        if fringes.luma is not None:
            weights = np.asarray(fringes.luma, np.float64) / np.sum(fringes.luma)
            back = back - (weights @ back)[None, :]         # what a plane adds to the luminance comes off all three
        moved = [(index, plane, to_camera[index:index + 1].astype(np.float32))
                 for index, plane in ((0, fringes.red), (2, fringes.blue)) if plane is not None]
        # From the changes of the planes that move to the frame's colours, as a 3 x 3 matrix (OpenCV is several
        # times faster from three channels to three than from two): a plane that stays counts for nothing.
        spread = np.zeros((3, 3), np.float32)
        spread[:, :len(moved)] = back[:, [index for index, _, _ in moved]]
        per_diagonal = np.float32(1. / ((width / 2) ** 2 + (height / 2) ** 2))

    def with_fringes(rows, start, stop, square, move):
        """`rows` (the stripe resampled as without) with the camera's red and blue read from their own places.
        `move`: where green is read (a factor on the offset from the centre), or None where it stays."""
        ys = np.arange(start, stop, dtype=np.float32) - np.float32(cy)
        # the squared radius at which the lens drew the point, as a share of half the diagonal
        drawn = square * per_diagonal if move is None else square * move * move * per_diagonal
        maps = []
        for _, plane, _ in moved:
            more = np.float32(1 + plane[0]) + np.float32(plane[1]) * drawn
            if move is not None:
                more *= move
            maps.append((more * xs[None, :], more * ys[:, None]))
        first = min(max(int(np.floor(min(float(down.min()) for _, down in maps) + cy)) - 3, 0), start)
        last = max(min(int(np.ceil(max(float(down.max()) for _, down in maps) + cy)) + 4, height), stop)
        source, there = image[first:last].astype(np.float32), rows.astype(np.float32)
        changes = []
        for (_, _, row), (across, down) in zip(moved, maps):
            own = cv2.remap(cv2.transform(source, row), across + np.float32(cx), down + np.float32(cy - first),
                            cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE)
            changes.append(cv2.subtract(own, cv2.transform(there, row)))
        change = cv2.transform(cv2.merge((changes + changes)[:3] if len(changes) > 1 else changes * 3), spread)
        # to 16 bit: rounds to nearest and saturates at 0 and 65535
        return cv2.addWeighted(there, 1., change, 1., 0., dtype=cv2.CV_16U)

    def stripe(start):
        stop = min(start + ROWS, height)
        ys = np.arange(start, stop, dtype=np.float32) - np.float32(cy)
        square = (ys * ys)[:, None] + xs2[None, :]
        index = (square * np.float32(per_square)).astype(np.int32)
        if factor is None:
            move, rows = None, image[start:stop]
        else:
            move = np.take(factor, index)
            rows = cv2.remap(image, move * xs[None, :] + np.float32(cx), move * ys[:, None] + np.float32(cy),
                             cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE)
        if fringes:
            rows = with_fringes(rows, start, stop, square, move)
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
