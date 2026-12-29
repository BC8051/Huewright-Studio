"""What the camera wrote into the file about the picture (3.1, culling part A): where its own JPEG lies, and where it
focused.

Small reads at places the file names, each of them checked against the file's size; the sensor's data are never read, and
LibRaw is not asked (it reads the whole file for the JPEG alone: 0.1 to 1.9 s for the samples, 1 to 7 ms here). For a
file that is damaged or not built as expected the answer is None; nothing here raises.

Every number below was checked against pictures; what could not be checked is left out. docs/studio/CULLING-3.1.md says
which file showed what. All places are fractions of the picture as it is seen (turned), x from the left, y from the top.

  Fujifilm   0x1023: x, y in pixels of the JPEG in the RAF.
  Sony       0x2027: width, height, x, y of the picture the numbers are for.
  Canon      0x0026, 0x003C: the frames of the focus points from the middle (up is positive), and which were in focus.
  Nikon Z    0x00B7, versions 03xx and 04xx: the place where the camera names one (byte 7); a grid of points otherwise,
             which is not read.
  Panasonic  0x004D: x, y as fractions; a number beyond 1 means none.
  Olympus    0x0305 of the camera settings: x, y as fractions.
"""
from dataclasses import dataclass
import os
import struct

import numpy as np

from . import raw_container
from .lens_makers import _File, _below, _directory, _exif_of_jpeg, _tiff

MAKE, ORIENTATION, EXIF, MAKER_NOTE = 271, 274, 34665, 37500
JPEG_IN_RW2 = 0x002E
SMALLEST = 640                  # pixels of the long side: a smaller JPEG is a thumbnail, not a picture to look at
SEGMENTS, BOXES, TRACKS = 64, 256, 16               # more than any camera writes
_UNREADABLE = (OSError, ValueError, struct.error, ArithmeticError, IndexError, MemoryError)


@dataclass(frozen=True)
class Jpeg:
    """Where a JPEG lies in the file (`start`, `length`), its size as it is stored, and how it is turned (EXIF's 1 to 8)."""
    start: int
    length: int
    width: int
    height: int
    orientation: int = 1


# ---- turning -----------------------------------------------------------------------------------------------------------

def turned(x, y, orientation):
    """A place of the stored picture in the picture as it is seen, both in fractions."""
    return {2: (1 - x, y), 3: (1 - x, 1 - y), 4: (x, 1 - y), 5: (y, x), 6: (1 - y, x), 7: (1 - y, 1 - x),
            8: (y, 1 - x)}.get(orientation, (x, y))


def turned_back(x, y, orientation):
    """The other way round: from the picture as it is seen to the stored one."""
    return turned(x, y, {6: 8, 8: 6}.get(orientation, orientation))


# ---- the JPEG ----------------------------------------------------------------------------------------------------------

def _frame(file, start, length):
    """(width, height) of the JPEG at `start`, or None when these bytes are not a picture: a CR2 and an ARW keep the
    sensor's data as lossless JPEG, which begins alike."""
    if length < 1024 or start < 0 or start + length > file.size or file.bytes(start, 2) != b'\xff\xd8':
        return None
    at = start + 2
    for _ in range(SEGMENTS):
        mark, kind, size = struct.unpack('>BBH', file.bytes(at, 4))
        if mark != 0xff:
            return None
        if kind == 0xff:                    # a fill byte
            at += 1
            continue
        if 0xc0 <= kind <= 0xcf and kind not in (0xc4, 0xc8, 0xcc):
            height, width = struct.unpack('>HH', file.bytes(at + 5, 4))
            return (width, height) if kind <= 0xc2 and width and height else None
        at += 2 + size
    return None


def _boxes(file, start, end):
    """(kind, first byte of the content, past the last) of the boxes in this part of a CR3."""
    for _ in range(BOXES):
        if start + 8 > end:
            return
        size, kind = struct.unpack('>I4s', file.bytes(start, 8))
        head = 8
        if size == 1:
            size, head = struct.unpack('>Q', file.bytes(start + 8, 8))[0], 16
        elif size == 0:
            size = end - start
        if size < head or start + size > end:
            return
        yield kind, start + head, start + size
        start += size


def _inside(file, start, end, *kinds):
    """The first box of the kinds, one inside the other, or None."""
    for kind in kinds:
        found = next(((a, b) for which, a, b in _boxes(file, start, end) if which == kind), None)
        if found is None:
            return None
        start, end = found
    return start, end


def _cr3_parts(file):
    """The boxes of a CR3 by name: its small TIFFs (CMT1 to CMT4), and 'tracks', the places of its pictures."""
    parts = {'tracks': []}
    whole = _inside(file, 0, file.size, b'moov')
    if whole is None:
        return parts
    for kind, start, end in _boxes(file, *whole):
        if kind == b'uuid':
            for name, a, _ in _boxes(file, start + 16, end):
                parts.setdefault(name, a)
        elif kind == b'trak' and len(parts['tracks']) < TRACKS:
            table = _inside(file, start, end, b'mdia', b'minf', b'stbl')
            if table is None:
                continue
            lengths, places = _inside(file, *table, b'stsz'), _inside(file, *table, b'co64')
            if lengths is None or places is None:
                continue
            length, count = struct.unpack('>II', file.bytes(lengths[0] + 4, 8))
            if not length and count:
                length, = struct.unpack('>I', file.bytes(lengths[0] + 12, 4))
            if struct.unpack('>I', file.bytes(places[0] + 4, 4))[0]:
                parts['tracks'].append((struct.unpack('>Q', file.bytes(places[0] + 8, 8))[0], length))
    return parts


def _turn_of(directory):
    value = directory.numbers(ORIENTATION)[:1] if directory is not None else ()
    return value[0] if value and 1 <= value[0] <= 8 else None


def _exif_head(file, start):
    """The first directory of the EXIF in a JPEG (the one with the orientation), or None. EXIF is not always the first
    segment: a photo program may write its own before it."""
    at = start + 2
    for _ in range(SEGMENTS):
        mark, kind, size = struct.unpack('>BBH', file.bytes(at, 4))
        if mark != 0xff or not 0xe0 <= kind <= 0xef and kind != 0xfe:
            return None
        if kind == 0xe1 and size > 16 and file.bytes(at + 4, 6) == b'Exif\0\0':
            return _tiff(file, at + 10)
        at += 2 + size
    return None


def _quietly(what, *arguments):
    try:
        return what(*arguments)
    except _UNREADABLE:
        return None


def _candidates(path, file, magic):
    """(start, length) of what may be JPEGs, and the orientation the file states outside of them."""
    if magic.startswith(raw_container.RAF_MAGIC):
        return [struct.unpack('>II', file.bytes(84, 8))], None
    if magic[:3] == b'\xff\xd8\xff':
        return [(0, file.size)], None
    if magic[4:12] == b'ftypcrx ':
        parts = _cr3_parts(file)
        first = _quietly(_tiff, file, parts[b'CMT1']) if b'CMT1' in parts else None
        return parts['tracks'], _turn_of(first)
    if magic[:4] not in raw_container.TIFF_MAGICS:
        return [], None
    first = _tiff(file, 0, raw_container.TIFF_MAGICS)
    places = [(start, length) for length, start in raw_container._jpeg_places(path)]
    if magic[:4] == b'IIU\0' and first.place(JPEG_IN_RW2):
        places.append(first.place(JPEG_IN_RW2))
    maker, note = _quietly(_note, file, magic) or ('', None)
    if maker == 'olympus':
        for settings in _below(note, 0x2020):
            start, length = settings.numbers(0x0101)[:1], settings.numbers(0x0102)[:1]
            if start and length:
                places.append((note.base + start[0], length[0]))
    return places, _turn_of(first)


def jpeg(path):
    """The largest JPEG picture of the file (a RAW's own rendering, or the JPEG file itself) as a `Jpeg`, or None."""
    try:
        with open(path, 'rb') as opened:
            file = _File(opened)
            places, turn = _candidates(path, file, file.bytes(0, 16))
            best = None
            for start, length in places:
                size = _quietly(_frame, file, start, length)
                if size and max(size) >= SMALLEST and (best is None or size[0] * size[1] > best[2] * best[3]):
                    best = start, length, *size
            if best is None and places != [(0, file.size)]:
                return None
            if best is None:                        # a small JPEG file is all there is
                size = _quietly(_frame, file, 0, file.size)
                if not size:
                    return None
                best = 0, file.size, *size
            # The JPEG's own EXIF has the last word, as it has when LibRaw hands the picture out.
            own = _turn_of(_quietly(_exif_head, file, best[0]))
            return Jpeg(*best, own or turn or 1)
    except _UNREADABLE:
        return None


# ---- the maker's note --------------------------------------------------------------------------------------------------

def _exif(file, magic):
    """(the camera's maker in capitals, the EXIF directory or None)."""
    if magic.startswith(raw_container.RAF_MAGIC):
        return 'FUJIFILM', _exif_of_jpeg(file, struct.unpack('>I', file.bytes(84, 4))[0])
    if magic[:3] == b'\xff\xd8\xff':
        first = _exif_head(file, 0)
        if first is None:
            return '', None
    else:
        first = _tiff(file, 0, raw_container.TIFF_MAGICS)
        if magic[:4] == b'IIU\0':
            place = first.place(JPEG_IN_RW2)
            return 'PANASONIC', _exif_of_jpeg(file, place[0]) if place else None
    return first.text(MAKE).upper(), next(iter(_below(first, EXIF)), None)


def _note(file, magic):
    """(the maker, the directory of its note), or None."""
    if magic[4:12] == b'ftypcrx ':
        parts = _cr3_parts(file)
        return ('canon', _tiff(file, parts[b'CMT3'])) if b'CMT3' in parts else None
    make, exif = _exif(file, magic)
    place = exif.place(MAKER_NOTE) if exif is not None else None
    if place is None or place[1] < 20:
        return None
    start, head = place[0], file.bytes(place[0], 20)
    if head.startswith(b'FUJIFILM'):
        return 'fujifilm', _directory(file, '<', start, struct.unpack('<I', head[8:12])[0])
    if head.startswith(b'Nikon\0'):
        return 'nikon', _tiff(file, start + 10)
    if head.startswith(b'Panasonic\0'):
        return 'panasonic', _directory(file, exif.order, exif.base, start + 12 - exif.base)
    if head.startswith(b'OLYMPUS\0'):
        return 'olympus', _directory(file, '<' if head[8:10] == b'II' else '>', start, 12)
    if head.startswith(b'OM SYSTEM\0'):
        return 'olympus', _directory(file, '<' if head[12:14] == b'II' else '>', start, 16)
    if head.startswith(b'SONY'):
        return 'sony', _directory(file, exif.order, exif.base, start + 12 - exif.base)
    if make.startswith(('CANON', 'SONY')):              # these two begin with the directory at once
        return make.split()[0].lower(), _directory(file, exif.order, exif.base, start - exif.base)
    return None


def _fujifilm(note, picture):
    x, y = note.numbers(0x1023)[:2]
    return (x / picture.width, y / picture.height) if x and y else None


def _sony(note, picture):
    width, height, x, y = note.numbers(0x2027)[:4]
    # (the numbers are for the picture the JPEG shows, whatever size it has)
    if not width or not height or not x or not y or abs(width / height / (picture.width / picture.height) - 1) > .02:
        return None
    return x / width, y / height


def _canon(note, picture):
    values = note.numbers(0x0026) or note.numbers(0x003C)
    count, valid, width, height = values[2], values[3], values[6], values[7]
    if not 0 < valid <= count <= 4096 or not width or not height or len(values) < 8 + 4 * count:
        return None
    numbers = np.array(values[8:8 + 4 * count], np.int64).reshape(4, count)
    numbers[2:] = np.where(numbers[2:] > 32767, numbers[2:] - 65536, numbers[2:])
    mask = np.array(values[8 + 4 * count:8 + 4 * count + (count + 15) // 16], np.uint16)
    used = (mask[:, None] >> np.arange(16) & 1).ravel()[:count].astype(bool) if len(mask) == (count + 15) // 16 else np.zeros(count, bool)
    used &= numbers[0] > 0
    if not used.any():
        if valid != 1 or numbers[0, 0] <= 0:
            return None                 # a field of points of which none was in focus says nothing
        used[0] = True
    x, y = numbers[2, used], -numbers[3, used]
    # Several points in focus: the one nearest to the middle of them all, so that it is a place the camera did name.
    nearest = np.argmin(np.hypot(x - np.median(x), y - np.median(y)))
    return .5 + x[nearest] / width, .5 + y[nearest] / height


def _nikon(note, picture):
    data = (note.raw(0x00B7) or (0, 0, b''))[2]
    place = {b'03': 0x2a, b'04': 0x3e}.get(data[:2])
    if place is None or len(data) < place + 8 or data[7] != 1:
        return None
    width, height, x, y = struct.unpack_from('<4H', data, place)
    if not width or not height or not x or not y or abs(width / height / (picture.width / picture.height) - 1) > .02:
        return None
    return x / width, y / height


def _rationals(directory, tag):
    kind, count, data = directory.raw(tag)
    if kind not in (5, 10):
        return ()
    numbers = struct.unpack(directory.order + ('II' if kind == 5 else 'ii') * count, data)
    return [a / b if b else None for a, b in zip(numbers[::2], numbers[1::2])]


def _panasonic(note, picture):
    x, y = _rationals(note, 0x004D)[:2]
    return x, y


def _olympus(note, picture):
    for settings in _below(note, 0x2020):
        _, x, y = _rationals(settings, 0x0305)[:3]
        return x, y
    return None


_MAKERS = {'fujifilm': _fujifilm, 'sony': _sony, 'canon': _canon, 'nikon': _nikon, 'panasonic': _panasonic,
           'olympus': _olympus}


@dataclass(frozen=True)
class Said:
    """What the camera wrote: `focus`, the place it focused at, or None; `faces`: ((box, eyes), ...) with the box and the
    middles of the eyes; `maker`."""
    focus: tuple | None = None
    faces: tuple = ()
    maker: str = ''


def look(path, picture):
    """`Said` for the file whose JPEG is `picture` (from `jpeg`)."""
    try:
        with open(path, 'rb') as opened:
            file = _File(opened)
            found = _note(file, file.bytes(0, 16))
            if found is None:
                return Said()
            maker, note = found
            focus = None
            try:
                focus = _MAKERS[maker](note, picture)
            except (TypeError, *_UNREADABLE):
                pass                                # the tag is not there, or shorter than it should be
            if focus is not None and None not in focus and all(0 < value < 1 for value in focus):
                focus = tuple(float(value) for value in turned(*focus, picture.orientation))
            else:
                focus = None
            return Said(focus, (), maker)
    except _UNREADABLE:
        return Said()
