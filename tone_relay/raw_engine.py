"""LibRaw unpacking with independent, scene-linear FP32 mosaic development."""

from dataclasses import dataclass, replace
from pathlib import Path

import cv2
import numpy as np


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


@dataclass(frozen=True)
class RawOptions:
    engine: str = 'legacy'
    method: str = 'auto'
    recovery: float = .8
    shadows: float = 0.
    noise: float = 0.
    wb_kelvin: int = 0  # 0 = As Shot; otherwise target illuminant CCT

    def __post_init__(self):
        if self.engine not in ('legacy', 'fp32', 'native_f') or self.method not in RAW_METHODS:
            raise ValueError('未辨識的 RAW 顯影方式')
        if not all(np.isfinite(value) and 0 <= value <= 1 for value in (self.recovery, self.shadows, self.noise)):
            raise ValueError('RAW 調整需介於 0 與 1')
        if not isinstance(self.wb_kelvin, int) or (self.wb_kelvin != 0 and not 1667 <= self.wb_kelvin <= 25000):
            raise ValueError('RAW 色溫需介於 1667 與 25000 K，或為 As Shot (0)')


LEGACY = RawOptions()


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
    if pattern is None and not stacked and getattr(raw, 'num_colors', 0) == 1:
        pattern = np.zeros((1, 1), np.intp)
        letters = letters or 'G'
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


def recover_highlights(rgb, saturated, amount):
    """Estimate a partially clipped channel where nearby measured ratios agree."""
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
                weight = cv2.GaussianBlur(valid.astype(np.float32), (0, 0), 8.)
                divisor = np.maximum(weight, 1e-5)
                local = cv2.GaussianBlur(known, (0, 0), 8.) / divisor
                spread = cv2.GaussianBlur(known * ratios, (0, 0), 8.) / divisor - local**2
                brush = needed & (weight >= .055) & (spread <= (.22 * local)**2)
                estimate = local[brush] * luminance[brush]
                delta = np.clip(estimate - source[..., channel][brush], 0., .85)
                rgb[..., channel][brush] += delta * amount
                recovered[brush] |= delta > 1e-4
                wanted &= ~brush
                distant = needed & ~brush
                if distant.any():
                    box = (97, 97)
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
    native_preview = xtrans and preview_size != (width, height)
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


def _libraw_scene(raw, sensor, method, preview_side, progress, wb_gains=None):
    import rawpy

    if method == 'lmmse' and not rawpy.flags.get('DEMOSAIC_PACK_GPL2'):
        raise UnsupportedSensor('此版 LibRaw 未編入 LMMSE')
    algorithm = rawpy.DemosaicAlgorithm.LMMSE if method == 'lmmse' else rawpy.DemosaicAlgorithm.AHD
    if progress:
        progress('LibRaw 線性顯影', 0, 0)
    wb = dict(use_camera_wb=True) if wb_gains is None else dict(use_camera_wb=False, user_wb=[float(v) for v in wb_gains])
    native = raw.postprocess(demosaic_algorithm=algorithm, output_bps=16,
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
    from .color import srgb_to_linear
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
        low = target / np.maximum(-chroma.min(axis=-1), 1.e-6)
        high = (1 - target) / np.maximum(chroma.max(axis=-1), 1.e-6)
        mix = np.minimum(1., np.minimum(low, high))
        pixels = target[..., None] + chroma * mix[..., None]
        pixels = np.clip(pixels, 0., 1.)
        srgb = np.where(pixels <= .0031308, 12.92 * pixels, 1.055 * pixels**(1 / 2.4) - .055)
        result[y:y+192] = np.rint(srgb * 65535).astype(np.uint16)
    return result
