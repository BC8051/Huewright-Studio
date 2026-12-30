"""Cameras the decoder does not know: which colours, black level and picture area a RAW file gets (3.0.1).

LibRaw 0.22.2 knows the cameras up to about the end of 2024. What it does with a later one was measured on 27 files of
18 cameras (docs/studio/NEW-CAMERAS-3.0.1.md): no colour matrix at all (the sensor's own colours went to the
screen), the matrix of an earlier camera whose name the new one's begins with (the S1R's for the S1R II), a black
level read from the wrong place (a magenta picture), or a frame with an empty margin at the right and the bottom. None
of it was said.

`assets/cameras.json` (written by scripts/make_camera_data.py) says what is known about such cameras. A camera that
LibRaw does know is left alone entirely: every property and every pixel is LibRaw's. For another one
(`calibrate`, once the file is unpacked):

* colours: the camera's own matrix from the data file; else the matrix of the camera the data file names as the
  lender (the same sensor); else the mean of the maker's cameras; else the mean of all makers. Never the matrix
  LibRaw took by the beginning of the name. The last three are said (`Calibration.note`).
* black level: LibRaw's, unless the sensor's masked border, or else the data file, contradicts it and the picture has
  nothing darker (`_black`).
* picture area: without the lines at the right and the bottom edge that hold no data at all (`_area`).

`CameraRaw` is a RawPy whose properties answer with these values, and whose `postprocess` develops with them, so that
everything that reads a RAW (the develop, its cleaning steps, the white balance, FP32) works from the same numbers.
"""
from dataclasses import dataclass, replace
from functools import lru_cache
import json
import logging
from pathlib import Path
import re
import threading

import cv2
import numpy as np
import rawpy

from . import raw_container

_LOG = logging.getLogger(__name__)
DATA = Path(__file__).with_name('assets') / 'cameras.json'
FORMAT = 1                          # of the data file: another number is a file for a later Huewright
XYZ_FROM_SRGB = np.array([[0.4124564, 0.3575761, 0.1804375],
                          [0.2126729, 0.7151522, 0.0721750],
                          [0.0193339, 0.1191920, 0.9503041]])
# LibRaw's output matrices from linear sRGB (D65), for the two spaces the develops ask for.
_OUTPUT = {rawpy.ColorSpace.sRGB: np.eye(3),
           rawpy.ColorSpace.ProPhoto: np.array([[0.529317, 0.330092, 0.140588],
                                                [0.098368, 0.873465, 0.028169],
                                                [0.016879, 0.117663, 0.865457]])}
_MAKERS = (('NIKON', 'Nikon'), ('CANON', 'Canon'), ('FUJI', 'Fujifilm'), ('SONY', 'Sony'), ('PANASONIC', 'Panasonic'),
           ('OLYMPUS', 'Olympus'), ('OM DIGITAL', 'Olympus'), ('OM SYSTEM', 'Olympus'), ('LEICA', 'Leica'),
           ('PENTAX', 'Pentax'), ('ASAHI', 'Pentax'), ('RICOH', 'Ricoh'), ('SIGMA', 'Sigma'), ('HASSELBLAD', 'Hasselblad'),
           ('SAMSUNG', 'Samsung'), ('KODAK', 'Kodak'), ('EASTMAN', 'Kodak'), ('MINOLTA', 'Minolta'), ('KONICA', 'Minolta'),
           ('PHASE ONE', 'PhaseOne'), ('LEAF', 'Leaf'), ('MAMIYA', 'Mamiya'), ('SEIKO EPSON', 'Epson'), ('EPSON', 'Epson'),
           ('CASIO', 'Casio'))
MARGIN = 12                         # lines beside the picture that get a copy of it, for the interpolation
UNSEEN = '這台相機的專用色彩還沒有用實拍檔驗證過。'      # `Calibration.note` of a camera whose colours are its own
EMPTY_SHARE = .12                   # of a side: the largest empty margin that is cut where the maker states no crop


def maker_of(make):
    """The maker's name as the data file has it, or '' for one it does not list."""
    make = make.upper()
    return next((name for start, name in _MAKERS if make.startswith(start)), '')


def key(model, make=''):
    """A model's name reduced to its letters, digits and plus signs, without the maker's name before it."""
    model = model.strip().upper()
    words = {word for word in make.upper().split() if len(word) > 2} | {'NIKON', 'CANON', 'PENTAX', 'OLYMPUS', 'LEICA',
                                                                       'KODAK', 'SAMSUNG', 'RICOH', 'SIGMA'}
    while ' ' in model and model.split(' ', 1)[0] in words:
        model = model.split(' ', 1)[1].strip()
    return re.sub('[^A-Z0-9+]', '', model)


@lru_cache(maxsize=1)
def data():
    """The data file. One that is missing, damaged or of another format is as good as empty: every camera is then
    LibRaw's own business, as up to 3.0.0."""
    try:
        read = json.loads(DATA.read_text(encoding='utf-8'))
        if read.get('format') != FORMAT:
            raise ValueError(f'camera data of format {read.get("format")}')
        read['known'] = {maker: frozenset(names) for maker, names in read['known'].items()}
        return read
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
        _LOG.warning('no camera data: %s', error)
        return {'cameras': {}, 'known': {}, 'prefixes': {}, 'averages': {}}


def entry_of(make, model):
    """What the data file says about a camera, or None."""
    return data()['cameras'].get(maker_of(make), {}).get(key(model, make))


def _guessed(maker, name):
    """Whether LibRaw's table answers this name with the entry of another camera whose name it begins with."""
    for start in data()['prefixes'].get(maker, ()):         # in the order of the table: the first that fits is used
        if name.startswith(start):
            return name != start
    return False


def known(make, model):
    """Whether LibRaw knows this camera; also when that cannot be told (the file does not say which it is, or it is
    from a maker the data file does not list: a phone, a scientific camera)."""
    maker, name = maker_of(make), key(model, make)
    listed = data()['known']
    return not name or maker not in listed or name in listed[maker]


def renewed(path):
    """'' for a photo that is developed as before 3.0.1; else a name of the camera data it is developed with, for
    pictures of it that are kept (a thumbnail made with the wrong colours is not to come back)."""
    make, model = raw_container.identity(path)
    listed = maker_of(make) and known(make, model) and entry_of(make, model) is None
    if not model or listed or Path(path).suffix.lower() == '.dng':
        return ''
    return f'{model} {data().get("version", "")}'


@dataclass(frozen=True)
class Calibration:
    """What replaces LibRaw's values for one file; None and '' where LibRaw's stand."""
    make: str = ''
    model: str = ''
    matrix: tuple | None = None         # XYZ to the camera's R, G, B: three rows
    lender: str = ''                    # whose matrix it is when it is not the camera's: a model, a maker or '*'
    # 'own' (tried on a file of the camera), 'unseen' (its own, on no file yet), 'borrowed' (another camera's: the
    # same one under another name, or the same sensor), 'maker' and 'all' (means).
    kind: str = ''
    black: int | None = None
    size: tuple | None = None           # (width, height) of the part with data
    unsure: bool = False                # a camera nothing is known about: the picture is to be checked (`agreement`)
    slight: bool = False                # the matrix differs from the one LibRaw has by less than anybody would see
    mono: bool = False                  # a sensor without colour filters: one channel, no colours to be right or wrong
    given: str = ''                     # the colours the caller gave (`camera_updates.Colours.text`), and
    dated: str = ''                     # the version of the data file they are from

    @property
    def replaces(self):
        return self.matrix is not None or self.black is not None or self.size is not None

    @property
    def values(self):
        """What the pixels of a develop depend on, to name a result that is kept."""
        return self.matrix, self.black, self.size

    @property
    def note(self):
        """For the photographer: whose colours this photo has where they are not known to be right, or ''."""
        if self.mono:
            return MONO
        if self.kind == 'borrowed':
            return f'這台相機還沒有專用色彩，暫用 {self.lender} 的。'
        if self.kind == 'maker':
            return f'這台相機還沒有專用色彩，暫用 {self.lender} 各機型的平均。'
        if self.kind == 'all':
            return '這台相機還沒有專用色彩，暫用各廠牌的平均。'
        if self.dated:
            return UPDATED_UNSEEN.format(version=self.dated) if self.kind == 'unseen' else UPDATED.format(version=self.dated)
        return UNSEEN if self.kind == 'unseen' else ''


# (3.2: from a data file the photographer downloaded, `camera_updates`)
UPDATED = '這台相機的色彩來自下載的更新（{version}）。'
UPDATED_UNSEEN = '這台相機的色彩來自下載的更新（{version}），還沒有用實拍檔驗證過。'


def in_short(note):
    """`Calibration.note` for the status line."""
    start = UPDATED.partition('{')[0]
    return '更新的色彩' if note.startswith(start) else '色彩未驗證' if note == UNSEEN else '暫用色彩'


# (3.2: made from the DNG standard and tried on files made for it. No file of a real camera has been seen.)
MONO = '這張 RAW 來自沒有彩色濾鏡的黑白感光元件：白平衡、去彩噪和色差校正沒有作用。這類檔案可以嘗試開啟，還沒有用相機的檔案確認過。'


def one_colour(raw):
    """Whether the file is of a sensor without colour filters: LibRaw gives one channel then, not three."""
    try:
        return raw.num_colors == 1 and raw.raw_type == rawpy.RawType.Flat
    except (AttributeError, rawpy.LibRawError):
        return False


def _rows(numbers):
    return tuple(tuple(value / 10000 for value in numbers[start:start + 3]) for start in (0, 3, 6))


def colours(make, model, entry=None):
    """(matrix, lender, kind) for a camera, or (None, '', '') when LibRaw's own matrix is right for it.

    The order: the camera itself; the one the data file names for it; the mean of its maker; the mean of all."""
    entry = entry or entry_of(make, model)
    if entry is not None:
        if entry.get('matrix') == 'libraw':
            return None, '', ''
        if 'matrix' in entry:
            return _rows(entry['matrix']), '', 'own' if entry.get('level') == 'verified' else 'unseen'
        lender = data()['cameras'].get(maker_of(make), {}).get(key(entry.get('borrow', '')), {})
        if isinstance(lender.get('matrix'), list):
            return _rows(lender['matrix']), entry['borrow'], 'borrowed'
    averages, maker = data()['averages'], maker_of(make)
    if maker in averages:
        return _rows(averages[maker]), maker, 'maker'
    if '*' in averages:
        return _rows(averages['*']), '*', 'all'
    return None, '', ''


def _trichromatic(raw):
    try:
        return raw.num_colors == 3 and set(raw.color_desc.rstrip(b'\0').decode('ascii')) == set('RGB')
    except (AttributeError, ValueError, rawpy.LibRawError):
        return False


def _empty_lines(values, axis, black):
    """How many lines at the far end of `axis` hold no data at all.

    A line without data is zero throughout, in a mosaic, or in a colour of a frame that has all three at every pixel
    (a reduced-size file: its zero is not black once it is taken for a colour). What the sensor records of
    darkness is its black level and noise around it, never zero in a whole line, so a night photo or a frame taken with
    the cap on keeps every line. A file whose black level is zero (or near it) cannot be told apart: nothing is
    cut there."""
    if black < 16:
        return 0
    count = values.shape[axis]
    for lines in range(count):
        line = values[:, count - 1 - lines] if axis == 1 else values[count - 1 - lines]
        channels = line[:, :3].max(0) if line.ndim == 2 else (line.max(),)
        if min(channels) > 0:
            return lines
    return 0                                    # nothing in the whole frame: not ours to cut


def listed_area(entry, width, height):
    """The (width, height) of the picture that the data file has for this camera's frames of this size, or None."""
    size = (entry or {}).get('area', {}).get(f'{width}x{height}')
    return tuple(size) if size and size[0] <= width and size[1] <= height else None


def _area(raw, entry=None):
    """(width, height) of the frame without its margin at the right and the bottom, or None for all of it: as the data
    file lists it for the camera, else without the lines that are empty.

    Never into the picture the maker states inside the frame (LibRaw's crop): a file with lines missing there was
    not copied whole, and is shown as it is."""
    try:
        values, sizes = raw.libraw('raw_image_visible'), raw.libraw('sizes')
        black = min(int(v) for v in raw.libraw('black_level_per_channel')[:3])
    except (RuntimeError, ValueError, TypeError, rawpy.LibRawError):
        return None
    if values is None or values.ndim not in (2, 3) or min(values.shape[:2]) < 64:
        return None
    if entry is not None and (listed := listed_area(entry, *values.shape[1::-1])) is not None:
        return listed if listed != values.shape[1::-1] else None
    if values.ndim == 2 and values[-1].any() and values[:, -1].any():
        return None                             # the usual case, in two looks
    kept = []
    for axis, start, length, margin in ((1, sizes.crop_left_margin, sizes.crop_width, sizes.left_margin),
                                        (0, sizes.crop_top_margin, sizes.crop_height, sizes.top_margin)):
        full = values.shape[axis]
        rest = full - _empty_lines(values, axis, black)
        needed = start - margin + length if length and start + length < 65535 else round(full * (1 - EMPTY_SHARE))
        if rest < min(needed, full):
            return None
        kept.append(rest)
    return tuple(kept) if tuple(kept) != values.shape[1::-1] else None


def _masked_level(raw):
    """The level of the sensor's masked border (what it records without light), or None where there is none that can
    be trusted: the strips at the left and the top, their inner and outer lines left out, all colours alike."""
    try:
        values, sizes = raw.libraw('raw_image'), raw.libraw('sizes')
    except (RuntimeError, ValueError, rawpy.LibRawError):
        return None
    if values is None or values.ndim != 2:
        return None
    left, top = sizes.left_margin, sizes.top_margin
    strips = []
    if left >= 24:
        strips.append(values[top + 16:top + sizes.height - 16, left // 4:left * 5 // 8])
    if top >= 24:
        strips.append(values[top // 4:top * 5 // 8, left + 16:left + sizes.width - 16])
    levels = []
    for strip in strips:
        if strip.size < 4000:
            continue
        low, middle, high = np.percentile(strip[:, ::3], (10, 50, 90))
        phases = [float(np.median(strip[y::2, x::2])) for y in (0, 1) for x in (0, 1)]
        if middle > 0 and high - low <= max(32., middle / 4) and max(phases) - min(phases) <= max(4., middle / 64):
            levels.append(float(middle))
    if not levels or max(levels) - min(levels) > max(8., max(levels) / 32):
        return None
    return int(round(float(np.mean(levels))))


def _black(raw, entry, maker):
    """The black level where LibRaw's is wrong, else None. A camera whose directory LibRaw reads in the wrong place
    gets numbers that are far below anything in the picture (R6 Mark III: 0, 58, 145 and 113, where the darkest
    thousandth of the picture is at 525), and unequal ones."""
    try:
        reported = [int(v) for v in raw.libraw('black_level_per_channel')]
        values, white = raw.libraw('raw_image_visible'), int(raw.libraw('white_level'))
    except (RuntimeError, ValueError, TypeError, rawpy.LibRawError):
        return None
    if values is None or values.ndim != 2 or len(reported) < 3:
        return None
    if len(reported) == 4 and reported[3] <= 0:
        reported[3] = reported[1]
    darkest = float(np.percentile(values[::7, ::7], .1))
    if max(reported) >= darkest * .75:
        return None                             # there is something as dark as this in the picture: it can be right
    candidates = [_masked_level(raw)]
    if entry is not None:
        candidates.append(entry.get('black'))
    bits = max(1, white).bit_length()
    candidates.append(data().get('blacks', {}).get(maker, {}).get(str(bits)) if max(reported) - min(reported) > 16
                      or max(reported) < 16 else None)
    noise = max(4., darkest / 32)
    for level in candidates:
        if level is not None and max(reported) + max(8, level // 16) < level <= darkest + noise:
            return int(level)
    return None


def _near(matrix, raw):
    """Whether this matrix gives practically the colours LibRaw's own gives (below: a mean of about 1 on the 18
    colours of a ColorChecker; the S1R's matrix on an S1R II is at 0.31, no matrix at all above 0.5)."""
    given = np.asarray(raw.libraw('rgb_xyz_matrix'), np.float64)[:3]
    if matrix is None or not given.any():
        return matrix is None
    apart = np.linalg.solve(_normalised(matrix)[0], _normalised(given)[0]) - np.eye(3)
    return bool(np.abs(apart).max() < .08)


def _colourless(raw):
    """Whether LibRaw has no colours for this mosaic at all, in its table or from the file (then it hands the
    sensor's own on as if they were sRGB)."""
    try:
        return (raw.libraw('raw_type') == rawpy.RawType.Flat and raw.libraw('raw_pattern') is not None and _trichromatic(raw)
                and not np.any(np.asarray(raw.libraw('rgb_xyz_matrix'))) and not np.any(np.asarray(raw.libraw('color_matrix'))))
    except (AttributeError, NotImplementedError, RuntimeError, ValueError, rawpy.LibRawError):
        return False


def calibrate(raw, path, given=None):
    """What LibRaw's values are to be replaced by for this file (already unpacked), as a `Calibration`. `given`: the
    `camera_updates.Colours` this photo has instead of the program's own."""
    make, model = raw_container.identity(path)
    if Path(path).suffix.lower() == '.dng':
        return Calibration(make, model)         # a DNG states its colours, black level and picture area itself
    entry, maker = entry_of(make, model), maker_of(make)
    unsure = entry is None
    if given is not None:
        entry = {**(entry or {}), 'matrix': list(given.matrix), 'level': 'verified' if given.tried else 'usable'}
        if given.black is not None:
            entry['black'] = given.black
    text, version = (given.text, given.version) if given is not None else ('', '')
    # (A maker the data file does not list, and no colours either: a camera nothing is known about, checked as one.)
    if known(make, model) and not (not maker and model and _colourless(raw)):
        # A camera LibRaw knows keeps every pixel, also the one or two empty lines some of them have (X-H2S, X-S20: one
        # row): only one the data file lists for its margin (X-M5: 12 columns) loses that, and only one it has a newer
        # matrix for, or LibRaw has none for, gets other colours.
        renewed = entry is not None and isinstance(entry.get('matrix'), list)
        own = colours(make, model, entry) if renewed or model and _colourless(raw) else (None, '', '')
        return Calibration(make, model, *own, size=_area(raw, entry) if entry is not None and 'area' in entry else None,
                           slight=_near(own[0], raw), given=text, dated=version)
    size = _area(raw, entry)
    if not _trichromatic(raw):
        return Calibration(make, model, size=size)
    matrix, lender, kind = colours(make, model, entry)
    if entry is None and np.any(np.asarray(raw.libraw('rgb_xyz_matrix'))) and not _guessed(maker, key(model, make)):
        matrix, lender, kind = None, '', ''     # LibRaw knows it by something else than the beginning of its name
    return Calibration(make, model, matrix, lender, kind, _black(raw, entry, maker), size, unsure=unsure,
                       slight=_near(matrix, raw), given=text, dated=version)


_used = threading.local()


def take_used():
    """The `Calibration` of the last file this thread calibrated since the last call (none: LibRaw's own values)."""
    last, _used.last = getattr(_used, 'last', None), None
    return last or Calibration()


def _normalised(matrix):
    """LibRaw's camera matrix of XYZ-to-camera rows: (3 x 3 from linear sRGB to the camera, white to 1), and the
    sums it was divided by."""
    mixed = np.asarray(matrix, np.float64) @ XYZ_FROM_SRGB
    sums = mixed.sum(1)
    return mixed / sums[:, None], sums


class CameraRaw(rawpy.RawPy):
    """A RawPy that answers with the values of its `Calibration` (none until `calibrated` is called: then it is a
    RawPy in every respect). `libraw(name)` is LibRaw's own answer."""
    calibration = Calibration()

    def calibrated(self, path, unsure=False, given=None):
        """`unsure`: compare the picture with the camera's JPEG (`agreement`) whichever camera it is. `given`: as for `calibrate`."""
        found = replace(calibrate(self, path, given), mono=one_colour(self))
        self.calibration = _used.last = replace(found, unsure=True) if unsure else found
        if self.calibration.replaces:
            _LOG.info('camera data for %s %s: %s', self.calibration.make, self.calibration.model, self.calibration)
        return self

    def extract_thumb(self):
        """A preview in a format RawPy has no name for (HEVC: a Canon CR3 taken with HDR PQ on) is one that cannot be
        read, like every other such: 3.0.0 did not open these photos at all."""
        try:
            return super().extract_thumb()
        except NotImplementedError as error:
            raise rawpy.LibRawUnsupportedThumbnailError(str(error)) from error

    def libraw(self, name):
        kept, self.calibration = self.calibration, CameraRaw.calibration
        try:
            return getattr(rawpy.RawPy, name).__get__(self)
        finally:
            self.calibration = kept

    @property
    def rgb_xyz_matrix(self):
        given = super().rgb_xyz_matrix
        if self.calibration.matrix is not None:
            given = np.zeros_like(given)
            given[:3] = self.calibration.matrix
        return given

    @property
    def color_matrix(self):
        given = super().color_matrix
        return given if self.calibration.matrix is None else np.zeros_like(np.asarray(given))

    @property
    def black_level_per_channel(self):
        given = super().black_level_per_channel
        return given if self.calibration.black is None else [self.calibration.black] * len(given)

    @property
    def camera_white_level_per_channel(self):
        # (read from the same wrong place as the black level)
        return super().camera_white_level_per_channel if self.calibration.black is None else None

    @property
    def sizes(self):                # RawPy's own raw_image_visible and raw_colors_visible go by it as well
        given = super().sizes
        if self.calibration.size is None:
            return given
        width, height = self.calibration.size
        return given._replace(width=width, height=height, iwidth=width, iheight=height)

    def _fill_margin(self):
        """Continue the picture's colour pattern a few lines into the empty margin, so that the interpolation does not
        mix the picture's last lines with nothing."""
        values, sizes = self.raw_image, super().sizes
        width, height = self.calibration.size
        left, top = sizes.left_margin, sizes.top_margin
        for axis, end, limit in ((1, left + width, left + sizes.width), (0, top + height, top + sizes.height)):
            reach = min(MARGIN, limit - end)
            if reach > 0:
                span = [slice(None)] * values.ndim
                source = list(span)
                span[axis], source[axis] = slice(end, end + reach), slice(end - MARGIN, end - MARGIN + reach)
                values[tuple(span)] = values[tuple(source)]      # (a multiple of 2 and of 6 lines back: one colour)

    def postprocess(self, params=None, **options):
        has = self.calibration
        if not has.replaces:
            return super().postprocess(params, **options)
        if params is not None:
            raise TypeError('a calibrated RAW is developed with keywords')
        if has.black is not None:
            options.update(user_black=has.black, user_cblack=[0, 0, 0, 0])
        given = super().sizes               # (LibRaw's own change with a half-size develop)
        if has.size is not None:
            self._fill_margin()
        space = options.get('output_color', rawpy.ColorSpace.sRGB)
        if has.matrix is not None:
            if options.get('output_bps') != 16 or options.get('gamma') != (1., 1.) or space not in _OUTPUT:
                raise ValueError('camera data are for a 16-bit linear develop in sRGB or ProPhoto')
            options['output_color'] = rawpy.ColorSpace.raw
            camera, sums = _normalised(has.matrix)
            gains = np.asarray(super().camera_whitebalance[:3], np.float64)
            if options.get('use_camera_wb') and not (np.isfinite(gains).all() and (gains > 0).all()):
                # no white balance in the file: daylight by this matrix, as LibRaw has it for a camera it knows
                options.update(use_camera_wb=False, user_wb=[float(v) for v in (*(1 / sums), 1 / sums[1])])
        image = super().postprocess(**options)
        if has.size is not None:
            image = _cut(image, given, has.size)
        if has.matrix is not None:
            image = _coloured(image, _OUTPUT[space] @ np.linalg.inv(camera))
        return image


def _cut(image, sizes, size):
    """The developed frame (turned as the file says, whole or at half size) without the empty margin: `sizes` are
    LibRaw's before the develop, `size` the (width, height) with data."""
    width, height = size
    flip = sizes.flip
    turned = image.swapaxes(0, 1) if flip & 4 else image
    rows = round(turned.shape[0] * height / sizes.height)
    cols = round(turned.shape[1] * width / sizes.width)
    turned = turned[turned.shape[0] - rows:] if flip & 2 else turned[:rows]
    turned = turned[:, turned.shape[1] - cols:] if flip & 1 else turned[:, :cols]
    return np.ascontiguousarray(turned.swapaxes(0, 1) if flip & 4 else turned)


def _coloured(image, matrix, rows=512):
    """The camera's colours (16-bit, white-balanced) through `matrix`, as LibRaw's convert_to_rgb does it: summed as
    floats, cut to the 16-bit range, the fraction dropped."""
    matrix = matrix.astype(np.float32)
    result = image if image.flags.writeable and image.flags.c_contiguous else image.copy()
    for start in range(0, len(result), rows):
        part = cv2.transform(result[start:start + rows].astype(np.float32), matrix)
        result[start:start + rows] = np.clip(part, 0, 65535, out=part).astype(np.uint16)
    return result


# ---- a camera nothing is known about: was its file unpacked rightly? ---------------------------------------------------

SIDE = 192, 128                     # both pictures at this size, long side first
FINE, COARSE = 1.2, 8.              # the detail that is compared: what lies between these two blurs
TILE, REACH = 32, 10                # it is compared tile by tile, each looked for this far around its place
AGREE = .80                         # what half of the tiles reach where the two pictures show the same
PLAIN = .004                        # detail (standard deviation, display values 0 to 1) below which a tile shows too little
ZOOMS = 1., 1.25, 1.5, 2.           # a camera's digital zoom or crop mode shortens the JPEG, not the RAW


def _detail(picture, size):
    """(the detail of a picture's tones by rank, the detail in its own tones)."""
    grey = cv2.resize(picture, size, interpolation=cv2.INTER_AREA).astype(np.float32)
    grey = grey.mean(-1) if grey.ndim == 3 else grey

    def between(plane):
        return cv2.GaussianBlur(plane, (0, 0), FINE) - cv2.GaussianBlur(plane, (0, 0), COARSE)

    rank = np.empty(grey.size, np.float32)
    rank[np.argsort(grey, axis=None, kind='stable')] = np.linspace(0, 1, grey.size, dtype=np.float32)
    return between(rank.reshape(grey.shape)), between(grey)


def _middle(picture, aspect, zoom=1.):
    height, width = picture.shape[:2]
    cols, rows = (height * aspect, height) if width / height > aspect else (width, width / aspect)
    cols, rows = max(8, round(cols / zoom)), max(8, round(rows / zoom))
    left, top = max(0, (width - cols) // 2), max(0, (height - rows) // 2)
    return np.ascontiguousarray(picture[top:top + rows, left:left + cols])


def _tiles(ours, camera, contrast):
    """The median, over the tiles of the camera's picture with something in them, of how well each is found in ours
    near its place; None with fewer than four such tiles."""
    ours = cv2.copyMakeBorder(ours, REACH, REACH, REACH, REACH, cv2.BORDER_REFLECT_101)
    found = []
    for y in range(0, camera.shape[0] - TILE + 1, TILE // 2):
        for x in range(0, camera.shape[1] - TILE + 1, TILE // 2):
            if contrast[y:y + TILE, x:x + TILE].std() < PLAIN:
                continue
            place = ours[y:y + TILE + 2 * REACH, x:x + TILE + 2 * REACH]
            found.append(float(cv2.matchTemplate(place, camera[y:y + TILE, x:x + TILE], cv2.TM_CCOEFF_NORMED).max()))
    return float(np.median(found)) if len(found) >= 4 else None


def agreement(image, camera):
    """How far the developed picture shows what the camera's own JPEG shows, 0 to 1, or None when it cannot be told
    (no JPEG, or one that is nearly without detail: a frame with the cap on, a blank wall).

    Tones are compared by rank, so that no curve matters, and only their fine structure: a frame unpacked with a wrong
    row length keeps its light and dark areas roughly where they were, but none of its contours. Tile by tile, and each
    tile looked for around its place, because a camera corrects its lens in the JPEG: laid on each other whole, six of
    152 rightly unpacked files (a 16-50 mm at 16, an LX100) agreed no better than 0.45 to 0.61, as wrongly unpacked ones
    do. Tile by tile the 152 agree by 0.93 and more, and 120 frames broken in ten ways by 0.75 at most
    (docs/studio/NEW-CAMERAS-3.0.1.md).

    The frame is cut to the JPEG's shape and, for a digital zoom, to its middle, and turned as the camera may have
    turned one of the two; the best way counts."""
    if camera is None or min(camera.shape[:2]) < 64 or min(image.shape[:2]) < 64:
        return None
    image = image.astype(np.float32) / (65535. if image.dtype == np.uint16 else 255.)
    camera = camera.astype(np.float32) / (65535. if camera.dtype == np.uint16 else 255.)
    if (image.shape[0] > image.shape[1]) != (camera.shape[0] > camera.shape[1]):
        camera = np.ascontiguousarray(np.rot90(camera))
    height, width = camera.shape[:2]
    size = SIDE if width >= height else SIDE[::-1]
    shown, contrast = _detail(camera, size)
    best = None
    for zoom in ZOOMS:
        ours, _own = _detail(_middle(image, width / height, zoom), size)
        for turned, plain in ((shown, contrast), (shown[::-1, ::-1], contrast[::-1, ::-1])):
            found = _tiles(ours, np.ascontiguousarray(turned), plain)
            if found is None:
                return None
            best = found if best is None else max(best, found)
        if best > .9:
            break
    return best
