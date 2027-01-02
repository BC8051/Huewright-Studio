"""Publish original-data DNG copies and full-resolution rendered files."""
from concurrent.futures import CancelledError
from contextlib import ExitStack, contextmanager, suppress
from dataclasses import dataclass, field, replace
from functools import lru_cache
import errno
import os
from pathlib import Path
import re
import shutil
import struct
import subprocess
import sys
import tempfile
from time import time
import zlib

import cv2
import numpy as np
from PIL import Image
from rawpy import LibRawError
import tifffile

from .adobe import adobe_look, editable_packet, move_new, rendered_packet
from .color import as_float, srgb_to_linear, to_u16
from .color_gpu import accelerator
from .crop import crop_pixels
from .failures import describe
from .geometry import apply_pixels as apply_geometry
from .edit_state import EditSettings
from .export_metadata import embed_export_metadata, read_metadata
from .raw_engine import LEGACY
from .imaging import Optics, RAW_EXTS, SRGB_PROFILE, as_shot_kelvin, load_photo, open_raw, render_color, resize_photo, resolve_render_depth
from . import colour_range, colour_spaces, light_scene, relight2, scene_effects, sky
from .lr_profile import creative_profile, make_look, photo_xmp
from .output_finish import EncodingOptions, Sharpening, Watermark, finish_output
from .retouch import Retouch, analyze as analyze_people, analyze_pose, look_first, look_on, on_the_window, render_retouch

ADOBE_DOWNLOAD = 'https://helpx.adobe.com/camera-raw/desktop/dng-and-file-formats/adobe-dng-converter.html'
RAW_COMPRESSION = (1, 7, 8, 32946, 52546)
CFA = 32803
LINEAR_RAW = 34892

@dataclass(frozen=True)
class Formats:
    raw_dng: bool = False
    linear_dng: bool = False
    tiff: bool = False
    cube: bool = False
    embed_original: bool = False
    editable_dng: bool = False
    png: bool = False
    jpeg: bool = False
    webp: bool = False
    psd: bool = False
    long_edge: int = 0
    watermark: Watermark | None = None
    sharpening: Sharpening = Sharpening()
    encoding: EncodingOptions = EncodingOptions()
    plain_names: bool = False       # 2.5 simple export: "DSCF0278.jpg" in place of "DSCF0278_Rendered.jpg"
    frame: object = None            # 3.2: a border or a wider sheet round the photo (`social_layout.Frame`)
    space: str = 'srgb'             # 3.2: the colour space of the flattened files (`colour_spaces`)
    smooth: bool = False            # 3.2: files of 8 bits without steps in their gradients (`_encoder_rgb8`)

    @property
    def flattened(self):
        return self.tiff or self.png or self.jpeg or self.webp or self.psd

    @property
    def rendered(self):
        return self.linear_dng or self.flattened

    @property
    def any_output(self):
        return self.raw_dng or self.editable_dng or self.rendered or self.cube


OUTPUT_SUFFIXES = ('_RAW.dng', '_Profile.xmp', '_Editable.dng', '_Rendered.dng',
                   '_Rendered.tif', '_Rendered.png', '_Rendered.jpg', '_Rendered.webp', '_Rendered.psd', '.cube')


def output_tail(tail, formats):
    """The ending of one output's file name: with plain names a rendered file is "<stem>.jpg", the others keep
    theirs (the RAW-preserving DNG, its profile and the editable DNG would otherwise all be "<stem>.dng")."""
    return tail.removeprefix('_Rendered') if formats.plain_names else tail


def output_tails(formats):
    """Every ending an export with these formats can write, for the check of names that are taken."""
    return tuple(dict.fromkeys(output_tail(tail, formats) for tail in OUTPUT_SUFFIXES))


def planned_tails(formats):
    """The endings of the files an export with exactly these formats writes."""
    kinds = (('_RAW.dng', formats.raw_dng), ('_Profile.xmp', formats.raw_dng), ('_Editable.dng', formats.editable_dng),
             ('_Rendered.dng', formats.linear_dng), ('_Rendered.tif', formats.tiff), ('_Rendered.png', formats.png),
             ('_Rendered.jpg', formats.jpeg), ('_Rendered.webp', formats.webp), ('_Rendered.psd', formats.psd),
             ('.cube', formats.cube))
    return tuple(output_tail(tail, formats) for tail, wanted in kinds if wanted)


def _fetch_tiff_root(file):
    head = file.read(8)
    if len(head) != 8 or head[:2] not in (b'II', b'MM'):
        raise ValueError('輸出檔不是可用的 DNG。')
    endian = '<' if head[:2] == b'II' else '>'
    magic, offset = struct.unpack(endian + 'HI', head[2:])
    if magic != 42 or offset < 8:
        raise ValueError('目前只支援一般 TIFF 結構的 DNG。')
    file.seek(offset)
    count_bytes = file.read(2)
    if len(count_bytes) != 2:
        raise ValueError('DNG 的影像目錄不完整。')
    count, = struct.unpack(endian + 'H', count_bytes)
    payload = file.read(count * 12 + 4)
    if len(payload) != count * 12 + 4:
        raise ValueError('DNG 的影像目錄不完整。')
    return endian, [payload[i:i+12] for i in range(0, count * 12, 12)], payload[-4:]

def embed_xmp_in_dng(file_path, build_packet):
    """Append a replacement IFD0. Existing TIFF value, tile and strip offsets stay valid."""
    with Path(file_path).open('r+b') as f:
        endian, entries, next_ifd = _fetch_tiff_root(f)
        tags = [(struct.unpack_from(endian + 'H', entry)[0], entry) for entry in entries]
        if not any(tag == 50706 for tag, _ in tags):
            raise ValueError('輸出檔缺少 DNG 版本標籤。')
        old = None
        for tag, entry in tags:
            if tag == 700:
                _, typ, length, offset = struct.unpack(endian + 'HHII', entry)
                if typ not in (1, 7) or length > 16 * 1024 * 1024:
                    raise ValueError('來源 DNG 的 XMP 不是支援的格式。')
                if length:
                    f.seek(offset)
                    old = f.read(length) if length > 4 else entry[8:8 + length]
                    if len(old) != length:
                        raise ValueError('來源 DNG 的 XMP 資料不完整。')
        packet = build_packet(old)
        if len(packet) < 5:
            raise ValueError('新的 XMP 資料不完整。')
        f.seek(0, os.SEEK_END)
        packet_offset = (f.tell() + 3) & ~3
        root_offset = (packet_offset + len(packet) + 3) & ~3
        if root_offset + len(entries) * 12 + 18 >= 2**32:
            raise ValueError('DNG 太大，無法附加描述檔。')
        f.seek(packet_offset)
        f.write(packet)
        f.seek(root_offset)
        new_entries = {tag:entry for tag, entry in tags if tag != 700}
        new_entries[700] = struct.pack(endian + 'HHII', 700, 1, len(packet), packet_offset)
        f.write(struct.pack(endian + 'H',len(new_entries)))
        f.write(b''.join(new_entries[k] for k in sorted(new_entries)) + next_ifd)
        f.flush()
        f.seek(4)
        f.write(struct.pack(endian + 'I', root_offset))
        f.flush()

def _raw_page(tif):
    if 50706 not in tif.pages[0].tags:
        raise ValueError('檔案缺少 DNG 標籤。')
    candidates = list(tif.pages)
    while candidates:
        page = candidates.pop(0)
        if page.photometric in (CFA, LINEAR_RAW) and not (page.subfiletype & 1):
            return page
        if page.pages is not None:
            candidates.extend(page.pages)
    raise ValueError('DNG 找不到主要 RAW 影像。')


def raw_page(path):
    with tifffile.TiffFile(path) as tif:
        page = _raw_page(tif)
        return int(page.photometric), int(page.compression), (page.imagewidth, page.imagelength)


def _of_the_sensor(path):
    """Whether a DNG has the picture as the sensor gave it: a mosaic, or one channel (a sensor without colour filters)."""
    with tifffile.TiffFile(path) as tif:
        page = _raw_page(tif)
        return page.photometric == CFA or page.samplesperpixel == 1

def find_adobe():
    choices = [os.environ.get('ADOBE_DNG_CONVERTER')]
    if sys.platform == 'darwin':
        for folder in (Path('/Applications'), Path.home() / 'Applications'):
            choices.append(folder / 'Adobe DNG Converter.app/Contents/MacOS/Adobe DNG Converter')
    if os.name == 'nt':
        for value in ('ProgramFiles', 'ProgramW6432', 'ProgramFiles(x86)'):
            root = os.environ.get(value)
            if root:
                folder = Path(root)
                choices.extend(folder / suffix for suffix in [
                    'Adobe/Adobe DNG Converter/Adobe DNG Converter.exe',
                    'Adobe/Adobe DNG Converter.exe', 'Adobe DNG Converter.exe'])
    return next((str(c) for c in choices if c and Path(c).is_file()), None)

def find_dnglab():
    own_asset = Path(__file__).with_name('assets')
    exe = 'dnglab.exe' if os.name == 'nt' else 'dnglab'
    given = os.environ.get('TONERELAY_DNGLAB')
    for path in (given, own_asset / exe, shutil.which(exe)):
        if path and Path(path).is_file():
            return str(path)
    return None

def _run_converter(command, dest):
    kwargs = {'creationflags': subprocess.CREATE_NO_WINDOW} if os.name == 'nt' else {}
    process = subprocess.run(command, capture_output=True, timeout=420, **kwargs)
    if process.returncode or not dest.is_file() or not dest.stat().st_size:
        detail = process.stderr.decode('utf-8', errors='replace').strip()
        raise ValueError((detail or 'RAW 轉換器未產生影像。')[-1100:])
    return raw_page(dest)

def _verify_sensor(source, dest):
    try:
        with open_raw(source) as first, open_raw(dest) as second:
            if not np.array_equal(first.raw_image, second.raw_image):
                raise ValueError('轉換前後的感光元件取樣值未完全相符。')
    except (LibRawError, ValueError, OSError) as exc:
        raise ValueError(f'無法驗證 RAW 取樣值。{exc}') from exc

def _camera_raw_copy(source, dest, embed_original, adobe_path=None):
    if source.suffix.lower() == '.dng':
        if not _of_the_sensor(source):
            raise ValueError('來源已是線性 DNG。請選原尺寸線性 DNG 或 TIFF。')
        shutil.copyfile(source, dest)
        return
    errors = []
    converter = find_dnglab()
    adobe = adobe_path or find_adobe()
    if not (converter or adobe):
        raise ValueError('未找到 DNGLab 或 Adobe DNG Converter。可在輸出視窗指定 Adobe DNG Converter。')
    if source.suffix.lower() == '.ori':     # (an .ORF under a name the converters need not know)
        with tempfile.TemporaryDirectory(prefix='.huewright-', dir=dest.parent, ignore_cleanup_errors=True) as folder:
            named = Path(folder) / (source.stem + '.orf')
            shutil.copyfile(source, named)
            _camera_raw_copy(named, dest, embed_original, adobe_path)
        return
    if converter:
        try:
            commands = [converter, 'convert', '-c', 'lossless', '--embed-raw',
                        str(bool(embed_original)).lower(), str(source), str(dest)]
            _, compression, _ = _run_converter(commands, dest)
            if not _of_the_sensor(dest) or compression not in RAW_COMPRESSION:
                raise ValueError('此檔未轉成感光元件拼色 DNG。')
            _verify_sensor(source, dest)
            return
        except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
            errors.append(f'DNGLab · {describe(exc)}')
            dest.unlink(missing_ok=True)
    if adobe:
        try:
            path = Path(adobe)
            if path.suffix == '.app':
                path = path / 'Contents/MacOS/Adobe DNG Converter'
            cli = [str(path), '-c', '-p1', '-d', str(dest.parent), '-o', dest.name]
            if embed_original:
                cli.append('-e')
            _, compression, _ = _run_converter([*cli, str(source)], dest)
            if not _of_the_sensor(dest) or compression not in RAW_COMPRESSION:
                raise ValueError('此檔未轉成感光元件拼色 DNG。')
            _verify_sensor(source, dest)
            return
        except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
            errors.append(f'Adobe · {describe(exc)}')
    raise ValueError('RAW 轉檔失敗。\n' + '\n'.join(errors))

def write_cube(path, cube):
    values = cube.transpose(2, 1, 0, 3).reshape(-1, 3)
    with Path(path).open('w', encoding='ascii', newline='\n') as file:
        file.write(f'TITLE "Huewright"\nLUT_3D_SIZE {len(cube)}\nDOMAIN_MIN 0 0 0\nDOMAIN_MAX 1 1 1\n')
        np.savetxt(file, values, fmt='%.8f')

def write_rendered_tiff(path, image, packet=None, *, compression='deflate', capture_tags=(), icc=None):
    tags = () if packet is None else ((700, 'B', len(packet), packet, True),)
    compressed = compression != 'none'
    tifffile.imwrite(path, image, photometric='rgb', metadata=None,
                     compression=compression if compressed else None, predictor=2 if compressed else None,
                     iccprofile=icc or SRGB_PROFILE.tobytes(), software='Huewright',
                     rowsperstrip=64, extratags=tags + capture_tags)

def _all_there(path):
    """A TIFF or DNG that was just written, on a disk that may have become full with it: NumPy hands the last pixels over when it closes its
    copy of the file, and says nothing when they find no room. Raises OSError, as any other write does."""
    size = os.stat(path).st_size
    with tifffile.TiffFile(path) as file:
        first = file.pages[0]
        for page in (first, *(first.pages or ())):
            if any(start + length > size for start, length in zip(page.dataoffsets, page.databytecounts)):
                raise OSError(errno.ENOSPC, os.strerror(errno.ENOSPC), str(path))


def _png_chunk(kind, payload):
    return struct.pack('>I', len(payload)) + kind + payload + struct.pack('>I', zlib.crc32(kind + payload))

def write_png16(path, image, packet, *, compression=4, exif=None, icc=None, name='sRGB ICC'):
    ok, encoded = cv2.imencode('.png', cv2.cvtColor(image, cv2.COLOR_RGB2BGR),
                               [cv2.IMWRITE_PNG_COMPRESSION, compression])
    if not ok:
        raise ValueError('無法編碼 16-bit PNG。')
    block = memoryview(encoded).cast('B')
    with Path(path).open('wb') as file:
        # IHDR is followed by the color profile and international XMP text chunks.
        file.write(block[:33])
        file.write(_png_chunk(b'iCCP', name.encode('latin-1') + b'\0\0' + zlib.compress(icc or SRGB_PROFILE.tobytes())))
        file.write(_png_chunk(b'iTXt', b'XML:com.adobe.xmp\0\0\0\0\0' + packet))
        if exif is not None:
            file.write(_png_chunk(b'eXIf', exif[6:]))
        file.write(block[33:])

def _resource_block(number, payload):
    return (b'8BIM' + struct.pack('>H2xI', number, len(payload))
            + payload + bytes(len(payload) % 2))

def write_psd16(path, image, packet, *, icc=None):
    h, w = image.shape[:2]
    if max(h, w) > 30000 or image.nbytes >= 2**31 - 1024*1024:
        raise ValueError('影像超出 PSD 尺寸限制，可改用 TIFF。')
    resources = (_resource_block(1039, icc or SRGB_PROFILE.tobytes()) + _resource_block(1060, packet))
    with Path(path).open('wb') as file:
        file.write(struct.pack('>4sH6xHIIHH', b'8BPS', 1, 3, h, w, 16, 3))
        file.write(struct.pack('>II', 0, len(resources)))
        file.write(resources)
        file.write(struct.pack('>IH', 0, 0))
        for channel in range(3):
            for y in range(0, h, 160):
                file.write(np.ascontiguousarray(image[y:y+160, :, channel], dtype='>u2').tobytes())

def _rational(data):
    return tuple(part for value in data for part in (round(value * 1000000), 1000000))

def write_linear_dng(path, image, packet=None):
    # XYZ D65 to linear sRGB, with a Bradford-adapted sRGB to XYZ D50 forward matrix.
    color_matrix = [3.2404542, -1.5371385, -0.4985314,
                    -0.9692660, 1.8760108, 0.0415560,
                     0.0556434, -0.2040259, 1.0572252]
    forward_matrix = [0.4360747, 0.3850649, 0.1430804,
                      0.2225045, 0.7168786, 0.0606169,
                      0.0139322, 0.0971045, 0.7141733]
    root_tags = [
        (271, 's', 0, 'Huewright', True), (272, 's', 0, 'Linear sRGB', True),
        (50706, 'B', 4, bytes((1, 4, 0, 0)), True),
        (50707, 'B', 4, bytes((1, 1, 0, 0)), True),
        (50708, 's', 0, 'Huewright Linear sRGB', True),
        (50721, '2i', 9, _rational(color_matrix), True),
        (50728, '2I', 3, (1, 1, 1, 1, 1, 1), True),
        (50730, '2i', 1, (0, 1), True),
        (50778, 'H', 1, 21, True),
        (50936, 's', 0, 'Huewright Linear sRGB', True),
        (50940, 'f', 4, (0., 0., 1., 1.), True),
        (50964, '2i', 9, _rational(forward_matrix), True),
    ]
    if packet is not None:
        root_tags.append((700, 'B', len(packet), packet, True))
    h, w = image.shape[:2]
    main_tags = [
        (50713, 'H', 2, (1, 1), True),
        (50714, 'H', 3, (0, 0, 0), True),
        (50717, 'I', 3, (65535, 65535, 65535), True),
        (50718, '2I', 2, (1, 1, 1, 1), True),
        (50719, 'I', 2, (0, 0), True),
        (50720, 'I', 2, (w, h), True),
        (50829, 'I', 4, (0, 0, h, w), True),
    ]
    thumbnail = (resize_photo(image, 256) >> 8).astype(np.uint8)
    linear = np.empty_like(image)
    for y in range(0, h, 128):
        linear[y:y + 128] = to_u16(srgb_to_linear(as_float(image[y:y + 128])))
    with tifffile.TiffWriter(path, byteorder='<') as tif:
        tif.write(thumbnail, photometric='rgb', subfiletype=1, subifds=1, metadata=None,
                  software='Huewright', extratags=root_tags)
        tif.write(linear, photometric=LINEAR_RAW, metadata=None, rowsperstrip=64, extratags=main_tags)

def _publish(outputs, destination):
    published = []
    try:
        for output in outputs:
            target = destination / output.name
            move_new(output, target)
            published.append(target)
    except Exception:                       # (a name that is taken: none of this photo's files stays)
        for target in published:
            target.unlink(missing_ok=True)
        raise
    return published

def safe_stem(stem):
    stem = re.sub(r'[<>:"/\\|?*\x00-\x1f]', '_', stem.strip()).strip('. ')[:96]
    # (macOS and Linux count a name in bytes, 255 at most: room for 200, the longest ending and a serial number)
    stem = stem.encode('utf-8')[:200].decode('utf-8', 'ignore').rstrip('. ')
    if not stem:
        raise ValueError('請輸入匯出檔名。')
    if re.fullmatch(r'(CON|PRN|AUX|NUL|CONIN\$|CONOUT\$|(COM|LPT)[0-9¹²³]) *(?:\..*)?', stem, re.IGNORECASE):
        stem = '_' + stem
    return stem


def photo_stem(source, suffix=''):
    """The name of a photo's output. A photo called ' .jpg' or '..jpg' leaves nothing to name it by: one such photo
    ended the whole batch, and could not be exported from the simple dialog, which has no field for the name."""
    name = Path(source).stem + suffix
    return safe_stem(name if name.strip('. ') else 'photo')


class _Written:
    """A file as Pillow gets it for a JPEG. By its number (`fileno`) Pillow writes a JPEG of a large photo in one call of the system and does not look
    how much of it was written: on a disk that became full with it the end was missing, and the export said that it was done (until 3.2)."""

    def __init__(self, file):
        self.write, self.flush = file.write, file.flush


_JPEG_BASE = []
_JPEG_TOP = {99: 3.5, 100: 3.}


def jpeg_tables(quality):
    """Quantisation tables for the two highest JPEG qualities; None below them (the encoder's own scale applies).

    The encoder's 100 divides every coefficient by 1 and its 99 by at most 2: files twice the size of what other
    editors write at their highest setting, for a difference nobody can see (owner's 40 MP photo, 2026-12-23: 38.9 MB
    against Lightroom's 19.5 MB; measured error 53.8 dB against 47.2 dB). 100 and 99 therefore use the standard
    tables at 3 % and 3.5 % of their size, between the encoder's 98 (4 %) and 99 (2 %): on that photo 100 gives
    the size and the error of Lightroom's highest setting (8.95 MB and 47.0 dB against 9.12 MB and 47.2 dB for a
    12 MP crop; 14.1 MB before). The tables are the JPEG standard's, scaled the way the encoder scales them."""
    scale = _JPEG_TOP.get(int(quality))
    if scale is None:
        return None
    if not _JPEG_BASE:
        from io import BytesIO
        from PIL import Image
        data = BytesIO()
        Image.new('RGB', (8, 8)).save(data, 'JPEG', quality=50)        # quality 50 is the unscaled standard pair
        with Image.open(BytesIO(data.getvalue())) as image:
            _JPEG_BASE.extend([list(image.quantization[0]), list(image.quantization[1])])
    return [[int(min(255, max(1, (value * int(scale * 10) + 500) // 1000))) for value in table] for table in _JPEG_BASE]


def jpeg_arguments(encoding):
    """`save` arguments for the JPEG of an export: the quality, or the tables that stand for 99 and 100."""
    tables = jpeg_tables(encoding.jpeg_quality)
    quality = {'quality': encoding.jpeg_quality} if tables is None else {'qtables': tables}
    return {**quality, 'subsampling': encoding.jpeg_subsampling}


def keeps_grain(kind, quality):
    """Whether a file of this type and quality still has the grain of `_encoder_rgb8` in it. Below, the compression takes it for noise
    and drops it, and its steps are as wide as before (measured on a gradient: from 0.41 of a step to 0.20 at 95, but to 0.52 at 92)."""
    return kind == 'jpeg' and quality >= 95 or kind == 'webp' and quality >= 100


def _encoder_rgb8(image, smooth=False):
    """8 bits for JPEG and WebP. `smooth`: what lies between two of their steps becomes a mixture of both, in place of a line where
    one ends and the next begins (`_grain`). A colour that is one of the steps stays as it is, white and a border too."""
    output = np.empty(image.shape, dtype=np.uint8)
    grain = None
    if smooth:
        grain = _grain()
        grain = np.tile(grain, (1, image.shape[1] // grain.shape[1] + 1))[:, :image.shape[1], None]     # (one for all three: no colour in it)
    for start in range(0, len(image), 128):
        stripe = image[start:start + 128].astype(np.uint32)
        output[start:start + 128] = (stripe + (128 if grain is None else grain[start % 256:start % 256 + len(stripe)])) // 257
    return Image.fromarray(output)


@lru_cache(maxsize=1)
def _grain(side=256):
    """What is added before the division: every number from 0 to 256 equally often, neighbours unlike each other, so that the grain
    is as fine as it can be. The same in every run and on every computer: whole numbers only, and `RandomState` is frozen for good."""
    rank = np.random.RandomState(3202).permutation(side * side).reshape(side, side).astype(np.int64)
    near = 1, 6, 15, 20, 15, 6, 1
    for _ in range(3):                      # each takes its place by how it differs from those around it
        around = rank
        for axis in (0, 1):
            around = sum(weight * np.roll(around, step - 3, axis) for step, weight in enumerate(near))
        order = np.argsort((rank * sum(near) ** 2 - around).ravel(), kind='stable')
        rank = np.empty(side * side, np.int64)
        rank[order] = np.arange(side * side)
        rank = rank.reshape(side, side)
    return (rank * 257 // rank.size).astype(np.uint32)


def _remove_left_overs(destination, age=24 * 3600):
    """Folders and files of this name are the unfinished output of a program that was ended (a crash, a power cut):
    up to hundreds of megabytes that stayed among the user's pictures. Another window may be at work: old ones only."""
    try:
        entries = [entry for entry in os.scandir(destination) if re.fullmatch(r'\.tonerelay-[a-z0-9_]{8}', entry.name)]
    except OSError:
        return
    for entry in entries:
        try:
            if time() - entry.stat(follow_symlinks=False).st_mtime < age:
                continue
            if entry.is_dir(follow_symlinks=False):
                shutil.rmtree(entry.path, ignore_errors=True)
            elif entry.is_file(follow_symlinks=False):
                os.unlink(entry.path)
        except OSError:
            continue


@contextmanager
def _stage(destination):
    if destination not in _SEEN:            # (once a session for a folder, not for every photo of a batch)
        _SEEN.add(destination)
        _remove_left_overs(destination)
    # (a folder that a virus scanner or a sync program still looks into on Windows must not turn a finished export
    # into a failed one)
    with tempfile.TemporaryDirectory(prefix='.tonerelay-', dir=destination, ignore_cleanup_errors=True) as directory:
        _UNFINISHED.add(directory)
        try:
            yield Path(directory)
        finally:
            _UNFINISHED.discard(directory)


_SEEN = set()
_UNFINISHED = set()         # the folders where files are being written before they are moved to their place


def discard_unfinished():
    """The program ends while an export runs: take its unfinished files out of the user's folder."""
    for folder in tuple(_UNFINISHED):
        shutil.rmtree(folder, ignore_errors=True)


@dataclass(frozen=True)
class Target:
    """One version of a photo that is to be written: where, under which name and as what. `name`: what the user calls the
    version ('' where there is only one); the progress says it. `take`: a function that is given the finished full-size
    picture, to read, in place of any file (a collage takes its photos this way)."""
    destination: Path | None
    stem: str
    formats: Formats
    name: str = ''
    take: object = None


@dataclass(eq=False)
class Outcome:
    """What became of a `Target`: the files in their place, or why there are none."""
    target: Target
    outputs: list = field(default_factory=list)
    error: Exception | None = None
    done: bool = False
    stem: str = ''                  # what follows is of the export while it runs
    stage: Path | None = None       # the folder the files are made in
    files: list = field(default_factory=list)


def _lightly(error):
    """The error without the frames it came through: they hold pictures of hundreds of megabytes."""
    link = error
    while link is not None:
        link.__traceback__ = None
        link = link.__cause__ or link.__context__
    return error


class _On:
    """What is done for one version, for `_Work.on`. (Not a generator: its frame would hold the error that holds it.)"""

    def __init__(self, work, outcome):
        self.work, self.outcome = work, outcome

    def __enter__(self):
        return self.outcome

    def __exit__(self, _kind, error, _trace):
        self.work.current = None
        if not isinstance(error, Exception):
            return False
        self.outcome.error = error
        if self.outcome.stage is not None:  # (after a full disk the next version needs the room)
            with suppress(OSError):
                for file in self.outcome.stage.iterdir():
                    file.unlink()
        if len(self.work.outcomes) > 1:
            _lightly(error)
        return not isinstance(error, CancelledError)


class _Work:
    """The versions of one photo while they are exported. What goes wrong inside `on(outcome)` is the end of that version
    only; what goes wrong anywhere else, and a cancelled export, is the end of all that are not finished. The finished
    ones stay, the others leave nothing behind."""

    def __init__(self, targets, progress):
        self.outcomes, self.tell, self.current = [Outcome(target) for target in targets], progress, None
        self.folders = ExitStack()

    def __enter__(self):
        for outcome in self.outcomes:
            if outcome.target.take is not None:
                continue
            with self.on(outcome):
                destination = Path(outcome.target.destination).resolve()
                if not destination.is_dir():
                    raise ValueError('請指定已存在的輸出資料夾。')
                outcome.stem = safe_stem(outcome.target.stem)
                outcome.stage = self.folders.enter_context(_stage(destination))
        return self

    def __exit__(self, _kind, error, _trace):
        if isinstance(error, Exception):
            for outcome in self.left():
                outcome.error = error if len(self.outcomes) == 1 else _lightly(error)
        self.folders.close()
        return isinstance(error, Exception)

    def left(self, wanted=None):
        """The versions that are neither finished nor given up; with `wanted`, those whose formats have it."""
        return [outcome for outcome in self.outcomes if outcome.error is None and not outcome.done
                and (wanted is None or getattr(outcome.target.formats, wanted))]

    def on(self, outcome):
        self.current = outcome
        return _On(self, outcome)

    def say(self, text):
        name = self.current.target.name if self.current is not None else ''
        self.tell(f'版本 {self.outcomes.index(self.current) + 1}/{len(self.outcomes)} · {name} · {text}' if name else text)


def export_photo(source, destination, stem, formats, cube, *arguments, **options):
    """One version of a photo: the files, or the error it failed with. For the arguments see `export_targets`."""
    outcome, = export_targets(source, (Target(destination, stem, formats),), cube, *arguments, **options)
    return _delivered(outcome)


def _delivered(outcome):
    error, outcome.error = outcome.error, None
    if error is None:
        return outcome.outputs
    try:
        raise error
    finally:
        del error                           # (or it and its frames would hold each other, and the pictures in them)


def export_targets(source, targets, cube, optics=Optics(), retouch=Retouch(),
                   strokes=(), analysis=None, adobe_path=None, progress=lambda _s: None, *,
                   state=None, render_workers=1, developed=None, light_frame=None):
    """An `Outcome` for each `Target`. The photo is opened, developed and computed once, at full size, whatever the
    versions ask for; then each of them is written from that picture, one after the other, and moved to its place before
    the next one is begun.

    `developed`: a callable that returns the photo already developed at full size with the state's RAW and
    negative options (the frame the window keeps for its zoomed view), or None to develop it here. The frame
    is only read. `light_frame`: the photo at the preview's size with these options, when the caller has it; the
    lamps of version 2 take their scene from it (light_scene.py). Without it, it is developed here: the same pixels."""
    source = Path(source).resolve()
    with _Work(targets, progress) as work:
        progress = work.say
        for outcome in work.left('raw_dng'):
            with work.on(outcome):
                if source.suffix.lower() not in RAW_EXTS:
                    raise ValueError('保留 RAW 的 DNG 需要 RAF、ARW 或其他相機 RAW 來源。')
                progress('正在無損轉存 RAW…')
                dng = outcome.stage / (outcome.stem + '_RAW.dng')
                _camera_raw_copy(source, dng, outcome.target.formats.embed_original, adobe_path)
                look = adobe_look(state, outcome.stem) if state is not None else make_look(cube, outcome.stem)
                embed_xmp_in_dng(dng, lambda old: editable_packet(state, look, old)
                                 if state is not None else photo_xmp(look, old))
                raw_page(dng)
                profile = outcome.stage / (outcome.stem + '_Profile.xmp')
                profile.write_bytes(creative_profile(look))
                outcome.files.extend([dng, profile])
        settings = state or EditSettings()

        def decode_progress(stage, done, total):
            progress(f'{stage} {done} / {total}' if total else stage)

        editable = work.left('editable_dng')
        if editable:
            progress('正在解碼原尺寸影像…')
            base = load_photo(source, raw_options=settings.raw, progress=decode_progress).image
            loose = state is None           # (settings without a record: the look is the cube)
            if loose:
                state = EditSettings(optics=optics, portrait=retouch, strokes=tuple(strokes))
            for outcome in editable:
                with work.on(outcome):
                    progress('正在寫入可續編 DNG 與內嵌設定…')
                    dng = outcome.stage / (outcome.stem + '_Editable.dng')
                    look = make_look(cube, outcome.stem) if loose else adobe_look(state, outcome.stem)
                    write_linear_dng(dng, base, editable_packet(replace(state, raw=LEGACY), look, linear=True))
                    raw_page(dng)
                    outcome.files.append(dng)
        if work.left('rendered'):
            effective = state.film.apply_optics(optics) if state is not None else optics
            effective = scene_effects.facing(effective, settings.geometry)
            effective = colour_range.on_frame(effective, settings.raw, settings.negative, lambda: as_shot_kelvin(source, settings.raw), source)
            skied = effective.sky.active or effective.scene_effects.active
            lit = relight2.active(effective)
            scene = None
            # 3.1: a photo that was never opened is analysed on the frame the window would show, so that the file has the
            # marks the photo gets once it is opened.
            unseen = analysis is None and on_the_window(retouch)
            first = look_first(retouch, analysis, bool(settings.raw.vignetting))
            regional = state is not None and state.match is not None and bool(state.match_regions)
            if editable and settings.negative.mode == 'off':
                image = base
            else:
                if editable:
                    del base
                if (lit or unseen or first or regional or skied) and light_frame is None and source.suffix.lower() in RAW_EXTS:
                    # (before the full-size develop, whose working frames would lie in memory beside this one's)
                    light_frame = light_scene.frame(source, None, settings.raw, settings.negative)
                progress('正在解碼原尺寸影像…')
                image = None
                if developed is not None:
                    try:
                        image = developed()
                    except Exception:           # noqa: BLE001 - the window's frame failed: develop the file here
                        image = None
                    if image is not None:
                        image = image.view()
                        image.flags.writeable = False       # shared with the zoomed view
                if image is None:
                    image = load_photo(source, raw_options=settings.raw, negative=settings.negative,
                                       progress=decode_progress).image
            if lit or unseen or first or regional or skied:
                light_frame = light_scene.frame(source, image, settings.raw, settings.negative, light_frame)
            if unseen:
                progress('正在分析人物（每張照片一次，約數秒）…')
                analysis = analyze_people(light_frame)
                if retouch.needs_pose:
                    analysis = analyze_pose(light_frame, analysis)
            if first and analysis is not None:
                look_on(light_frame, retouch, analysis)
            progress('正在套用局部修飾和顏色…')
            v2_analysis = None
            if retouch.v2.active:
                from .portrait_v2 import studio as pv2
                if pv2.missing():
                    raise ValueError('人像 V2 模型尚未下載，請在人像修飾 › 人像 V2 下載後再匯出。')
                progress('人像 V2 · 分析原尺寸人物…')
                v2_analysis = pv2.analyze(image)
            image = render_retouch(image, retouch, strokes, analysis)
            if v2_analysis is not None:
                progress('人像 V2 · 套用調整…')
                image = pv2.apply(image, retouch.v2, v2_analysis)
            try:
                depth, _ = resolve_render_depth(image, effective, gpu=accelerator.enabled, progress=progress)
                if lit:
                    # (a repair reports its steps with their number; this function's `progress` takes a sentence)
                    scene, _ = light_scene.for_photo(light_frame, effective, retouch, tuple(strokes), analysis,
                                                     gpu=accelerator.enabled,
                                                     progress=lambda stage, *_: progress(stage))
            except ValueError as error:
                from .depth import ready
                if ready():
                    raise
                # 3.0: said with the name of the effect (it was only 請先在模型庫安裝 Depth Anything V2 Small). The
                # export stops, like one with an AI mask whose model is missing: a file without the lighting
                # would look like the finished photo.
                raise ValueError('這張照片的 AI 打光需要深度模型。請先在模型庫安裝 Depth Anything V2 Small，'
                                 '或關閉打光後再匯出。') from error
            new_sky = effects = None
            on = dict(made=image, own={}) if v2_analysis is not None else {}
            if effective.scene_effects.active:
                effects = scene_effects.plan(light_frame, effective.scene_effects, retouch, tuple(strokes), analysis,
                                             progress=lambda text, *_: progress(text), **on)
            if effective.sky.active:
                # (raises where the picture or the model is missing: a file with the old sky would look like the finished photo)
                new_sky = sky.plan(light_frame, effective.sky, retouch, tuple(strokes), analysis, progress=lambda text, *_: progress(text),
                                   **on)
                if not new_sky.area.found:
                    progress(sky.NO_SKY)
            lens_maps = None
            if effective.lens.active:
                from .lens_analysis import analyze
                lens_maps = analyze(image, effective.lens, gpu=accelerator.enabled, progress=progress,
                                    path=source, geometry_changed=bool(strokes) or retouch.shape != Retouch().shape)
            guard = None
            if state is not None and state.match_guard is not None and state.match is not None:
                from .color import build_cube
                from .content_guard import plan
                progress('正在分析內容保護區域…')
                base = build_cube(None, state.tone / 100, state.chroma / 100, state.skin / 100, state.grade,
                                  size=len(cube), film=state.film)
                guard = plan(image, state.match_guard, base)
            parts, laid = None, cube
            if regional:
                # On parts of the person only: the photo gets the edit without the match, the parts their own cubes.
                # (`cube` stays the match of the whole photo: a .cube or a profile has no places.)
                from . import match_region
                from .color import build_cube
                settings_of_cube = state.tone / 100, state.chroma / 100, state.skin / 100, state.grade
                laid = build_cube(None, *settings_of_cube, film=state.film)
                parts = match_region.plan(
                    match_region.on_photo(light_frame, retouch, tuple(strokes), analysis, progress=lambda text, *_: progress(text)),
                    match_region.cubes(state.match, state.match_regions, *settings_of_cube, film=state.film), laid)
            image = render_color(image, laid, effective, workers=render_workers, depth=depth, guard=guard, light_scene=scene,
                                 parts=parts, sky=new_sky, effects=effects,
                                 lens_maps=lens_maps, lens_progress=lambda i, n: progress(f'鏡頭模糊 · CPU {i}/{n}'),
                                 rays_progress=progress)
            if state is not None:
                image = apply_geometry(image, state.geometry)  # turns, straighten, perspective: of the finished picture
                image = crop_pixels(image, state.crop)        # the crop is a window on that
            image = image.view()
            image.flags.writeable = False                     # each version starts from this same picture
            facts = {}

            def metadata():
                if source not in facts:
                    facts[source] = read_metadata(source)
                return facts[source]
            for outcome in work.left('rendered'):
                with work.on(outcome):
                    if outcome.target.take is not None:
                        outcome.target.take(image)
                        outcome.done = True
                        continue
                    _write_rendered(image, outcome, state, metadata, progress)
                    _finish(outcome, cube, progress)
        for outcome in work.left():
            with work.on(outcome):
                _finish(outcome, cube, progress)
    return work.outcomes


def _finish(outcome, cube, progress):
    if outcome.target.formats.cube:
        target = outcome.stage / (outcome.stem + '.cube')
        write_cube(target, cube)
        outcome.files.append(target)
    if not outcome.files:
        raise ValueError('請至少勾選一種匯出格式。')
    progress('正在整理輸出檔案…')
    outcome.outputs = _publish(outcome.files, Path(outcome.target.destination).resolve())
    outcome.done = True


def export_picture(picture, target, progress=lambda _s: None):
    """A picture that was put together already (a collage), as the files of one `Target`; nothing is known of a camera."""
    with _Work((target,), progress) as work:
        for outcome in work.left():
            with work.on(outcome):
                _write_rendered(picture, outcome, None, lambda: ({}, {}, {}), work.say)
                _finish(outcome, None, work.say)
    return _delivered(work.outcomes[0])


def _write_rendered(image, outcome, state, metadata, progress):
    """The files of one version from the finished full-size picture, which is only read. Everything that depends on the
    size of the output happens here and nowhere before: the reduction, the sharpening of what was reduced, the watermark."""
    formats, stage, stem, outputs = outcome.target.formats, outcome.stage, outcome.stem, outcome.files
    packet = rendered_packet()
    if formats.linear_dng:
        progress('正在寫入 16-bit 線性 DNG…')
        dng = stage / (stem + output_tail('_Rendered.dng', formats))
        write_linear_dng(dng, image, rendered_packet(state))
        raw_page(dng)
        _all_there(dng)
        outputs.append(dng)
    if formats.flattened and formats.frame is not None:
        from . import social_layout
        progress('正在處理輸出尺寸、銳化與浮水印…')
        image = social_layout.framed(image, formats.frame, formats.long_edge, formats.watermark, sharpening=formats.sharpening)
    elif formats.flattened and (formats.long_edge or formats.watermark is not None or formats.sharpening.active):
        progress('正在處理輸出尺寸、銳化與浮水印…')
        image = finish_output(image, formats.long_edge, formats.watermark, sharpening=formats.sharpening)
    icc = None                                  # (that of sRGB, and nothing of the picture is touched)
    if formats.flattened and formats.space != colour_spaces.USUAL:
        # Last of all: the borders, the watermark and the reduction were made in sRGB like the photo, and go along.
        progress('正在轉換色彩空間…')
        image, icc = colour_spaces.convert(image, formats.space), colour_spaces.profile(formats.space)
    exif, capture_tags = None, ()
    encoding = formats.encoding
    if formats.flattened and encoding.preserve_metadata:
        found = metadata()
        packet, exif, capture_tags = embed_export_metadata(packet, found, image.shape, formats.space)
        if not any(found):
            progress('來源沒有可匯出的拍攝和著作資料。')
    if formats.tiff:
        progress('正在寫入 16-bit TIFF…')
        tif = stage / (stem + output_tail('_Rendered.tif', formats))
        write_rendered_tiff(tif, image, packet, compression=encoding.tiff_compression,
                            capture_tags=capture_tags, **({} if icc is None else {'icc': icc}))
        _all_there(tif)
        outputs.append(tif)
    if formats.png:
        progress('正在寫入 16-bit PNG…')
        target = stage / (stem + output_tail('_Rendered.png', formats))
        write_png16(target, image, packet, compression=encoding.png_compression, exif=exif,
                    **({} if icc is None else {'icc': icc, 'name': colour_spaces.SPACES[formats.space].name}))
        outputs.append(target)
    if formats.psd:
        progress('正在寫入 16-bit 平面 PSD…')
        target = stage / (stem + output_tail('_Rendered.psd', formats))
        write_psd16(target, image, packet, **({} if icc is None else {'icc': icc}))
        outputs.append(target)
    if formats.jpeg or formats.webp:
        for name, wanted, limit in (('WebP', formats.webp, 16383), ('JPEG', formats.jpeg, 65500)):
            if wanted and max(image.shape[:2]) > limit:
                raise ValueError(f'{name} 的長邊上限是 {limit} px，這張是 {max(image.shape[:2])} px。'
                                 '請縮小輸出尺寸，或改用 TIFF。')
        extra = {'icc_profile': icc or SRGB_PROFILE.tobytes(), 'xmp': packet}
        if exif is not None:
            extra['exif'] = exif
        if formats.jpeg:
            progress('正在寫入 JPEG…')
            target = stage / (stem + output_tail('_Rendered.jpg', formats))
            smooth = formats.smooth and keeps_grain('jpeg', encoding.jpeg_quality)
            rgb = _encoder_rgb8(image, smooth)
            with open(target, 'xb') as file:
                rgb.save(_Written(file), 'JPEG', **jpeg_arguments(encoding), **extra)
            outputs.append(target)
        if formats.webp:
            progress('正在寫入 WebP…')
            target = stage / (stem + output_tail('_Rendered.webp', formats))
            smooth = formats.smooth and encoding.webp_lossless
            rgb = _encoder_rgb8(image, smooth)
            rgb.save(target, lossless=encoding.webp_lossless, quality=encoding.webp_quality,
                     method=4, **extra)
            outputs.append(target)
