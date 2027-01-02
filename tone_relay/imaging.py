"""Load camera and rendered photos, and render full-resolution color and light."""
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
from io import BytesIO
import logging
import math
import os
from pathlib import Path
import shutil
import struct
import tempfile
from threading import Lock
from time import perf_counter

import cv2
import numpy as np
from PIL import Image, ImageCms, ImageOps
import rawpy
import tifffile

from .libraw_threads import demosaic_options, deterministic, xtrans_passes
from .bloom import diffuse
from .lens_blur import LensBlur
from .creative_rays import RaysEdit
from .ai_masks import AI_MASK_LABELS, resolve_ai_mattes
from .buffers import owned_rgb16
from .failures import UnreadablePhoto, UnsupportedRaw, undecodable, unreadable
from .color import (GradeWheel, apply_cube, as_float, channel_max, channel_min, exposure_luminance,
                    linear_to_srgb, smoothstep, srgb_to_linear, to_u16)
from .color_gpu import accelerator
from .depth import depth_map, ready as depth_ready
from .optical_diffusion import apply_diffusion, diffusion_field
from .sky import SkyEdit, sky_progress
from .scene_effects import EffectEdit
from .relight import (LightShafts, StudioLight, apply_light, apply_procedural_shafts, apply_studio_light, light_field,
                      procedural_shaft_field, shaft_grid, shaft_uses_depth, shaft_uses_subject,
                      studio_active, studio_fields, studio_needs_depth, studio_needs_subject)
from . import colour_mist, denoise_order, glow2, lens_checked, lens_makers, lens_sources, mask_grade, raw_clean, raw_denoise, relight2
from .raw_develop import _embedded_preview, develop_camera_raw, note_time, three_channels
from . import raw_exposure
from . import camera_updates, cameras, raw_container, raw_unpack, tiff_photos
from .photo_copies import file_of
from .cameras import CameraRaw
from .raw_engine import DETAIL_FIELDS, LEGACY, LENS_FIELDS, LOOK_FIELDS, SCENE_LOOKS, RawDiagnostics, UnsupportedSensor, develop_scene, display_rgb, sensor_info
from .film_negative import Negative, invert_negative

# UniqueCameraModel of our own linear DNG files. Files exported before the 2.5 rename carry the former name.
LINEAR_DNG_MODELS = ('Huewright Linear sRGB', 'ToneRelay Linear sRGB')
RAW_EXTS = frozenset((
    '.raf .arw .sr2 .srf .crw .cr2 .cr3 .nef .nrw .dng .orf .ori .rw2 .pef .srw '
    '.raw .rwl .3fr .fff .iiq .mos .x3f .dcr .kdc .mrw .erf .mef .gpr'
).split())
# RAW files whose settings are not in NAME.xmp: those of a DNG are inside it, and an .ORI (the single frame an Olympus or
# OM camera writes beside its high resolution shot NAME.ORF) is no photo to Adobe's programs, for which NAME.xmp is the
# .ORF's. Theirs are in NAME.DNG.xmp and NAME.ORI.xmp (sidecar.py).
FULL_NAME_XMP = frozenset(('.dng', '.ori'))
HEIF_EXTS = frozenset(('.heic', '.heif', '.hif'))
PHOTO_EXTS = RAW_EXTS | HEIF_EXTS | frozenset('.jpg .jpeg .tif .tiff .png .webp'.split())
# Pillow refuses a picture of more than twice this many pixels as an attack; its default (179 MP) refused the JPEGs
# of 200 MP phones and stitched panoramas.
Image.MAX_IMAGE_PIXELS = 250_000_000
SRGB_PROFILE = ImageCms.ImageCmsProfile(ImageCms.createProfile('sRGB'))
SRGB_TAGS = SRGB_PROFILE.tobytes()[128:]
LUMA = np.array([.2126, .7152, .0722], dtype=np.float32)
_LOG = logging.getLogger(__name__)
_AUTO_DEPTH = object()
XYZ_D50_TO_SRGB = np.array([
    [3.1338561, -1.6168667, -0.4906146],
    [-0.9787684, 1.9161415, 0.0334540],
    [0.0719453, -0.2289914, 1.4052427],
], dtype=np.float32)
MASK_GRADES = ('exposure', 'contrast', 'highlights', 'shadows', 'saturation', 'temperature', 'tint')
MASK_OPERATIONS = ('none', 'union', 'intersection', 'subtract')

def is_photo(path):
    """Whether this is a file of a supported ending. An entry the system refuses to describe (no permission, a
    cloud placeholder, a name that is too long) is none: it used to keep its whole folder from opening."""
    try:
        return path.suffix.lower() in PHOTO_EXTS and path.is_file()
    except OSError:
        return False


@dataclass(frozen=True)
class AsShotWB:
    kelvin: int
    source: str
    estimated: bool
    adjustable: bool = False


def _planckian_xy(k):
    """Standard piecewise approximation of the Planckian locus, 1667–25000 K."""
    k = np.asarray(k, dtype=np.float64)
    x = np.where(k <= 4000,
                 -.2661239e9/k**3 - .2343580e6/k**2 + .8776956e3/k + .179910,
                 -3.0258469e9/k**3 + 2.1070379e6/k**2 + .2226347e3/k + .240390)
    y = np.where(k <= 2222, -1.1063814*x**3 - 1.34811020*x**2 + 2.18555832*x - .20219683,
                 np.where(k <= 4000, -.9549476*x**3 - 1.37418593*x**2 + 2.09137015*x - .16748867,
                          3.0817580*x**3 - 5.87338670*x**2 + 3.75112997*x - .37001483))
    return np.stack((x, y), axis=-1)


def _xy_uv(xy):
    x, y = np.moveaxis(np.asarray(xy, dtype=np.float64), -1, 0)
    denom = -2*x + 12*y + 3
    return np.stack((4*x/denom, 6*y/denom), axis=-1)


# Fine reciprocal-temperature grid: better resolution at low temperatures.
_CCT_GRID = 1e6 / np.linspace(40., 1e6/1667., 4096)
_CCT_UV = _xy_uv(_planckian_xy(_CCT_GRID))


def _cct_from_xy(xy):
    xy = np.asarray(xy, dtype=np.float64)
    if xy.shape != (2,) or not np.isfinite(xy).all() or (xy <= 0).any() or xy.sum() >= 1:
        return None
    uv = _xy_uv(xy)
    distance = np.sum((_CCT_UV - uv)**2, axis=1)
    index = int(np.argmin(distance))
    # Do not silently clamp out-of-range or very non-Planckian illuminants.
    if index in (0, len(_CCT_GRID)-1) or distance[index] > .035**2:
        return None
    return float(_CCT_GRID[index])


def _xy_from_neutral(matrix, neutral):
    matrix = np.asarray(matrix, dtype=np.float64)
    neutral = np.asarray(neutral, dtype=np.float64)
    if matrix.shape != (3, 3) or neutral.shape != (3,) or not np.isfinite(matrix).all():
        return None
    if not np.isfinite(neutral).all() or np.any(neutral <= 0):
        return None
    try:
        if np.linalg.cond(matrix) > 100:
            return None
        xyz = np.linalg.solve(matrix, neutral)
    except np.linalg.LinAlgError:
        return None
    if not np.isfinite(xyz).all() or (xyz <= 0).any():
        return None
    return xyz[:2] / xyz.sum()


def _fuji_manual_from_note(note):
    # Fuji MakerNote has its own little-endian IFD, relative to its header.
    if not isinstance(note, (bytes, bytearray)) or not note.startswith(b'FUJIFILM') or len(note) < 14:
        return None
    start, = struct.unpack_from('<I', note, 8)
    if start < 12 or start + 2 > len(note):
        return None
    count, = struct.unpack_from('<H', note, start)
    if count > 4096 or start + 2 + count*12 > len(note):
        return None
    values = {}
    for i in range(count):
        pos = start + 2 + i*12
        tag, kind, n = struct.unpack_from('<HHI', note, pos)
        if tag in (0x1002, 0x1005) and kind == 3 and n == 1:
            values[tag], = struct.unpack_from('<H', note, pos+8)
    k = values.get(0x1005, 0)
    # The temperature field may be a retained setting when not in Kelvin mode.
    return k if values.get(0x1002) == 0x0ff0 and 1667 <= k <= 25000 else None


def _fuji_manual_from_jpeg(file):
    with Image.open(file) as jpeg:
        exif = jpeg.getexif()
        return _fuji_manual_from_note(exif.get_ifd(34665).get(37500))


def _fuji_manual_kelvin(raw, path):
    if Path(path).suffix.lower() != '.raf':
        return None
    # Inspect only embedded JPEG metadata, not its RGB pixels. Validate bounds.
    try:
        with open(path, 'rb') as f:
            header = f.read(92)
            if header.startswith(b'FUJIFILMCCD-RAW') and len(header) == 92:
                offset, length = struct.unpack_from('>II', header, 84)
                if 92 <= offset and 2 <= length <= 64*1024*1024 and offset+length <= os.fstat(f.fileno()).st_size:
                    f.seek(offset)
                    data = f.read(length)
                    if data.startswith(b'\xff\xd8'):
                        k = _fuji_manual_from_jpeg(BytesIO(data))
                        if k is not None:
                            return k
    except Exception:
        pass
    try:
        thumb = raw.extract_thumb()
        if thumb.format == rawpy.ThumbFormat.JPEG:
            return _fuji_manual_from_jpeg(BytesIO(thumb.data))
    except Exception:
        pass
    return None


def _dng_values(page, code, count):
    tag = page.tags.get(code)
    if tag is None or tag.count != count:
        return None
    data = np.asarray(tag.value, dtype=np.float64).reshape(-1)
    if int(tag.dtype) in (5, 10):
        if data.size != count*2 or np.any(data[1::2] == 0):
            return None
        data = data[::2] / data[1::2]
    if data.size != count or not np.isfinite(data).all():
        return None
    return data


def _dng_as_shot_xy(path):
    # DNG white balance and profiles are IFD0 metadata, not the preview.
    if Path(path).suffix.lower() != '.dng':
        return None
    try:
        with tifffile.TiffFile(path) as tif:
            page = tif.pages[0]
            xy = _dng_values(page, 50729, 2)
            if xy is not None and _cct_from_xy(xy) is not None:
                return xy
    except Exception:
        pass
    return None


def _as_shot_wb(raw, path):
    """Read capture WB; never substitute a fixed daylight/default Kelvin."""
    k = _fuji_manual_kelvin(raw, path)
    if k is not None:
        return AsShotWB(int(k), 'Fujifilm MakerNote（相機 K 設定）', False)
    xy = _dng_as_shot_xy(path)
    if xy is not None:
        k = _cct_from_xy(xy)
        if k is not None:
            return AsShotWB(int(round(k/10)*10), 'DNG AsShotWhiteXY', True)
    try:
        letters = raw.color_desc.rstrip(b'\0').decode('ascii')
        # Unsupported spectral channels/monochrome must not produce invented K.
        if set(letters) != set('RGB'):
            return None
        gains = np.asarray(raw.camera_whitebalance, dtype=np.float64)
        matrix = np.asarray(raw.rgb_xyz_matrix, dtype=np.float64)
        rows = [letters.index(c) for c in 'RGB']
        if gains.ndim != 1 or matrix.shape != (4, 3) or len(gains) <= max(rows):
            return None
        gains = gains[rows]
        if not np.isfinite(gains).all() or (gains <= 0).any():
            return None
        # LibRaw cam_xyz stores per-channel XYZ-to-camera calibration rows
        # (the same convention as DNG ColorMatrix). White is reciprocal gains.
        xy = _xy_from_neutral(matrix[rows], 1/gains)
        k = _cct_from_xy(xy) if xy is not None else None
        if k is not None:
            return AsShotWB(int(round(k/50)*50), 'LibRaw 拍攝白平衡係數＋相機色彩矩陣', True)
    except Exception:
        pass
    return None



def _kelvin_gains(raw, as_shot, target):
    """Relative-to-capture illuminant adjustment in the camera sensor domain.

    Using the same single calibration matrix for both whites preserves the
    original camera gain ratios at the anchor. It is not an Adobe DCP model.
    Returns a four-channel RawPy user_wb list, or None for an unsupported
    sensor/calibration; the caller must not silently fake a requested Kelvin.
    """
    if as_shot is None or not 1667 <= target <= 25000:
        return None
    try:
        letters = raw.color_desc.rstrip(b'\\0').decode('ascii')
        matrix = np.asarray(raw.rgb_xyz_matrix, dtype=np.float64)
        gains = np.asarray(raw.camera_whitebalance, dtype=np.float64).copy()
        if set(letters) != set('RGB') or len(letters) not in (3, 4) or matrix.shape != (4, 3) or gains.shape != (4,):
            return None
        rows = [letters.index(c) for c in 'RGB']
        cal = matrix[rows]
        if not np.isfinite(cal).all() or np.linalg.cond(cal) > 100:
            return None
        if not np.isfinite(gains[rows]).all() or np.any(gains[rows] <= 0):
            return None
        def response(k):
            x, y = _planckian_xy(k)
            return cal @ np.array([x/y, 1., (1.-x-y)/y])
        base = response(as_shot.kelvin)
        dest = response(target)
        if not np.isfinite([base, dest]).all() or np.any(base <= 1e-6) or np.any(dest <= 1e-6):
            return None
        ratio = dict(zip('RGB', base/dest))
        g = letters.index('G')
        original_green = gains[g]
        for i in range(4):
            c = letters[i] if i < len(letters) else 'G'
            if not np.isfinite(gains[i]) or gains[i] <= 0:
                if c != 'G':
                    return None
                gains[i] = original_green
            gains[i] *= ratio[c]
        gains /= gains[g]
        if not np.isfinite(gains).all() or np.any(gains <= 0) or np.any(gains > 64):
            return None
        return [float(v) for v in gains]
    except (AttributeError, TypeError, ValueError, np.linalg.LinAlgError):
        return None


def _raw_wb_settings(raw, path, options, camera_raw):
    wb = _as_shot_wb(raw, path) if camera_raw else None
    if wb is None:
        return None, None
    # Validate both ends (no fake adjustable K on an invalid matrix).
    adjustable = 1667 <= wb.kelvin <= 25000 and all(
        _kelvin_gains(raw, wb, k) is not None for k in (min(2000, wb.kelvin), max(15000, wb.kelvin)))
    wb = replace(wb, adjustable=adjustable)
    if not options.wb_kelvin or options.wb_kelvin == wb.kelvin:
        return wb, None
    gains = _kelvin_gains(raw, wb, options.wb_kelvin) if adjustable else None
    if gains is None:
        # A copied/stale unsupported edit must not lock the user out of the photo.
        # UI explicitly indicates that the requested target is not applied.
        return replace(wb, adjustable=False), None
    return wb, gains


def as_shot_kelvin(path, options):
    """The Kelvin of a RAW as shot, as its development finds it (`Photo.as_shot_wb`); None where its white balance cannot be
    changed. For an export, which is given the developed pixels only."""
    path = Path(path)
    if path.suffix.lower() not in RAW_EXTS:
        return None
    try:
        with _unpacked_raw(path, options=options) as raw:       # (with the colours it is developed with)
            white = _raw_wb_settings(raw, path, options, True)[0]
    except Exception:                       # noqa: BLE001 - a file that cannot be read is said where it is developed
        return None
    return white.kelvin if white is not None and white.adjustable else None


def kelvin_matrix(from_kelvin, to_kelvin):
    """Linear sRGB matrix of the provisional white-balance change, or None when there is nothing to preview."""
    if from_kelvin == to_kelvin:
        return None
    if not (1667 <= from_kelvin <= 25000 and 1667 <= to_kelvin <= 25000):
        return None
    # Bradford chromatic adaptation, target white -> previous white.
    xyz = np.array([[.4124564, .3575761, .1804375],
                    [.2126729, .7151522, .0721750],
                    [.0193339, .1191920, .9503041]], dtype=np.float64)
    bradford = np.array([[.8951, .2664, -.1614],
                         [-.7502, 1.7135, .0367],
                         [.0389, -.0685, 1.0296]], dtype=np.float64)
    def cone(k):
        x, y = _planckian_xy(k)
        return bradford @ np.array([x/y, 1., (1.-x-y)/y])
    transform = (np.linalg.inv(xyz) @ np.linalg.inv(bradford)
                 @ np.diag(cone(from_kelvin)/cone(to_kelvin)) @ bradford @ xyz)
    return transform.astype(np.float32)


def quick_kelvin_preview(image, from_kelvin, to_kelvin):
    """Approximate a RAW WB change on a small cached display RGB image.

    Only used by the drag preview. Settled previews and exports still use the
    camera-space gains and RAW decoder. Display clipping/tone mapping cannot
    be reversed here, so the result is deliberately provisional.
    """
    small = resize_photo(image, 520)
    transform = kelvin_matrix(from_kelvin, to_kelvin)
    if transform is None:
        return small
    linear = srgb_to_linear(as_float(small))
    return to_u16(linear_to_srgb(linear @ transform.T))


@dataclass
class Photo:
    name: str
    image: np.ndarray
    size: tuple[int, int]
    is_raw: bool
    diagnostics: RawDiagnostics | None = None
    as_shot_wb: AsShotWB | None = None
    # 2.5: the developed frame the preview was reduced from, when the decoder made a larger one anyway (Legacy
    # RAW: LibRaw's half-size frame, 3876 x 2589 for 40 MP). A HiDPI fit view is drawn from it instead of
    # developing the photo a second time at full size. Only with `load_photo(keep_wide=True)`.
    wide: np.ndarray | None = None
    wide_shape: tuple | None = None     # (h, w) of `wide`; stays when the pixels are dropped to save memory
    # 2.8: the settings ask for the AI RAW noise reduction and this (preview) frame was developed without it,
    # because the model is not installed. The window says so and develops the photo again once the model is there.
    ai_missing: bool = False
    # 3.0.1: whose colours a camera without its own has (`cameras.Calibration.note`); 3.2: what is wrong with a TIFF
    # (`tiff_photos.warning`); '' for every other photo.
    camera_note: str = ''
    # 3.1: what a camera's RAW says about the corrections of its lens (`lens_makers.info`), None where it says nothing.
    lens: lens_makers.LensInfo | None = None
    # 3.2: the downloaded colours this photo was developed with (`RawOptions.camera_colours`), '' for the program's own.
    camera_colours: str = ''

# --- 2.8: a mask is put together from components (owner 2026-12-24: "as in Lightroom: I select the person, it is
# not selected well, so I take the brush and remove what I do not want; every mask can be added to and subtracted
# from") -------------------------------------------------------------------------------------------------------
# A LightMask is its own shape (a gradient, an AI selection or, new, brush strokes) and then, in order, its
# `parts`: each a shape of its own that is added to it, subtracted from it or intersected with it.
MASK_SHAPES = ('linear', 'radial', 'brush')
MASK_PART_MODES = ('add', 'subtract', 'intersect')
BRUSH_SIDE = 768                    # px of the long side the strokes of a brush are painted at
BRUSH_STROKES = 400                 # strokes kept in one brush (the oldest are painted first)
_BRUSH_MATTES = OrderedDict()       # (strokes, feather, size) -> painted matte; the last few, and their prefixes
_BRUSH_LOCK = Lock()


def _lay_stroke(matte, stroke, feather, size):
    """`matte` with one more stroke on it: (radius in short sides, erase, ((x, y), ...) in frame fractions)."""
    radius, erase, points = stroke
    width, height = size
    reach = max(.6, radius * min(width, height))
    layer = np.zeros((height, width), np.uint8)
    # 1/16 px positions: a small brush does not snap to the pixel grid.
    spots = np.round(np.asarray(points, np.float64) * (width, height) * 16).astype(np.int32)
    thickness = max(1, round(reach * 2))
    if len(spots) > 1:
        cv2.polylines(layer, [spots.reshape(-1, 1, 2)], False, 255, thickness, cv2.LINE_AA, 4)
    for x, y in (spots[0], spots[-1]):
        cv2.circle(layer, (int(x), int(y)), max(1, round(reach * 16)), 255, -1, cv2.LINE_AA, 4)
    layer = layer.astype(np.float32) / 255.
    sigma = reach * feather * .55
    if sigma >= .3:
        layer = cv2.GaussianBlur(layer, (0, 0), sigma)
    return matte * (1 - layer) if erase else np.maximum(matte, layer)


def brush_matte(strokes, feather, shape):
    """The strokes of a brush as a matte (float32, long side BRUSH_SIDE) for a frame of `shape` (h, w). Kept
    with the strokes it was painted from: one more stroke at the end only lays that stroke on the last one."""
    height, width = shape[:2]
    scale = BRUSH_SIDE / max(height, width)
    size = max(1, round(width * scale)), max(1, round(height * scale))
    key = strokes, round(feather, 4), size
    with _BRUSH_LOCK:
        held = _BRUSH_MATTES.get(key)
        if held is not None:
            _BRUSH_MATTES.move_to_end(key)
            return held
        before = _BRUSH_MATTES.get((strokes[:-1], key[1], size)) if strokes else None
    matte, rest = (before, strokes[-1:]) if before is not None else (np.zeros(size[::-1], np.float32), strokes)
    for stroke in rest:
        matte = _lay_stroke(matte, stroke, key[1], size)
    matte.setflags(write=False)
    with _BRUSH_LOCK:
        _BRUSH_MATTES[key] = matte
        while len(_BRUSH_MATTES) > 10:
            _BRUSH_MATTES.popitem(last=False)
    return matte


def _shape_coverage(kind, start, end, feather, strokes, shape, y, stop, matte, angle=0.):
    """Rows y..stop of one shape's coverage of a frame of `shape`: a gradient, brush strokes, or the AI
    selection `matte` (a PIL image; none yet: nothing is covered). `angle`: degrees an ellipse is turned clockwise."""
    height, width = shape
    if kind == 'brush':
        if not strokes:
            return np.zeros((stop - y, width), dtype=np.float32)
        return scale_map(Image.fromarray(brush_matte(strokes, feather, shape)), shape, y, stop)
    if kind not in MASK_SHAPES:
        if matte is None:
            return np.zeros((stop - y, width), dtype=np.float32)
        return scale_map(matte, shape, y, stop)
    x = (np.arange(width, dtype=np.float32) + .5) / width - start[0]
    yy = ((np.arange(y, stop, dtype=np.float32) + .5) / height - start[1])[:, None]
    dx, dy = end[0] - start[0], end[1] - start[1]
    feather = max(.015, feather)
    if kind == 'radial' and angle:          # (in pixels: a turn in fractions of a frame that is no square would shear it)
        cos, sin = np.float32(math.cos(math.radians(angle))), np.float32(math.sin(math.radians(angle)))
        across, down = x * width, yy * height
        position = np.hypot((across * cos + down * sin) / (max(abs(dx), .013) * width),
                            (down * cos - across * sin) / (max(abs(dy), .013) * height))
        return 1 - smoothstep(1 - feather, 1., position)
    if kind == 'radial':
        position = np.hypot(x / max(abs(dx), .013), yy / max(abs(dy), .013))
        return 1 - smoothstep(1 - feather, 1., position)
    dx, dy = dx * width, dy * height
    position = (x * width * dx + yy * height * dy) / max(dx * dx + dy * dy, 1.)
    return 1 - smoothstep(.5 - feather * .5, .5 + feather * .5, position)


def _soft_matte(matte, feather):
    if matte is None:
        return None
    sigma = max(matte.shape) * feather * .009
    if sigma >= .20:
        matte = cv2.GaussianBlur(matte, (0, 0), sigma)
    return Image.fromarray(matte)


@dataclass(frozen=True)
class MaskPart:
    """One component of a mask after its own shape: added to it, subtracted from it or intersected with it."""
    kind: str
    mode: str = 'add'
    start: tuple[float, float] = (.5, .5)
    end: tuple[float, float] = (.75, .5)
    feather: float = .5
    inverted: bool = False
    strokes: tuple = ()             # a brush: ((radius, erase, ((x, y), ...)), ...)
    angle: float = 0.               # 3.3, 'radial': degrees it is turned clockwise; not written while it is 0

    @property
    def is_ai(self):
        return self.kind in AI_MASK_LABELS

    def coverage(self, shape, y, stop, matte=None):
        mask = _shape_coverage(self.kind, self.start, self.end, self.feather, self.strokes, shape, y, stop, matte, self.angle)
        return 1 - mask if self.inverted else mask


@dataclass(frozen=True)
class LightMask:
    kind: str
    start: tuple[float, float]
    end: tuple[float, float]
    exposure: float = .5
    feather: float = .70
    inverted: bool = False
    contrast: float = 0.
    highlights: float = 0.
    shadows: float = 0.
    saturation: float = 0.
    temperature: float = 0.
    tint: float = 0.
    operation: str = 'none'
    operand: str = ''
    strokes: tuple = ()             # 2.8, kind 'brush': ((radius, erase, ((x, y), ...)), ...)
    parts: tuple[MaskPart, ...] = ()    # 2.8: what is added to, subtracted from or intersected with it, in order
    # 3.3 (mask_grade.py). Not written into a record while they have their defaults (`edit_state._pack_optics`).
    texture: float = 0.
    clarity: float = 0.
    wheels: tuple[GradeWheel, ...] = mask_grade.WHEELS      # shadows, midtones, highlights, all
    # 3.3, the mask page (mask_page.py). Not written into a record either while they have their defaults.
    name: str = ''                  # what the user called it; none: 「遮罩 N」 by its place in the list
    hidden: bool = False            # the eye of the list: it is kept, and does nothing to the photo
    amount: float = 1.              # 總量, 0 to 2: how much of all its adjustments is applied
    whites: float = 0.              # 白色 and 黑色, as the sliders of the whole photo (mask_grade.tone)
    blacks: float = 0.
    flipped: bool = False           # the whole of it turned round, components and all (`inverted` is its own shape's)
    hue: float = 0.                 # 色相: every colour turned round the colour circle, in hundreds of degrees (-1.8 to 1.8)
    angle: float = 0.               # its own ellipse ('radial') turned, in degrees clockwise (-180 to 180)
    number: int = 0                 # 3.3: the number it was made with (mask_numbers.py); 0: its place in the list, as before

    @property
    def is_ai(self):
        return self.kind in AI_MASK_LABELS

    @property
    def active(self):
        return not self.hidden and bool(self.texture or self.clarity or self.lights)

    @property
    def lights(self):
        """Whether it changes light or colour (`_local_grade`), not only detail."""
        return (any(getattr(self, field) for field in MASK_GRADES) or mask_grade.graded(self)
                or mask_grade.toned(self) or bool(self.hue))

    def strength(self, cover):
        """The coverage as the adjustments take it: every one of them is in proportion to it, so 總量 is a factor of it.
        At 100 % it is the coverage itself."""
        return cover if self.amount == 1. else cover * np.float32(self.amount)

    @property
    def ai_kinds(self):
        """The AI selections this mask is made of (its own, its operand's, its parts')."""
        kinds = [self.kind, self.operand if self.operation != 'none' else '', *(part.kind for part in self.parts)]
        return tuple(dict.fromkeys(kind for kind in kinds if kind in AI_MASK_LABELS))

    def prepare_matte(self, matte):
        return _soft_matte(matte, self.feather)

    def matte_inputs(self, mattes):
        """(its own matte, what `coverage` takes as `operand`) from the AI selections of the photo."""
        operand = self.prepare_matte(mattes.get(self.operand)) if self.operation != 'none' else None
        if self.parts:
            operand = operand, tuple(_soft_matte(mattes.get(part.kind), part.feather) if part.is_ai else None
                                     for part in self.parts)
        return self.prepare_matte(mattes.get(self.kind)), operand

    def coverage(self, shape, y=0, stop=None, *, matte=None, operand=None, cols=None):
        """`operand`: the prepared matte of the operand, or (that, the prepared mattes of the parts): the second
        value of `matte_inputs`."""
        if cols is not None:
            return self.coverage(shape, y, stop, matte=matte, operand=operand)[:, cols]
        operand, parts = operand if isinstance(operand, tuple) else (operand, ())
        result = self._coverage(shape, y, stop, matte)
        end = shape[0] if stop is None else stop
        if operand is not None:
            other = scale_map(operand, shape, y, end)
            if self.operation == 'union':
                result = np.maximum(result, other)
            elif self.operation == 'intersection':
                result = np.minimum(result, other)
            elif self.operation == 'subtract':
                result = np.maximum(result - other, 0.)
        for index, part in enumerate(self.parts):
            other = part.coverage(shape, y, end, parts[index] if index < len(parts) else None)
            if part.mode == 'subtract':
                result = result * (1 - other)
            elif part.mode == 'intersect':
                result = np.minimum(result, other)
            else:
                result = np.maximum(result, other)
        return 1 - result if self.flipped else result

    def _coverage(self, shape, y, stop, matte):
        stop = shape[0] if stop is None else stop
        mask = _shape_coverage(self.kind, self.start, self.end, self.feather, self.strokes, shape, y, stop, matte, self.angle)
        return 1 - mask if self.inverted else mask

@dataclass(frozen=True)
class Optics:
    glow: float = 0.
    halation: float = 0.
    radius: float = 0.45
    threshold: float = 0.64
    vignette: float = 0.
    vignette_midpoint: float = .50
    vignette_feather: float = .60
    texture: float = 0.
    clarity: float = 0.
    dehaze: float = 0.
    grain: float = 0.
    grain_size: float = .40
    masks: tuple[LightMask, ...] = ()
    denoise: float = 0.
    bloom: float = 0.
    bloom_threshold: float = .42
    bloom_knee: float = .35
    bloom_radius: float = .45
    relight: float = 0.
    relight_x: float = .38
    relight_y: float = .30
    relight_radius: float = .55
    relight_distance: float = .28
    relight_warmth: float = 0.
    relight_shadows: float = 0.
    studio_lights: tuple[StudioLight, ...] = ()
    light_shafts: LightShafts = LightShafts()
    diffusion_mode: str = 'black_mist'
    diffusion_amount: float = 0.
    diffusion_radius: float = .35
    diffusion_scope: str = ''
    lens: LensBlur = LensBlur()
    # Studio 2.4 Creative Rays (P8 engine). Older catalogs have no 'rays' key and keep it off.
    rays: RaysEdit = RaysEdit()
    # 2.5: how much of what the AI denoise (`denoise`) removed is given back as luminance detail and fine grain
    # (denoise.keep_detail), 0 to 1. A record made before it existed reads as 0 where it used the denoise.
    denoise_detail: float = .5
    # Version of the lamps (`studio_lights`): 1 is the one of 3.0.1 and before (relight.py), 2 has cast shadows and
    # may darken (relight2.py). A record without it is version 1. Neither field is written while it has its default
    # (`edit_state.encode_state`), so the name of every other photo's record stays what it was.
    light_model: int = 1
    light_ambient: float = 0.       # version 2: how far the light the photo was taken in is turned down, 0 to 1
    # Version of glow, halation, bloom and black mist: 1 is the one of 3.0.1 and before, 2 is glow2.py (which also holds the
    # rules by which a photo gets one or the other). Not written while it is 1, for the same reason.
    glow_model: int = 1
    # Whether the AI selections are found before the noise reduction (2) or, in the file, after it as up to 3.1.0 (1):
    # denoise_order.py, with the rules by which a photo gets one or the other. Not written while it is 1.
    denoise_order: int = 1
    # 3.2: another sky (sky.py). Not in a record while there is none.
    sky: SkyEdit = SkyEdit()
    # 3.2: petals, snow, sparks or rain (scene_effects.py). Not in a record while there are none.
    scene_effects: EffectEdit = EffectEdit()
    # 3.2: the coloured ring around the sun, with the filters of colour_mist.py only. Not in a record while it is 0.
    diffusion_ring: float = 0.

    @property
    def active(self):
        return bool(self.glow or self.halation or self.vignette or self.texture or self.clarity
                    or self.dehaze or self.grain or self.denoise or self.bloom or self.relight
                    or self.lens.active or self.diffusion_amount or studio_active(self) or self.rays.active
                    or relight2.active(self) or self.sky.active or self.scene_effects.active
                    or any(mask.active for mask in self.masks))

_SHAFT_SUBJECT = LightMask('subject', (0., 0.), (1., 1.), exposure=0.)


def render_mask_requests(optics, *, include_overlays=False, include_optional=True):
    """Include the subject matte needed for light placement or shaft occlusion."""
    optics = relight2.without_lamps(optics)         # (the matte of version 2 comes with its scene: light_scene.py)
    masks = optics.masks if include_overlays else tuple(mask for mask in optics.masks if mask.active)
    extra = tuple(kind for mask in masks for kind in mask.ai_kinds if kind != mask.kind)
    shafts = optics.light_shafts
    needs_subject = (studio_needs_subject(optics) or (shafts.active and not shafts.procedural)
                     or (include_optional and shaft_uses_subject(shafts)))
    if needs_subject:
        extra += ('subject',)
    if optics.diffusion_amount and optics.diffusion_scope in AI_MASK_LABELS:
        extra += (optics.diffusion_scope,)
    existing = {mask.kind for mask in masks}
    masks += tuple(LightMask(kind, (0., 0.), (1., 1.), exposure=0.)
                   for kind in dict.fromkeys(extra) if kind not in existing)
    return masks


def resolve_render_mattes(image, optics, cache=None, *, include_overlays=False, require_active=False,
                          gpu=True, progress=None):
    optics = relight2.without_lamps(optics)
    requests = render_mask_requests(optics, include_overlays=include_overlays, include_optional=False)
    mattes = resolve_ai_mattes(image, requests, cache, gpu=gpu, progress=progress, require_active=require_active)
    if studio_needs_subject(optics) and 'subject' not in mattes:
        # (a mask without its selection is left out; a light that lies on the subject has no meaning without it)
        raise ValueError(mattes.get('_failed', {}).get('subject', '主體選取失敗'))
    if shaft_uses_subject(optics.light_shafts) and 'subject' not in mattes:
        if progress:
            progress('建立光束主體保護遮罩…')
        try:
            mattes.update(resolve_ai_mattes(image, (_SHAFT_SUBJECT,), cache, gpu=gpu))
            if 'subject' not in mattes:
                raise ValueError(mattes.get('_failed', {}).get('subject', '主體選取失敗'))
        except Exception as error:
            _LOG.warning('Optional subject holdout for light shafts unavailable: %s', error)
            if progress:
                progress('主體保護無法使用。光束沿用手動遮擋。')
    return mattes


def without_depth_light(optics):
    """The edit without the lighting that cannot be computed without a depth map (no depth model on this computer,
    or it cannot run): what the drag preview already left out while no depth was at hand."""
    shafts = optics.light_shafts
    return replace(optics, relight=0.,
                   studio_lights=tuple(light for light in optics.studio_lights if not light.needs_depth),
                   light_shafts=LightShafts() if shafts.active and not shafts.procedural else shafts)


def resolve_render_depth(image, optics, cache=None, *, gpu=True, progress=None):
    optics = relight2.without_lamps(optics)         # (those of version 2 have their own: light_scene.py)
    required = bool(optics.relight or studio_needs_depth(optics))
    if not required and not shaft_uses_depth(optics.light_shafts):
        return None, None
    if not required and not depth_ready():
        if progress:
            progress('請安裝深度模型以使用光束深度遮擋。')
        return None, None
    if progress and (cache is None or '_depth_result' not in cache):
        progress('估計場景深度 · Depth Anything V2 Small')
    try:
        depth, provider = depth_map(image, gpu=gpu, cache=cache)
    except Exception as error:
        if required:
            raise
        _LOG.warning('Optional depth for light shafts unavailable: %s', error)
        if progress:
            progress('深度遮擋無法使用。光束沿用手動遮擋。')
        return None, None
    if progress:
        progress(f'光束深度 · {provider}' if not required else f'AI 打光 · {provider}')
    return depth, provider


def _orientation(image, tag):
    if tag in (2, 5, 7):
        image = image[:, ::-1]
    if tag == 3:
        image = image[::-1, ::-1]
    if tag == 4:
        image = image[::-1, :]
    if tag in (5, 8):
        image = np.rot90(image)
    if tag in (6, 7):
        image = np.rot90(image, 3)
    return np.ascontiguousarray(image)

def _curve(data, x):
    if data[:4] == b'curv':
        count, = struct.unpack_from('>I', data, 8)
        if count == 0:
            return x
        if count == 1:
            gamma, = struct.unpack_from('>H', data, 12)
            return x ** (gamma / 256)
        values = np.frombuffer(data, dtype='>u2', count=count, offset=12) / 65535
        return np.interp(x, np.linspace(0, 1, count), values)
    if data[:4] != b'para':
        raise ValueError('未知的 ICC 色調曲線。')
    kind, = struct.unpack_from('>H', data, 8)
    if kind > 4:
        raise ValueError('未知的 ICC 參數曲線。')
    count = (1, 3, 4, 5, 7)[kind]
    p = struct.unpack_from(f'>{count}i', data, 12)
    p = [a / 65536 for a in p]
    if kind == 0:
        return x ** p[0]
    g, a, b = p[:3]
    high = np.maximum(a * x + b, 0) ** g
    if kind < 3:
        c = p[3] if kind == 2 else 0.
        return np.where(x >= -b / a, high + c, c)
    c, d = p[3:5]
    e, f = p[5:] if kind == 4 else (0., 0.)
    return np.where(x >= d, high + e, c * x + f)

def _matrix_icc(image, profile):
    try:
        n, = struct.unpack_from('>I', profile, 128)
        if n > 1000 or profile[16:20] != b'RGB ' or profile[20:24] != b'XYZ ':
            raise ValueError('ICC 非矩陣型 RGB。')
        tags = {}
        for i in range(n):
            key, offset, size = struct.unpack_from('>4s2I', profile, 132 + i * 12)
            tags[key] = profile[offset:offset + size]
        xyz = np.array([struct.unpack_from('>3i', tags[ch + b'XYZ'], 8)
                        for ch in (b'r', b'g', b'b')], dtype=np.float32) / 65536
        trcs = [tags[ch + b'TRC'] for ch in (b'r', b'g', b'b')]
        handles = [_curve(data, np.linspace(0, 1, 65536, dtype=np.float32)).astype(np.float32)
                   for data in trcs]
        if np.any(~np.isfinite(handles)):
            raise ValueError('ICC 曲線資料無效。')
    except (ValueError, KeyError, ZeroDivisionError, struct.error) as exc:
        raise ValueError('這張高位元照片的 ICC 需先在原編輯器轉成 sRGB、Adobe RGB 或 Display P3。') from exc
    matrix = (XYZ_D50_TO_SRGB @ xyz.T).T
    out = np.empty_like(image)
    for y in range(0, len(image), 128):
        stripe = image[y:y + 128]
        linear = np.stack([handles[i][stripe[..., i]] for i in range(3)], axis=-1)
        out[y:y + 128] = to_u16(linear_to_srgb(linear @ matrix))
    return out

def _real_icc(profile):
    """The profile when it is one at all. A photo with junk where its profile should be used to be refused
    ("cannot open profile from string"); like other editors, it is taken as sRGB."""
    return profile if profile and len(profile) > 132 and profile[36:40] == b'acsp' else None


def _gray_icc(image, profile):
    """A gray photo in the profile of a gray space (Gray Gamma 2.2, Dot Gain 20 %): its curve, to sRGB."""
    try:
        count, = struct.unpack_from('>I', profile, 128)
        entries = (struct.unpack_from('>4s2I', profile, 132 + i * 12) for i in range(min(count, 1000)))
        data = next(profile[offset:offset + size] for key, offset, size in entries if key == b'kTRC')
        curve = _curve(data, np.linspace(0, 1, 65536, dtype=np.float32)).astype(np.float32)
        if not np.isfinite(curve).all():
            raise ValueError('ICC 曲線資料無效。')
    except (ValueError, StopIteration, ZeroDivisionError, struct.error):
        return image                                # without a readable curve: as if it had no profile
    return to_u16(linear_to_srgb(curve))[image]


def _rgb16(array, profile=None):
    profile = _real_icc(profile)
    if array.ndim == 2:
        array = np.repeat(array[..., None], 3, axis=-1)
    elif array.ndim == 3 and array.shape[2] in (1, 2):
        array = np.repeat(array[..., :1], 3, axis=-1)
    if array.ndim != 3 or array.shape[2] not in (3, 4):
        raise ValueError('請選擇 RGB 或灰階照片。')
    array = array[..., :3]
    if array.dtype.kind == 'u' and array.dtype.itemsize == 2:
        array = np.ascontiguousarray(array, dtype=np.uint16)
    else:
        array = to_u16(as_float(array))
    if profile and profile[16:20] == b'GRAY':
        return _gray_icc(array, profile)
    if profile and profile[128:] != SRGB_TAGS:
        return _matrix_icc(array, profile)
    return array

def _read_tiff(path):
    with tifffile.TiffFile(path) as tif:
        page = tif.pages[0]
        if page.photometric not in (0, 1, 2):
            return _read_pillow(path)
        icc = page.tags.get(34675)
        orientation = page.tags.get(274)
        values = page.asarray()
        if page.planarconfig == 2:
            values = np.moveaxis(values, 0, -1)
        if page.photometric == 0:
            values = np.iinfo(values.dtype).max - values if values.dtype.kind == 'u' else 1 - values
        try:
            values = _rgb16(values, icc.value if icc else None)
        except ValueError:
            if values.dtype != np.uint8 or icc is None:
                raise
            return _read_pillow(path)       # 8 bits: the colour engine takes any profile (scanners, table profiles)
        return _orientation(values, orientation.value if orientation else 1)

def _read_any_tiff(path):
    """`_read_tiff`, and 3.2 where it gives up: the kinds of Photoshop that it does not know (tiff_photos.py)."""
    try:
        try:
            return _read_tiff(path)
        except (OSError, ValueError, TypeError):
            with tifffile.TiffFile(path) as tif:
                page = tif.pages[0]
                icc, orientation = page.tags.get(34675), page.tags.get(274)
                image = tiff_photos.read(page, icc.value if icc else None)
                if image is None:
                    raise
                return _orientation(image, orientation.value if orientation else 1)
    except RuntimeError as error:           # (what the unpackers raise; `load_photo` says a sentence for a file that is damaged)
        raise OSError(str(error)) from error

def _read_png16(path, pil):
    # OpenCV's decoder (2.8.1): the former one, in Python, took 55 s for a 24 MP file (this application's own PNG
    # export), and the window hardly moved meanwhile. The samples are the same; a damaged file gives None.
    values = cv2.imdecode(np.fromfile(path, np.uint8), cv2.IMREAD_UNCHANGED)
    if values is None or values.dtype != np.uint16:
        raise OSError('damaged or incomplete PNG data')
    if values.ndim == 3:
        values = values[..., 2::-1]                 # BGR(A) to RGB
    return _orientation(_rgb16(values, pil.info.get('icc_profile')), pil.getexif().get(274, 1))

def _to_srgb(image, icc):
    """A PIL image through its profile to sRGB; the image as it is when it has no profile that can be used."""
    icc = _real_icc(icc)
    if icc is None:
        return image
    for candidate in (lambda: image, lambda: image.convert('RGB')):
        try:
            return ImageCms.profileToProfile(candidate(), ImageCms.ImageCmsProfile(BytesIO(icc)), SRGB_PROFILE,
                                             outputMode='RGB')
        except (ImageCms.PyCMSError, OSError, ValueError):
            continue
    return image


def _read_pillow(path):
    with Image.open(path) as pil:
        if pil.format == 'PNG':
            with path.open('rb') as file:
                header = file.read(26)
            if len(header) > 24 and header[24] == 16:
                return _read_png16(path, pil)
        icc = pil.info.get('icc_profile')
        image = ImageOps.exif_transpose(pil)
        if image.mode == 'I;16':
            return _rgb16(np.asarray(image), icc)
        image = _to_srgb(image, icc)
        return np.ascontiguousarray(np.asarray(image.convert('RGB')).astype(np.uint16) * 257)

def _read_heif(path):
    import pillow_heif
    # Decode the primary image using its HEIF container transformations.
    # libheif/pillow-heif expands 10/12-bit samples to uint16. Never infer
    # normalization from image.max(): a dark photo can have a low maximum.
    with Path(path).open('rb') as source:
        image = pillow_heif.open_heif(source, convert_hdr_to_8bit=False,
                                     hdr_to_16bit=True)
        info = image.info
        data = np.asarray(image)
        if info.get('bit_depth', 8) > 8 and data.dtype != np.uint16:
            raise ValueError('HEIF 高位元解碼未保留 16-bit 像素，已停止匯入。')
        if Path(path).suffix.lower() == '.hif':
            # FUJIFILM HIF is rendered SDR sRGB. Do not silently interpret
            # unrelated PQ/HLG HIF files as ordinary sRGB.
            nclx = info.get('nclx_profile') or {}
            if nclx.get('transfer_characteristics') in (16, 18):
                raise ValueError('此 HIF 使用 PQ/HLG HDR；目前只支援 SDR HIF。')
            if not info.get('icc_profile') and nclx.get('color_primaries') not in (None, 1, 2):
                raise ValueError('此 HIF 使用非 sRGB 色域且沒有 ICC，暫不支援。')
        # The decoded pixels already include HEIF irot/imir; do not apply
        # EXIF orientation a second time. Preserve the existing ICC pipeline.
        return owned_rgb16(_rgb16(data, info.get('icc_profile')))

def resize_photo(image, max_side):
    h, w = image.shape[:2]
    if max(w, h) <= max_side:
        return image
    scale = max_side / max(w, h)
    return cv2.resize(image, (max(1, round(w * scale)), max(1, round(h * scale))),
                      interpolation=cv2.INTER_AREA)

def open_file_releases_gil():
    """Whether RawPy.open_file lets other threads run Python while LibRaw parses the file.

    LibRaw reads a few MB of a camera file in small pieces while it opens it (about 600 reads and 900 seeks for
    an X-T5 RAF), which takes from a quarter to several seconds on a cold external disk. RawPy 0.28 releases
    Python's lock around that call on Windows only; on macOS the interface thread could not run any Python until
    the file was open, so browsing a folder froze the window once per photo (owner's log of 2026-12-22). The
    macOS build of 2.5 patches RawPy (scripts/patches/rawpy-0.28.0-open-file-nogil.patch) and marks itself.
    TONERELAY_RAW_OPEN=path / buffer overrides the choice (tests, rollback)."""
    choice = os.environ.get('TONERELAY_RAW_OPEN', '').strip().lower()
    if choice in ('path', 'buffer'):
        return choice == 'path'
    return os.name == 'nt' or bool(getattr(getattr(rawpy, '_rawpy', None), 'TONERELAY_OPEN_FILE_NOGIL', False))


class _HeldRaw(CameraRaw):
    """A RAW opened from memory that keeps its bytes for as long as it lives.

    RawPy drops its own reference to the buffer after unpack(), but LibRaw still reads the buffer later
    (extract_thumb after a develop, for example); holding it here keeps that memory valid."""


class _Bytes:
    def __init__(self, data):
        self.data = data

    def read(self):
        return self.data          # the same object: no second copy of the file


def _open_raw_buffer(name):
    with open(name, 'rb') as file:
        return _open_raw_bytes(file.read())        # Python releases its lock while the disk is read


def _open_raw_bytes(data):
    raw = _HeldRaw()
    raw.tonerelay_bytes = data
    raw.open_buffer(_Bytes(data))  # LibRaw parses the memory copy without Python's lock
    raw.set_unpack_params(shot_select=0)
    return raw


def _open_raw_path(name):
    raw = CameraRaw()
    raw.open_file(name)
    raw.set_unpack_params(shot_select=0)        # (what rawpy.imread does)
    return raw


def open_raw(path):
    """The file as a `cameras.CameraRaw`: a RawPy, with LibRaw's own values until `calibrated(path)` is called."""
    name = str(path)
    if (os.name == 'nt' and not name.isascii()) or not open_file_releases_gil():
        return _open_raw_buffer(name)
    return _open_raw_path(name)


def _unpacked_raw(path, photo=None, options=None):
    """The file open, unpacked and with its camera's values. `photo`: what it is a temporary copy of. `options`: its RawOptions,
    which say whose colours it has (`camera_updates.for_photo`).

    A file LibRaw refuses in a packing it does not know (3.0.1: Sony Compressed HQ, Nikon HE and HE*) goes through
    `raw_unpack`; where that cannot unpack it either, LibRaw's refusal stands. No other file comes near it. Its
    decoders are not released ones, so such a picture is always compared with the camera's JPEG (`_check_unpacked`)."""
    began = perf_counter()
    try:
        raw = _unpack(open_raw(path))
        helped = False
    except (rawpy.LibRawFileUnsupportedError, rawpy.LibRawDataError):
        data = raw_unpack.uncompressed(path)
        if data is None:
            raise
        raw = _unpack(_open_raw_bytes(data))
        helped = True
    note_time('unpack', perf_counter() - began)
    return raw.calibrated(photo or path, unsure=helped, given=camera_updates.for_photo(photo or path, options))


def _unpack(raw):
    try:
        raw.unpack()
    except BaseException:
        raw.close()
        raise
    return raw


RAF_MAGIC = b'FUJIFILMCCD-RAW '


def raf_preview_jpeg(path):
    """The full-size camera JPEG of a FUJIFILM RAF, read from the file header without LibRaw, or None.

    The RAF header stores that JPEG's offset and length (big-endian, at 0x54 and 0x58); it is the same byte
    string LibRaw's extract_thumb returns for these files. Two plain reads instead of LibRaw parsing the whole
    header: no lock held, and a fraction of the reads on a slow disk."""
    try:
        with open(path, 'rb') as file:
            header = file.read(0x5c)
            if len(header) < 0x5c or not header.startswith(RAF_MAGIC):
                return None
            offset, length = struct.unpack('>II', header[0x54:0x5c])
            size = os.fstat(file.fileno()).st_size
            if offset < 0x5c or length < 4 or offset + length > size:
                return None
            file.seek(offset)
            data = file.read(length)
    except OSError:
        return None
    return data if len(data) == length and data[:2] == b'\xff\xd8' else None


def _raw_preview_image(path, *, jpeg_only=False):
    """The camera's embedded preview as a PIL image (RAF: straight from the header; others: LibRaw).
    None for a bitmap preview when jpeg_only."""
    if Path(path).suffix.lower() == '.raf':
        data = raf_preview_jpeg(path)
        if data is not None:
            return Image.open(BytesIO(data))
    try:
        with open_raw(path) as raw:
            thumb = raw.extract_thumb()
            if thumb.format == rawpy.ThumbFormat.JPEG:
                return Image.open(BytesIO(thumb.data))       # bytes: a copy
            return None if jpeg_only else Image.fromarray(thumb.data)   # converted while LibRaw is still open
    except rawpy.LibRawError:
        # A file LibRaw does not open at all (a camera or a packing newer than it): the JPEG is there all the same.
        data = raw_container.embedded_jpeg(path)
        if data is None:
            raise
        image = Image.open(BytesIO(data))
        exif = image.getexif()
        # Which way up is in the file's own directory, not in the JPEG: LibRaw adds it to what it extracts.
        exif.setdefault(raw_container.ORIENTATION, raw_container.orientation(path))
        return image


def _heif_thumbnail(path, side):
    """A HEIF's own stored thumbnail (iPhone, many cameras) instead of decoding the full frame.
    None when the file has none that decodes, is smaller than the request, or disagrees in orientation."""
    import pillow_heif
    from .heif_thumb import jpeg_thumbnail
    with Path(path).open('rb') as source:
        heif = pillow_heif.open_heif(source, convert_hdr_to_8bit=True)
        primary = heif[0]
        sizes = list(primary.info.get('thumbnails') or [])
        w, h = primary.size
        # Camera HIF (Sony, FUJIFILM, Canon): an embedded JPEG preview, ~10 ms instead of a full HEVC decode.
        jpeg = jpeg_thumbnail(path, (w, h))
        icc = primary.info.get('icc_profile')
        if jpeg is not None and max(jpeg.size) >= min(side, 150):
            jpeg.thumbnail((side, side), Image.Resampling.LANCZOS)
            return np.asarray(_to_srgb(jpeg, icc).convert('RGB')).astype(np.uint16) * 257
        for index in sorted(range(len(sizes)), key=lambda i: sizes[i]):
            if sizes[index] < side:
                continue
            try:
                image = primary.get_thumbnail(index).to_pillow()
            except (ValueError, RuntimeError, IndexError, OSError):
                continue
            tw, th = image.size
            if (tw >= th) != (w >= h) and abs(tw - th) > 2:
                continue      # transformations not applied to this thumbnail: use the full frame
            image = image.convert('RGB')
            image.thumbnail((side, side), Image.Resampling.LANCZOS)
            return np.asarray(_to_srgb(image, icc).convert('RGB')).astype(np.uint16) * 257
    return None


def quick_preview(path, side=1600):
    """Studio 2.4 beta.2: an instant look at a photo while the real decode runs.

    The camera's embedded JPEG (RAW) or a reduced JPEG decode, as uint8 sRGB, or None when no cheap
    preview exists (HEIF, TIFF, PNG: their full decode is already short). Display only; never edited."""
    path = Path(file_of(path))
    suffix = path.suffix.lower()
    try:
        if suffix in RAW_EXTS:
            image = _raw_preview_image(path, jpeg_only=True)
            if image is None:
                return None
        elif suffix in ('.jpg', '.jpeg'):
            image = Image.open(path)
        else:
            return None
        with image:
            image.draft('RGB', (side, side))
            oriented = ImageOps.exif_transpose(image)
            oriented.thumbnail((side, side), Image.Resampling.BILINEAR)
            return np.ascontiguousarray(np.asarray(_small_srgb(oriented)))
    except (OSError, ValueError, TypeError, rawpy.LibRawError):
        return None


def _small_srgb(image):
    """A thumbnail in sRGB: through its profile, as the photo itself is shown (Adobe RGB and Display P3 were pale)."""
    return _to_srgb(image, image.info.get('icc_profile')).convert('RGB')


def thumbnail_photo(path, side=112):
    path = Path(file_of(path))
    if path.suffix.lower() in HEIF_EXTS:
        try:
            image = _heif_thumbnail(path, side)
        except Exception:     # noqa: BLE001 - any container problem falls back to the verified decoder
            image = None
        return image if image is not None else load_photo(path, side).image
    try:
        if path.suffix.lower() in RAW_EXTS:
            image = _raw_preview_image(path)
        else:
            image = Image.open(path)
        with image:
            if image.format == 'TIFF' and image.tag_v2.get(284) == 2 or image.mode.startswith(('I', 'F')):
                # Separate planes, 16-bit gray and float: Pillow reads the first wrongly and clips the others to white.
                return load_photo(path, side).image
            image.draft('RGB', (side*2, side*2))
            oriented = ImageOps.exif_transpose(image)
            oriented.thumbnail((side, side), Image.Resampling.LANCZOS)
            return np.asarray(_small_srgb(oriented)).astype(np.uint16)*257
    except (OSError, ValueError, TypeError, rawpy.LibRawError):
        return load_photo(path, side).image

def _develop(raw, preview_side, camera_raw, baseline_ev=None, *, wb_gains=None, colour_noise=.25, luma_noise=0.,
             hot_pixels=.25, sharpen=.4, look='standard', false_colour=.5, lens_correction='embedded',
             ai_denoise=0., adaptive=1., lens_known=lens_checked.NOW, lens_profile='', lens_numbers='', lens_settled=False,
             lens_source=None, progress=None):
    """`lens_source`: the RAW file whose own lens tables the develop uses (`lens_correction`), or None for none; it
    also names the photo in the cache of the AI noise reduction. A DNG's own are other ones and not used (`lens_sources`)."""
    sizes = raw.sizes
    w, h = sizes.width, sizes.height
    if sizes.flip in (5, 6):
        w, h = h, w
    if camera_raw:
        if ai_denoise > 0 and not raw_denoise.available():
            # As with an engine that is not there: the photo stays usable, but no export goes out without it.
            if not preview_side:
                raise raw_denoise.ModelMissing(raw_denoise.MISSING)
            ai_denoise = 0.
            raw_denoise.note_skipped()          # (`Photo.ai_missing`: the window says so and develops again later)
        ai_key = (raw_denoise.names(lens_source, raw, half=bool(preview_side), hot_pixels=round(float(hot_pixels), 4),
                                    gains=None if wb_gains is None else [round(float(v), 6) for v in wb_gains],
                                    passes=0 if preview_side else xtrans_passes(), clean=raw_clean.enabled(),
                                    # (only where there is one, so that every other photo keeps its results)
                                    **({'camera': has.values} if (has := getattr(raw, 'calibration', None)) and has.replaces else {}))
                  if ai_denoise > 0 and lens_source else None)
        image = develop_camera_raw(raw, bool(preview_side), baseline_ev, wb_gains=wb_gains, colour_noise=colour_noise,
                                   luma_noise=luma_noise, hot_pixels=hot_pixels, sharpen=sharpen, look=look,
                                   false_colour=false_colour, ai_denoise=ai_denoise, ai_key=ai_key, progress=progress,
                                   adaptive=adaptive,
                                   lens=lens_sources.look(lens_source, lens_sources.Asked(
                                       lens_correction, lens_known, lens_profile, lens_numbers, lens_settled))[0] if lens_source else None,
                                   # what the file says its data lie below the camera's rendering (the scene looks)
                                   exposure=raw_exposure.lift(lens_source) if lens_source and look in SCENE_LOOKS else None)
    else:
        # A rendered linear DNG already contains its intended tone.
        with deterministic(raw, half_size=bool(preview_side)):   # RAW Lab K1: X-Trans OpenMP race
            image = raw.postprocess(use_camera_wb=True, no_auto_bright=True,
                                    highlight_mode=rawpy.HighlightMode.Blend,
                                    output_bps=16, half_size=bool(preview_side),
                                    gamma=(2.4, 12.92), output_color=rawpy.ColorSpace.sRGB,
                                    **demosaic_options(raw, half_size=bool(preview_side)))
        image = owned_rgb16(three_channels(image) if image.shape[2] == 1 else image, force=True)
    return image, (w, h) if preview_side else (image.shape[1], image.shape[0])


def _dng_baseline_ev(path):
    try:
        with tifffile.TiffFile(path) as tif:
            pages = [tif.pages[0]]
            while pages:
                page = pages.pop()
                tag = page.tags.get(50730)
                if tag is not None:
                    numerator, denominator = tag.value
                    return numerator / denominator if denominator else None
                if page.pages is not None:
                    pages.extend(page.pages)
    except (OSError, ValueError, TypeError, IndexError):
        return None
    return None


def _develop_selected(raw, path, preview_side, camera_raw, baseline_ev, options, negative, progress, *,
                      decode_path=None, wb_gains=None):
    if options.engine != 'legacy':
        reference = _embedded_preview(raw) if camera_raw and negative.mode == 'off' else None
        try:
            scene = develop_scene(raw, path, options, preview_side, progress=progress, linear_dng=not camera_raw, wb_gains=wb_gains)
        except (UnsupportedSensor, rawpy.LibRawError) as error:
            diagnostic = RawDiagnostics(sensor_info(raw, path, linear_dng=not camera_raw), 'Legacy', fallback=str(error))
        else:
            sensor = scene.diagnostics.sensor
            size = sensor.size[::-1] if sensor.orientation & 4 else sensor.size
            if not preview_side:
                size = scene.rgb.shape[:2][::-1]
            image = (display_rgb(scene, options.shadows, reference=reference, baseline_ev=baseline_ev)
                     if negative.mode == 'off' else
                     invert_negative(scene.rgb, negative, linear=True, progress=progress))
            return image, size, camera_raw, scene.diagnostics
    else:
        diagnostic = None
    if progress:
        progress('Legacy RAW 顯影', 0, 0)
    detail = {name: getattr(options, name) for name in (*DETAIL_FIELDS, *LOOK_FIELDS, *LENS_FIELDS)}
    if negative.mode != 'off' and detail['look'] in (*SCENE_LOOKS, 'adaptive'):
        # These looks render a scene. A film negative is none, and its conversion was set up on
        # the frame the 'standard' look gives: it keeps that.
        detail['look'] = 'standard'
    if diagnostic is not None:
        with _unpacked_raw(decode_path or path, path, options) as fallback:
            image, size = _develop(fallback, preview_side, camera_raw, baseline_ev, wb_gains=wb_gains,
                                   lens_source=path, progress=progress, **detail)
    else:
        image, size = _develop(raw, preview_side, camera_raw, baseline_ev, wb_gains=wb_gains,
                               lens_source=path, progress=progress, **detail)
    if negative.mode != 'off' and preview_side:
        image = resize_photo(image, preview_side)
    return invert_negative(image, negative, progress=progress), size, camera_raw, diagnostic


def _read_raw(path, preview_side, options, negative, progress, native_cancel=None):
    if options.engine != 'native_f':
        return _read_studio_raw(path, preview_side, options, negative, progress)
    from .native_f import NativeUnavailable, develop
    try:
        return develop(path, preview_side, options, negative, progress, native_cancel)
    except NativeUnavailable as exc:
        # Preserve the ability to reopen the photo and select a supported engine.
        # Never publish an FP32 or Legacy export under a Native edit.
        reason = f'Native F 未套用：{exc}。請改用 FP32 或 Legacy。'
        if not preview_side:
            raise ValueError(reason) from exc
    if progress:
        progress(reason, 0, 0)
    image, size, camera, diag, wb = _read_studio_raw(
        path, preview_side, replace(options, engine='fp32'), negative, progress)
    if diag is not None:
        diag = replace(diag, method=diag.method + ' · Native F 未套用',
                       fallback=' '.join(s for s in (reason, diag.fallback) if s))
    return image, size, camera, diag, wb


def _read_studio_raw(path, preview_side, options, negative, progress):
    is_dng = path.suffix.lower() == '.dng'
    if is_dng:
        with tifffile.TiffFile(path) as tif:
            root = tif.pages[0]
            camera = root.tags.get(50708)
            if camera is not None and camera.value in LINEAR_DNG_MODELS and root.pages is not None:
                for page in root.pages:
                    if page.photometric == 34892 and len(page.shape) == 3 and page.shape[-1] == 3:
                        linear = page.asarray()
                        if linear.dtype == np.uint16:
                            h, w = linear.shape[:2]
                            if preview_side is not None:
                                linear = resize_photo(linear, preview_side)
                            image = (to_u16(linear_to_srgb(as_float(linear))) if negative.mode == 'off'
                                     else invert_negative(linear, negative, linear=True, progress=progress))
                            return image, (w, h), False, None, None
    baseline_ev = _dng_baseline_ev(path) if is_dng else None
    # Decoder failures surface here, before optional white balance probes.
    with _unpacked_raw(path, options=options) as raw:
        pattern = raw.raw_pattern if is_dng else None
        if pattern is None or pattern.shape != (6, 6) or np.any(pattern):
            camera_raw = not is_dng or pattern is not None or cameras.one_colour(raw)
            wb, gains = _raw_wb_settings(raw, path, options, camera_raw)
            return (*_develop_selected(raw, path, preview_side, camera_raw, baseline_ev, options, negative, progress, wb_gains=gains), wb)
    # LibRaw can replace a valid DNG X-Trans pattern with an empty RAF pattern
    # when the DNG carries Fujifilm's Make. Process a temporary copy as generic DNG.
    with tempfile.TemporaryDirectory(prefix='tonerelay-dng-') as folder:
        copy = Path(folder) / 'preview.dng'
        shutil.copyfile(path, copy)
        with tifffile.TiffFile(copy, mode='r+b') as tif:
            make = tif.pages[0].tags.get(271)
            if make is None or 'FUJI' not in make.value.upper():
                raise ValueError('這張 DNG 的 X-Trans 排列資料無法解碼。')
            make.overwrite('Huewright DNG', erase=False)
        with _unpacked_raw(copy, path, options) as raw:
            if raw.raw_pattern is not None and not np.any(raw.raw_pattern):
                raise ValueError('這張 DNG 的 X-Trans 排列資料無法解碼。')
            wb, gains = _raw_wb_settings(raw, path, options, True)
            return (*_develop_selected(raw, path, preview_side, True, baseline_ev, options, negative, progress,
                                       decode_path=copy, wb_gains=gains), wb)

WIDE_MIN = 1.25         # a frame this much larger than the preview is worth keeping beside it


# What the decoders raise for a file they cannot read (a cancelled load and a fault of ours pass through).
_UNREADABLE = (OSError, ValueError, EOFError, SyntaxError, IndexError, KeyError, struct.error, rawpy.LibRawError,
               Image.DecompressionBombError, MemoryError)


def load_photo(path, preview_side=None, **options):
    """The photo, developed; `_load_photo` has the options. A file that cannot be read says why in a sentence for the
    user (failures.unreadable) in place of its decoder's words. (3.2: also for a virtual copy, whose file is its photo's.)"""
    path = file_of(path)
    try:
        return _load_photo(path, preview_side, **options)
    except _UNREADABLE as error:
        if isinstance(error, rawpy.LibRawError) and not isinstance(error, rawpy.LibRawUnsufficientMemoryError):
            reason = undecodable(path)
            if reason:
                raise UnsupportedRaw(reason) from error
        reason = unreadable(path, error)
        if reason == str(error):
            raise
        raise UnreadablePhoto(reason) from error


def _check_whole(path):
    """Refuse a RAW file built like a TIFF whose own tables name image data beyond its end: a copy or download that
    was not finished. LibRaw goes on with what it finds: a truncated Sony ARW opened black, or as noise in which
    every site was a hot pixel, and the repair of those took all the memory (5 GB) until the system ended the
    program.

    TIFF itself only (3.0.1). A Panasonic RW2 is built like one under a number of its own, and writes -1 where a TIFF
    has the place of its data: 3.0.0 refused the files of the S1, S1H, S1R, S5, G9, LX3, FZ28, FX150 and of the Leica
    D-LUX 4 as cut short."""
    try:
        size = path.stat().st_size
        with path.open('rb') as file:
            if file.read(4) not in (b'II*\0', b'MM\0*'):
                return
        with tifffile.TiffFile(path) as file:
            starts = [offset for page in file.pages for part in (page, *(page.pages or ()))
                      for offset, length in zip(part.dataoffsets, part.databytecounts) if length]
    except Exception:           # noqa: BLE001 - not built like a TIFF, or unusual: LibRaw decides
        return
    if any(start >= size for start in starts):
        raise OSError('the file ends before its image data')


def _check_unpacked(path, image, used):
    """Refuse the picture of a camera nothing is known about when the camera's JPEG plainly shows something else:
    noise or a slanted picture is no answer to a photographer. What cannot be told passes."""
    try:
        jpeg = _raw_preview_image(path, jpeg_only=True)
        if jpeg is None:
            return
        with jpeg:
            jpeg.draft('RGB', (800, 800))
            shown = ImageOps.exif_transpose(jpeg).convert('RGB')
            shown.thumbnail((800, 800), Image.Resampling.BOX)
            shown = np.asarray(shown)
    except (OSError, ValueError, TypeError, SyntaxError, rawpy.LibRawError):
        return
    small = resize_photo(image, 1600)
    found = cameras.agreement(small, shown)
    _LOG.info('%s %s is not in the camera data; its picture agrees with the camera\'s JPEG by %s', used.make, used.model,
              'an unknown amount' if found is None else f'{found:.2f}')
    reason = undecodable(path, mismatch=True) if found is not None and found < cameras.AGREE else ''
    if reason:
        raise UnsupportedRaw(reason)


def _load_photo(path, preview_side=None, *, raw_options=LEGACY, negative=Negative(), progress=None, native_cancel=None,
                keep_wide=False):
    path = Path(path)
    suffix = path.suffix.lower()
    if suffix not in PHOTO_EXTS:
        raise ValueError(f'暫不支援 {suffix or "未提供副檔名"}。')
    is_raw = suffix in RAW_EXTS
    diagnostics = None
    wb = None
    ai_missing = False
    used = cameras.Calibration()
    if is_raw:
        _check_whole(path)
        raw_denoise.take_skipped()
        cameras.take_used()
        image, source_size, is_raw, diagnostics, wb = _read_raw(path, preview_side, raw_options, negative, progress, native_cancel)
        ai_missing = raw_denoise.take_skipped()
        used = cameras.take_used()
        if used.unsure and is_raw and negative.mode == 'off':
            _check_unpacked(path, image, used)
        # (A colour temperature pasted onto a photo of a black and white sensor has nothing to change there.)
        if preview_side is None and is_raw and raw_options.wb_kelvin and not used.mono and (wb is None or not wb.adjustable):
            raise ValueError('指定的 RAW 色溫無法套用；請先重設白平衡再匯出。')
    else:
        if suffix in ('.tif', '.tiff'):
            image = _read_any_tiff(path)
        elif suffix in HEIF_EXTS:
            image = _read_heif(path)
        else:
            image = _read_pillow(path)
        source_size = image.shape[1], image.shape[0]
        if negative.mode != 'off':
            if preview_side:
                image = resize_photo(image, preview_side)
            image = invert_negative(image, negative, progress=progress)
    if raw_options.distortion:
        # Lightroom's manual Distortion: the frame of any photo, bent before anything is measured from it.
        from .geometry import distort
        image = distort(image, raw_options.distortion)
    wide = None
    if preview_side:
        if keep_wide and suffix in RAW_EXTS and max(image.shape[:2]) >= preview_side * WIDE_MIN:
            wide = owned_rgb16(image)
        image = resize_photo(image, preview_side)
    if raw_options.vignetting:
        # The manual vignetting comes last, on the sizes that are kept: a factor for each pixel, and a photo of many of them takes seconds.
        from .lens_manual import shade
        image, wide = (None if frame is None else
                       shade(frame, raw_options.vignetting, raw_options.vignetting_midpoint, raw_clean.workers(frame.shape[0] * frame.shape[1]))
                       for frame in (image, wide))
    return Photo(path.name, owned_rgb16(image), source_size, is_raw, diagnostics, wb, wide,
                 wide.shape[:2] if wide is not None else None, ai_missing,
                 used.note if is_raw else tiff_photos.warning(path) if suffix in ('.tif', '.tiff') else '',
                 lens_sources.look(path, lens_sources.Asked.of(raw_options))[1] if is_raw else None, used.given if is_raw else '')

def _apply_lighting(linear, optics, light, studio, rays, shape, y, stop, cols=None, lamps=None):
    if light is not None:
        linear = apply_light(linear, scale_map(light, shape, y, stop, cols), optics)
    if studio is not None:
        planes = tuple(scale_map(plane, shape, y, stop, cols) for plane in studio)
        shafts = LightShafts() if rays is not None else optics.light_shafts
        linear = apply_studio_light(linear, planes, shafts)
    if lamps is not None:
        linear = lamps.apply(linear, shape, y, stop, cols)      # version 2 (relight2.py)
    if rays is not None:
        linear = apply_procedural_shafts(linear, scale_map(rays, shape, y, stop, cols), optics.light_shafts)
    return linear


def _spatial_maps(image, cube, optics, light, studio, rays, small=None, lamps=None, parts=None):
    glow = halation = clarity = haze = grain = bloom = diffusion = None
    clear = optics.clarity or any(mask.clarity for mask in optics.masks)
    if optics.glow or optics.halation or clear or optics.dehaze or optics.bloom or optics.diffusion_amount:
        if small is None:
            small = resize_photo(image, 1100)
        rgb = apply_cube(small, cube) if parts is None else parts.whole(small, cube)
        lightness = rgb @ LUMA
        side = max(small.shape[:2])
        if optics.glow or optics.halation or optics.bloom or optics.diffusion_amount:
            h, w = lightness.shape
            linear = _apply_lighting(srgb_to_linear(rgb), optics, light, studio, rays, (h, w), 0, h, lamps=lamps)
        if optics.glow or optics.halation:
            # (a stored threshold of 1 - no slider gives it - made 0 / 0: black patches where the picture is white)
            presence = smoothstep(min(optics.threshold, .99), min(1., optics.threshold + .21),
                                  linear_to_srgb(linear @ LUMA)
                                  if light is not None or studio is not None or rays is not None or lamps is not None
                                  else lightness)
            energy = (linear @ LUMA) * presence
            sigma = max(.65, side * (.0016 + .016 * optics.radius))
            glow = Image.fromarray(cv2.GaussianBlur(energy, (0, 0), sigma * 2.))
            halo = np.clip(cv2.GaussianBlur(energy, (0, 0), sigma) - energy * .58, 0, 1)
            halation = Image.fromarray(halo)
        if optics.bloom:
            field = diffuse(linear, LUMA, optics.bloom_threshold,
                            optics.bloom_knee, optics.bloom_radius)
            bloom = tuple(Image.fromarray(channel) for channel in np.moveaxis(field, -1, 0))
        if optics.diffusion_amount:
            field = diffusion_field(linear, optics.diffusion_mode, optics.diffusion_radius)
            diffusion = tuple(Image.fromarray(channel) for channel in np.moveaxis(field, -1, 0))
        if clear:
            clarity = Image.fromarray(cv2.GaussianBlur(lightness, (0, 0), max(1., side * .011)))
        if optics.dehaze:
            kernel = max(3, (int(side * .015) // 2) * 2 + 1)
            dark = cv2.erode(channel_min(srgb_to_linear(rgb)), np.ones((kernel, kernel), np.uint8))
            haze = Image.fromarray(cv2.GaussianBlur(dark, (0, 0), max(1., side * .009)))
    if optics.grain:
        h, w = image.shape[:2]
        density = 1900. / (1. + optics.grain_size * 2.6)
        dimensions = tuple(max(2, round(side / max(h, w) * density)) for side in (h, w))
        noise = np.random.default_rng(2309).standard_normal(dimensions, dtype=np.float32)
        grain = Image.fromarray(noise)
    return glow, halation, clarity, haze, grain, bloom, diffusion

def scale_map(image, target_shape, y, stop, cols=None):
    """Rows y..stop of `image` scaled to the frame; `cols` (a slice) keeps only those columns. The rows are
    always resampled at full width, so a column window holds exactly the values of the full-width call."""
    h, w = target_shape
    step = image.height / h
    rows = np.asarray(image.resize((w, stop - y), Image.Resampling.BILINEAR,
                                   box=(0, step * y, image.width, min(image.height, step * stop))))
    return rows if cols is None else rows[:, cols]

def _local_grade(result, masks, covers):
    """`covers`: how far each of the masks covers each pixel of `result`."""
    adjustments = {}
    for mask, coverage in zip(masks, covers):
        for field in MASK_GRADES:
            change = getattr(mask, field)
            if change:
                adjustments[field] = adjustments.get(field, 0.) + coverage * change
    stops = adjustments.get('exposure', 0.)
    if adjustments.keys() & {'contrast', 'highlights', 'shadows'}:
        luma = np.sqrt(np.clip(result @ LUMA, 0., 1.))
        stops = (stops + adjustments.get('contrast', 0.) * (luma - .5) * 1.25
                 + adjustments.get('highlights', 0.) * smoothstep(.49, .96, luma) * .92
                 + adjustments.get('shadows', 0.) * (1 - smoothstep(.15, .65, luma)) * 1.15)
    if not np.isscalar(stops):
        gain = np.exp2(np.clip(stops, -6, 6))
        peak = np.clip(channel_max(result), 0, 1)
        mapped = exposure_luminance(peak, gain, knee=.58)
        result *= np.divide(mapped, peak, out=gain, where=peak > 1e-7)[..., None]
    result = mask_grade.tone(result, masks, covers)         # 3.3: 白色 and 黑色
    if 'saturation' in adjustments:
        neutral = (result @ LUMA)[..., None]
        result = neutral + (result - neutral) * np.clip(1 + adjustments['saturation'][..., None], 0, 2.5)
    if adjustments.keys() & {'temperature', 'tint'}:
        warm = np.clip(adjustments.get('temperature', 0.), -2., 2.)
        tint = np.clip(adjustments.get('tint', 0.), -2., 2.)
        result[..., 0] *= np.exp2(.31 * warm + .13 * tint)
        result[..., 1] *= np.exp2(-.21 * tint)
        result[..., 2] *= np.exp2(-.36 * warm + .12 * tint)
    result = mask_grade.turn(result, masks, covers)         # 3.3: 色相
    return mask_grade.grade(result, masks, covers)


def render_color(image, cube, optics=Optics(), *, use_gpu=True, workers=1, ai_mattes=None,
                 depth=_AUTO_DEPTH, frame_shape=None, progress=None, lens_maps=None, lens_live=False,
                 lens_view=False, lens_progress=None, guard=None, rays_inputs=None, rays_quality='final',
                 rays_live=False, rays_progress=None, region=None, maps_source=None, light_scene=_AUTO_DEPTH, parts=None,
                 rays_source=None, sky=None, effects=None):
    # `region` (x0, y0, x1, y1): return only that part of the result (2.5 drag preview of a zoomed-in view).
    # The maps of the spatial effects still come from the whole frame and the rows are processed in the full
    # frame's bands, so the part equals the same pixels of the full render to within one 16-bit code (BLAS and
    # NumPy kernels may round the last elements of a run differently; bit-identical on the development
    # machine). Not available with Lens Blur, Creative Rays or denoise, which work on the whole frame. `maps_source`: the caller's resize_photo(image, 1100), reused
    # between frames.
    # `guard`: optional content_guard.GuardPlan. It withdraws only the reference match layer
    # inside protected regions; without it this function is unchanged.
    # `sky`: the sky.Plan of the photo, for an edit with another sky. It is laid here, after the noise reduction and before
    # everything else, so that beams, blur, glow, masks and colours see it; what the networks find comes from the frame
    # before it. An edit with a sky and no plan is drawn without it (the caller has said why).
    # `effects`: the scene_effects.Plan, as `sky`. Laid after the beams and the lens blur (its pieces have a focus of their own)
    # and before everything that has to do with colour, glow and film.
    # `parts`: optional match_region.RegionPlan: the reference match on parts of the person only. `cube` is then the
    # edit without the match.
    # Match the settled preview. Derive independent masks and illumination
    # from the edited scene before denoising and spatially varying defocus.
    # Creative Rays (2.4): the light field is solved from this unprocessed frame (the one the depth and
    # subject maps belong to) and added to the scene after denoise, before Lens Blur and the colour grade:
    # the beams are defocused with the air they cross and graded with the scene (order study:
    # docs/studio/STUDIO-2.4-PIPELINE.md). Lens maps are analysed from the unlit frame.
    # `rays_inputs` is (depth, subject) from creative_rays.analysis_inputs; None means "resolve here".
    # `rays_source`: that unprocessed frame, when `image` has been through the noise reduction already (the window).
    rays_source = image if rays_source is None else rays_source
    rays_on = optics.rays.active and not lens_view
    if region is not None and (rays_on or optics.lens.active or lens_view or optics.denoise):
        raise ValueError('region rendering covers the colour and effect tiles only')
    if ai_mattes is None and optics.denoise and not lens_view and denoise_order.first(optics):
        # What an AI mask selects is found before the noise reduction. The file of 3.1.0 found it after it, a few pixels at the
        # edge, which photos finished with it keep (denoise_order.py).
        ai_mattes = resolve_render_mattes(image, optics, gpu=use_gpu and accelerator.enabled, require_active=True)
    if (optics.lens.active or rays_on) and not lens_view:
        # Masks and depth for the later stages come from the unprocessed frame, never the lit/blurred one.
        if ai_mattes is None:
            ai_mattes = resolve_render_mattes(image, optics, gpu=use_gpu and accelerator.enabled, require_active=True)
        if depth is _AUTO_DEPTH:
            depth, _ = resolve_render_depth(image, optics, gpu=use_gpu and accelerator.enabled)
    if optics.denoise:
        from .denoise import denoise_rgb

        image = denoise_rgb(image, optics.denoise, detail=optics.denoise_detail, gpu=use_gpu and accelerator.enabled)
    if parts is not None and not parts.layers:
        parts = guard = None                    # (none of them is on the photo: the edit without the match)
    outlines = image                            # where the parts are is told from the photo, not from light or blur
    h, w = image.shape[:2]
    axis = np.linspace(0., 1., len(cube), dtype=np.float32)
    identity = all(np.all(cube[..., c] == axis.reshape(tuple(len(cube) if j == c else 1 for j in range(3))))
                   for c in range(3))
    if (optics.lens.active or (lens_view and optics.lens.enabled)) and lens_maps is None:
        from .lens_analysis import analyze
        lens_maps = analyze(image, optics.lens, gpu=use_gpu and accelerator.enabled)
    lit_source = rays_source
    if optics.sky.active and not lens_view:
        if sky is not None:
            if ai_mattes is None:
                ai_mattes = resolve_render_mattes(image, optics, gpu=use_gpu and accelerator.enabled, require_active=True)
            if depth is _AUTO_DEPTH:
                depth, _ = resolve_render_depth(image, optics, gpu=use_gpu and accelerator.enabled)
            if rays_on and rays_inputs is None:
                from . import creative_rays
                rays_inputs = creative_rays.analysis_inputs(rays_source, gpu=use_gpu and accelerator.enabled, progress=rays_progress)
            image = rays_source = sky.lay(image, sky_progress(rays_progress))
            maps_source = maps_source if maps_source is None else sky.lay(maps_source)
        optics = replace(optics, sky=SkyEdit())
    if rays_on:
        image = _apply_rays(image, rays_source, optics.rays, rays_inputs, rays_quality, rays_live, use_gpu,
                            rays_progress)
        optics = replace(optics, rays=RaysEdit())
    if optics.lens.active or (lens_view and optics.lens.enabled):
        # Apply optical defocus before film grain and local color processing.
        image = lens_maps.render(image, optics.lens, live=lens_live, progress=lens_progress,
                                 visualize=lens_view)
        if lens_view:
            return image
        optics = replace(optics, lens=LensBlur())
    if optics.scene_effects.active:
        if effects is not None:
            if ai_mattes is None:
                ai_mattes = resolve_render_mattes(image, optics, gpu=use_gpu and accelerator.enabled, require_active=True)
            if depth is _AUTO_DEPTH:
                depth, _ = resolve_render_depth(image, optics, gpu=use_gpu and accelerator.enabled)
            image = effects.lay(image)
            maps_source = maps_source if maps_source is None else effects.lay(maps_source)
        optics = replace(optics, scene_effects=EffectEdit())
    if region is not None:
        x0, y0, x1, y1 = region
        if not (0 <= x0 < x1 <= w and 0 <= y0 < y1 <= h):
            raise ValueError('region outside the frame')
    else:
        x0, y0, x1, y1 = 0, 0, w, h
    if parts is not None and region is not None:
        raise ValueError('region rendering does not know the parts of a reference match')
    if identity and not optics.active and image.dtype == np.uint16 and parts is None:
        return image if region is None else np.ascontiguousarray(image[y0:y1, x0:x1])
    if (not optics.active and guard is None and parts is None and image.dtype == np.uint16
            and (not use_gpu or not accelerator.enabled or (accelerator.attempted and accelerator.mapper is None))):
        # Only the cube, on the CPU: the native core writes to_u16(apply_cube()) in one pass over all cores,
        # bit for bit what the tile loop below produces (2.4.1; 40 MP in about 0.3 s instead of 4 s).
        from . import color_native
        direct = color_native.lut(image if region is None else np.ascontiguousarray(image[y0:y1, x0:x1]),
                                  cube, 'u16')
        if direct is not None:
            if progress:
                progress(0, 1)
                progress(1, 1)
            return direct
    mapper = accelerator.apply if use_gpu else apply_cube
    enabled_masks = tuple(mask for mask in optics.masks if mask.active)
    if ai_mattes is None:
        ai_mattes = resolve_render_mattes(image, optics, gpu=use_gpu and accelerator.enabled, require_active=True)
    if depth is _AUTO_DEPTH:
        depth, _ = resolve_render_depth(image, optics, gpu=use_gpu and accelerator.enabled)
    lamps = None
    if relight2.active(optics):
        # Version 2 of the lamps. `light_scene`: what the preview, the 100 % view and the export share
        # (light_scene.py); nothing given means "resolve here", from this frame at the preview's size. The rest of
        # this function sees an edit without lamps.
        if light_scene is _AUTO_DEPTH or light_scene is None:
            from . import light_scene as scenes
            light_scene = scenes.resolve(resize_photo(lit_source, scenes.SIDE), optics,
                                         gpu=use_gpu and accelerator.enabled, strict=True)
        lamps = relight2.fields(light_scene, optics, frame_shape or (h, w), live=rays_live)
    optics = relight2.without_lamps(optics)
    light = Image.fromarray(light_field(depth, optics)) if optics.relight else None
    shafts = optics.light_shafts
    subject = ai_mattes.get('subject')
    use_studio_depth = studio_needs_depth(optics)
    studio = (tuple(Image.fromarray(plane) for plane in studio_fields(
        depth if use_studio_depth else None, optics, subject=subject,
        include_shafts=not shafts.procedural, frame_shape=frame_shape or (h, w)))
        if use_studio_depth or any(lamp.active for lamp in optics.studio_lights) else None)
    rays = None
    if shafts.active and shafts.procedural:
        rays = Image.fromarray(procedural_shaft_field(
            shafts, shaft_grid(frame_shape or (h, w)),
            depth=depth if shaft_uses_depth(shafts) else None,
            subject=subject if shaft_uses_subject(shafts) else None))
    lit = light is not None or studio is not None or rays is not None or lamps is not None
    diffusion_mask = None
    if optics.diffusion_amount and optics.diffusion_scope:
        selected = ai_mattes.get(optics.diffusion_scope)
        if selected is not None:
            diffusion_mask = Image.fromarray(selected)
        else:
            optics = replace(optics, diffusion_amount=0.)
    lighted = (lambda linear: _apply_lighting(
        linear, optics, light, studio, rays, linear.shape[:2], 0, len(linear), lamps=lamps)) if lit else None
    glowing = glow2.fields(image, cube, optics, lighted, parts)
    misted = colour_mist.field(image, cube, optics, lighted, parts)
    optics = glow2.without(optics)
    if misted is not None:
        optics = replace(optics, diffusion_amount=0.)
    glow, halo, clarity, haze, grain, bloom, diffusion = _spatial_maps(image, cube, optics, light, studio, rays,
                                                                       small=maps_source, lamps=lamps, parts=parts)
    texture_sigma = max(.60, max(h, w) * .00072)
    texture = optics.texture or any(mask.texture for mask in enabled_masks)
    padding = int(np.ceil(texture_sigma * 4)) if texture else 0
    lit_masks = any(mask.lights for mask in enabled_masks)
    masks = tuple((mask, mask.matte_inputs(ai_mattes)) for mask in enabled_masks)
    if optics.vignette:
        xx = ((np.arange(w, dtype=np.float32) + .5) / w * 2 - 1) ** 2
        yy = ((np.arange(h, dtype=np.float32) + .5) / h * 2 - 1) ** 2
        edge0 = max(.025, .22 + (optics.vignette_midpoint - .5) * .70)
        edge1 = edge0 + .30 + optics.vignette_feather * 2.
    if region is None:
        cols = wide = inner = None
        out = np.empty_like(image)
    else:
        cols = slice(x0, x1)
        # Columns the texture blur needs around the region. The window starts and ends on a multiple of 32
        # (plus one spare block) so that OpenCV's vector loops visit each kept pixel as in the full frame.
        left = max(0, (x0 - padding) // 32 * 32) if padding else x0
        right = min(w, -(-(x1 + padding) // 32) * 32 + 32) if padding else x1
        wide, inner = slice(left, right), slice(x0 - left, x1 - left)
        out = np.empty((y1 - y0, x1 - x0, 3), image.dtype)
    tile_height = max(1, min(96, 700000 // w))
    def render_tile(y):
        stop = min(h, y + tile_height)
        start = max(0, y - padding)
        crop = slice(y - start, stop - start)
        pixels = image[start:min(h, stop + padding)] if wide is None else image[start:min(h, stop + padding), wide]
        result = as_float(pixels) if identity else mapper(pixels, cube)
        if guard is not None:
            rows = (scale_map(guard.weight, (h, w), start, min(h, stop + padding), wide)
                    if guard.weight is not None else None)
            if parts is None:
                result = guard.mix(as_float(pixels), result, mapper(pixels, guard.base_cube), rows)
        if parts is not None:
            end = min(h, stop + padding)
            result = parts.mix(pixels, outlines[start:end], result, (h, w), start, end, guard,
                               rows if guard is not None else None)
        covers = tuple(mask.strength(mask.coverage((h, w), y, stop, matte=matte, operand=operand, cols=cols))
                       for mask, (matte, operand) in masks)
        if padding:
            lightness = result @ LUMA
            softened = cv2.GaussianBlur(lightness, (0, 0), texture_sigma)
            detail = lightness[crop] - softened[crop]
            result = result[crop]
            if inner is not None:
                detail, result = detail[:, inner], result[:, inner]
            detail = detail * mask_grade.amount('texture', optics.texture, enabled_masks, covers) * .74
            result = result + detail[..., None]
        if clarity is not None:
            lightness = np.clip(result @ LUMA, 0, 1)
            base = scale_map(clarity, (h, w), y, stop, cols)
            weight = smoothstep(.05, .31, lightness) * (1 - smoothstep(.70, .98, lightness))
            much = mask_grade.amount('clarity', optics.clarity, enabled_masks, covers)
            result = result + ((lightness - base) * much * weight * .88)[..., None]
        if (glow is not None or optics.vignette or lit_masks or haze is not None or bloom is not None
                or lit or diffusion is not None or glowing is not None or misted is not None):
            result = srgb_to_linear(result)
            if haze is not None:
                veil = scale_map(haze, (h, w), y, stop, cols)
                alpha = (veil * .72 + .045) * optics.dehaze
                result = np.maximum((result - alpha[..., None] * .74) / (1 - alpha[..., None]), 0.)
            if lit_masks:
                result = _local_grade(result, enabled_masks, covers)
            result = _apply_lighting(result, optics, light, studio, rays, (h, w), y, stop, cols, lamps)
            if glowing is not None:
                result = glowing.apply(result, (h, w), y, stop, cols, diffusion_mask)
            if glow is not None:
                white = scale_map(glow, (h, w), y, stop, cols)[..., None] * optics.glow * .32
                warm = scale_map(halo, (h, w), y, stop, cols)[..., None] * optics.halation
                result += (1 - result) * (white + warm * np.array([.74, .19, .047], dtype=np.float32))
            if bloom is not None:
                spread = np.stack([scale_map(channel, (h, w), y, stop, cols) for channel in bloom], axis=-1)
                # Linear-light screen blend gives a display-referred roll-off
                # at white while retaining chroma transported by the blur.
                result += np.maximum(0., 1. - result) * spread * optics.bloom
            if diffusion is not None:
                field = np.stack([scale_map(channel, (h, w), y, stop, cols) for channel in diffusion], axis=-1)
                alpha = scale_map(diffusion_mask, (h, w), y, stop, cols) if diffusion_mask is not None else None
                result = apply_diffusion(result, field, optics.diffusion_mode, optics.diffusion_amount, mask=alpha)
            if misted is not None:
                result = misted.apply(result, (h, w), y, stop, cols, diffusion_mask)
            if optics.vignette:
                falloff = smoothstep(edge0, edge1, (xx if cols is None else xx[cols])[None, :] + yy[y:stop, None])
                result *= 1 - falloff[..., None] * optics.vignette * .72
            result = linear_to_srgb(result)
        if grain is not None:
            result = _apply_grain(result, grain, optics.grain, (h, w), y, stop, cols)
        if region is None:
            out[y:stop] = to_u16(result)
        else:
            top, bottom = max(y, y0), min(stop, y1)
            out[top - y0:bottom - y0] = to_u16(result[top - y:bottom - y])
    # A region uses the full frame's bands (rows are resampled per band), cut to its own rows afterwards.
    tiles = range(y0 // tile_height * tile_height, y1, tile_height)
    if progress:
        progress(0, len(tiles))
    if workers > 1 and (y1 - y0) * (x1 - x0) >= 1_500_000 and len(tiles) > 1:
        with ThreadPoolExecutor(max_workers=min(int(workers), 4, len(tiles))) as pool:
            for done, _ in enumerate(pool.map(render_tile, tiles), 1):
                if progress:
                    progress(done, len(tiles))
    else:
        for done, y in enumerate(tiles, 1):
            render_tile(y)
            if progress:
                progress(done, len(tiles))
    return out


def _apply_grain(result, grain, amount, shape, y, stop, cols=None):
    brightness = np.clip(result @ LUMA, 0, 1)
    weight = .2 + .8 * np.sin(np.pi * brightness)
    texture = scale_map(grain, shape, y, stop, cols) * weight * amount * .036
    return result + texture[..., None]


def _apply_rays(out, source, edit, inputs, quality, live, gpu, progress):
    from . import creative_rays
    if inputs is None:
        inputs = creative_rays.analysis_inputs(source, gpu=gpu and accelerator.enabled, progress=progress)
    depth, subject = inputs
    if progress:
        progress('創意光束 · 渲染光場')
    return creative_rays.render(out, source, edit, depth=depth, subject=subject, quality=quality,
                                freeze_auto=live, keep=quality != 'final')
