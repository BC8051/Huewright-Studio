"""LibRaw unpacking with independent, scene-linear FP32 mosaic development."""

from dataclasses import dataclass, field, replace
from pathlib import Path

import cv2
import numpy as np

from . import camera_updates, lens_checked
from .lens_curves import pack_is_known
from .lens_profile import FORMER as FORMER_LENS, MODES as LENS_CORRECTIONS     # 'embedded', 'always', 'vignetting', 'off'


RAW_METHODS = ('auto', 'edge', 'linear', 'ahd', 'lmmse')
XYZ_FROM_SRGB = np.array([
    [.4124564, .3575761, .1804375],
    [.2126729, .7151522, .0721750],
    [.0193339, .1191920, .9503041],
], np.float64)
LUMA = XYZ_FROM_SRGB[1].astype(np.float32)
_FILTER = np.array([1., 2., 1.], np.float32)
# A full X-Trans repeat. RAW crops can start at any of the 36 sample phases.
_XTRANS = np.array([list(row) for row in (
    'GGRGGB', 'GGBGGR', 'BRGRBG', 'GGBGGR', 'GGRGGB', 'RBGBRG',
)])


# The Legacy camera-RAW develop's renderings (raw_develop): 'standard' (2.5, the default: the curve follows the
# camera's JPEG), 'scene' (2.8, to be chosen: one curve of the scene's exposure, the same brightness from photo to
# photo; not the default because it takes more of some photos' highlights to the display's limit) and 'camera'
# (up to 2.5.0-dev.1). A stored photo keeps the look it names; one that names none is 'standard'
# (`edit_state.decode_state`).
# 'adaptive' (3.1, to be chosen: owner 2026-12-28): 'standard' with tone and colour chosen for the one photo
# (adaptive_tone), by the strength `RawOptions.adaptive`.
LOOKS = 'standard', 'adaptive', 'scene', 'scene_soft', 'scene_wide', 'camera'
# The scene looks: 'scene' and two variants of it for the owner to try (2026-12-24), each an id of its own so that
# a photo remembers which it has. 'scene_soft': the same curve with protected highlights (no channel runs into
# the display's limit, white held at 253 of 255 as 'standard' holds it); 'scene_wide': that, with the softer
# shoulder for every frame and white only where the sensor is saturated (most highlight detail, darker lights).
SCENE_LOOKS = 'scene', 'scene_soft', 'scene_wide'
FORMER_LOOK = 'camera'               # the only rendering up to 2.5.0-dev.1: what records without a look were made with


@dataclass(frozen=True)
class RawOptions:
    engine: str = 'legacy'
    method: str = 'auto'
    recovery: float = .8
    shadows: float = 0.
    noise: float = 0.
    wb_kelvin: int = 0  # 0 = As Shot; otherwise target illuminant CCT
    colour_noise: float = .25  # Legacy camera RAW: colour noise removed by the develop (raw_clean), 0 = none
    luma_noise: float = 0.  # the same for luminance noise; off unless asked for, as in Lightroom
    hot_pixels: float = .25  # how readily single hot photosites are repaired before the interpolation, 0 = never
    sharpen: float = .4  # capture sharpening of the Legacy camera-RAW develop (0 to 1.5; 0.4 is Lightroom's default 40)
    look: str = 'standard'  # raw_develop.LOOKS: 'standard'; 'scene' (2.8) when chosen; 'camera' for the rendering up to 2.5.0-dev.1
    false_colour: float = .5  # how much of the colour the interpolation invents on fine texture is taken out, 0 = none
    # The lens corrections the RAW file itself carries (lens_profile.MODES): 'embedded' = its vignetting and its
    # distortion as far as the camera itself had them switched on, 'always' = in any case (3.1), 'vignetting' = the
    # vignetting only (no pixel moves), 'off' = none, as up to 2.5.0-dev.1.
    lens_correction: str = 'embedded'
    ai_denoise: float = 0.  # how much of the frame the RawNIND network cleaned replaces the develop's own (raw_denoise)
    # Lightroom's manual Distortion (Geometry panel), -100 to 100: positive takes out barrel distortion. Not a
    # RAW setting only: `imaging.load_photo` bends the frame of any photo by it (geometry.distort), so everything
    # that follows - masks, strokes, the preview, an export - works on the frame as it is seen.
    distortion: float = 0.
    # Strength of the look 'adaptive', 0 to 2: 1 is what the analysis asks for, 0 the look 'standard'. No effect with
    # another look. Not written into a record while it has its default (`edit_state.encode_state`).
    adaptive: float = 1.
    # 3.2: which list of checked lenses 'embedded' goes by (lens_checked). A photo that was edited when the list was shorter keeps
    # that one, or a lens added to the list would move its picture. Not written while it is the newest.
    lens_known: int = lens_checked.NOW
    # 3.2: numbers for the lens from elsewhere than the file (lens_sources): which ('' the usual order, 'file', 'lcp:<name>', and with a
    # '~' before it where nobody chose it), and the numbers themselves for this photo (lens_curves), so that it keeps them.
    lens_profile: str = ''
    lens_numbers: str = ''
    # The photo was edited: nothing that the photographer brings along later is applied to it unasked. No setting: it does not make
    # two options different, and is not stored (`edit_state.decode_state` finds it).
    lens_settled: bool = field(default=False, compare=False)
    # 3.2: the manual vignetting slider of any photo (lens_manual), -100 to 100: positive lifts the corners; and how far in it reaches
    # (0 to 100, 50 as the light falls off). As `distortion` it is applied to the loaded frame.
    vignetting: float = 0.
    vignetting_midpoint: float = 50.
    # 3.2: the colours of a camera newer than this program, from a data file that was downloaded (`camera_updates.Colours.text`): the
    # photo keeps the ones it was developed with. '' for all others.
    camera_colours: str = ''

    def __post_init__(self):
        if self.engine not in ('legacy', 'fp32', 'native_f') or self.method not in RAW_METHODS:
            raise ValueError('未辨識的 RAW 顯影方式')
        if not all(np.isfinite(value) and 0 <= value <= 1
                   for value in (self.recovery, self.shadows, self.noise, self.colour_noise, self.luma_noise,
                                 self.hot_pixels, self.false_colour, self.ai_denoise)):
            raise ValueError('RAW 調整需介於 0 與 1')
        if not (np.isfinite(self.sharpen) and 0 <= self.sharpen <= 1.5) or self.look not in LOOKS:
            raise ValueError('未辨識的 RAW 顯影風格或銳利化數值')
        if self.lens_correction not in LENS_CORRECTIONS or len(self.lens_profile) > 200 or not pack_is_known(self.lens_numbers):
            raise ValueError('未辨識的鏡頭校正方式')
        if not (np.isfinite(self.distortion) and -100 <= self.distortion <= 100):
            raise ValueError('變形校正需介於 -100 與 100')
        if not (-100 <= self.vignetting <= 100 and 0 <= self.vignetting_midpoint <= 100):
            raise ValueError('暗角校正需介於 -100 與 100')
        if not camera_updates.pack_is_known(self.camera_colours):
            raise ValueError('未辨識的相機色彩')
        if not (np.isfinite(self.adaptive) and 0 <= self.adaptive <= 2):
            raise ValueError('自適應強度需介於 0 與 200')
        if not isinstance(self.wb_kelvin, int) or (self.wb_kelvin != 0 and not 1667 <= self.wb_kelvin <= 25000):
            raise ValueError('RAW 色溫需介於 1667 與 25000 K，或為 As Shot (0)')


LEGACY = RawOptions()
# The settings of the Legacy camera-RAW develop set in the Detail panel: the cleaning steps and the false-colour
# step (raw_clean), the capture sharpening and the look (raw_develop). In the order of the fields, which the develop dialog relies on.
CLEAN_FIELDS = 'colour_noise', 'luma_noise', 'hot_pixels', 'sharpen', 'look', 'false_colour'
# Those and the lens correction, which is set in the same panel but moves the picture's content: what was placed
# on the photo (masks, strokes, lights) and what was analysed from it does not stay valid across a change of it.
DETAIL_FIELDS = *CLEAN_FIELDS, 'lens_correction', 'ai_denoise'
# Settings that are not the develop's own (they are applied to the loaded frame of any photo).
FRAME_FIELDS = ('distortion',)
# Settings of one look only.
LOOK_FIELDS = ('adaptive',)
# What goes with `lens_correction` (3.2): not in a record, nor in a digest of the settings, while they have their defaults.
LENS_FIELDS = 'lens_known', 'lens_profile', 'lens_numbers', 'lens_settled'
# The manual vignetting: applied to the loaded frame too, but no pixel moves.
SHADE_FIELDS = 'vignetting', 'vignetting_midpoint'
# Whose colours the photo's camera has, where they are not the program's own: no setting of anybody's, and never pasted.
COLOUR_FIELDS = ('camera_colours',)
# What the records made before a setting existed were made with, where that is not the setting's default.
FORMER_SETTINGS = {'look': FORMER_LOOK, 'lens_correction': FORMER_LENS}


class UnsupportedSensor(ValueError):
    """The sensor layout or calibration cannot be used by this route."""


@dataclass(frozen=True)
class Sensor:
    format: str
    family: str
    size: tuple[int, int]
    pattern: np.ndarray | None
    letters: str
    black: tuple[float, ...]
    white: tuple[float, ...]
    balance: tuple[float, ...]
    native_white: tuple[bool, ...]
    iso: float | None
    orientation: int


@dataclass(frozen=True)
class RawDiagnostics:
    sensor: Sensor
    method: str
    mask: np.ndarray | None = None
    sensor_saturated: float | None = None
    fallback: str = ''


@dataclass
class Scene:
    rgb: np.ndarray
    diagnostics: RawDiagnostics


def _is_xtrans(names):
    # Rotations, reflections and red/blue exchange preserve the X-Trans geometry.
    for layout in (_XTRANS, _XTRANS[:, ::-1]):
        for turn in range(4):
            rotated = np.rot90(layout, turn)
            for y, x in np.argwhere(rotated == names[0, 0]):
                if np.array_equal(np.roll(rotated, (-int(y), -int(x)), (0, 1)), names):
                    return True
    return False


def _is_bayer(names):
    return (names.shape == (2, 2) and np.count_nonzero(names == 'G') == 2
            and bool(names[0, 0] == 'G') == bool(names[1, 1] == 'G'))


def classify_cfa(pattern, letters, *, stacked=False, linear_dng=False):
    if linear_dng:
        return 'Linear DNG'
    if stacked:
        return 'Layered/linear RGB'
    if pattern is None:
        return 'Monochrome' if len(set(letters.strip('\0'))) == 1 else 'Unknown'
    if (pattern.ndim != 2 or pattern.dtype.kind not in 'ui' or not pattern.size
            or pattern.min() < 0 or pattern.max() >= len(letters)):
        return 'Invalid CFA'
    names = np.asarray(list(letters))[pattern]
    channels = set(names.ravel())
    if len(channels) == 1:
        return 'Monochrome'
    if 'Y' in channels:
        return 'RYYB' if channels == {'R', 'Y', 'B'} else 'Other CFA'
    if 'W' in channels:
        return 'RGBW'
    if channels == {'R', 'G', 'B', 'E'}:
        return 'RGBE'
    if channels != {'R', 'G', 'B'}:
        return 'Other CFA'
    if _is_bayer(names):
        return 'Bayer'
    for width, family in ((2, 'Quad Bayer'), (3, 'Nona Bayer')):
        if names.shape == (2 * width, 2 * width) and any(
            _is_bayer(coarse) and np.array_equal(shifted, coarse.repeat(width, 0).repeat(width, 1))
            for dy in range(width) for dx in range(width)
            for shifted in (np.roll(names, (dy, dx), axis=(0, 1)),)
            for coarse in (shifted[::width, ::width],)
        ):
            return family
    if names.shape == (6, 6) and sorted(np.unique(names, return_counts=True)[1]) == [8, 8, 20]:
        exchanged = np.where(names == 'R', 'B', np.where(names == 'B', 'R', names))
        if _is_xtrans(names) or _is_xtrans(exchanged):
            return 'X-Trans'
    return 'Other CFA'


def _levels(raw):
    black = tuple(float(value) for value in raw.black_level_per_channel)
    reported = raw.camera_white_level_per_channel
    upper = float(raw.white_level)
    native = tuple(reported is not None and index < len(reported)
                   and np.isfinite(reported[index]) and reported[index] > value + 8
                   for index, value in enumerate(black))
    white = tuple(float(reported[index]) if native[index] else upper for index in range(len(black)))
    return black, white, native


def sensor_info(raw, path, *, linear_dng=False):
    sizes = raw.sizes
    pattern = raw.raw_pattern
    letters = raw.color_desc.rstrip(b'\0').decode('ascii', errors='replace')
    stacked = raw.raw_type.name != 'Flat'
    if pattern is not None:
        # LibRaw's COLOR coordinates are relative to its visible rectangle.
        pattern = np.array(pattern, dtype=np.intp, copy=True)
    if not stacked and getattr(raw, 'num_colors', 0) == 1:      # (rawpy names a pattern of [[6]] then, a colour there is not)
        pattern = np.zeros((1, 1), np.intp)
        letters = 'G'
    family = classify_cfa(pattern, letters, stacked=stacked, linear_dng=linear_dng)
    if Path(path).suffix.casefold() == '.x3f' and stacked:
        family = 'Foveon'
    black, white, native = _levels(raw)
    try:
        iso = float(raw.other.iso_speed)
        iso = iso if np.isfinite(iso) and iso > 0 else None
    except (AttributeError, ValueError, TypeError):
        iso = None
    return Sensor(Path(path).suffix.lstrip('.').upper(), family,
                  (int(sizes.width), int(sizes.height)), pattern, letters, black, white,
                  tuple(float(value) for value in raw.camera_whitebalance), native, iso, int(sizes.flip))


def orient(image, flip):
    if flip & 1:
        image = image[:, ::-1]
    if flip & 2:
        image = image[::-1]
    if flip & 4:
        image = image.swapaxes(0, 1)
    return image


def camera_matrix(raw, sensor):
    """Convert white-balanced camera RGB to linear sRGB using LibRaw's calibration rows."""
    matrix = np.asarray(raw.rgb_xyz_matrix, np.float64)
    if matrix.shape != (4, 3) or not np.isfinite(matrix).all():
        raise UnsupportedSensor('相機色彩矩陣無效')
    rows = []
    for color in 'RGB':
        index = sensor.letters.index(color)
        rows.append(matrix[index])
    xyz_to_camera = np.asarray(rows)
    camera_from_rgb = xyz_to_camera @ XYZ_FROM_SRGB
    white = camera_from_rgb.sum(axis=1)
    if np.any(white <= 1e-5) or np.linalg.cond(camera_from_rgb) > 40:
        raise UnsupportedSensor('缺少可用的相機色彩矩陣')
    return np.linalg.inv(camera_from_rgb / white[:, None]).astype(np.float32)


def _phase_layout(pattern, letters):
    return np.array(['RGB'.find(letter) for letter in letters], np.int8)[pattern]


def _wb_gains(sensor):
    green = [value for letter, value in zip(sensor.letters, sensor.balance) if letter == 'G' and value > 0]
    first_green = green[0] if green else 1.
    balance = np.array([value / first_green if value > 0 else 1. for value in sensor.balance], np.float32)
    return np.clip(np.nan_to_num(balance, nan=1.), .125, 8.)


def _reduced_counts(raw, sensor, size):
    """Downsample each CFA phase separately and count saturation on captured samples."""
    height, width = raw.shape
    ph, pw = sensor.pattern.shape
    out_w, out_h = size
    output = np.empty((out_h, out_w), np.float32)
    clipped = np.empty_like(output, dtype=bool)
    channels = np.unique(sensor.pattern)
    spans = tuple(sensor.white[index] - sensor.black[index] for index in channels)
    scale = max(spans)
    if scale < 16 or any(not np.isfinite(span) or span < 8 for span in spans):
        raise UnsupportedSensor('感光元件黑白電平無效')
    gains = _wb_gains(sensor) if sensor.family != 'Monochrome' else np.ones(len(sensor.white), np.float32)
    total = 0
    for y, x in np.ndindex(sensor.pattern.shape):
        index = sensor.pattern[y, x]
        source = raw[y::ph, x::pw]
        mask = source >= sensor.white[index] - 1
        total += np.count_nonzero(mask)
        target = output[y::ph, x::pw]
        if target.shape != source.shape:
            samples = cv2.resize(source.astype(np.float32), target.shape[::-1], interpolation=cv2.INTER_AREA)
            mask = cv2.resize(mask.astype(np.float32), target.shape[::-1], interpolation=cv2.INTER_AREA) >= .4
        else:
            samples = source
        target[:] = samples
        target -= sensor.black[index]
        np.maximum(target, 0., out=target)
        target *= gains[index] / scale
        clipped[y::ph, x::pw] = mask
    return output, clipped, total / raw.size


def _area_weights(source, target):
    """Row weights of an exact INTER_AREA reduction from source to target samples."""
    ratio = source / target
    edges = np.arange(target + 1, dtype=np.float64) * ratio
    first = np.floor(edges[:-1]).astype(np.intp)
    last = np.minimum(np.ceil(edges[1:]).astype(np.intp), source)
    return edges, first, last, ratio


_GREEN_CROSS = np.array([[0, .25, 0], [.25, 0, .25], [0, .25, 0]], np.float32)


def _bayer_area_preview(raw, sensor, size, block=512):
    """Reduce a 2x2 Bayer mosaic straight to preview RGB without a second demosaic.

    Each output pixel averages the captured samples of every colour inside its
    own INTER_AREA footprint, so all three channels share the centre of the
    reduced full-size development.  Red and blue are averaged as differences
    from a bilinear green, the way the full demosaic interpolates them.  The
    per-phase reduction used before moved the two diagonal phases about half a
    preview pixel apart.
    """
    height, width = raw.shape
    out_w, out_h = size
    pattern = sensor.pattern
    channels = np.unique(pattern)
    spans = tuple(sensor.white[index] - sensor.black[index] for index in channels)
    scale = max(spans)
    if scale < 16 or any(not np.isfinite(span) or span < 8 for span in spans):
        raise UnsupportedSensor('感光元件黑白電平無效')
    gains = _wb_gains(sensor)
    color = _phase_layout(pattern, sensor.letters)
    if sorted(color.ravel().tolist()) != [0, 1, 1, 2]:
        raise UnsupportedSensor('Bayer 排列無效')
    edges, _, _, ratio = _area_weights(height, out_h)
    even = np.zeros((1, width), np.float32)
    even[:, 0::2] = 1
    # Reduced counts of each column phase are fixed; only data rows vary.
    column_weight = [cv2.resize(even, (out_w, 1), interpolation=cv2.INTER_AREA)[0].astype(np.float64)]
    column_weight.append(1 - column_weight[0])
    values = np.zeros((out_h, out_w, 3), np.float64)
    weights = np.zeros_like(values)
    clipped = np.zeros_like(values)
    total = 0
    columns = np.arange(width) % 2
    # Per row parity: black level, scale, white threshold and non-green flag of every column.
    black = np.asarray(sensor.black, np.float32)[pattern][:, columns]
    factor = (gains[pattern] / scale).astype(np.float32)[:, columns]
    white = np.asarray(sensor.white, np.float32)[pattern][:, columns] - 1
    chroma = (color != 1).astype(np.float32)[:, columns]
    lowest_white = float(white.min())
    for y0 in range(0, height, block):
        y1 = min(y0 + block, height)
        h0, h1 = max(0, y0 - 1), min(height, y1 + 1)
        source = raw[h0:h1]
        plane = source.astype(np.float32)
        for py in range(2):
            rows = plane[py::2]
            parity = (h0 + py) % 2
            rows -= black[parity]
            np.maximum(rows, 0., out=rows)
            rows *= factor[parity]
        green = cv2.filter2D(plane, -1, _GREEN_CROSS, borderType=cv2.BORDER_REFLECT_101)
        active = slice(y0 - h0, y1 - h0)
        measured, green = plane[active], green[active]
        for py in range(2):
            measured[py::2] -= green[py::2] * chroma[(y0 + py) % 2]
        sources = [(values, measured)]
        window = source[active]
        if float(window.max()) >= lowest_white:
            saturated = np.empty(window.shape, np.float32)
            for py in range(2):
                saturated[py::2] = window[py::2] >= white[(y0 + py) % 2]
            total += int(np.count_nonzero(saturated))
            sources.append((clipped, saturated))
        rows = np.arange(y0, y1)
        o0 = int(np.searchsorted(edges, y0, side='right')) - 1
        o1 = min(out_h, int(np.searchsorted(edges, y1, side='left')))
        lower = np.maximum(edges[o0:o1, None], rows[None, :])
        upper = np.minimum(edges[o0 + 1:o1 + 1, None], rows[None, :] + 1)
        vertical = (np.clip(upper - lower, 0, None) / ratio).astype(np.float32)
        for target, data in sources:
            whole = cv2.resize(data, (out_w, y1 - y0), interpolation=cv2.INTER_AREA)
            np.multiply(data, even, out=data)
            first = cv2.resize(data, (out_w, y1 - y0), interpolation=cv2.INTER_AREA)
            whole -= first
            both = np.concatenate((first, whole), axis=1)
            for py in range(2):
                reduced = vertical[:, py::2] @ both[py::2]
                for px in range(2):
                    channel = color[(y0 + py) % 2, px]
                    target[o0:o1, :, channel] += reduced[:, px * out_w:(px + 1) * out_w]
        for py in range(2):
            share = vertical[:, py::2].sum(axis=1, dtype=np.float64)
            for px in range(2):
                channel = color[(y0 + py) % 2, px]
                weights[o0:o1, :, channel] += share[:, None] * column_weight[px][None, :]
    divisor = np.maximum(weights, 1e-12)
    rgb = values / divisor
    rgb[..., 0] += rgb[..., 1]
    rgb[..., 2] += rgb[..., 1]
    saturation = clipped / divisor >= .4
    return rgb.astype(np.float32), saturation, total / raw.size


def _classes(layout, shape):
    y = np.arange(shape[0]) % layout.shape[0]
    x = np.arange(shape[1]) % layout.shape[1]
    return layout[y[:, None], x[None, :]]


def _interpolate(values, known, kernel):
    weight = cv2.sepFilter2D(known.astype(np.float32), -1, kernel, kernel)
    numerator = cv2.sepFilter2D(values * known, -1, kernel, kernel)
    return np.divide(numerator, np.maximum(weight, 1e-6))


def _green_edge_energy(sensor_plane, known_green, axis):
    samples = np.moveaxis(sensor_plane, axis, 0)
    known = np.moveaxis(known_green, axis, 0)
    adjacent = known[:-1] & known[1:]
    energy = np.abs(np.diff(samples, axis=0)) * adjacent
    border = ((0, 1), (0, 0))
    support = cv2.blur(np.pad(adjacent.astype(np.float32), border), (9, 9))
    energy = cv2.blur(np.pad(energy, border), (9, 9))
    return np.moveaxis(energy / np.maximum(support, .02), 0, axis)


def _xtrans_green(sensor_plane, classes, green, known_green):
    """Estimate missing green from opposing native green sites on the two axes."""
    period = 6
    height, width = sensor_plane.shape
    padded = cv2.copyMakeBorder(sensor_plane, period, period, period, period, cv2.BORDER_REFLECT_101)
    layout = classes[:period, :period]
    vertical_energy = _green_edge_energy(sensor_plane, known_green, 0)
    horizontal_energy = _green_edge_energy(sensor_plane, known_green, 1)
    direction = np.abs(vertical_energy - horizontal_energy) / np.maximum(vertical_energy + horizontal_energy, .012)
    # Adjacent measured green pairs expose ambiguous two-axis detail. Keep
    # the isotropic estimate there, even if a distant pair agrees by aliasing.
    limit = .15 + .10 * np.clip((np.minimum(vertical_energy, horizontal_energy) - .06) / .14, 0., 1.)
    confidence = np.clip((direction - limit) / (.52 - limit), 0., 1.)
    for y, x in np.argwhere(layout != 1):
        pairs = []
        for axis, coordinate, other, extent in ((0, y, x, height), (1, x, y, width)):
            line = layout[:, other] if axis == 0 else layout[other]
            previous = next(step for step in range(1, period) if line[(coordinate - step) % period] == 1)
            following = next(step for step in range(1, period) if line[(coordinate + step) % period] == 1)
            dy, dx = (1, 0) if axis == 0 else (0, 1)
            upper = padded[period + y - dy * previous:period + height - dy * previous:period,
                           period + x - dx * previous:period + width - dx * previous:period]
            lower = padded[period + y + dy * following:period + height + dy * following:period,
                           period + x + dx * following:period + width + dx * following:period]
            distance = previous + following
            candidate = (following * upper + previous * lower) / distance
            indices = np.arange(coordinate, extent, period)
            supported = (indices >= previous) & (indices + following < extent)
            supported = supported[:, None] if axis == 0 else supported[None, :]
            weight = supported / (.006 + np.abs(lower - upper) / distance)**2
            pairs.append((candidate, weight))
        (vertical, wv), (horizontal, wh) = pairs
        target = green[y::period, x::period]
        denominator = wv + wh
        directed = np.divide(vertical * wv + horizontal * wh, denominator,
                             out=target.copy(), where=denominator > 0)
        target += (directed - target) * confidence[y::period, x::period]
    return green


def demosaic(sensor_plane, classes, *, method='edge', pattern_side=2, xtrans=False):
    """Interpolate a white-balanced mosaic while retaining its measured samples."""
    kernel = _FILTER if pattern_side == 2 else cv2.getGaussianKernel(9, 2.1, cv2.CV_32F).ravel()
    known_green = classes == 1
    green = _interpolate(sensor_plane, known_green, kernel)
    if method == 'edge' and xtrans and min(sensor_plane.shape) >= 6:
        green = _xtrans_green(sensor_plane, classes, green, known_green)
    if method == 'edge' and pattern_side == 2 and min(sensor_plane.shape) >= 5:
        padded = cv2.copyMakeBorder(sensor_plane, 2, 2, 2, 2, cv2.BORDER_REFLECT_101)
        left, right = padded[2:-2, 1:-3], padded[2:-2, 3:-1]
        top, bottom = padded[1:-3, 2:-2], padded[3:-1, 2:-2]
        dh = 2 * sensor_plane - padded[2:-2, :-4] - padded[2:-2, 4:]
        dv = 2 * sensor_plane - padded[:-4, 2:-2] - padded[4:, 2:-2]
        wh = 1 / (.004 + np.abs(left - right) + np.abs(dh))**2
        wv = 1 / (.004 + np.abs(top - bottom) + np.abs(dv))**2
        horizontal = (left + right) * .5 + dh * .25
        vertical = (top + bottom) * .5 + dv * .25
        proposed = (horizontal * wh + vertical * wv) / (wh + wv)
        low = np.minimum(np.minimum(left, right), np.minimum(top, bottom))
        high = np.maximum(np.maximum(left, right), np.maximum(top, bottom))
        green = np.clip(proposed, low - .012, high + .012)
    green[known_green] = sensor_plane[known_green]
    result = np.empty((*sensor_plane.shape, 3), np.float32)
    result[..., 1] = green
    for color in (0, 2):
        measured = classes == color
        if method == 'linear':
            values = _interpolate(sensor_plane, measured, kernel)
        else:
            values = green + _interpolate(sensor_plane - green, measured, kernel)
        values[measured] = sensor_plane[measured]
        result[..., color] = values
    return result


def _saturation_channels(clipped, classes, pattern_side):
    # A measured clipped site is always marked. Missing sites are inferred
    # from nearby samples of the same color, never from the display values.
    kernel = _FILTER if pattern_side == 2 else np.ones(7, np.float32)
    masks = []
    for channel in range(3):
        samples = classes == channel
        inferred = _interpolate(clipped.astype(np.float32), samples, kernel) >= .70
        inferred[samples] = clipped[samples]
        masks.append(inferred)
    return np.stack(masks, axis=-1)


def recover_highlights(rgb, saturated, amount, reduction=1.):
    """Estimate a partially clipped channel where nearby measured ratios agree.

    reduction is the source-to-frame size ratio of a preview.  It keeps the
    neighbourhoods at the same physical extent as the full-size frame; the
    default 1 leaves full-size development unchanged.
    """
    sigma = 8. / reduction
    side = max(3, int(round(97 / reduction)) | 1)
    partial = saturated.any(axis=-1) & ~saturated.all(axis=-1)
    fully_clipped = saturated.all(axis=-1)
    recovered = np.zeros(partial.shape, bool)
    if amount and partial.any():
        source = rgb.copy()
        for channel in range(3):
            wanted = partial & saturated[..., channel]
            if not wanted.any():
                continue
            for guide in (1, 0, 2):
                if guide == channel:
                    continue
                luminance = source[..., guide]
                valid = (~saturated[..., channel] & ~saturated[..., guide]
                         & (luminance > .04) & (source[..., channel] > .025))
                needed = wanted & ~saturated[..., guide]
                if not valid.any() or not needed.any():
                    continue
                ratios = np.clip(source[..., channel] / np.maximum(luminance, .02), .24, 4.)
                known = ratios * valid
                weight = cv2.GaussianBlur(valid.astype(np.float32), (0, 0), sigma)
                divisor = np.maximum(weight, 1e-5)
                local = cv2.GaussianBlur(known, (0, 0), sigma) / divisor
                spread = cv2.GaussianBlur(known * ratios, (0, 0), sigma) / divisor - local**2
                brush = needed & (weight >= .055) & (spread <= (.22 * local)**2)
                estimate = local[brush] * luminance[brush]
                delta = np.clip(estimate - source[..., channel][brush], 0., .85)
                rgb[..., channel][brush] += delta * amount
                recovered[brush] |= delta > 1e-4
                wanted &= ~brush
                distant = needed & ~brush
                if distant.any():
                    box = (side, side)
                    weight = cv2.boxFilter(valid.astype(np.float32), -1, box)
                    mean = cv2.boxFilter(known, -1, box) / np.maximum(weight, 1e-5)
                    spread = cv2.boxFilter(known * ratios, -1, box) / np.maximum(weight, 1e-5) - mean**2
                    distant &= (weight >= .09) & (spread < (.13 * mean)**2)
                    proposal = mean[distant] * luminance[distant]
                    delta = np.clip(proposal - source[..., channel][distant], 0., .65)
                    rgb[..., channel][distant] += delta * (.72 * amount)
                    recovered[distant] |= delta > 1e-4
                    wanted &= ~distant
    return (partial.astype(np.uint8) | (fully_clipped.astype(np.uint8) << 1) | (recovered.astype(np.uint8) << 2))


def _reduce_noise(plane, clipped, layout, strength):
    h, w = layout.shape
    result = plane.copy()
    for y, x in np.ndindex(layout.shape):
        source = np.ascontiguousarray(plane[y::h, x::w])
        if min(source.shape) < 3:
            continue
        filtered = cv2.bilateralFilter(source, 5, .014 + .018 * strength, 1.3)
        weight = np.clip(1 - source / .22, 0, 1) * strength
        weight[clipped[y::h, x::w]] = 0
        result[y::h, x::w] = source + (filtered - source) * weight
    return result


def _size_for(width, height, maximum, minimum=1):
    ratio = min(1., maximum / max(width, height)) if maximum else 1.
    return max(minimum, round(width * ratio)), max(minimum, round(height * ratio))


def _fp32_scene(raw, sensor, settings, preview_side, progress):
    sensor_data = raw.raw_image_visible
    height, width = sensor_data.shape
    side = max(sensor.pattern.shape)
    if not np.isclose(raw.sizes.pixel_aspect, 1., atol=.002):
        raise UnsupportedSensor('此 RAW 需要 LibRaw 的像素長寬比校正')
    layout = _phase_layout(sensor.pattern, sensor.letters)
    matrix = camera_matrix(raw, sensor) if sensor.family != 'Monochrome' else None
    preview_size = _size_for(width, height, preview_side, side)
    xtrans = sensor.family == 'X-Trans'
    reduced = preview_size != (width, height)
    bayer = sensor.family == 'Bayer' and sensor.pattern.shape == (2, 2) and matrix is not None
    reduction = width / preview_size[0]
    if bayer and reduced and reduction >= 2:
        return _bayer_preview_scene(sensor_data, sensor, settings, preview_size, matrix, progress)
    native_preview = (xtrans or bayer) and reduced
    # Process the original CFA before removing spatial samples. The native row
    # strips are reduced horizontally into a smaller buffer, then vertically.
    working_size = (width, height) if native_preview else preview_size
    plane, clipped, fraction = _reduced_counts(sensor_data, sensor, working_size)
    del sensor_data
    height, width = plane.shape
    rgb = np.empty((height, preview_size[0], 3), np.float32)
    diag_size = _size_for(width, height, 1024)
    diag = np.zeros((diag_size[1], diag_size[0]), np.uint8)
    block = 256
    jobs = (height + block - 1) // block
    if progress:
        progress('FP32 線性顯影', 0, jobs)
    for index, y in enumerate(range(0, height, block), 1):
        stop = min(y + block, height)
        halo = 56 + (2 * side if settings.noise else 0)
        first, last = max(0, y - halo), min(height, stop + halo)
        local_mosaic = plane[first:last]
        local_clipped = clipped[first:last]
        active = slice(y - first, stop - first)
        if matrix is None:
            data = np.repeat(local_mosaic[..., None], 3, axis=-1)
            bits = local_clipped.astype(np.uint8) * 2
        else:
            pattern = np.roll(layout, -(first % layout.shape[0]), axis=0)
            classes = _classes(pattern, local_mosaic.shape)
            if settings.noise:
                local_mosaic = _reduce_noise(local_mosaic, local_clipped, pattern, settings.noise)
            data = demosaic(local_mosaic, classes, method=settings.method, pattern_side=side, xtrans=xtrans)
            if local_clipped.any():
                saturation = _saturation_channels(local_clipped, classes, side)
                bits = recover_highlights(data, saturation, settings.recovery)
            else:
                bits = np.zeros(local_clipped.shape, np.uint8)
            data = cv2.transform(data, matrix)
        native_rows = data[active]
        rgb[y:stop] = (cv2.resize(native_rows, (preview_size[0], stop - y), interpolation=cv2.INTER_AREA)
                       if native_preview else native_rows)
        # Sample diagnostic boundaries in the same coordinates for every strip.
        top = (y * diag_size[1] + height - 1) // height
        bottom = (stop * diag_size[1] + height - 1) // height
        src_y = np.arange(top, bottom, dtype=np.intp) * height // diag_size[1] - first
        src_x = np.arange(diag_size[0], dtype=np.intp) * width // diag_size[0]
        diag[top:bottom] = bits[src_y[:, None], src_x[None, :]]
        if progress:
            progress('FP32 線性顯影', index, jobs)
    if native_preview:
        rgb = cv2.resize(rgb, preview_size, interpolation=cv2.INTER_AREA)
    method = ('FP32 monochrome' if matrix is None else f'FP32 edge-directed {sensor.family}'
              if settings.method == 'edge' and (side == 2 or xtrans) else f'FP32 {sensor.family} {settings.method}')
    return Scene(orient(rgb, sensor.orientation),
                 RawDiagnostics(sensor, method, orient(diag, sensor.orientation), fraction))


def _bayer_preview_scene(sensor_data, sensor, settings, preview_size, matrix, progress):
    """Preview a 2x2 Bayer frame reduced by at least two from area-registered samples."""
    height, width = sensor_data.shape
    if progress:
        progress('FP32 線性顯影', 0, 1)
    rgb, saturation, fraction = _bayer_area_preview(sensor_data, sensor, preview_size)
    if saturation.any():
        bits = recover_highlights(rgb, saturation, settings.recovery, width / preview_size[0])
    else:
        bits = np.zeros(rgb.shape[:2], np.uint8)
    rgb = cv2.transform(rgb, matrix)
    out_h, out_w = rgb.shape[:2]
    diag_w, diag_h = _size_for(out_w, out_h, 1024)
    src_y = np.arange(diag_h, dtype=np.intp) * out_h // diag_h
    src_x = np.arange(diag_w, dtype=np.intp) * out_w // diag_w
    diag = bits[src_y[:, None], src_x[None, :]]
    if progress:
        progress('FP32 線性顯影', 1, 1)
    method = (f'FP32 edge-directed {sensor.family}' if settings.method == 'edge'
              else f'FP32 {sensor.family} {settings.method}')
    return Scene(orient(rgb, sensor.orientation),
                 RawDiagnostics(sensor, method, orient(diag, sensor.orientation), fraction))


def _libraw_scene(raw, sensor, method, preview_side, progress, wb_gains=None):
    import rawpy

    if method == 'lmmse' and not rawpy.flags.get('DEMOSAIC_PACK_GPL2'):
        raise UnsupportedSensor('此版 LibRaw 未編入 LMMSE')
    algorithm = rawpy.DemosaicAlgorithm.LMMSE if method == 'lmmse' else rawpy.DemosaicAlgorithm.AHD
    if progress:
        progress('LibRaw 線性顯影', 0, 0)
    wb = dict(use_camera_wb=True) if wb_gains is None else dict(use_camera_wb=False, user_wb=[float(v) for v in wb_gains])
    from .libraw_threads import demosaic_options, deterministic
    with deterministic(raw, half_size=False):   # RAW Lab K1: X-Trans OpenMP race (full size here)
        native = raw.postprocess(**demosaic_options(raw, algorithm=algorithm), output_bps=16,
                                output_color=rawpy.ColorSpace.sRGB, gamma=(1., 1.),
                                no_auto_bright=True, **wb,
                                highlight_mode=rawpy.HighlightMode.Clip,
                                half_size=False)
    size = _size_for(native.shape[1], native.shape[0], preview_side)
    if size != native.shape[:2][::-1]:
        native = cv2.resize(native, size, interpolation=cv2.INTER_AREA)
    rgb = native.astype(np.float32)
    rgb *= 1. / 65535
    label = ('Linear DNG (LibRaw)' if sensor.family == 'Linear DNG' else
             'Markesteijn (LibRaw)' if sensor.family == 'X-Trans' else f'{algorithm.name} (LibRaw)')
    return Scene(rgb, RawDiagnostics(sensor, label))


def develop_scene(raw, path, settings, preview_side=None, *, progress=None, linear_dng=False, wb_gains=None):
    sensor = sensor_info(raw, path, linear_dng=linear_dng)
    if sensor.family not in ('Bayer', 'X-Trans', 'Quad Bayer', 'Nona Bayer', 'Monochrome', 'Linear DNG'):
        if sensor.family == 'Invalid CFA':
            raise UnsupportedSensor('LibRaw 回傳的 CFA 排列無效，已轉到 Legacy 顯影')
        raise UnsupportedSensor(f'{sensor.family} 目前使用 Legacy 解碼與顯影')
    if wb_gains is not None:
        sensor = replace(sensor, balance=tuple(wb_gains))
    method = settings.method
    if method == 'auto':
        method = 'edge'
    if sensor.family == 'Linear DNG':
        return _libraw_scene(raw, sensor, 'ahd', preview_side, progress, wb_gains)
    if method in ('ahd', 'lmmse') and sensor.family != 'Monochrome':
        if sensor.family not in ('Bayer', 'X-Trans') or (sensor.family == 'X-Trans' and method == 'lmmse'):
            raise UnsupportedSensor(f'{sensor.family} 不支援所選的 LibRaw 對照演算法')
        return _libraw_scene(raw, sensor, method, preview_side, progress, wb_gains)
    if sensor.pattern is None or not sensor.letters or sensor.pattern.max() >= len(sensor.black):
        raise UnsupportedSensor('缺少完整的感光元件排列')
    effective = RawOptions('fp32', 'linear' if method == 'linear' else 'edge',
                           settings.recovery, settings.shadows, settings.noise)
    return _fp32_scene(raw, sensor, effective, preview_side, progress)


def display_rgb(scene, shadows=0., *, reference=None, baseline_ev=None):
    """Map the linear working frame to a 16-bit sRGB display preview."""
    image = scene.rgb
    from .color import channel_max, channel_min, srgb_to_linear
    from .raw_develop import QUANTILES, _analysis_image

    aspect = None if reference is None else max(reference.shape[:2]) / min(reference.shape[:2])
    sample = (_analysis_image(image, aspect) @ LUMA).clip(0)
    p98 = float(np.quantile(sample, .98))
    gain = (float(np.clip(.76 / max(.045, p98), .42, 5.2)) if baseline_ev is None else
            float(np.exp2(np.clip(baseline_ev, -2, 3))))
    curve = None
    if reference is not None:
        target = srgb_to_linear(_analysis_image(reference).astype(np.float32) / 255) @ LUMA
        x, indexes = np.unique(np.quantile(sample, QUANTILES), return_index=True)
        if x.size >= 5 and x[-1] - x[0] > .001 and np.ptp(target) >= .025:
            y = np.quantile(target, QUANTILES)[indexes]
            positive = x > 1.e-6
            x, y = x[positive], y[positive]
            if x.size >= 3:
                y = np.maximum.accumulate(np.clip(y, x * .08, np.minimum(.968, x * 32)))
                y = y * .98 + .02 * np.clip(x * gain, 0, 1)
                curve = np.r_[0., x, x[-1] + max(.18, x[-1] * .5)], np.r_[0., y, .999]
    result = np.empty(image.shape, np.uint16)
    for y in range(0, image.shape[0], 192):
        pixels = image[y:y+192]
        light = np.maximum(pixels @ LUMA, 0.)
        display_light = (np.interp(light, *curve).astype(np.float32) if curve is not None else light * gain)
        if shadows:
            display_light += (shadows * .085 * np.sqrt(np.clip(display_light, 0, .26))
                              * np.clip(1 - display_light / .32, 0, 1))
        target = (display_light if curve is not None else np.where(
            display_light <= .64, display_light, .64 + .36 * -np.expm1(-np.maximum(display_light - .64, 0) / .36)))
        scaled = pixels * (target / np.maximum(light, 1e-7))[..., None]
        chroma = scaled - target[..., None]
        low = target / np.maximum(-channel_min(chroma), 1.e-6)
        high = (1 - target) / np.maximum(channel_max(chroma), 1.e-6)
        mix = np.minimum(1., np.minimum(low, high))
        pixels = target[..., None] + chroma * mix[..., None]
        pixels = np.clip(pixels, 0., 1.)
        srgb = np.where(pixels <= .0031308, 12.92 * pixels, 1.055 * pixels**(1 / 2.4) - .055)
        result[y:y+192] = np.rint(srgb * 65535).astype(np.uint16)
    return result
