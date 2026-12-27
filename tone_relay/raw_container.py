"""What a RAW file says about itself, read from its own directories without LibRaw (3.0.1).

LibRaw does not tell RawPy which camera a file is from, and it says nothing at all about a file it cannot open. Both
matter for a camera that is newer than the decoder: the colours to use (`cameras`), and whether a file that does
not open is damaged or only packed in a way this decoder does not know yet, with the camera's JPEG inside it whole.

Only directories and a few bytes are read, never the image data: a few small reads a file, no lock held. Every
answer is None (or empty) for a file that is not built as expected; nothing here raises for a damaged file.
"""
from dataclasses import dataclass, field
import os
import struct

TIFF_MAGICS = (b'II*\0', b'MM\0*', b'IIU\0', b'IIRO', b'IIRS', b'MMOR')      # TIFF; RW2; three of ORF
RAF_MAGIC = b'FUJIFILMCCD-RAW '
_SIZES = {1: 1, 2: 1, 3: 2, 4: 4, 5: 8, 6: 1, 7: 1, 8: 2, 9: 4, 10: 8, 11: 4, 12: 8, 13: 4}
_NUMBERS = {1: 'B', 3: 'H', 4: 'I', 13: 'I'}
DIRECTORIES, ENTRIES, VALUES = 40, 1024, 4096           # more than any camera writes: a damaged file ends here
MAKE, MODEL, SUB, COMPRESSION, PHOTOMETRIC, ORIENTATION = 271, 272, 330, 259, 262, 274
CFA = 32803                                             # PhotometricInterpretation of a sensor's mosaic


@dataclass
class Directory:
    """One image file directory: `tags` (numbers as a tuple, text as str), how deep it hangs, and at which byte of
    the file it begins."""
    tags: dict = field(default_factory=dict)
    depth: int = 0
    at: int = 0

    def number(self, tag, default=None):
        value = self.tags.get(tag)
        return value[0] if isinstance(value, tuple) and value else default

    def text(self, tag):
        value = self.tags.get(tag)
        return value if isinstance(value, str) else ''


def _directory(file, order, base, position, size):
    """(tags, position of the next directory) at `position`, or None."""
    if not 0 < position <= size - base - 2:
        return None
    file.seek(base + position)
    count, = struct.unpack(order + 'H', file.read(2))
    if not 0 < count <= ENTRIES:
        return None
    data = file.read(12 * count + 4)
    if len(data) < 12 * count:
        return None
    tags = {}
    for index in range(count):
        tag, kind, number, value = struct.unpack_from(order + 'HHII', data, 12 * index)
        width = _SIZES.get(kind)
        if width is None or number > VALUES or (kind != 2 and kind not in _NUMBERS):
            continue
        length = width * number
        if length <= 4:
            raw = data[12 * index + 8:12 * index + 8 + length]
        else:
            if base + value + length > size:
                continue
            file.seek(base + value)
            raw = file.read(length)
        if len(raw) != length or tag in tags:
            continue
        tags[tag] = (raw.split(b'\0')[0].decode('latin-1').strip() if kind == 2
                     else struct.unpack(order + _NUMBERS[kind] * number, raw))
    following = struct.unpack(order + 'I', data[-4:])[0] if len(data) == 12 * count + 4 else 0
    return tags, following


def _tiff(file, base, size):
    """The directories of a TIFF that starts at `base`, its sub-directories after their parent."""
    file.seek(base)
    head = file.read(8)
    if len(head) < 8 or head[:4] not in TIFF_MAGICS:
        return []
    order = '<' if head[:2] == b'II' else '>'
    first, = struct.unpack(order + 'I', head[4:8])
    found, seen, waiting = [], set(), [(first, 0)]
    while waiting and len(found) < DIRECTORIES:
        position, depth = waiting.pop(0)
        if position in seen:
            continue
        seen.add(position)
        read = _directory(file, order, base, position, size)
        if read is None:
            continue
        tags, following = read
        found.append(Directory(tags, depth, base + position))
        below = [(at, depth + 1) for at in tags.get(SUB, ()) if isinstance(at, int)] if depth < 3 else []
        waiting[:0] = below
        if following:
            waiting.append((following, depth))
    return found


def _cr3(file, size):
    """The TIFF with the make and the model in a CR3 (its CMT1 box), as directories."""
    file.seek(0)
    head = file.read(min(size, 1 << 16))
    at = head.find(b'CMT1')
    return _tiff(file, at + 4, size) if at >= 0 else []


def _raf(file, size):
    file.seek(0)
    head = file.read(100)
    if len(head) < 100:
        return []
    model = head[28:60].split(b'\0')[0].decode('latin-1').strip()
    offset, length = struct.unpack('>II', head[84:92])
    tags = {MAKE: 'FUJIFILM', MODEL: model}
    if offset >= 92 and length >= 4 and offset + length <= size:
        tags[513], tags[514] = (offset,), (length,)
    return [Directory(tags)]


def directories(path):
    """The file's directories; empty when it has none this module can read."""
    try:
        with open(path, 'rb') as file:
            size = os.fstat(file.fileno()).st_size
            head = file.read(16)
            if head[:4] in TIFF_MAGICS:
                return _tiff(file, 0, size)
            if head.startswith(RAF_MAGIC):
                return _raf(file, size)
            if head[4:12] == b'ftypcrx ':
                return _cr3(file, size)
    except (OSError, struct.error, ValueError):
        pass
    return []


def identity(path):
    """(make, model) as the camera wrote them ('SONY', 'ILCE-7M5'), or ('', '')."""
    for directory in directories(path):
        make, model = directory.text(MAKE), directory.text(MODEL)
        if make and model:
            return make, model
    return '', ''


def orientation(path):
    """How the photo is turned, as TIFF and EXIF number it (1 to 8); 1 where the file does not say."""
    value = next((d.number(ORIENTATION) for d in directories(path) if d.number(ORIENTATION)), 1)
    return value if 1 <= value <= 8 else 1


def sensor_directory(path):
    """The directory of the sensor's data in a file built like a TIFF: the largest one that holds a mosaic."""
    mosaics = [d for d in directories(path) if d.number(PHOTOMETRIC) == CFA and d.number(256) and d.number(257)]
    return max(mosaics, key=lambda d: d.number(256) * d.number(257), default=None)


def _data_range(directory):
    """(first byte, past the last) of a directory's image data, or None."""
    starts = directory.tags.get(273) or directory.tags.get(324)
    lengths = directory.tags.get(279) or directory.tags.get(325)
    if not starts or not lengths or len(starts) != len(lengths) or not lengths[0]:
        return None
    return min(starts), max(start + length for start, length in zip(starts, lengths))


def whole(path):
    """Whether the sensor's data lie inside the file: False for one that was cut short, None when the file does not
    say where they are."""
    directory = sensor_directory(path)
    span = _data_range(directory) if directory is not None else None
    if span is None:
        return None
    try:
        return span[1] <= os.path.getsize(path)
    except OSError:
        return None


def packing(path):
    """How the sensor's data are packed, where that is one of the ways cameras began to use lately; '' for any other.

    'sony-hq': Sony's 'Compressed' and 'Compressed HQ' of the A7 V and later (TIFF compression 32766).
    'nikon-he': Nikon's High Efficiency and High Efficiency* (the data begin with the codec's own name; the TIFF
    number is the one of every other NEF)."""
    directory = sensor_directory(path)
    if directory is None:
        return ''
    kind = directory.number(COMPRESSION)
    if kind == 32766:
        return 'sony-hq'
    if kind == 34713:
        span = _data_range(directory)
        try:
            with open(path, 'rb') as file:
                file.seek(span[0])
                if b'INTOPIX' in file.read(64):
                    return 'nikon-he'
        except (OSError, TypeError):
            pass
    return ''


def _jpeg_places(path):
    places = []
    for directory in directories(path):
        start, length = directory.number(513), directory.number(514)
        if start and length:
            places.append((length, start))
        elif directory.number(COMPRESSION) in (6, 7) and directory.number(PHOTOMETRIC) != CFA:
            starts, lengths = directory.tags.get(273), directory.tags.get(279)
            if starts and lengths and len(starts) == len(lengths) == 1:
                places.append((lengths[0], starts[0]))
    return sorted(set(places), reverse=True)


def _shown(data):
    """Whether these bytes begin an ordinary JPEG picture. A CR2 or an ARW keeps the sensor's data as lossless JPEG,
    which starts with the same bytes and which no picture reader opens."""
    at = 2
    while at + 4 <= len(data) and data[at] == 0xff:
        marker, length = data[at + 1], struct.unpack_from('>H', data, at + 2)[0]
        if 0xc0 <= marker <= 0xcf and marker not in (0xc4, 0xc8, 0xcc):
            return marker <= 0xc2
        at += 2 + length
    return False


def embedded_jpeg(path):
    """The bytes of the largest JPEG picture the file carries (the camera's own rendering), or None. For the files
    LibRaw does not open; for the others its own `extract_thumb` stays the source."""
    try:
        size = os.path.getsize(path)
        with open(path, 'rb') as file:
            for length, start in _jpeg_places(path):
                if length < 1024 or start + length > size:
                    continue
                file.seek(start)
                data = file.read(length)
                if data[:3] == b'\xff\xd8\xff' and _shown(data):
                    return data
    except OSError:
        pass
    return None
