"""Where the eyes are in a photo (3.1, culling part A), from the camera's own JPEG: docs/studio/CULLING-3.1.md.

Nothing here says whether an eye is sharp: it says where to look, and gives the picture to look at.
"""
from collections import OrderedDict
from contextlib import closing
from dataclasses import dataclass, replace
from io import BytesIO
import json
import os
from pathlib import Path
import sqlite3
import struct
from threading import Lock, Semaphore, local
from time import time

import cv2
import numpy as np
from PIL import Image, ImageOps

from . import eyes_camera, imaging
from .edit_state import file_signature, same_file
from .portrait_landmarks import EYE_OPENINGS, SIDE, _landmarker, _window
from .thumbnail_cache import content_of

VERSION = 1             # of the search: raise it when `find` answers otherwise, and what was kept is searched again


@dataclass(frozen=True)
class Eye:
    """The centre of an eye and half its width, as fractions: `x`, `y` of the picture's width and height as it is seen
    (turned), `radius` of its short side."""
    x: float
    y: float
    radius: float


@dataclass(frozen=True)
class Face:
    """`box`: (left, top, right, bottom) in fractions; `eyes`: none, one or two `Eye`; `score`: 0 to 1."""
    box: tuple
    eyes: tuple = ()
    score: float = 1.


@dataclass(frozen=True)
class Found:
    """`source`: how the place was found: 'user' (put there by hand), 'camera' (the camera wrote it down), 'faces' (our own
    search), 'focus' (no face: the camera's focus point), 'none' (nothing: the middle of the picture). `point`: the place to
    look at, the nearer eye of the main face; `span`: how much around it belongs to it (both eyes), as a fraction of the
    short side; `faces`: all faces, the main one first; `focus`: the camera's focus point or None; `size`: (width, height)
    in pixels of the picture `crop` cuts from, as it is seen."""
    source: str
    point: tuple
    span: float
    faces: tuple = ()
    focus: tuple | None = None
    size: tuple = (0, 0)


# ---- the picture -------------------------------------------------------------------------------------------------------

PLAIN_SPAN = .25                # around a point that is no eye
WHOLE = 36e6                    # pixels: up to here the search takes the JPEG in full, and `crop` gets its part for nothing
HEAVY = 40e6                    # above, one picture at a time is in memory in full
LARGEST = 250e6                 # and beyond that none (the limit of `imaging` for any picture)
KEPT = 192 << 20                # bytes of decoded pieces that are kept
KEPT_ONE = 100 << 20            # of one of them
PIECE = 1920, 1440              # pixels that are decoded and kept around a place at least
SEARCHED = 1600                 # the long side of the picture that is searched, about
_UNREADABLE = (OSError, ValueError, TypeError, EOFError, SyntaxError, IndexError, KeyError, struct.error, cv2.error,
               MemoryError, ArithmeticError, RuntimeError, Image.DecompressionBombError, imaging.rawpy.LibRawError)
_heavy = Semaphore(1)


class _Cancelled(Exception):
    pass


@dataclass(frozen=True)
class _Head:
    """What the header of a JPEG says: its size, the samples of a pixel, where the frame's header is, where the coded data
    begin, the units (`unit` pixels) between two restart marks (0: none), the colour profile."""
    width: int
    height: int
    samples: int
    frame: int
    data: int
    progressive: bool
    restart: int
    unit: tuple
    profile: bytes | None


def _jpeg_head(data):
    at, frame, restart, profile = 2, None, 0, {}
    while at + 4 <= len(data):
        if data[at] != 0xff:
            return None
        kind, size = data[at + 1], struct.unpack_from('>H', data, at + 2)[0]
        if kind == 0xff:
            at += 1
            continue
        if 0xc0 <= kind <= 0xc2:
            _, height, width, samples = struct.unpack_from('>BHHB', data, at + 4)
            factors = [data[at + 11 + 3 * index] for index in range(samples)]
            frame = at, width, height, samples, kind == 0xc2, factors
        elif kind == 0xdd:
            restart, = struct.unpack_from('>H', data, at + 4)
        elif kind == 0xe2 and data[at + 4:at + 16] == b'ICC_PROFILE\0':
            profile[data[at + 16]] = bytes(data[at + 18:at + 2 + size])
        elif kind == 0xda:
            if frame is None:
                return None
            begin, width, height, samples, progressive, factors = frame
            wide, high = max(f >> 4 for f in factors), max(f & 15 for f in factors)
            unit = (8 * wide, 8 * high) if samples > 1 else (8, 8)
            return _Head(width, height, samples, begin, at + 2 + size, progressive, restart, unit,
                         b''.join(profile[k] for k in sorted(profile)) or None)
        at += 2 + size
    return None


def _decoded(data):
    image = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR_RGB | cv2.IMREAD_IGNORE_ORIENTATION)
    if image is None:
        raise OSError('the JPEG cannot be decoded')
    return image


def _with_size(data, head, width, height, end):
    """The header of the JPEG with another size, and nothing of its coded data."""
    at = head.frame + 5
    return data[:at] + struct.pack('>HH', height, width) + data[at + 4:end]


def _between_marks(data, head, left, top, right, bottom):
    """(left, top, pixels) with the part of the picture that is asked for, from the JPEG's restart marks; None when it has
    none or they are not where they should be.

    A camera that writes restart marks (Fujifilm, Olympus, Pentax: every 4 units) lets the decoder start anew at each of
    them. So the marks around the place are kept and everything else is left out: a small JPEG with the same pixels."""
    if not head.restart or head.progressive or head.samples != 3:
        return None
    across, down = -(-head.width // head.unit[0]), -(-head.height // head.unit[1])
    count = -(-across * down // head.restart)
    coded = np.frombuffer(data, np.uint8, offset=head.data)
    marks = np.flatnonzero(coded[:-1] == 0xff)
    marks = marks[(coded[marks + 1] & 0xf8) == 0xd0]
    if len(marks) != count - 1 or np.any((coded[marks + 1] & 7) != np.arange(len(marks)) % 8):
        return None
    starts, ends = np.r_[0, marks + 2], np.r_[marks, len(coded)]
    first, last = top // head.unit[1], min(down, -(-bottom // head.unit[1]))
    if across % head.restart == 0:
        row = across // head.restart
        step = head.restart * head.unit[0]
        begin, stop = left // step, min(row, -(-right // step))
        pieces = [index for line in range(first, last) for index in range(line * row + begin, line * row + stop)]
        left, width = begin * step, min(head.width, stop * step) - begin * step
    else:                                       # the marks do not fall on the ends of the lines: whole lines
        while first * across % head.restart:
            first -= 1
        pieces = range(first * across // head.restart, min(count, -(-last * across // head.restart)))
        left, width = 0, head.width
    top, height = first * head.unit[1], min(head.height, last * head.unit[1]) - first * head.unit[1]
    parts = [_with_size(data, head, width, height, head.data)]
    for number, index in enumerate(pieces):
        if number:
            parts.append(bytes((0xff, 0xd0 + (number - 1) % 8)))
        parts.append(data[head.data + starts[index]:head.data + ends[index]])
    parts.append(b'\xff\xd9')
    image = _decoded(b''.join(parts))
    return (left, top, image) if image.shape == (height, width, 3) else None


def _part(data, head, left, top, right, bottom):
    """(left, top, pixels) of a JPEG with at least the part that is asked for."""
    # The colours of two neighbouring units are smoothed into each other: a margin, or the piece's edge differs.
    margin = 16
    left, top = max(0, left - margin), max(0, top - margin)
    right, bottom = min(head.width, right + margin), min(head.height, bottom + margin)
    if (right - left) * (bottom - top) < .6 * head.width * head.height:
        try:
            found = _between_marks(data, head, left, top, right, bottom)
        except (cv2.error, OSError, ValueError, IndexError):
            found = None
        if found is not None:
            return found
    if not head.progressive and head.samples in (1, 3) and bottom < .9 * head.height:
        # Without marks the decoder has to go through all that comes before, but not through what comes after.
        # (The end mark is left out: the decoder would look for it, and write a line about all it passes to the console.)
        height = min(head.height, -(-bottom // head.unit[1]) * head.unit[1])
        try:
            image = _decoded(_with_size(data, head, head.width, height, max(0, data.find(b'\xff\xd9', head.data))))
            if image.shape[:2] == (height, head.width):
                return 0, 0, image
        except (cv2.error, OSError):
            pass
    return 0, 0, _decoded(data)


@dataclass(frozen=True)
class _Photo:
    """A photo's picture: `jpeg` when it is a JPEG in the file; the size as it is stored; how it is turned."""
    path: str
    stamp: tuple
    width: int
    height: int
    orientation: int = 1
    jpeg: eyes_camera.Jpeg | None = None

    @property
    def seen(self):
        return (self.height, self.width) if self.orientation > 4 else (self.width, self.height)


def _photo(path):
    """The `_Photo` of a file, or None when it has no picture that can be read quickly."""
    path = Path(path)
    stat = path.stat()
    stamp = stat.st_size, stat.st_mtime_ns
    jpeg = eyes_camera.jpeg(path)
    if jpeg is not None:
        if jpeg.width * jpeg.height > LARGEST:
            return None
        return _Photo(str(path), stamp, jpeg.width, jpeg.height, jpeg.orientation, jpeg)
    suffix = path.suffix.lower()
    if suffix in imaging.RAW_EXTS or suffix not in imaging.PHOTO_EXTS:
        return None
    if suffix in imaging.HEIF_EXTS:
        import pillow_heif
        with path.open('rb') as file:
            width, height = pillow_heif.open_heif(file).size
    else:
        with Image.open(path) as image:
            width, height = image.size
            if image.format == 'TIFF':              # (Pillow turns this one by itself, and says so before it does)
                width, height = image.tag_v2.get(256, width), image.tag_v2.get(257, height)
            if image.getexif().get(eyes_camera.ORIENTATION, 1) > 4:
                width, height = height, width
    if not 0 < width * height <= LARGEST:
        return None
    return _Photo(str(path), stamp, width, height)          # (decoded as it is seen)


def _bytes(photo):
    with open(photo.path, 'rb') as file:
        file.seek(photo.jpeg.start)
        data = file.read(photo.jpeg.length)
    if len(data) < 1024:
        raise OSError('the file ends early')
    return data


def _open_whole(photo):
    """All of a file that is not a JPEG: uint8 sRGB, as it is seen."""
    path = Path(photo.path)
    if path.suffix.lower() in imaging.HEIF_EXTS:
        import pillow_heif
        with path.open('rb') as file:
            image = pillow_heif.open_heif(file, convert_hdr_to_8bit=True).to_pillow()
        return np.asarray(imaging._to_srgb(image, image.info.get('icc_profile')).convert('RGB'))
    with Image.open(path) as image:
        if image.mode in ('1', 'L', 'LA', 'P', 'RGB', 'RGBA', 'RGBX', 'CMYK') and not (
                image.format == 'TIFF' and image.tag_v2.get(284) == 2) and not (
                image.format == 'PNG' and _sixteen_bits(path)):
            ImageOps.exif_transpose(image, in_place=True)       # (no copy of a large picture where none is needed)
            image = imaging._to_srgb(image, image.info.get('icc_profile'))
            return np.asarray(image if image.mode == 'RGB' else image.convert('RGB'))
    return (imaging.load_photo(path).image >> 8).astype(np.uint8)


def _sixteen_bits(path):
    with open(path, 'rb') as file:
        return file.read(26)[24:25] == b'\x10'


class _Pieces:
    """Decoded parts of pictures, the last ones used: at most `KEPT` bytes, for any number of threads."""

    def __init__(self, limit=None):
        self.limit, self.lock, self.held, self.bytes = limit, Lock(), OrderedDict(), 0

    def get(self, photo, left, top, right, bottom):
        """(left, top, pixels, profile) of a piece that holds the rectangle, or None."""
        with self.lock:
            piece = self.held.get(photo.path)
            if piece is None or piece[0] != photo.stamp:
                return None
            _, x, y, pixels, _ = piece
            if left < x or top < y or right > x + pixels.shape[1] or bottom > y + pixels.shape[0]:
                return None
            self.held.move_to_end(photo.path)
            return piece[1:]

    def put(self, photo, left, top, pixels, profile):
        limit = KEPT if self.limit is None else self.limit
        with self.lock:
            former = self.held.pop(photo.path, None)
            if former is not None:
                self.bytes -= former[3].nbytes
            if pixels.nbytes > min(KEPT_ONE, limit):
                return
            self.held[photo.path] = photo.stamp, left, top, pixels, profile
            self.bytes += pixels.nbytes
            while self.bytes > limit:
                self.bytes -= self.held.popitem(last=False)[1][3].nbytes

    def clear(self):
        with self.lock:
            self.held.clear()
            self.bytes = 0


_pieces = _Pieces()


def release():
    """Give back the decoded pieces: nobody looks at eyes any more. What was found stays."""
    _pieces.clear()


def _keep_around(photo, image, offset, rectangle, profile):
    """Keep of a decoded picture (its corner at `offset`) what lies around the rectangle, `PIECE` at least."""
    x0, y0 = offset
    if image.nbytes <= PIECE[0] * PIECE[1] * 3:
        _pieces.put(photo, x0, y0, image, profile)
        return
    spans = []
    for low, high, least, start, length in ((rectangle[0], rectangle[2], PIECE[0], x0, image.shape[1]),
                                            (rectangle[1], rectangle[3], PIECE[1], y0, image.shape[0])):
        more = max(0, least - (high - low))
        low = max(start, low - more // 2)
        high = min(start + length, max(high, low + least))
        spans.append((max(start, min(low, high - least)), high))
    (left, right), (top, bottom) = spans
    _pieces.put(photo, left, top, image[top - y0:bottom - y0, left - x0:right - x0].copy(), profile)


def _stored(photo, left, top, right, bottom):
    """((left, top), pixels, profile) of the picture as it is stored, with at least the rectangle that is asked for."""
    held = _pieces.get(photo, left, top, right, bottom)
    if held is not None:
        return held[:2], held[2], held[3]
    grown = []
    for low, high, least, length in ((left, right, PIECE[0], photo.width), (top, bottom, PIECE[1], photo.height)):
        more = max(0, least - (high - low)) // 2
        grown += [max(0, low - more), min(length, high + more)]
    x0, x1, y0, y1 = grown
    large = photo.width * photo.height > HEAVY
    if large:
        _heavy.acquire()
    try:
        if photo.jpeg is None:
            offset, image, profile = (0, 0), _open_whole(photo), None
        else:
            data = _bytes(photo)
            head = _jpeg_head(data)
            if head is None:
                raise OSError('not a JPEG')
            if head.samples == 4:
                offset, image, profile = (0, 0), _four_colours(data), None
            else:
                x, y, image = _part(data, head, x0, y0, x1, y1)
                offset, profile = (x, y), head.profile
        if image.shape[0] + offset[1] < bottom or image.shape[1] + offset[0] < right:
            raise OSError('the picture is smaller than its header says')
        _keep_around(photo, image, offset, (left, top, right, bottom), profile)
        return offset, image, profile
    finally:
        if large:
            _heavy.release()


def _four_colours(data):
    with Image.open(BytesIO(data)) as image:
        return np.asarray(imaging._small_srgb(image))


def _srgb(image, profile):
    if profile is None or not image.size:
        return image
    return np.asarray(imaging._to_srgb(Image.fromarray(np.ascontiguousarray(image)), profile).convert('RGB'))


def crop(path, point, width, height, scale=1.):
    """uint8 sRGB (height, width, 3) of the camera's JPEG around `point`, `scale` screen pixels per pixel of that JPEG
    (1 = 100 %), black where it lies outside the picture; or None when there is no such picture. For a worker thread.

    The left edge is round(x * picture's width - width / (2 * scale)) in pixels of the picture as it is seen, the upper
    edge likewise."""
    try:
        width, height, scale = int(width), int(height), float(scale)
        if width < 1 or height < 1 or not 0 < scale < 1e4:
            return None
        photo = _photo(path)
        if photo is None:
            return None
        w, h = photo.seen
        left, top = round(point[0] * w - width / (2 * scale)), round(point[1] * h - height / (2 * scale))
        across, down = max(1, round(width / scale)), max(1, round(height / scale))
        x0, y0, x1, y1 = max(0, left), max(0, top), min(w, left + across), min(h, top + down)
        out = np.zeros((height, width, 3), np.uint8)
        if x0 >= x1 or y0 >= y1:
            return out
        turn = photo.orientation
        corners = [eyes_camera.turned_back(x / w, y / h, turn) for x, y in ((x0, y0), (x1, y1))]
        a, b = sorted(round(x * photo.width) for x, _ in corners)
        c, d = sorted(round(y * photo.height) for _, y in corners)
        (x, y), image, profile = _stored(photo, a, c, b, d)
        seen = _srgb(imaging._orientation(image[c - y:d - y, a - x:b - x], turn), profile)
        if scale == 1:
            out[y0 - top:y1 - top, x0 - left:x1 - left] = seen
            return out
        # Where the piece lies on the screen, to the pixel; what sticks out of the picture stays black.
        u0, v0 = round((x0 - left) * scale), round((y0 - top) * scale)
        u1, v1 = min(width, round((x1 - left) * scale)), min(height, round((y1 - top) * scale))
        if u1 > u0 and v1 > v0:
            out[v0:v1, u0:u1] = cv2.resize(seen, (u1 - u0, v1 - v0),
                                           interpolation=cv2.INTER_AREA if scale < 1 else cv2.INTER_LINEAR)
        return out
    except _UNREADABLE:
        return None


# ---- the search --------------------------------------------------------------------------------------------------------

_models = local()
SCORE = .6              # of the face detector: below, a place is not looked at again
CERTAIN = .84           # the middle one of three readings of the same place: a face (the document has the counts)
POSSIBLE = .76          # below that none; between the two a face when the contour model does not deny it (`DENIED`), or
DENIED = -3.            # when half of it is known as one by itself: the other half lies under hair or a hand
ASKEW = .87             # for a head that is not upright, where the contour model denies it
READINGS = 96, 144, 208         # pixels of the face's longer side in them
APART = .16             # how far they may put an eye from each other, in the face's longer side
SURE = 8.               # of the contour model (its logit): a face as the detector has it gets 12 to 23
AGREED = .15            # else its eye has to lie this near to the detector's, in the face's longer side
PLAIN = 15.             # from here on nobody asks whether the head is askew,
PLAINER = 10., .9       # nor from here on when the detector is as sure as this
SMALL, TURNED = 1280, 480       # the long side of the look for small faces, and of those for heads that are not upright
BYSTANDER = .08         # of the picture's long side: a smaller face is not the main one with the focus point elsewhere
TURNS = 0, 90, -90, 180, 45, -45, 135, -135          # degrees: the detector knows heads that are 40 or so from upright
CLOSER, OTHERS = 3, 5   # faces that are worked out in full, and others that get one look
TRIED = 8               # places that are worked out at most, for a photo with many things like faces


def _detector():
    if not hasattr(_models, 'faces'):
        from .retouch import _model_bytes
        _models.faces = cv2.FaceDetectorYN.create('onnx', _model_bytes('face.onnx'), np.empty(0, np.uint8), (640, 640),
                                                  .5, .3, 80)
    return _models.faces


def _boxes(image, turn=0, all_of_it=True):
    """The detector's rows for a uint8 RGB picture that is turned by `turn` degrees (to the left) before, as fractions of
    the picture as it was given. A face that is askew there gets a box as wide as it is high. `all_of_it`: with its corners
    after the turn too."""
    height, width = image.shape[:2]
    matrix = None
    if turn:
        matrix = cv2.getRotationMatrix2D(((width - 1) / 2, (height - 1) / 2), turn, 1.)
        across, down = abs(matrix[0, 0]), abs(matrix[0, 1])
        w, h = width, height
        if all_of_it:
            w, h = round(width * across + height * down), round(width * down + height * across)
        matrix[:, 2] += (w - width) / 2, (h - height) / 2
        image = cv2.warpAffine(image, matrix, (w, h), flags=cv2.INTER_LINEAR)
    image = np.ascontiguousarray(image[..., ::-1])
    h, w = image.shape[:2]
    detector = _detector()
    detector.setInputSize((w, h))
    found = detector.detect(image)[1]
    if found is None:
        return np.empty((0, 15), np.float64)
    found = found[np.isfinite(found).all(axis=1)]         # (first: a picture of a few pixels gives rows of infinities, which warned below)
    inside = (found[:, 0] + found[:, 2] * .5 < w) & (found[:, 1] + found[:, 3] * .5 < h)
    rows = found[inside].astype(np.float64)
    if matrix is not None and len(rows):
        places = np.concatenate((rows[:, None, :2] + rows[:, None, 2:4] / 2, rows[:, 4:14].reshape(-1, 5, 2)), axis=1)
        places = cv2.transform(places, cv2.invertAffineTransform(matrix))
        if turn % 180 == 90:
            rows[:, 2:4] = rows[:, 3:1:-1].copy()
        elif turn % 90:
            rows[:, 2:4] = rows[:, 2:4].max(axis=1, keepdims=True)
        rows[:, :2] = places[:, 0] - rows[:, 2:4] / 2
        rows[:, 4:14] = places[:, 1:].reshape(-1, 10)
    rows[:, :14:2] /= width
    rows[:, 1:14:2] /= height
    return rows


def _smaller(image, width, height):
    """A picture made smaller: by halves, which takes a fraction of the time of any other factor, then the rest."""
    while image.shape[1] >= 2 * width and image.shape[0] >= 2 * height and min(width, height) > 1:
        image = cv2.resize(image, (image.shape[1] // 2, image.shape[0] // 2), interpolation=cv2.INTER_AREA)
    if image.shape[1] == width and image.shape[0] == height:
        return image
    return cv2.resize(image, (width, height), interpolation=cv2.INTER_LINEAR)


def _shrunk(image, side):
    h, w = image.shape[:2]
    if max(h, w) <= side:
        return image
    return _smaller(image, max(1, round(w * side / max(h, w))), max(1, round(h * side / max(h, w))))


def _square(image, middle, half, side):
    """(`side` x `side` pixels, their number for one of the picture, the corner) around a place of the picture; black where
    it lies outside."""
    h, w = image.shape[:2]
    x0, y0, step = middle[0] - half, middle[1] - half, side / (2 * half)
    a, b = max(0, int(np.floor(x0))), max(0, int(np.floor(y0)))
    c, d = min(w, int(np.ceil(x0 + 2 * half))), min(h, int(np.ceil(y0 + 2 * half)))
    out = np.zeros((side, side, 3), np.uint8)
    if c - a > 1 and d - b > 1:
        part = np.ascontiguousarray(image[b:d, a:c])
        if step < .75:                              # (warpAffine takes single pixels: smaller by areas first)
            u, v = max(1, round((c - a) * step)), max(1, round((d - b) * step))
            part = _smaller(part, u, v)
        fx, fy = (c - a) / part.shape[1], (d - b) / part.shape[0]
        matrix = np.array([[fx * step, 0, (a - x0 + fx / 2) * step - .5], [0, fy * step, (b - y0 + fy / 2) * step - .5]])
        out = cv2.warpAffine(part, matrix, (side, side), flags=cv2.INTER_LINEAR)
    return out, step, (x0, y0)


def _read_again(image, row, turn=0, sizes=READINGS):
    """The place of a detector's row looked at again, large enough and by itself: (the middle of the readings, how far
    apart they put the eyes, how many there are). The detector knows faces of 10 to 300 pixels best, and one reading of a
    face that is half hidden differs from the next; what is no face is seldom taken for one three times."""
    h, w = image.shape[:2]
    longer = max(row[2] * w, row[3] * h)
    middle, half = ((row[0] + row[2] / 2) * w, (row[1] + row[3] / 2) * h), 1.15 * longer
    rows = []
    for size in sizes:
        side = round(2.3 * size)
        piece, step, corner = _square(image, middle, half, side)
        found = _boxes(piece, turn, False)
        away = np.hypot(found[:, 0] + found[:, 2] / 2 - .5, found[:, 1] + found[:, 3] / 2 - .5)
        found = found[away < .2]
        if len(found):
            best = found[np.argmax(found[:, 14])].copy()
            best[:14] *= side / step
            best[0], best[1] = best[0] + corner[0], best[1] + corner[1]
            best[4:14:2] += corner[0]
            best[5:14:2] += corner[1]
            rows.append(best)
    if not rows:
        return None, 1., 0
    rows = np.array(rows)
    one = np.median(rows, axis=0)
    apart = float(np.hypot(rows[:, 4:8:2] - one[4:8:2], rows[:, 5:8:2] - one[5:8:2]).max() / max(one[2], one[3], 1.))
    one[:14:2] /= w
    one[1:14:2] /= h
    return one, apart, len(rows)


@dataclass
class _Known:
    """One face, worked out: the detector's row (fractions), the contour model's points (478 x, y in fractions, z in
    widths of the picture) and how sure it is."""
    row: np.ndarray
    points: np.ndarray
    sure: float
    halves: np.ndarray | None = None        # from `_halves`, where it was asked for


def _contours(image, row, again=0):
    """`_Known` for a detector's row (fractions) in a uint8 RGB picture, or None. `again`: how often the model looks once
    more, each time through a window laid by its last answer: that takes it from a rough place to the exact one."""
    h, w = image.shape[:2]
    if min(row[2] * w, row[3] * h) < 10:
        return None
    centre, angle, side, _, _ = _window(np.asarray(row, np.float32), w, h)
    if not 8 < side < 8 * max(w, h):
        return None
    # A square that holds the turned window, then the turn, as the model wants it: 256 pixels, the head upright.
    reach = side * .75
    large = round(2 * reach * SIDE / side)
    piece, step, corner = _square(image, (float(centre[0]), float(centre[1])), reach, large)
    matrix = cv2.getRotationMatrix2D(((large - 1) / 2, (large - 1) / 2), angle, 1.)
    matrix[:, 2] += (SIDE - 1) / 2 - (large - 1) / 2
    seen = cv2.warpAffine(piece, matrix, (SIDE, SIDE), flags=cv2.INTER_LINEAR)
    net = _landmarker()
    net.setInput(np.ascontiguousarray(seen.astype(np.float32)[None] / 255))
    landmarks, logit = net.forward(('Identity', 'Identity_1'))
    points, sure = landmarks.reshape(478, 3).astype(np.float64), float(logit.ravel()[0])
    if not np.isfinite(points).all() or not np.isfinite(sure):
        return None
    flat = (cv2.transform(points[None, :, :2], cv2.invertAffineTransform(matrix))[0] + .5) / step + corner
    known = _Known(np.asarray(row, np.float64), np.column_stack((flat / (w, h), points[:, 2] / step / w)), sure)
    if again:
        better = _contours(image, _row_of(known), again - 1)
        if better is not None:
            better.row = known.row
            return better
    return known


def _halves(image, known):
    """How well each half of a face is known by itself, 0 to 1, in the order of EYE_OPENINGS: the detector is given each
    half alone, the other one black. It knows half a face about as well as a whole one, but not one with the eye under
    hair, a hand or a patch, nor the far side of a head that is turned away."""
    h, w = image.shape[:2]
    longer = max(known.row[2] * w, known.row[3] * h)
    middle = (known.row[0] + known.row[2] / 2) * w, (known.row[1] + known.row[3] / 2) * h
    one, other = (known.points[list(ring), :2].mean(axis=0) * (w, h) for ring in EYE_OPENINGS)
    along, bridge = other - one, known.points[168, :2] * (w, h)
    scores = np.zeros(2)
    if not np.hypot(*along) > 0:
        return scores
    for size in READINGS:
        side = round(2.3 * size)
        piece, step, corner = _square(image, middle, 1.15 * longer, side)
        x = (np.arange(side) + .5) / step
        beyond = (x[None] + corner[0] - bridge[0]) * along[0] + (x[:, None] + corner[1] - bridge[1]) * along[1] > 0
        for half in (0, 1):
            found = _boxes(np.where((beyond == (half == 0))[..., None], np.uint8(0), piece))
            away = np.hypot(found[:, 0] + found[:, 2] / 2 - .5, found[:, 1] + found[:, 3] / 2 - .5)
            scores[half] += max(found[away < .35, 14], default=0.) / len(READINGS)
    return scores


def _row_of(known):
    """The contour model's points as a row of the detector: the box, the eyes, the nose, the corners of the mouth."""
    flat = known.points[:468, :2]
    low, high = flat.min(axis=0), flat.max(axis=0)
    eyes = [known.points[list(ring), :2].mean(axis=0) for ring in EYE_OPENINGS]
    return np.concatenate((low, high - low, *eyes, *known.points[[1, 61, 291], :2], [known.row[14]]))


def _same(one, other):
    """Whether two rows are the same face."""
    a, b = one[:2] + one[2:4] * .5, other[:2] + other[2:4] * .5
    return bool(np.all(np.abs(a - b) < .5 * np.maximum(one[2:4], other[2:4])))


def _distinct(rows):
    """The rows without those that show a face for the second time, the surest reading of each."""
    kept = []
    for row in sorted(rows, key=lambda row: -row[14]):
        if row[14] >= SCORE and not any(_same(row, other) for other in kept):
            kept.append(np.asarray(row, np.float64))
    return kept


def _on(focus, row, reach=.75):
    """How far the focus point lies from the middle of a face, in the face's size; None when it is not on it."""
    if focus is None:
        return None
    away = max(abs(focus[0] - row[0] - row[2] / 2) / row[2], abs(focus[1] - row[1] - row[3] / 2) / row[3])
    return away if away < reach else None


def _below(focus, row):
    """Whether the focus point lies on the body under a face: two faces to the side, eight down."""
    return (abs(focus[0] - row[0] - row[2] / 2) < 2 * row[2]
            and -.5 * row[3] < focus[1] - row[1] - row[3] / 2 < 8 * row[3])


def _ranked(rows, focus):
    """The main face first: the one with the focus point, the one above it, else the largest, one near the edge of the
    picture counted less."""
    def rank(row):
        away = _on(focus, row)
        if away is not None:
            return 0, away
        x, y = row[0] + row[2] / 2, row[1] + row[3] / 2
        return (1 if focus is not None and _below(focus, row) else 2,
                -row[2] * row[3] * (1.4 - min(1., 2 * float(np.hypot(x - .5, y - .5)))))
    return sorted(rows, key=rank)


def _as_it_stands(image, read, check):
    """`_Known` for the readings of an upright head, or None when they are of no face."""
    known = _contours(image, read, 1)
    if read[14] >= CERTAIN:
        return known if known is not None else _Known(read, np.empty((0, 3)), -99.)
    if known is not None and known.sure < DENIED:
        check()
        known.halves = _halves(image, known)
        return known if known.halves.max() >= CERTAIN else None
    return known


def _worked_out(image, row, check):
    """`_Known` for a place where the detector says there is a face, or None when it is none. Without eyes that can be told
    when it is a helmet, a mask, dark glasses from the side."""
    def worth(score, known, turn=0):                    # the detector's word, the contour model's, and upright rather than not
        return score + .004 * min(known.sure, 20.) + (0. if turn else .02)

    best, most = _contours(image, row, 1), 0.
    if best is not None and (best.sure < SURE or row[14] < CERTAIN):
        best = None
    if best is not None:
        most = worth(float(row[14]), best)
    score = float(row[14])
    for turn in TURNS:
        if best is not None and (best.sure >= PLAIN or best.sure >= PLAINER[0] and score >= PLAINER[1]):
            break
        check()
        if turn:
            # A head on its side is taken for an upright one too, with the eyes somewhere; the right way up scores higher.
            quick, _, count = _read_again(image, row, turn, READINGS[:1])
            if not count or quick[14] < CERTAIN - .03:
                continue
        read, apart, count = _read_again(image, row, turn)
        if not count or apart > 1.25 * APART or read[14] < (CERTAIN if turn else POSSIBLE):
            continue
        if count < (2 if read[14] >= CERTAIN else 3):
            continue
        known = _contours(image, read, 1) if turn else _as_it_stands(image, read, check)
        if known is None or apart > APART and known.sure < SURE:
            continue
        if turn and known.sure < 0 and read[14] < ASKEW:            # seven more tries find a face in more things
            continue
        value = worth(float(read[14]), known, turn)
        if best is None or value > most:
            best, most, score = known, value, float(read[14])
    return best


def _known_faces(seen, detail, focus, check):
    """The faces of a picture as `_Known`, the main one first. `seen`: the picture in about 1600 pixels; `detail`: the same
    in as many as there are."""
    found, looked, tried = [], [], 0
    at_640 = _shrunk(seen, 640)

    def source(row):                                    # the smaller picture where the face is large enough in it
        return seen if max(row[2] * seen.shape[1], row[3] * seen.shape[0]) >= READINGS[-1] else detail

    def work(rows):
        nonlocal tried
        for row in _ranked([row for row in rows if not any(_same(row, other) for other in looked)], focus):
            check()
            looked.append(row)
            if len(found) < CLOSER and tried < TRIED:
                tried += 1
                known = _worked_out(source(row), row, check)
            elif len(found) < CLOSER + OTHERS and row[14] >= CERTAIN:
                known = _contours(source(row), row)
                known = known if known is not None and known.sure >= SURE else None
            else:
                break
            if known is None:
                continue
            place = next((index for index, other in enumerate(found) if _same(known.row, other.row)), None)
            if place is None:
                found.append(known)
            elif known.sure > found[place].sure + 4:    # the same face, understood better from here
                found[place] = known

    work(_distinct([*_boxes(_shrunk(at_640, 320)), *_boxes(at_640)]))
    check()
    if not found or focus is not None and not any(_on(focus, known.row) is not None or _below(focus, known.row)
                                                  for known in found):
        work(_distinct(_boxes(_shrunk(seen, SMALL))))
    if not found:
        small = _shrunk(at_640, TURNED)
        for turn in TURNS[1:]:
            check()
            work(_distinct(_boxes(small, turn)))
            if found:
                break
    if not found:
        return []
    order = {id(row): place for place, row in enumerate(_ranked([known.row for known in found], focus))}
    found.sort(key=lambda known: order[id(known.row)])
    if len(found[0].points) and found[0].halves is None:
        check()
        found[0].halves = _halves(source(found[0].row), found[0])
    return found


def _eyes(known, size):
    """The eyes of a face that can be told as `Eye`, the one to look at first."""
    w, h = size
    short, longer = min(w, h), max(known.row[2] * w, known.row[3] * h)
    if not len(known.points):
        return ()
    eyes, plain = [], None
    if known.halves is not None and abs(known.halves[0] - known.halves[1]) > .2:
        plain = int(np.argmax(known.halves))
    for index, ring in enumerate(EYE_OPENINGS):
        outline = known.points[list(ring), :2] * (w, h)
        width = float(np.hypot(*(outline[8] - outline[0])))
        x, y = outline.mean(axis=0)
        if known.sure < SURE:
            near = np.hypot(known.row[4:8:2] * w - x, known.row[5:8:2] * h - y).min()
            if near > AGREED * longer:
                continue
        if 0 < x < w and 0 < y < h:
            eyes.append((index == plain, width, Eye(float(x / w), float(y / h), max(width, .1 * longer) / 2 / short)))
    # The nearer one is seen wider, unless it is covered.
    return tuple(eye for *_, eye in sorted(eyes, key=lambda one: one[:2], reverse=True))


def _faces(known, size):
    faces = []
    for one in known:
        x, y, w, h = (float(value) for value in one.row[:4])
        faces.append(Face((x, y, x + w, y + h), _eyes(one, size), float(min(1., one.row[14]))))
    return tuple(faces)


def _around(eyes, size):
    """`span` for the eyes of a face: both with their lids and some skin."""
    w, h = size
    short = min(w, h)
    apart = max((np.hypot((a.x - b.x) * w, (a.y - b.y) * h) / short for a in eyes for b in eyes), default=0.)
    return float(min(1., 1.3 * (apart + 2 * max(eye.radius for eye in eyes))))


def _is_meant(face, focus, size):
    """Whether a face can be what the photo is of. With the focus point somewhere else, a small one is not: a bystander
    behind somebody in a helmet. A large one is: the photographer has focused and then turned the camera."""
    if focus is None:
        return True
    row = _box_row(face.box)
    return (_on(focus, row) is not None or _below(focus, row)
            or max(row[2] * size[0], row[3] * size[1]) > BYSTANDER * max(size))


def _answer(faces, focus, size):
    if faces and not _is_meant(faces[0], focus, size):
        return Found('focus', focus, PLAIN_SPAN, faces, focus, size)
    if faces and faces[0].eyes:
        eye = faces[0].eyes[0]
        return Found('faces', (eye.x, eye.y), _around(faces[0].eyes, size), faces, focus, size)
    if faces:
        left, top, right, bottom = faces[0].box     # a face whose eyes cannot be told: its middle, never an invented eye
        point = min(1., max(0., (left + right) / 2)), min(1., max(0., (top + bottom) / 2))
        across = max((right - left) * size[0], (bottom - top) * size[1]) / min(size)
        return Found('faces', point, float(min(1., across)), faces, focus, size)
    if focus is not None:
        return Found('focus', focus, PLAIN_SPAN, faces, focus, size)
    return Found('none', (.5, .5), PLAIN_SPAN, faces, None, size)


def _box_row(box):
    return np.array((box[0], box[1], box[2] - box[0], box[3] - box[1]))


def _to_search(photo, check):
    """(the picture to search, uint8 RGB as it is seen; the decoded picture as it is stored or None; its profile)."""
    if photo.jpeg is None:
        image = _open_whole(photo)
        return image, image, None
    data = _bytes(photo)
    check()
    head = _jpeg_head(data)
    if head is None:
        raise OSError('not a JPEG')
    if head.samples == 4:
        image = _four_colours(data)
        return imaging._orientation(image, photo.orientation), image, None
    if photo.width * photo.height <= WHOLE:
        image = _decoded(data)
        return imaging._orientation(_shrunk(image, SEARCHED), photo.orientation), image, head.profile
    with Image.open(BytesIO(data)) as image:
        short = SEARCHED * min(photo.width, photo.height) // max(photo.width, photo.height)
        image.draft('RGB', (SEARCHED, short) if photo.width >= photo.height else (short, SEARCHED))
        image = np.asarray(image.convert('RGB'))
    return imaging._orientation(_shrunk(image, SEARCHED), photo.orientation), None, None


def _as_seen(image, orientation):
    """The stored picture turned, without a copy of it."""
    if orientation in (2, 5, 7):
        image = image[:, ::-1]
    if orientation == 4:
        image = image[::-1]
    return np.rot90(image, {3: 2, 5: 1, 8: 1, 6: 3, 7: 3}.get(orientation, 0))


def find(path, cancelled=None):
    """`Found` for the photo at `path`, or None when it has no picture that can be read quickly. For a worker thread (some
    tenths of a second); `cancelled`: asked between the steps, a true answer ends it with None."""
    def check():
        if cancelled is not None and cancelled():
            raise _Cancelled

    try:
        check()
        photo = _photo(path)
        if photo is None:
            return None
        said = eyes_camera.look(path, photo.jpeg) if photo.jpeg is not None else eyes_camera.Said()
        check()
        large = photo.width * photo.height > HEAVY
        if large:
            _heavy.acquire()
        try:
            seen, whole, profile = _to_search(photo, check)
        finally:
            if large:
                _heavy.release()
        check()
        detail = _as_seen(whole, photo.orientation) if whole is not None else seen
        faces = _faces(_known_faces(seen, detail, said.focus, check), photo.seen)
        found = _answer(faces, said.focus, photo.seen)
        if whole is not None:           # the window asks for the picture around the place next
            x, y = eyes_camera.turned_back(*found.point, photo.orientation)
            x, y = round(x * photo.width), round(y * photo.height)
            _keep_around(photo, whole, (0, 0), (x, y, x, y), profile)
        return found
    except _Cancelled:
        return None
    except _UNREADABLE:
        return None


def _eight_bits(image):
    if not isinstance(image, np.ndarray):
        raise ValueError('RGB')
    if image.ndim != 3 or image.shape[2] < 3 or min(image.shape[:2]) < 1:
        raise ValueError('RGB')
    if image.dtype == np.uint16:
        return (image[..., :3] >> 8).astype(np.uint8)
    if image.dtype != np.uint8:
        raise ValueError('uint8 or uint16')
    return image[..., :3]


def _row_from(face, size):
    """A detector's row for a face that was found before: its box and eyes, and the mouth where it must be for them."""
    w, h = size
    left, top, right, bottom = face.box
    middle = np.array(((left + right) / 2 * w, (top + bottom) / 2 * h))
    if len(face.eyes) != 2:
        return None
    eyes = sorted(((eye.x * w, eye.y * h) for eye in face.eyes))
    up = np.mean(eyes, axis=0) - middle
    if np.hypot(*up) < .02 * max((right - left) * w, (bottom - top) * h):
        return None
    mouth = middle - .8 * up
    places = np.array((*eyes, middle, mouth, mouth)) / (w, h)
    return np.concatenate(((left, top, right - left, bottom - top), places.ravel(), (face.score,)))


def _taken_again(seen, face, size):
    """The same face in another rendering of the photo as `_Known`, or None. The contour model starts from where the face
    was and finds its way; the frame may differ by some percent of the picture."""
    left, top, right, bottom = face.box
    w, h = size
    longer = max((right - left) * w, (bottom - top) * h)
    row = _row_from(face, size)
    known = _contours(seen, row, 2) if row is not None else None
    if known is None or known.sure < SURE:
        # It has moved by more than the model can follow (a small face near the edge): the detector looks around the place.
        half = .9 * longer + .07 * max(w, h)
        side = round(min(640., 200 * half / longer))
        piece, step, corner = _square(seen, ((left + right) / 2 * w, (top + bottom) / 2 * h), half, side)
        rows = _boxes(piece)
        rows[:, :14] *= side / step
        rows = rows[(np.abs(np.log(rows[:, 2:4].max(axis=1) / longer)) < .5) & (rows[:, 14] >= SCORE)]
        if len(rows):
            best = rows[np.argmin(np.hypot(rows[:, 0] + rows[:, 2] / 2 - half, rows[:, 1] + rows[:, 3] / 2 - half))]
            best[0:14:2] += np.where(np.arange(7) == 1, 0., corner[0])
            best[1:14:2] += np.where(np.arange(7) == 1, 0., corner[1])
            best[:14:2] /= w
            best[1:14:2] /= h
            other = _contours(seen, best, 1)
            known = other if other is not None and (known is None or other.sure > known.sure) else known
    if known is None or known.sure < SURE:
        box = np.zeros(15)
        box[:4], box[14] = (left, top, right - left, bottom - top), face.score
        other = _worked_out(seen, box, lambda: None)
        known = other if other is not None and (known is None or other.sure > known.sure) else known
    return known if known is not None and len(known.points) else None


def _moved(place, old, new):
    return tuple(float(min(1., max(0., p + b - a))) for p, a, b in zip(place, old, new))


def find_in(image, hint=None):
    """`Found` in a picture that is there already (uint8 or uint16 RGB): the developed photo, whose frame can differ a
    little from the camera's JPEG (lens correction). `hint`: the `Found` of the JPEG, whose main face is taken again: the
    same eye, and a place the user chose moves with it."""
    try:
        image = _eight_bits(image)
        h, w = image.shape[:2]
        size = w, h
        seen = _shrunk(image, SEARCHED)
        if hint is not None:
            hint = replace(hint, size=size)
            if not hint.faces:
                return hint                             # a place without a face: the same place
            face = hint.faces[0]
            known = _taken_again(seen, face, size)
            if known is not None:
                eyes = _eyes(known, size)
                left, top, right, bottom = face.box
                longer = max((right - left) * w, (bottom - top) * h)
                if face.eyes and eyes:
                    # Which of the two was the one, seen from the middle between them: the frame may have moved.
                    old = np.mean([(eye.x, eye.y) for eye in face.eyes], axis=0) if len(face.eyes) == 2 else None
                    first = np.array((face.eyes[0].x, face.eyes[0].y))
                    if old is not None and len(eyes) == 2:
                        now = np.mean([(eye.x, eye.y) for eye in eyes], axis=0)
                        eyes = sorted(eyes, key=lambda eye: np.hypot(*((eye.x, eye.y) - now - first + old)))
                    else:
                        eyes = sorted(eyes, key=lambda eye: np.hypot(*((eye.x, eye.y) - first)))
                    reach = longer * AGREED if known.sure < SURE else longer / 2 + max(w, h) / 20
                    if np.hypot((eyes[0].x - first[0]) * w, (eyes[0].y - first[1]) * h) > reach:
                        return hint                     # another face, or no certain one
                    new = replace(face, box=(*_moved((left, top), first, (eyes[0].x, eyes[0].y)),
                                             *_moved((right, bottom), first, (eyes[0].x, eyes[0].y))), eyes=tuple(eyes))
                    point = _moved(hint.point, first, (eyes[0].x, eyes[0].y))
                    return replace(hint, point=point, faces=(new, *hint.faces[1:]))
            return hint                                 # (no worse than the frames differ)
        return _answer(_faces(_known_faces(seen, seen, None, lambda: None), size), None, size)
    except _UNREADABLE:
        return None


# ---- keeping -----------------------------------------------------------------------------------------------------------

def _written(found):
    return json.dumps([found.source, found.point, found.span, [[face.box, [[eye.x, eye.y, eye.radius] for eye in face.eyes],
                                                                face.score] for face in found.faces], found.focus, found.size])


def _read(text):
    source, point, span, faces, focus, size = json.loads(text)
    if source not in ('user', 'camera', 'faces', 'focus', 'none') or len(point) != 2 or len(size) != 2:
        raise ValueError(source)
    return Found(source, tuple(map(float, point)), float(span),
                 tuple(Face(tuple(map(float, box)), tuple(Eye(*map(float, eye)) for eye in eyes), float(score))
                       for box, eyes, score in faces), tuple(map(float, focus)) if focus else None, tuple(map(int, size)))


class EyeStore:
    """What was found, kept between sessions by the photo's path and `edit_state.file_signature` (never in the catalog of
    the edits).

    A small database, because two programs and several threads may write at once. It is worth nothing that the photos do
    not give again, except the places the user chose: a file that is damaged is put aside and begun anew, one that is held
    by another program is passed over, and what cannot be written is still held for this session. Nothing here raises.

    3.2: two frames of a burst can have one size and one time; when their names are exchanged, path, size and time are the other one's.
    `shares(path, signature)` says of which photos that is so (`ThumbnailCache.shares`). Of those, and of no others, a small part of the content is
    read, and `eyes_of` keeps of which picture the rows under a path are. When it is another one by now, they go along with their picture:
    a place set by hand is not lost, and not shown on the wrong photo. The rows stay under the path, where earlier versions look."""
    LIMIT = 100_000                 # photos that are kept, those searched first go first
    WAIT = .5                       # seconds for another program that writes at this moment
    NAME = 'eyes.sqlite3'

    def __init__(self, folder, shares=None):
        self.folder = folder
        self.file = Path(folder) / self.NAME
        self.shares = shares or (lambda path, signature: False)
        self._lock, self._session, self._writes, self._ready = Lock(), OrderedDict(), 0, False

    def _connect(self):
        db = sqlite3.connect(self.file, timeout=self.WAIT, isolation_level=None)
        try:
            db.execute('PRAGMA synchronous=OFF')
            if not self._ready:
                db.execute('CREATE TABLE IF NOT EXISTS eyes (path TEXT NOT NULL, chosen INTEGER NOT NULL, size INTEGER,'
                           ' mtime INTEGER, finder INTEGER, found TEXT, used REAL, PRIMARY KEY (path, chosen)) WITHOUT ROWID')
                # 3.2: how far the eyes are open (eyelids.py), beside the places and not in them: earlier versions read those.
                db.execute('CREATE TABLE IF NOT EXISTS lids (path TEXT PRIMARY KEY, size INTEGER, mtime INTEGER, reader INTEGER,'
                           ' seen TEXT, used REAL) WITHOUT ROWID')
                db.execute('CREATE TABLE IF NOT EXISTS eyes_of (path TEXT PRIMARY KEY, content TEXT) WITHOUT ROWID')
                db.execute('CREATE INDEX IF NOT EXISTS eyes_of_content ON eyes_of (content)')
                self._ready = True
            return db
        except BaseException:
            db.close()
            raise

    def _do(self, what, default=None):
        """`what(db)`, or the default when the database cannot be used now; a damaged one is put aside once."""
        for again in (False, True):
            try:
                self.file.parent.mkdir(parents=True, exist_ok=True)
                with closing(self._connect()) as db:
                    return what(db)
            except (sqlite3.OperationalError, sqlite3.InterfaceError, sqlite3.ProgrammingError):
                return default                      # locked, a full disk, a folder that cannot be written
            except (ValueError, TypeError):
                return default                      # what was asked, not the file: the places the user chose stay
            except sqlite3.DatabaseError:
                if again:
                    return default
                self._ready = False
                try:
                    os.replace(self.file, self.file.with_suffix('.damaged'))
                except OSError:
                    return default
            except OSError:
                return default
        return default

    @staticmethod
    def _key(path):
        # (a name with bytes that are no UTF-8, or half a character from Windows, as `sidecar._key` writes it)
        return str(Path(path).absolute()).encode('utf-8', 'backslashreplace').decode('utf-8')

    def _content(self, path, signature):
        """'' for a photo whose size and time tell it from the others of its folder: nothing is read."""
        return content_of(path) if self.shares(path, tuple(signature)) else ''

    @staticmethod
    def _settle(db, key, content):
        """Make the rows under `key` those of the picture `content`. Those of another picture wait under '#' and its content."""
        if not content:
            return
        before = db.execute('SELECT content FROM eyes_of WHERE path = ?', (key,)).fetchone()
        if before is not None and before[0] == content:
            return
        db.execute('BEGIN IMMEDIATE')
        source = db.execute("SELECT path FROM eyes WHERE path = ? UNION SELECT path FROM lids WHERE path = ?", (f'#{content}',) * 2).fetchone()
        source = source or db.execute('SELECT path FROM eyes_of WHERE content = ? AND path != ?', (content, key)).fetchone()
        for table in ('eyes', 'lids'):
            # (Rows from before this was known are taken for those of the photo that has the name, unless it is known better.)
            if before is not None or source is not None:
                away = f'#{before[0]}' if before is not None else f'?{key}'
                db.execute(f'UPDATE OR REPLACE {table} SET path = ? WHERE path = ?', (away, key))
            if source is not None:
                names = [row[1] for row in db.execute(f'PRAGMA table_info({table})')][1:]
                db.execute(f'INSERT OR REPLACE INTO {table} (path, {", ".join(names)}) SELECT ?, {", ".join(names)} FROM {table} WHERE path = ?',
                           (key, source[0]))
                if source[0].startswith('#'):
                    db.execute(f'DELETE FROM {table} WHERE path = ?', (source[0],))
        db.execute('INSERT OR REPLACE INTO eyes_of VALUES (?, ?)', (key, content))
        db.execute('COMMIT')

    def _hold(self, key, chosen, signature, found):
        with self._lock:
            self._session[key, chosen] = signature, found
            self._session.move_to_end((key, chosen))
            while len(self._session) > 4096:
                self._session.popitem(last=False)

    def get(self, path, signature):
        """The `Found` that is kept, or None."""
        if signature is None:
            return None
        key, content = self._key(path), self._content(path, signature)
        with self._lock:
            held = [self._session.get((key + content, chosen)) for chosen in (1, 0)]
        for one in held:
            if one is not None and same_file(one[0], signature):
                return one[1]

        def read(db):
            self._settle(db, key, content)
            rows = db.execute('SELECT chosen, size, mtime, finder, found FROM eyes WHERE path = ? ORDER BY chosen DESC',
                              (key,)).fetchall()
            for chosen, size, mtime, finder, text in rows:
                if same_file((size, mtime), signature) and (chosen or finder == VERSION):
                    try:
                        return chosen, _read(text)
                    except (ValueError, TypeError, KeyError):
                        continue
            return None

        kept = self._do(read)
        if kept is None:
            return None
        self._hold(key + content, kept[0], tuple(signature), kept[1])
        return kept[1]

    def put(self, path, signature, found):
        """Keep it. A place the user chose is not replaced by a found one."""
        if signature is not None and found is not None:
            self._write(path, signature, found, 1 if found.source == 'user' else 0)

    def _write(self, path, signature, found, chosen):
        key, content, signature = self._key(path), self._content(path, signature), tuple(signature)
        self._hold(key + content, chosen, signature, found)

        def write(db):
            self._settle(db, key, content)
            db.execute('INSERT OR REPLACE INTO eyes VALUES (?, ?, ?, ?, ?, ?, ?)',
                       (key, chosen, *signature, VERSION, _written(found), time()))
            self._writes += 1
            if self._writes % 500 == 1:
                db.execute('DELETE FROM eyes WHERE chosen = 0 AND used < (SELECT used FROM eyes WHERE chosen = 0'
                           ' ORDER BY used DESC LIMIT 1 OFFSET ?)', (self.LIMIT,))

        self._do(write)

    def choose(self, path, signature, point, found=None):
        """The user says where the eye is: the `Found` that holds from now on (source 'user')."""
        point = tuple(float(min(1., max(0., value))) for value in point)
        chosen = replace(found, source='user', point=point) if found is not None else Found('user', point, PLAIN_SPAN)
        if signature is not None:
            self._write(path, signature, chosen, 1)
        return chosen

    def forget(self, path):
        """Take the user's place back; the photo is searched again."""
        key, content = self._key(path), self._content_now(path)
        with self._lock:
            for chosen in (0, 1):
                self._session.pop((key + content, chosen), None)

        def forget(db):
            self._settle(db, key, content)
            for table in ('eyes', 'lids'):
                db.execute(f'DELETE FROM {table} WHERE path = ?', (key,))
        self._do(forget)

    def replaced(self, path):
        """Another photo has this name by now, and the same size and time (moved_photos.py): what is kept goes along with its picture
        where that can be told, else it is forgotten."""
        if not self._content_now(path):
            self.forget(path)

    def _content_now(self, path):
        try:
            return self._content(path, file_signature(Path(path)))
        except (OSError, ValueError, TypeError):
            return ''

    def lids(self, signatures, reader):
        """{path: text} of what `keep_lids` was given for those of `signatures` (path -> signature) that still are what they were.
        Photos whose content has to be asked are left out: `lids_of` answers for one at a time."""
        paths = {self._key(path): path for path in signatures if not self.shares(path, tuple(signatures[path]))}
        names = list(paths)

        def ask(db):
            found = {}
            for start in range(0, len(names), 500):
                part = names[start:start + 500]
                for key, size, mtime, text in db.execute('SELECT path, size, mtime, seen FROM lids WHERE reader = ? AND path IN '
                                                         f'({",".join("?" * len(part))})', (reader, *part)):
                    if same_file((size, mtime), signatures[paths[key]]):
                        found[paths[key]] = text
            return found
        return (self._do(ask) or {}) if names else {}

    def lids_of(self, path, signature, reader):
        """The same for one photo, whatever it shares with others, or None."""
        key, content = self._key(path), self._content(path, signature)

        def ask(db):
            self._settle(db, key, content)
            row = db.execute('SELECT size, mtime, seen FROM lids WHERE path = ? AND reader = ?', (key, reader)).fetchone()
            return row[2] if row is not None and same_file(row[:2], signature) else None
        return self._do(ask)

    def keep_lids(self, path, signature, text, reader):
        key, content, signature = self._key(path), self._content(path, signature), tuple(signature)

        def write(db):
            self._settle(db, key, content)
            db.execute('INSERT OR REPLACE INTO lids VALUES (?, ?, ?, ?, ?, ?)', (key, *signature, reader, text, time()))
            self._writes += 1
            if self._writes % 500 == 1:
                db.execute('DELETE FROM lids WHERE used < (SELECT used FROM lids ORDER BY used DESC LIMIT 1 OFFSET ?)', (self.LIMIT,))
        self._do(write)
