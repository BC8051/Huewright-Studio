"""Load camera and rendered photos, and render full-resolution color and light."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from io import BytesIO
import os
from pathlib import Path
import shutil
import struct
import tempfile

import cv2
import numpy as np
from PIL import Image, ImageCms, ImageOps
import png
import rawpy
import tifffile

from .ai_masks import AI_MASK_LABELS, resolve_ai_mattes
from .color import (apply_cube, as_float, exposure_luminance, linear_to_srgb,
                    smoothstep, srgb_to_linear, to_u16)
from .color_gpu import accelerator
from .raw_develop import develop_camera_raw

RAW_EXTS = frozenset('.raf .arw .cr2 .cr3 .nef .nrw .dng .orf .rw2 .pef .srw .raw .rwl .3fr .iiq .x3f'.split())
PHOTO_EXTS = RAW_EXTS | frozenset('.jpg .jpeg .tif .tiff .png .webp .heic .heif'.split())
SRGB_PROFILE = ImageCms.ImageCmsProfile(ImageCms.createProfile('sRGB'))
SRGB_TAGS = SRGB_PROFILE.tobytes()[128:]
LUMA = np.array([.2126, .7152, .0722], dtype=np.float32)
XYZ_D50_TO_SRGB = np.array([
    [3.1338561, -1.6168667, -0.4906146],
    [-0.9787684, 1.9161415, 0.0334540],
    [0.0719453, -0.2289914, 1.4052427],
], dtype=np.float32)
MASK_GRADES = ('exposure', 'contrast', 'highlights', 'shadows', 'saturation', 'temperature', 'tint')

@dataclass
class Photo:
    name: str
    image: np.ndarray
    size: tuple[int, int]
    is_raw: bool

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

    @property
    def is_ai(self):
        return self.kind in AI_MASK_LABELS

    @property
    def active(self):
        return any(getattr(self, field) for field in MASK_GRADES)

    def prepare_matte(self, matte):
        if matte is None:
            return None
        sigma = max(matte.shape) * self.feather * .009
        if sigma >= .20:
            matte = cv2.GaussianBlur(matte, (0, 0), sigma)
        return Image.fromarray(matte)

    def coverage(self, shape, y=0, stop=None, *, matte=None):
        height, width = shape
        stop = height if stop is None else stop
        if self.is_ai:
            if matte is None:
                return np.zeros((stop - y, width), dtype=np.float32)
            mask = scale_map(matte, shape, y, stop)
            return 1 - mask if self.inverted else mask
        x = (np.arange(width, dtype=np.float32) + .5) / width - self.start[0]
        yy = ((np.arange(y, stop, dtype=np.float32) + .5) / height - self.start[1])[:, None]
        dx, dy = self.end[0] - self.start[0], self.end[1] - self.start[1]
        feather = max(.015, self.feather)
        if self.kind == 'radial':
            position = np.hypot(x / max(abs(dx), .013), yy / max(abs(dy), .013))
            mask = 1 - smoothstep(1 - feather, 1., position)
        else:
            dx, dy = dx * width, dy * height
            position = (x * width * dx + yy * height * dy) / max(dx * dx + dy * dy, 1.)
            mask = 1 - smoothstep(.5 - feather * .5, .5 + feather * .5, position)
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

    @property
    def active(self):
        return bool(self.glow or self.halation or self.vignette or self.texture or self.clarity
                    or self.dehaze or self.grain or self.denoise or any(mask.active for mask in self.masks))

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

def _rgb16(array, profile=None):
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
        return _orientation(_rgb16(values, icc.value if icc else None), orientation.value if orientation else 1)

def _read_png16(path, pil):
    w, h, rows, info = png.Reader(filename=str(path)).asDirect()
    data = np.fromiter((v for row in rows for v in row), dtype=np.uint16, count=w*h*info['planes'])
    values = data.reshape(h, w, info['planes'])
    return _orientation(_rgb16(values, pil.info.get('icc_profile')), pil.getexif().get(274, 1))

def _read_pillow(path):
    with Image.open(path) as pil:
        if pil.format == 'PNG':
            with path.open('rb') as file:
                header = file.read(26)
            if len(header) > 24 and header[24] == 16:
                return _read_png16(path, pil)
        icc = pil.info.get('icc_profile')
        image = ImageOps.exif_transpose(pil)
        if icc:
            try:
                image = ImageCms.profileToProfile(image, ImageCms.ImageCmsProfile(BytesIO(icc)),
                                                  SRGB_PROFILE, outputMode='RGB')
            except ImageCms.PyCMSError:
                image = ImageCms.profileToProfile(image.convert('RGB'), ImageCms.ImageCmsProfile(BytesIO(icc)),
                                                  SRGB_PROFILE, outputMode='RGB')
        if image.mode == 'I;16':
            return _rgb16(np.asarray(image))
        return np.ascontiguousarray(np.asarray(image.convert('RGB')).astype(np.uint16) * 257)

def _read_heif(path):
    import pillow_heif
    image = pillow_heif.open_heif(path, convert_hdr_to_8bit=False)
    data = np.asarray(image)
    # HEIF decoder already applies container transforms and normalizes HDR samples.
    reported = image.info.get('bit_depth', 8)
    if data.dtype == np.uint16 and reported < 16 and int(data.max()) <= (1 << reported) - 1:
        data = np.rint(data.astype(np.float32) * (65535 / ((1 << reported) - 1))).astype(np.uint16)
    return _rgb16(data, image.info.get('icc_profile'))

def resize_photo(image, max_side):
    h, w = image.shape[:2]
    if max(w, h) <= max_side:
        return image
    scale = max_side / max(w, h)
    return cv2.resize(image, (max(1, round(w * scale)), max(1, round(h * scale))),
                      interpolation=cv2.INTER_AREA)

def open_raw(path):
    name = str(path)
    if os.name == 'nt' and not name.isascii():
        with open(name, 'rb') as file:
            return rawpy.imread(file)
    return rawpy.imread(name)

def thumbnail_photo(path, side=112):
    path = Path(path)
    try:
        if path.suffix.lower() in RAW_EXTS:
            with open_raw(path) as raw:
                thumb = raw.extract_thumb()
                image = (Image.open(BytesIO(thumb.data)) if thumb.format == rawpy.ThumbFormat.JPEG
                         else Image.fromarray(thumb.data))
        else:
            image = Image.open(path)
        with image:
            image.draft('RGB', (side*2, side*2))
            oriented = ImageOps.exif_transpose(image)
            oriented.thumbnail((side, side), Image.Resampling.LANCZOS)
            return np.asarray(oriented.convert('RGB')).astype(np.uint16)*257
    except (OSError, ValueError, TypeError, rawpy.LibRawError):
        return load_photo(path, side).image

def _develop(raw, preview_side, camera_raw, baseline_ev=None):
    sizes = raw.sizes
    w, h = sizes.width, sizes.height
    if sizes.flip in (5, 6):
        w, h = h, w
    if camera_raw:
        image = develop_camera_raw(raw, bool(preview_side), baseline_ev)
    else:
        # A rendered linear DNG already contains its intended tone.
        image = raw.postprocess(use_camera_wb=True, no_auto_bright=True,
                                highlight_mode=rawpy.HighlightMode.Blend,
                                output_bps=16, half_size=bool(preview_side),
                                gamma=(2.4, 12.92), output_color=rawpy.ColorSpace.sRGB)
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


def _read_raw(path, preview_side):
    is_dng = path.suffix.lower() == '.dng'
    if is_dng:
        with tifffile.TiffFile(path) as tif:
            root = tif.pages[0]
            camera = root.tags.get(50708)
            if camera is not None and camera.value == 'ToneRelay Linear sRGB' and root.pages is not None:
                for page in root.pages:
                    if page.photometric == 34892 and len(page.shape) == 3 and page.shape[-1] == 3:
                        linear = page.asarray()
                        if linear.dtype == np.uint16:
                            h, w = linear.shape[:2]
                            if preview_side is not None:
                                linear = resize_photo(linear, preview_side)
                            return to_u16(linear_to_srgb(as_float(linear))), (w, h), False
    baseline_ev = _dng_baseline_ev(path) if is_dng else None
    with open_raw(path) as raw:
        pattern = raw.raw_pattern if is_dng else None
        if pattern is None or pattern.shape != (6, 6) or np.any(pattern):
            camera_raw = not is_dng or pattern is not None
            return (*_develop(raw, preview_side, camera_raw, baseline_ev), camera_raw)
    # LibRaw can replace a valid DNG X-Trans pattern with an empty RAF pattern
    # when the DNG carries Fujifilm's Make. Process a temporary copy as generic DNG.
    with tempfile.TemporaryDirectory(prefix='tonerelay-dng-') as folder:
        copy = Path(folder) / 'preview.dng'
        shutil.copyfile(path, copy)
        with tifffile.TiffFile(copy, mode='r+b') as tif:
            make = tif.pages[0].tags.get(271)
            if make is None or 'FUJI' not in make.value.upper():
                raise ValueError('這張 DNG 的 X-Trans 排列資料無法解碼。')
            make.overwrite('ToneRelay DNG', erase=False)
        with open_raw(copy) as raw:
            if raw.raw_pattern is not None and not np.any(raw.raw_pattern):
                raise ValueError('這張 DNG 的 X-Trans 排列資料無法解碼。')
            return (*_develop(raw, preview_side, True, baseline_ev), True)

def load_photo(path, preview_side=None):
    path = Path(path)
    suffix = path.suffix.lower()
    if suffix not in PHOTO_EXTS:
        raise ValueError(f'暫不支援 {suffix or "未提供副檔名"}。')
    is_raw = suffix in RAW_EXTS
    if is_raw:
        image, source_size, is_raw = _read_raw(path, preview_side)
    else:
        if suffix in ('.tif', '.tiff'):
            image = _read_tiff(path)
        elif suffix in ('.heic', '.heif'):
            image = _read_heif(path)
        else:
            image = _read_pillow(path)
        source_size = image.shape[1], image.shape[0]
    if preview_side:
        image = resize_photo(image, preview_side)
    return Photo(path.name, image, source_size, is_raw)

def _spatial_maps(image, cube, optics):
    glow = halation = clarity = haze = grain = None
    if optics.glow or optics.halation or optics.clarity or optics.dehaze:
        small = resize_photo(image, 1100)
        rgb = apply_cube(small, cube)
        lightness = rgb @ LUMA
        side = max(small.shape[:2])
        if optics.glow or optics.halation:
            presence = smoothstep(optics.threshold, min(1., optics.threshold + .21), lightness)
            energy = (srgb_to_linear(rgb) @ LUMA) * presence
            sigma = max(.65, side * (.0016 + .016 * optics.radius))
            glow = Image.fromarray(cv2.GaussianBlur(energy, (0, 0), sigma * 2.))
            halo = np.clip(cv2.GaussianBlur(energy, (0, 0), sigma) - energy * .58, 0, 1)
            halation = Image.fromarray(halo)
        if optics.clarity:
            clarity = Image.fromarray(cv2.GaussianBlur(lightness, (0, 0), max(1., side * .011)))
        if optics.dehaze:
            kernel = max(3, (int(side * .015) // 2) * 2 + 1)
            dark = cv2.erode(srgb_to_linear(rgb).min(axis=2), np.ones((kernel, kernel), np.uint8))
            haze = Image.fromarray(cv2.GaussianBlur(dark, (0, 0), max(1., side * .009)))
    if optics.grain:
        h, w = image.shape[:2]
        density = 1900. / (1. + optics.grain_size * 2.6)
        dimensions = tuple(max(2, round(side / max(h, w) * density)) for side in (h, w))
        noise = np.random.default_rng(2309).standard_normal(dimensions, dtype=np.float32)
        grain = Image.fromarray(noise)
    return glow, halation, clarity, haze, grain

def scale_map(image, target_shape, y, stop):
    h, w = target_shape
    step = image.height / h
    return np.asarray(image.resize((w, stop - y), Image.Resampling.BILINEAR,
                                   box=(0, step * y, image.width, min(image.height, step * stop))))

def _local_grade(result, masks, shape, y, stop):
    adjustments = {}
    for mask, matte in masks:
        coverage = mask.coverage(shape, y, stop, matte=matte)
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
        peak = np.clip(result.max(axis=2), 0, 1)
        mapped = exposure_luminance(peak, gain, knee=.58)
        result *= np.divide(mapped, peak, out=gain, where=peak > 1e-7)[..., None]
    if 'saturation' in adjustments:
        neutral = (result @ LUMA)[..., None]
        result = neutral + (result - neutral) * np.clip(1 + adjustments['saturation'][..., None], 0, 2.5)
    if adjustments.keys() & {'temperature', 'tint'}:
        warm = np.clip(adjustments.get('temperature', 0.), -2., 2.)
        tint = np.clip(adjustments.get('tint', 0.), -2., 2.)
        result[..., 0] *= np.exp2(.31 * warm + .13 * tint)
        result[..., 1] *= np.exp2(-.21 * tint)
        result[..., 2] *= np.exp2(-.36 * warm + .12 * tint)
    return result


def render_color(image, cube, optics=Optics(), *, use_gpu=True, workers=1, ai_mattes=None):
    if optics.denoise:
        from .denoise import denoise_rgb

        image = denoise_rgb(image, optics.denoise, gpu=use_gpu and accelerator.enabled)
    h, w = image.shape[:2]
    axis = np.linspace(0., 1., len(cube), dtype=np.float32)
    identity = all(np.all(cube[..., c] == axis.reshape(tuple(len(cube) if j == c else 1 for j in range(3))))
                   for c in range(3))
    if identity and not optics.active and image.dtype == np.uint16:
        return image
    mapper = accelerator.apply if use_gpu else apply_cube
    glow, halo, clarity, haze, grain = _spatial_maps(image, cube, optics)
    texture_sigma = max(.60, max(h, w) * .00072)
    padding = int(np.ceil(texture_sigma * 4)) if optics.texture else 0
    enabled_masks = tuple(mask for mask in optics.masks if mask.active)
    ai_mattes = resolve_ai_mattes(image, enabled_masks) if ai_mattes is None else ai_mattes
    masks = tuple((mask, mask.prepare_matte(ai_mattes.get(mask.kind))) for mask in enabled_masks)
    if optics.vignette:
        xx = ((np.arange(w, dtype=np.float32) + .5) / w * 2 - 1) ** 2
        yy = ((np.arange(h, dtype=np.float32) + .5) / h * 2 - 1) ** 2
        inner = max(.025, .22 + (optics.vignette_midpoint - .5) * .70)
        outer = inner + .30 + optics.vignette_feather * 2.
    out = np.empty_like(image)
    tile_height = max(1, min(96, 700000 // w))
    def render_tile(y):
        stop = min(h, y + tile_height)
        start = max(0, y - padding)
        crop = slice(y - start, stop - start)
        pixels = image[start:min(h, stop + padding)]
        result = as_float(pixels) if identity else mapper(pixels, cube)
        if padding:
            lightness = result @ LUMA
            softened = cv2.GaussianBlur(lightness, (0, 0), texture_sigma)
            detail = (lightness[crop] - softened[crop]) * optics.texture * .74
            result = result[crop] + detail[..., None]
        if clarity is not None:
            lightness = np.clip(result @ LUMA, 0, 1)
            base = scale_map(clarity, (h, w), y, stop)
            weight = smoothstep(.05, .31, lightness) * (1 - smoothstep(.70, .98, lightness))
            result = result + ((lightness - base) * optics.clarity * weight * .88)[..., None]
        if glow is not None or optics.vignette or masks or haze is not None:
            result = srgb_to_linear(result)
            if haze is not None:
                veil = scale_map(haze, (h, w), y, stop)
                alpha = (veil * .72 + .045) * optics.dehaze
                result = np.maximum((result - alpha[..., None] * .74) / (1 - alpha[..., None]), 0.)
            if masks:
                result = _local_grade(result, masks, (h, w), y, stop)
            if glow is not None:
                white = scale_map(glow, (h, w), y, stop)[..., None] * optics.glow * .32
                warm = scale_map(halo, (h, w), y, stop)[..., None] * optics.halation
                result += (1 - result) * (white + warm * np.array([.74, .19, .047], dtype=np.float32))
            if optics.vignette:
                falloff = smoothstep(inner, outer, xx[None, :] + yy[y:stop, None])
                result *= 1 - falloff[..., None] * optics.vignette * .72
            result = linear_to_srgb(result)
        if grain is not None:
            brightness = np.clip(result @ LUMA, 0, 1)
            weight = .2 + .8 * np.sin(np.pi * brightness)
            texture = scale_map(grain, (h, w), y, stop) * weight * optics.grain * .036
            result = result + texture[..., None]
        out[y:stop] = to_u16(result)
    tiles = range(0, h, tile_height)
    if workers > 1 and h*w >= 1_500_000 and len(tiles) > 1:
        with ThreadPoolExecutor(max_workers=min(int(workers), 4, len(tiles))) as pool:
            for _ in pool.map(render_tile, tiles):
                pass
    else:
        for y in tiles:
            render_tile(y)
    return out
