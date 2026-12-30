"""How a photo was taken, read from the file itself (3.2): camera, lens, ISO, focal length, aperture, shutter, date.

    from tone_relay import capture_info

    info = capture_info.cached(path)        # or read(path): the same without the memory
    info.make, info.model                   # 'NIKON CORPORATION', 'NIKON Z 8': as the camera wrote them
    info.camera                             # 'NIKON Z 8', 'FUJIFILM X-T5': one name, to show and to filter by
    info.lens                               # 'XF18mmF2 R'; '18-70mm f/3.5-4.5' where the file has the range only
    info.fixed_lens                         # True: the lens is part of the camera, a missing name is no gap;
                                            # False: it takes other lenses; None: a camera this module does not know
    info.iso                                # 102400                    (int)
    info.focal                              # 35.5 millimetres          (float; not the 35 mm equivalent)
    info.aperture                           # 1.4 for f/1.4             (float)
    info.shutter                            # 0.004 seconds             (float)
    info.bias                               # -0.33 stops, 0.0 for none (float)
    info.taken                              # datetime, the camera's own clock, no time zone; with the fraction of a
                                            # second where the camera writes one, so that a burst sorts in order
    info.known                              # False: the file says nothing at all about how it was taken

Every field is None where the file does not say. **Nothing is guessed**: a lens that is known by a number only is not
named. The `*_text` functions write one value as the window shows it ('ISO 100', '50 mm', 'f/1.4', '1/250 s').

`cached` is for lists: it may be called from any number of threads, keeps the last `KEPT` files and reads a file again
once its size or its time of change is another. Both read the file (a few small reads, about a millisecond for a file
on this computer), so neither belongs on the interface thread; `remembered(path)` does: what `cached` said last, None
when it was not asked yet, without a look at the disk. None of them raises: a file that is missing, damaged, cut short
or built to do harm gives an empty `CaptureInfo`.

No Qt, no Pillow, no LibRaw here. What is where in the file is taken from the makers' numbers as ExifTool's tables list
them; benchmarks/capture_info32/compare.py holds every value against ExifTool for a folder of files.
"""
from collections import OrderedDict
from dataclasses import dataclass
from datetime import datetime
from io import BytesIO
import math
import os
import re
import stat
import struct
from threading import Lock
import zlib

from .eyes_camera import (BOXES, EXIF, JPEG_IN_RW2, MAKE, MAKER_NOTE, _UNREADABLE, _boxes, _cr3_parts, _exif_head,
                          _inside, _note, _quietly)
from .lens_makers import _File, _below, _directory, _tiff
from .raw_container import RAF_MAGIC, TIFF_MAGICS

MODEL, CHANGED, ARTIST, COPYRIGHT, XMP = 272, 306, 315, 33432, 700
SHUTTER, APERTURE, ISO, BIAS, FOCAL = 33434, 33437, 34855, 37380, 37386
TAKEN, DIGITIZED, LENS_RANGE, LENS_MAKE, LENS = 36867, 36868, 42034, 42035, 42036
PART_CHANGED, PART_TAKEN, PART_DIGITIZED = 37520, 37521, 37522          # the fractions of the seconds
SENSITIVITY, OUTPUT_SENSITIVITY, EXPOSURE_INDEX, ISO_SPEED = 34864, 34865, 34866, 34867
DNG_LENS_RANGE = 50736
ISO_FULL = 65535                # what the ISO tag says, two bytes wide, for this and everything above it
# Which tags hold the number the ISO tag is short for, by what the camera says it is (EXIF 2.3, SensitivityType).
_MEANT = {1: (OUTPUT_SENSITIVITY,), 2: (EXPOSURE_INDEX,), 3: (ISO_SPEED,), 4: (OUTPUT_SENSITIVITY, EXPOSURE_INDEX),
          5: (OUTPUT_SENSITIVITY, ISO_SPEED), 6: (EXPOSURE_INDEX, ISO_SPEED)}
_KIND = {OUTPUT_SENSITIVITY: 1, EXPOSURE_INDEX: 2, ISO_SPEED: 3}

VERSION = 1                     # raised when `read` finds more or something else: who stores its answers reads the files again
KEPT = 20000                    # files whose answer `cached` keeps
WINDOW, READS, ASKED = 1 << 16, 64, 1 << 16     # bytes of a read; reads of a file; questions to those bytes
LONGEST, NAME = 1 << 18, 128    # bytes of one value; characters of a name
ITEMS, CHUNKS = 1 << 14, 1024   # of a HEIF photo (a 200 MP one has 432 tiles); before the pixels of a PNG or a WebP


@dataclass(frozen=True)
class CaptureInfo:
    """See the module's text. The empty one stands for a file that says nothing."""
    make: str | None = None
    model: str | None = None
    lens: str | None = None
    fixed_lens: bool | None = None
    iso: int | None = None
    focal: float | None = None
    aperture: float | None = None
    shutter: float | None = None
    bias: float | None = None
    taken: datetime | None = None

    @property
    def camera(self):
        """The camera under one name, or None. Canon and Nikon write theirs into the model as well."""
        make, model = self.make or '', self.model or ''
        if make and model.lower().startswith(make.lower().split()[0]):
            return model
        return f'{make} {model}'.strip() or None

    @property
    def known(self):
        return any(value is not None for value in (self.make, self.model, self.lens, self.iso, self.focal, self.aperture,
                                                   self.shutter, self.taken))


EMPTY = CaptureInfo()


# ---- one value as text ---------------------------------------------------------------------------------------------

def _short(value, digits):
    return f'{value:.{digits}f}'.rstrip('0').rstrip('.') if digits else f'{value:.0f}'


def iso_text(value):
    return f'ISO {value:.0f}' if value else ''


def focal_text(value):
    return f'{_short(value, 1 if value >= 10 else 2)} mm' if value else ''


def aperture_text(value):
    return f'f/{_short(value, 1 if value >= 10 else 2)}' if value else ''


def shutter_text(value):
    """'1/250 s'; from 0.4 s on as a decimal number, as the cameras do."""
    if not value:
        return ''
    return f'1/{round(1 / value)} s' if value < .4 else f'{_short(value, 1 if value < 100 else 0)} s'


def bias_text(value):
    """'+0.33 EV', '-1 EV'; '' for none, and for what rounds to none."""
    shown = _short(abs(value), 2) if value else '0'
    return '' if shown == '0' else f'{"+" if value > 0 else "-"}{shown} EV'


def taken_text(value):
    """As EXIF writes it, without the fraction: '2026:12:15 21:17:56'."""
    return ('' if value is None else f'{value.year:04}:{value.month:02}:{value.day:02} '
                                     f'{value.hour:02}:{value.minute:02}:{value.second:02}')


# ---- reading ---------------------------------------------------------------------------------------------------------

class _Reader(_File):
    """`_File` that reads in pieces of `WINDOW` bytes and keeps them: most cameras write everything that is asked for
    into the first one. It gives up after `READS` of them, whatever the file sends it to."""

    def __init__(self, file, size):
        self.file, self.size, self.pieces, self.left = file, size, [], ASKED

    def bytes(self, position, length):
        self.left -= 1
        if length < 0 or length > LONGEST or position < 0 or position + length > self.size or self.left < 0:
            raise ValueError('outside the file, or too much asked')
        for start, piece in self.pieces:
            if start <= position and position + length <= start + len(piece):
                return piece[position - start:position - start + length]
        if len(self.pieces) >= READS:
            raise ValueError('too many places')
        self.file.seek(position)
        piece = self.file.read(max(length, WINDOW))
        if len(piece) < length:
            raise ValueError('the file ends early')
        self.pieces.append((position, piece))
        return piece[:length]


class _Inner(_File):
    """The part of a file from `start` on, as a file of its own: the TIFF or JPEG that another format wraps."""

    def __init__(self, file, start):
        self.whole, self.start, self.size = file, start, file.size - start

    def bytes(self, position, length):
        if position < 0:
            raise ValueError('before the part')
        return self.whole.bytes(self.start + position, length)


def _heif(file):
    """The EXIF block of a HEIF photo (ISO/IEC 23008-12): the item of that kind, and where it lies."""
    meta = _inside(file, 0, file.size, b'meta')
    parts = {kind: (start, end) for kind, start, end in _boxes(file, meta[0] + 4, meta[1])}
    start, end = parts[b'iinf']
    wide = file.bytes(start, 1)[0] > 0
    count = int.from_bytes(file.bytes(start + 4, 4 if wide else 2), 'big')
    start, wanted = start + (8 if wide else 6), None
    for _ in range(min(count, ITEMS)):
        size, kind, version = struct.unpack('>I4sB', file.bytes(start, 9))
        if kind == b'infe' and version >= 2:
            long = 2 if version == 2 else 4
            if file.bytes(start + 12 + long + 2, 4) == b'Exif':
                wanted = int.from_bytes(file.bytes(start + 12, long), 'big')
                break
        if size < 9 or start + size > end:
            break
        start += size
    if wanted is None:
        raise ValueError('no EXIF')
    start, end = parts[b'iloc']
    data = file.bytes(start, end - start)
    version, sizes = data[0], [data[4] >> 4, data[4] & 15, data[5] >> 4, data[5] & 15 if data[0] in (1, 2) else 0]
    if any(size not in (0, 4, 8) for size in sizes):
        raise ValueError('not a table of places')
    long = 2 if version < 2 else 4
    count, at = int.from_bytes(data[6:6 + long], 'big'), 6 + long
    for _ in range(min(count, ITEMS)):
        item, at = int.from_bytes(data[at:at + long], 'big'), at + long
        method = 0
        if version in (1, 2):
            method, at = data[at + 1] & 15, at + 2
        base, at = int.from_bytes(data[at + 2:at + 2 + sizes[2]], 'big'), at + 2 + sizes[2]
        pieces, at = int.from_bytes(data[at:at + 2], 'big'), at + 2
        if item == wanted and pieces:
            place = base + int.from_bytes(data[at + sizes[3]:at + sizes[3] + sizes[0]], 'big')
            if method == 1:
                place += parts[b'idat'][0]
            elif method:
                break
            return _Inner(file, place + 4 + int.from_bytes(file.bytes(place, 4), 'big'))
        at += pieces * (sizes[3] + sizes[0] + sizes[1])
        if at >= len(data):
            break
    raise ValueError('no place')


def _png(file):
    at = 8
    for _ in range(CHUNKS):
        size, kind = struct.unpack('>I4s', file.bytes(at, 8))
        if kind == b'eXIf':
            return _Inner(file, at + 8)
        if kind == b'zTXt' and file.bytes(at + 8, 22) == b'Raw profile type exif\0':       # (older ImageMagick)
            text = zlib.decompressobj().decompress(file.bytes(at + 31, size - 23), LONGEST)
            block = bytes.fromhex(b''.join(text.split(b'\n')[3:]).decode('ascii'))
            return _Reader(BytesIO(block[6:]), len(block) - 6)
        if kind in (b'IDAT', b'IEND'):
            break
        at += 12 + size
    raise ValueError('no EXIF')


def _webp(file):
    at = 12
    for _ in range(CHUNKS):
        kind, size = struct.unpack('<4sI', file.bytes(at, 8))
        if kind == b'EXIF':
            return _Inner(file, at + (14 if file.bytes(at + 8, 6) == b'Exif\0\0' else 8))
        at += 8 + size + size % 2
    raise ValueError('no EXIF')


def _mrw(file):
    """Minolta: blocks of their own, one of which (TTW) is a TIFF."""
    at = 8
    for _ in range(CHUNKS):
        kind, size = struct.unpack('>4sI', file.bytes(at, 8))
        if kind == b'\0TTW':
            return _Inner(file, at + 8)
        at += 8 + size
    raise ValueError('no TIFF')


def _x3f(file):
    """Sigma: the camera's JPEG with its EXIF. (The first ones, SD9 and SD10, have neither.)"""
    at, = struct.unpack('<I', file.bytes(file.size - 4, 4))
    head, _, count = struct.unpack('<4sII', file.bytes(at, 12))
    if head == b'SECd':
        for index in range(min(count, BOXES)):
            start, _, kind = struct.unpack('<II4s', file.bytes(at + 12 + 12 * index, 12))
            if kind in (b'IMA2', b'IMAG') and file.bytes(start + 28, 4) == b'\xff\xd8\xff\xe1':
                return _Inner(file, start + 28)
    raise ValueError('no JPEG')


def _opened(file):
    """The file, or the TIFF or JPEG inside it that says how the photo was taken."""
    magic = file.bytes(0, 16)
    if magic[4:8] == b'ftyp' and magic[8:12] != b'crx ':
        return _heif(file)
    if magic[:4] == b'RIFF' and magic[8:12] == b'WEBP':
        return _webp(file)
    for start, inside in ((b'\x89PNG\r\n\x1a\n', _png), (b'\0MRM', _mrw), (b'FOVb', _x3f)):
        if magic.startswith(start):
            return inside(file)
    return file


def _heads(file, magic):
    """(the first directories, the EXIF directories) of a file, the ones with the first word first."""
    if magic.startswith(RAF_MAGIC):
        heads = [_quietly(_exif_head, file, struct.unpack('>I', file.bytes(84, 4))[0])]
    elif magic[:3] == b'\xff\xd8\xff':
        heads = [_exif_head(file, 0)]
    elif magic[4:12] == b'ftypcrx ':
        parts = _cr3_parts(file)
        heads, exifs = [[_quietly(_tiff, file, parts[name])] if name in parts else [] for name in (b'CMT1', b'CMT2')]
        return [head for head in heads if head], [exif for exif in exifs if exif]
    else:
        heads = [_tiff(file, 0, TIFF_MAGICS)]
        if magic[:4] == b'IIU\0' and heads[0].place(JPEG_IN_RW2):          # Panasonic: the JPEG's EXIF says more
            heads.append(_quietly(_exif_head, file, heads[0].place(JPEG_IN_RW2)[0]))
    heads = [head for head in heads if head is not None]
    return heads, [exif for head in heads for exif in (_quietly(_below, head, EXIF) or ())[:1]]


# ---- values ------------------------------------------------------------------------------------------------------------

def _text(directory, tag):
    """The text of a tag without what cameras pad it with, or ''."""
    kind, _, data = _quietly(directory.raw, tag) or (0, 0, b'')
    if kind not in (1, 2, 7, 129):
        return ''
    data = data.split(b'\0')[0]
    try:
        text = data.decode('utf-8')
    except UnicodeDecodeError:
        text = data.decode('latin-1')
    return ''.join(c for c in text if c.isprintable()).strip()


def _ratio(directory, tag, index=0):
    """One number of a tag as (above, below) the line, as the file has it, or None."""
    kind, count, data = _quietly(directory.raw, tag) or (0, 0, b'')
    if index >= count:
        return None
    if kind in (5, 10):
        above, below = struct.unpack_from(directory.order + ('2I' if kind == 5 else '2i'), data, 8 * index)
        return (above, below) if below else None
    if kind in (11, 12):
        value, = struct.unpack_from(directory.order + ('f' if kind == 11 else 'd'), data, (4 if kind == 11 else 8) * index)
        return (round(value * 1e6), 10 ** 6) if math.isfinite(value) and abs(value) < 2000 else None
    numbers = directory.numbers(tag)
    return (numbers[index], 1) if len(numbers) > index else None


def _first(ask, directories, tags, usable=bool):
    """The first usable answer of the directories to the tags, the tags in order of preference; None for none."""
    for tag in tags:
        for directory in directories:
            value = _quietly(ask, directory, tag)
            if value is not None and usable(value):
                return value
    return None


def _within(low, high):
    return lambda ratio: low < ratio[0] / ratio[1] <= high


# tag: which values a camera can mean. (Lenses without contacts give 0 for the aperture and the focal length.)
_LIMITS = {SHUTTER: _within(0, 1e6), APERTURE: _within(0, 1000), FOCAL: _within(0, 1e5),
           BIAS: lambda ratio: abs(ratio[0] / ratio[1]) <= 20}


def _moment(directories, tag, part):
    """The `datetime` in a date tag, with the fraction of the second from `part`, or None."""
    for directory in directories:
        found = re.match(r'(\d{4})\D(\d\d)\D(\d\d)\D(\d\d)\D(\d\d)\D(\d\d)', _text(directory, tag))
        if found is None:
            continue
        try:
            moment = datetime(*map(int, found.groups()))
        except ValueError:                              # the clock was never set: 0000:00:00
            continue
        digits = re.match(r'\d{1,6}', _first(_text, directories, (part,)) or '')
        return moment.replace(microsecond=int(digits[0].ljust(6, '0'))) if digits else moment
    return None


# ---- the lens --------------------------------------------------------------------------------------------------------

_SAYS_NOTHING = re.compile(r'\W*|(no[- ]?lens|none|n/?a|unknown)\W*|0*(\.0+)?\s*mm(\s*f/?0*(\.0+)?)?', re.IGNORECASE)


def _name(text):
    """A lens's name, or '' for what cameras write without one: '----', '0.0 mm f/0.0', 'NO-LENS'."""
    text = text[:NAME].strip()
    return '' if _SAYS_NOTHING.fullmatch(text) else text


def _range(short, long=None, wide=None, tele=None):
    """'18-55mm f/2.8-4' from the two focal lengths and the largest aperture at each, or ''. Without the first of the
    two apertures there is none in the name."""
    if not short or not 0 < short < 1e4:
        return ''
    long = long if long and short <= long < 1e4 else short
    name = f'{_short(short, 1)}{f"-{_short(long, 1)}" if long > short else ""}mm'
    if not wide or not .5 <= wide < 100:
        return name
    tele = tele if tele and long > short and wide < tele < 100 else wide
    return f'{name} f/{_short(wide, 1)}{f"-{_short(tele, 1)}" if tele > wide else ""}'


def _of_four(directory, tag):
    """The range in four numbers of one tag: shortest, longest, the aperture at each."""
    pairs = [_ratio(directory, tag, index) for index in range(4)]
    return _range(*(pair and pair[0] / pair[1] for pair in pairs))


def _of_sony(note):
    """0xB02A: the focal lengths in decimal digits, two to a byte, and the apertures times ten."""
    data = (note.raw(0xB02A) or (0, 0, b''))[2]
    if len(data) != 8:
        return ''
    digits = data.hex()
    # (the first half of an aperture's byte goes up to 15: 'b0' is f/11)
    wide, tele = (int(digits[at], 16) + int(digits[at + 1]) / 10 for at in (10, 12))
    return _range(int(digits[2:6]), int(digits[6:10]), wide, tele) if wide else ''


def _of_fujifilm(note):
    return _range(*(pair and pair[0] / pair[1] for pair in (_ratio(note, tag) for tag in (0x1404, 0x1405, 0x1406, 0x1407))))


def _of_canon(note):
    """0x0001, the camera's settings: the longest, the shortest, and how many of these make a millimetre."""
    values = note.numbers(0x0001)
    return _range(values[24] / (values[25] or 1), values[23] / (values[25] or 1)) if len(values) > 25 else ''


def _equipment(note):
    """Olympus keeps the lens in a directory of its own; the first cameras wrote that as plain bytes."""
    found = _below(note, 0x2010)
    if not found and note.place(0x2010):
        found = [_directory(note.file, note.order, note.base, note.place(0x2010)[0] - note.base)]
    return found


def _of_olympus(note):
    for part in _equipment(note):
        stops = [(part.numbers(tag) or (0,))[0] for tag in (0x0205, 0x0206)]
        return _range(*((part.numbers(tag) or (0,))[0] for tag in (0x0207, 0x0208)),
                      *(2 ** (stop / 512) if stop else 0 for stop in stops))
    return ''


def _older_note(directories):
    """(the maker, the directory of its note) in the forms `eyes_camera._note` leaves out, or None."""
    for exif in directories:
        place = exif.place(MAKER_NOTE)
        if place is None or place[1] < 20:
            continue
        start, head = place[0], exif.file.bytes(place[0], 20)
        if head.startswith(b'OLYMP\0'):
            return 'olympus', _directory(exif.file, exif.order, exif.base, start + 8 - exif.base)
        if head.startswith(b'PENTAX \0'):
            return 'pentax', _directory(exif.file, '<' if head[8:10] == b'II' else '>', start, 10)
    return None


# maker: the names in its note, the ranges in its note. The first that says something counts.
_LENSES = {
    'canon': ((lambda note: _text(note, 0x0095),), (_of_canon,)),
    'nikon': ((), (lambda note: _of_four(note, 0x0084),)),
    'sony': ((), (_of_sony,)),
    'fujifilm': ((), (_of_fujifilm,)),
    'panasonic': ((lambda note: _text(note, 0x0051),), ()),
    'olympus': ((lambda note: next((_text(part, 0x0203) for part in _equipment(note)), ''),), (_of_olympus,)),
    # (the Q alone: the other cameras of Pentax write a number that only a list of all lenses could name)
    'pentax': ((lambda note: (note.raw(0x0239) or (0, 0, b''))[2][12:42].split(b'\0')[0].decode('latin-1').strip(),), ()),
}


def _lens_in_xmp(head):
    """The name a converter to DNG keeps in the XMP packet when the camera wrote none into the EXIF."""
    place = head.place(XMP)                     # (Lightroom keeps its settings in the same packet: many kilobytes)
    data = head.file.bytes(place[0], min(place[1], LONGEST)) if place else b''
    found = re.search(rb'aux:Lens(?:="([^"<]{1,128})"|>([^<]{1,128})<)', data)
    return (found[1] or found[2]).decode('utf-8', 'replace').strip() if found else ''


def _lens(heads, exifs, note):
    name = _first(lambda directory, tag: _name(_text(directory, tag)), exifs, (LENS,))
    maker, note = note or ('', None)
    names, ranges = _LENSES.get(maker, ((), ()))
    for ask in names:
        name = name or _name(_quietly(ask, note) or '')
    name = name or _first(lambda head, _: _name(_lens_in_xmp(head)), heads, (XMP,))
    for ask in ranges:
        name = name or _quietly(ask, note)
    return name or _first(_of_four, exifs, (LENS_RANGE,)) or _first(_of_four, heads, (DNG_LENS_RANGE,)) or None


# ---- whether the lens comes off ----------------------------------------------------------------------------------------

# (the maker, the model, whether the lens is part of the camera): the first line that fits both from their beginnings.
_BODIES = [(maker, re.compile(model), fixed) for maker, model, fixed in (
    ('canon', r'canon eos|eos', False), ('canon', r'.*(powershot|ixus|ixy|elph)', True),
    ('nikon', r'(nikon )?(d\d|df\b|z ?[a-z0-9]|1 [a-z])', False), ('nikon', r'coolpix|e\d', True),
    ('fujifilm', r'x(100|[1-3]0$|70|f1$|q[12]|-s1$|-hf1| half)|gfx ?100 ?rf', True),
    ('fujifilm', r'x-|gfx|finepix ?s\d ?pro|finepix ?is', False), ('fujifilm', r'finepix', True),
    ('sony', r'dsc-|zv-1', True), ('sony', r'ilce|ilca|slt|dslr|nex|ilme|ilx|zv-e', False),
    ('panasonic', r'dmc-(g|l10?$)|dc-(g|s\d|b)', False), ('panasonic', r'(dmc|dc)-', True),
    ('leica', r'(leica )?([dvc]-lux|q|x)|digilux (1|2|zoom|4)', True),
    ('leica', r'(leica )?(m|sl|cl|tl|t |s\d|s )|digilux 3', False),
    ('olympus', r'e-(10|20|100rs)', True), ('olympus', r'e-|pen|om-|air', False), ('olympus', r'', True),
    ('om digital', r'om-', False), ('om digital', r'tg-', True),
    ('pentax', r'(pentax )?(k|q|645|\*ist)', False), ('ricoh', r'(pentax )(k|q|645|\*ist)', False),
    ('pentax', r'(pentax )?(optio|mx-1|x|wg|efina)', True), ('asahi', r'.*optio', True),
    ('ricoh', r'(ricoh )?(gr\b|gr[ -]|caplio|cx\d|g\d|r\d|wg|theta)|pentax', True),
    ('sigma', r'(sigma )?dp', True), ('sigma', r'(sigma )?(sd|fp|bf)', False),
    ('samsung', r'(samsung )?(nx|gx)', False), ('samsung', r'(samsung )?(sm-|gt-|galaxy|ex\d|wb|tl|st|pl|es)', True),
    ('hasselblad', r'l\dd|stellar', True), ('hasselblad', r'(hasselblad )?(x\dd|h\dd|cf|907x|hv|lunar|lusso)', False),
    ('phase one', r'', False), ('leaf', r'', False), ('mamiya', r'', False),
    ('minolta', r'.*dimage', True), ('konica', r'.*dimage', True), ('minolta', r'.*(maxxum|dynax|alpha)', False),
    ('konica', r'.*(maxxum|dynax|alpha)', False), ('eastman kodak', r'.*(easyshare|zoom)|kodak (c[dx]?|d[cx]|z|m|v)\d', True),
    ('dji', r'fc(220|[378]\d{3})', True),
    *((maker, r'', True) for maker in ('apple', 'google', 'huawei', 'honor', 'xiaomi', 'oneplus', 'oppo', 'vivo',
                                       'motorola', 'realme', 'casio', 'gopro', 'insta360')))]


def _is_fixed(make, model):
    make, model = (make or '').lower(), (model or '').lower()
    if not make or not model:
        return None
    return next((fixed for maker, known, fixed in _BODIES if make.startswith(maker) and known.match(model)), None)


# ---- the ISO -----------------------------------------------------------------------------------------------------------

_STEPS = 50, 64, 80, 100, 125, 160, 200, 250, 320, 400, 500, 640, 800, 1000, 1250, 1600, 2000, 2500, 3200, 4000, 5000, \
    6400, 8000, 10000, 12800, 16000, 20000, 25600, 32000, 40000, 51200, 64000, 80000


def _step(value):
    """The number on the camera's dial for an ISO that the file has as a power of two (129015 is set as 128000)."""
    doubled = 1
    while value / doubled > 90000 and doubled < 1 << 20:
        doubled *= 2
    nearest = min(_STEPS, key=lambda step: abs(math.log(step * doubled / value)))
    return nearest * doubled if abs(nearest * doubled / value - 1) < .03 else round(value)


def _iso_of_nikon(note):
    data = (note.raw(0x0025) or (0, 0, b''))[2]
    exact = _step(100 * 2 ** (data[0] / 12 - 5)) if data and data[0] else 0
    stated = (note.numbers(0x0002) or (0, 0))[1]
    return exact if exact >= ISO_FULL or not stated else stated


def _iso_of_canon(note):
    values = note.numbers(0x0004)
    if len(values) < 3 or not values[2] or values[2] > 1024 or values[1] > 1024:
        return 0
    return _step(2 ** (values[1] / 32) * 2 ** (values[2] / 32) * 100 / 32)


_ISO_OF = {'nikon': _iso_of_nikon, 'canon': _iso_of_canon}


def _iso(heads, exifs, note):
    """(the ISO or None, the tag that holds it when the ISO tag is too narrow for it). That tag, two bytes wide, says
    65535 for everything above; the value then stands in one of three others, or in the maker's note."""
    whole = lambda directory, tag: next((value for value in directory.numbers(tag) if value > 0), 0)
    stated = _first(whole, exifs + heads, (ISO,)) or 0
    if 0 < stated < ISO_FULL:
        return stated, None
    kind = _first(whole, exifs, (SENSITIVITY,)) or 0
    for tag in (*_MEANT.get(kind, ()), EXPOSURE_INDEX, OUTPUT_SENSITIVITY, ISO_SPEED):
        value = _first(whole, exifs, (tag,)) or 0
        if value > stated and value < 1 << 31:
            return value, tag
    if stated > ISO_FULL:
        return (stated, EXPOSURE_INDEX) if stated < 1 << 31 else (None, None)
    # Panasonic and Leica: the first directory of an RW2 has it, in four bytes and in two.
    raw = [head for head in heads if head.text(MAKE).upper().startswith(('PANASONIC', 'LEICA'))]
    maker, note = note or ('', None)
    for value in (_first(whole, raw, (0x0037,)), _first(whole, raw, (0x0017,)),
                  _quietly(_ISO_OF[maker], note) if maker in _ISO_OF else 0):
        if value and stated < value < 1 << 31:
            return value, EXPOSURE_INDEX if value >= ISO_FULL else None
    return stated or None, None


# ---- all of it ---------------------------------------------------------------------------------------------------------

def _look(path):
    """(`CaptureInfo`, {tag: text} of the first directory, {tag: value} of the EXIF directory) of a file; the values as
    the file has them, fractions as pairs. Raises what a damaged file makes it raise."""
    if not stat.S_ISREG(os.stat(path).st_mode):             # (a pipe would never answer)
        raise ValueError('not a file')
    with open(path, 'rb', buffering=0) as opened:
        whole = _Reader(opened, os.fstat(opened.fileno()).st_size)
        file = _opened(whole)
        magic = file.bytes(0, 16)
        try:
            heads, exifs = _heads(file, magic)
        except _UNREADABLE:
            if not magic.startswith(RAF_MAGIC):
                raise
            heads, exifs = [], []
        root = {tag: text for tag in (MAKE, MODEL, CHANGED, ARTIST, COPYRIGHT) if (text := _first(_text, heads, (tag,)))}
        if MODEL not in root and magic.startswith(RAF_MAGIC):
            root = {MAKE: 'FUJIFILM', MODEL: file.bytes(28, 32).split(b'\0')[0].decode('latin-1').strip(), **root}
        make, model = root.get(MAKE), root.get(MODEL)
        everywhere = exifs + heads
        detail = {tag: value for tag, usable in _LIMITS.items() if (value := _first(_ratio, everywhere, (tag,), usable))}
        note = _quietly(_note, file, magic) or _quietly(_older_note, exifs)
        iso, wide = _iso(heads, exifs, note)
        if iso:
            detail[ISO] = min(iso, ISO_FULL)
        if wide and iso >= ISO_FULL:
            detail[SENSITIVITY], detail[wide] = _KIND[wide], iso
        fixed = _is_fixed(make, model)
        lens = _first(lambda directory, tag: _name(_text(directory, tag)), exifs, (LENS,)) if fixed else _lens(heads, exifs, note)
        if lens:
            detail[LENS] = lens
        for tag in (TAKEN, DIGITIZED, LENS_MAKE):
            if text := _first(_text, exifs, (tag,)):
                detail[tag] = text
        taken = (_moment(everywhere, TAKEN, PART_TAKEN) or _moment(everywhere, DIGITIZED, PART_DIGITIZED)
                 or _moment(heads, CHANGED, PART_CHANGED))
    exact = {tag: detail[tag][0] / detail[tag][1] if tag in detail else None for tag in _LIMITS}
    return CaptureInfo(make and make[:NAME], model and model[:NAME], lens or None, fixed, iso, exact[FOCAL], exact[APERTURE],
                       exact[SHUTTER], exact[BIAS], taken), root, detail


_FAILURES = (*_UNREADABLE, KeyError, TypeError, OverflowError, zlib.error, RecursionError)


def read(path):
    """The `CaptureInfo` of a photo file, the empty one for a file that says nothing. Never raises."""
    try:
        return _look(path)[0]
    except _FAILURES:
        return EMPTY


def tags(path):
    """What an export carries on, by EXIF tag number: ({tag: text} of the first directory, {tag: value} of the EXIF
    one). Fractions are (above, below) as the file has them. The same reading as `read`; ({}, {}) for nothing."""
    try:
        _, root, detail = _look(path)
    except _FAILURES:
        return {}, {}
    return root, detail


def sensor(path):
    """(width, height of the picture in pixels, pixels to the unit, the unit (2 inch, 3 cm, 4 mm), the focal length for 35 mm film) as
    the EXIF directory has them, None for each it does not have: how large the sensor is (`lens_sources`). Never raises."""
    try:
        with open(path, 'rb', buffering=0) as opened:
            file = _opened(_Reader(opened, os.fstat(opened.fileno()).st_size))
            _, exifs = _heads(file, file.bytes(0, 16))
            whole = lambda tag: _first(lambda directory, tag: next(iter(directory.numbers(tag)), None), exifs, (tag,)) or None
            density = _first(_ratio, exifs, (0xA20E,), lambda pair: pair and pair[0] > 0 and pair[1] > 0)
            return whole(0xA002), whole(0xA003), density[0] / density[1] if density else None, whole(0xA210), whole(0xA405)
    except _FAILURES:
        return (None,) * 5


_kept, _lock = OrderedDict(), Lock()


def cached(path):
    """`read`, remembered by path, size and time of change, and by which file of the disk it is: two of a burst can have the same
    size and time, and their names can be exchanged. For any thread but the interface's: it asks the disk for those each time."""
    try:
        state = os.stat(path)
    except (OSError, ValueError):
        return EMPTY
    path = os.fspath(path)
    stamp = state.st_size, state.st_mtime_ns, state.st_ino, state.st_ctime_ns
    with _lock:
        kept = _kept.get(path)
        if kept is not None and kept[0] == stamp:
            _kept.move_to_end(path)
            return kept[1]
    found = read(path)
    with _lock:
        _kept[path] = stamp, found
        _kept.move_to_end(path)
        while len(_kept) > KEPT:
            _kept.popitem(last=False)
    return found


def remembered(path):
    """What `cached` said last about this file, or None. Asks nothing of the disk: for the interface thread."""
    with _lock:
        kept = _kept.get(os.fspath(path))
    return None if kept is None else kept[1]
