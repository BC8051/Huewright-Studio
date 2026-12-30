"""Lens corrections in the RAW files of Sony, Nikon Z and Panasonic (3.1), as `lens_profile.LensTables`.

`lens_profile.read` asks here for every file that is not a Fujifilm RAF; Canon and Olympus came with 3.2 and are read in
`lens_canon_olympus`, and of theirs only what was laid beside the camera's JPEG is used unasked (`lens_checked`). Each camera writes for the lens that took the
picture, also for one of another maker that reports itself through the mount (Sigma, Tamron), where a point of the
corrected picture lies on the sensor. What the numbers mean was checked against the cameras' own JPEGs, file by file:
docs/studio/LENS-CORRECTION-3.1.md has the measurements. In short, with the radius as a share of half the diagonal of
the camera's picture (o: in the corrected picture, s: on the sensor):

  Sony       tag 0x7037 of the sensor's directory: n, then n values d at the radii i / (n - 1), and G = 1 + d / 2^14.
             s = o x z x G(o x max(1, z)). The factor z is not in the file: 1 in a camera with a fixed lens; in the
             others the largest at which no point of the picture's border is read from outside the picture.
  Nikon      tag 0xC7D5 of the sensor's directory: a TIFF of its own whose tag 5 holds a polynomial (its first
             coefficient is the one of the highest power) and the scale q: s = o x (1 + a o^4 + b o^3 + c o^2) / (1 + q).
  Panasonic  tag 0x0119: 16 numbers with two checksums, the radius 1 in pixels among them:
             o = (s + a s^3 + b s^5 + c s^7) / (1 + k), which is turned round here.

Vignetting is given for Nikon only. Sony has a table too (0x7032), but the cameras' JPEGs show no more light at the
edges than the sensor's data do: what the table says is in the data already, or is not done at all. Panasonic's
JPEGs show none either, and no table was found. Nikon's polynomial (tag 6) is the light the lens loses; the camera
makes up for about half of it (NIKON_SHARE).
"""
from dataclasses import dataclass, replace
import os
import struct

import numpy as np

from . import lens_checked, lens_profile

_ORF = b'IIRO', b'IIRS', b'MMOR'                        # how an ORF begins
_SIZES = {1: 1, 2: 1, 3: 2, 4: 4, 5: 8, 6: 1, 7: 1, 8: 2, 9: 4, 10: 8, 11: 4, 12: 8, 13: 4}
_ENTRIES, _BELOW, _BYTES = 1024, 12, 16384      # of a directory; directories below one; of a value that is read
_BLOCK = 256                    # bytes of a Nikon block at most (84 and 116 in every file seen): its checksum goes byte by byte
_MAKE, _MODEL, _WIDTH, _LENGTH, _SUB, _EXIF, _MAKER_NOTE = 271, 272, 256, 257, 330, 34665, 37500
_EXIF_WIDTH, _EXIF_LENGTH, _LENS, _DNG, _PICTURE = 0xA002, 0xA003, 0xA434, 50706, 0xC620
_JPEG_IN_RW2 = 0x002E

SONY_DISTORTION, SONY_DISTORTION_SWITCH = 0x7037, 0x7036        # the switch: 0 off, 1 the lens needs it, 17 on, 255 none
SONY_FIXED_LENS = 'DSC-', 'ZV-1'                                # how the models with a lens of their own begin
NIKON_INFO, NIKON_CROP = 0xC7D5, 0x0045
NIKON_DISTORTION, NIKON_VIGNETTING = 5, 6                       # in the TIFF inside NIKON_INFO
NIKON_RADIUS = 0x1599A                                          # 21.6 mm x 4096, in every file seen, DX or FX
# How much of the light that Nikon's polynomial says is lost comes back, in stops. The cameras' JPEGs (vignette control
# 'Normal') have 0.36 to 0.79 of it, 12 files, median 0.49; the file does not say how much.
NIKON_SHARE = .5
PANASONIC_DISTORTION = 0x0119
# The makers whose frames get their colour fringes measured and taken out (`lens_profile.find_fringes`). The files'
# own tables for that are not used.
FRINGES = 'Sony', 'Nikon', 'Panasonic'

REACH = 1.06                    # radii up to here are worked out: the frame is a little larger than the camera's picture
NEEDED = 1.02                   # and up to here a table has to make sense
KNOTS = 256                     # of the tables that are handed on, evenly spaced in the radius (and the file's own)
PICTURE = 300., 20000.          # pixels: half the diagonal of a picture that is believed


@dataclass(frozen=True)
class LensInfo:
    """What a file says about its lens's corrections, for the window. `maker`: the camera's ('Sony', 'Nikon',
    'Panasonic', 'Fujifilm', 'Canon', 'Olympus'); `lens`: the lens's name or ''; `distortion`, `vignetting`: whether usable
    numbers are there and are not all zero; `off`: which of the two the photographer had switched off in the camera;
    `unchecked` (3.2): which of them nobody has compared with the camera's JPEG for this lens (`lens_checked`).
    Numbers from elsewhere (`lens_sources`): `profile`, `numbers`: for RawOptions; `title`: what the profile is called; `chosen`:
    whether the photographer named the source, for this photo or for the lens; `applied`: whether the develop uses any of it."""
    maker: str
    lens: str = ''
    distortion: bool = False
    vignetting: bool = False
    off: tuple = ()
    unchecked: tuple = ()
    profile: str = ''
    title: str = ''
    numbers: str = ''
    chosen: bool = False
    applied: bool = True


@dataclass(frozen=True)
class _Found:
    """What was understood of a file. `reference`: the radius 1 in pixels of the full-size frame; `radii`: radii in the
    corrected picture, from 0 to REACH; `factor`: the share of each at which the sensor has the point, or None;
    `bends`: which of the radii the factor has a bend at (a table's own); `light`: a function that gives the percent of
    light by the radius on the sensor, or None; `off`, `unchecked`: as in `LensInfo`."""
    maker: str
    reference: float = 0.
    radii: object = None
    factor: object = None
    bends: object = ()
    light: object = None
    off: tuple = ()
    unchecked: tuple = ()


def _radii():
    return np.linspace(0., REACH, 1061)


# ---- reading -----------------------------------------------------------------------------------------------------------

class _File:
    """Small reads at places a file names, every one of them checked against the file's size."""

    def __init__(self, file):
        self.file, self.size = file, os.fstat(file.fileno()).st_size

    def bytes(self, position, length):
        if length < 0 or length > _BYTES or position < 0 or position + length > self.size:
            raise ValueError('outside the file')
        self.file.seek(position)
        data = self.file.read(length)
        if len(data) != length:
            raise ValueError('the file ends early')
        return data


@dataclass
class _Directory:
    file: _File
    order: str
    base: int
    entries: dict

    def raw(self, tag):
        """(kind, count, the value's bytes), or None."""
        entry = self.entries.get(tag)
        if entry is None:
            return None
        kind, count, value = entry
        length = _SIZES.get(kind, 0) * count
        if not 0 < length <= _BYTES:
            return None
        return kind, count, (value[:length] if length <= 4
                             else self.file.bytes(self.base + struct.unpack(self.order + 'I', value)[0], length))

    def place(self, tag):
        """(first byte in the file, length) of a value of any length, or None."""
        entry = self.entries.get(tag)
        if entry is None or entry[0] not in _SIZES or _SIZES[entry[0]] * entry[1] <= 4:
            return None
        return self.base + struct.unpack(self.order + 'I', entry[2])[0], _SIZES[entry[0]] * entry[1]

    def numbers(self, tag):
        """The whole numbers of a tag, or ()."""
        found = self.raw(tag)
        letter = found and {1: 'B', 3: 'H', 4: 'I', 6: 'b', 8: 'h', 9: 'i', 13: 'I'}.get(found[0])
        return struct.unpack(self.order + letter * found[1], found[2]) if letter else ()

    def text(self, tag):
        found = self.raw(tag)
        return found[2].split(b'\0')[0].decode('utf-8', 'replace').strip() if found and found[0] == 2 else ''


def _directory(file, order, base, position):
    count, = struct.unpack(order + 'H', file.bytes(base + position, 2))
    if not 0 < count <= _ENTRIES:
        raise ValueError('not a directory')
    data = file.bytes(base + position + 2, 12 * count)
    entries = {}
    for at in range(0, 12 * count, 12):
        tag, kind, number = struct.unpack_from(order + 'HHI', data, at)
        entries.setdefault(tag, (kind, number, data[at + 8:at + 12]))
    return _Directory(file, order, base, entries)


def _tiff(file, base, magics=(b'II*\0', b'MM\0*')):
    """The first directory of the TIFF that begins at `base`."""
    head = file.bytes(base, 8)
    if head[:4] not in magics:
        raise ValueError('not a TIFF')
    order = '<' if head[:2] == b'II' else '>'
    return _directory(file, order, base, struct.unpack(order + 'I', head[4:])[0])


def _below(directory, tag):
    """The directories a tag points to: at most `_BELOW`, none of their own ones (so no loop is possible)."""
    found = []
    for position in directory.numbers(tag)[:_BELOW]:
        try:
            found.append(_directory(directory.file, directory.order, directory.base, position))
        except (ValueError, struct.error):
            pass
    return found


def _exif_of_jpeg(file, start):
    """The EXIF directory of a JPEG inside the file, or None."""
    head = file.bytes(start, 20)
    if head[:4] != b'\xff\xd8\xff\xe1' or head[6:12] != b'Exif\0\0':
        return None
    return next(iter(_below(_tiff(file, start + 12), _EXIF)), None)


def _lens_name(directory):
    name = directory.text(_LENS) if directory is not None else ''
    return name if name.strip('- ') else ''             # Sony: '----' without a lens, or with one that says nothing


# ---- what the makers write ------------------------------------------------------------------------------------------

def _usable(radii, factor):
    """The factors by radius when they can be a lens's: finite, within the limits, and with every point of the
    corrected picture farther out on the sensor than the one before it; None when they cannot."""
    needed = radii <= NEEDED
    if not np.all(np.isfinite(factor)) or np.any(factor <= .4) or np.any(factor > 2.5):
        return None
    if np.any(np.abs(factor / factor[0] - 1)[needed] * 100 > lens_profile.LIMIT_DISTORTION):
        return None
    sensor = radii * factor
    if np.any(np.diff(sensor)[needed[1:]] <= 0):
        return None
    if np.any(np.diff(sensor) <= 0):                    # beyond that: held at the last factor that makes sense
        last = int(np.argmax(np.diff(sensor) <= 0))
        factor = np.where(np.arange(len(factor)) > last, factor[last], factor)
    return factor


def _sony_scale(table, width, height):
    """The camera's z (see the module's text) for a lens whose G(radius) is `table`."""
    xs, ys = np.linspace(0, width / 2, 65), np.linspace(0, height / 2, 65)
    border = np.r_[np.hypot(width / 2, ys), np.hypot(xs, height / 2)] / (np.hypot(width, height) / 2)
    low, high = .5, 2.
    for _ in range(40):
        z = (low + high) / 2
        low, high = (z, high) if np.max(table(border * max(1., z)) * z) <= 1 else (low, z)
    return low


def _sony(first, exif):
    for sensor in _below(first, _SUB):
        values = sensor.numbers(SONY_DISTORTION)
        if values:
            break
    else:
        return None
    count, switch = values[0], sensor.numbers(SONY_DISTORTION_SWITCH)
    if sensor.entries[SONY_DISTORTION][0] != 8 or not 4 <= count <= len(values) - 1 or not switch or switch[0] not in (0, 1, 17):
        return None
    # The table's radius 1 is the corner of the whole picture, also when the photo was taken at another aspect ratio.
    # Older cameras state only the photo's size, and the sensor's with the lines around the picture.
    size = sensor.numbers(_PICTURE)
    if len(size) != 2:
        stated = [exif.numbers(tag)[:1] if exif is not None else () for tag in (_EXIF_WIDTH, _EXIF_LENGTH)]
        whole = [sensor.numbers(tag)[:1] for tag in (_WIDTH, _LENGTH)]
        if not whole[0] or not whole[1] or not whole[0][0] or not whole[1][0]:
            return None
        size = whole[0][0], whole[1][0]
        if stated[0] and stated[1] and stated[1][0] and abs(stated[0][0] / stated[1][0] / (size[0] / size[1]) - 1) < .02:
            size = stated[0][0], stated[1][0]
        else:
            size = 1.5 * (size[1] - 20), size[1] - 20
    if min(size) <= 0:
        return None
    knots, drawn = np.arange(count) / (count - 1), 1 + np.array(values[1:1 + count], np.float64) / 16384
    if np.any(np.abs(drawn - 1) * 100 > lens_profile.LIMIT_DISTORTION):
        return None

    def table(radii):
        return np.interp(radii, knots, drawn)

    z = 1. if first.text(_MODEL).startswith(SONY_FIXED_LENS) else _sony_scale(table, *size)
    bends = knots[1:] / max(1., z)
    radii = np.unique(np.r_[_radii(), bends])
    return _Found('Sony', float(np.hypot(*size)) / 2, radii, z * table(radii * max(1., z)), np.searchsorted(radii, bends),
                  off=('distortion',) if switch[0] == 0 else ())


def _checksum(data):
    """CRC-16 with the polynomial 0x1021, begun at 0xFFFF, as Nikon has it at the end of each block."""
    value = 0xFFFF
    for byte in data:
        value ^= byte << 8
        for _ in range(8):
            value = (value << 1 ^ 0x1021 if value & 0x8000 else value << 1) & 0xFFFF
    return value


def _nikon_block(info, tag, degree):
    """(the switch, the coefficients from the highest power down to the constant, the bytes) of one of the blocks, or
    None when it is not built as known: its version, its checksum, what its radius 1 is, its degree."""
    data = (info.raw(tag) or (0, 0, b''))[2]
    if not 24 + 8 * degree <= len(data) <= _BLOCK or data[:4] != b'0100' or _checksum(data[:-2]) != struct.unpack('<H', data[-2:])[0]:
        return None
    if data[5] != 1 or data[4] not in (1, 2, 3) or struct.unpack('<3I', data[8:20]) != (NIKON_RADIUS, 4096, degree):
        return None
    pairs = struct.unpack_from('<' + 'i' * (2 * degree + 2), data, 20)
    if any(value and not under for value, under in zip(pairs[::2], pairs[1::2])):
        return None
    return data[4], [value / under if value else 0. for value, under in zip(pairs[::2], pairs[1::2])], data


def _nikon(first, exif):
    for sensor in _below(first, _SUB):
        place = sensor.place(NIKON_INFO)
        if place is not None:
            break
    else:
        return None
    if place[1] < 18 or sensor.file.bytes(place[0], 6) != b'Nikon\0':
        return None
    info = _tiff(sensor.file, place[0] + 10, (b'II*\0',))
    # Radius 1 is the corner of the picture as it was taken (in DX or square format too).
    size = ()
    note = exif.place(_MAKER_NOTE) if exif is not None else None
    if note is not None and note[1] > 18 and sensor.file.bytes(note[0], 6) == b'Nikon\0':
        try:
            size = _tiff(sensor.file, note[0] + 10).numbers(NIKON_CROP)[2:4]
        except (ValueError, struct.error):
            pass
    if len(size) != 2 or min(size) <= 0:
        whole = [sensor.numbers(tag)[:1] for tag in (_WIDTH, _LENGTH)]
        if not whole[0] or not whole[1] or min(whole[0][0], whole[1][0]) < 200:
            return None
        size = whole[0][0] - 24, whole[1][0] - 16
    radii, factor, light, off = _radii(), None, None, []
    bent = _nikon_block(info, NIKON_DISTORTION, 4)
    if bent is not None and len(bent[2]) == 84 and bent[1][4] == 0:
        scale, under = struct.unpack_from('<2i', bent[2], 64)
        if under > 0 and abs(scale / under) <= .5:
            factor = (1 + np.polyval(bent[1], radii)) / (1 + scale / under)
            off += ['distortion'] if bent[0] == 2 else []
    dark = _nikon_block(info, NIKON_VIGNETTING, 8)
    if dark is not None and dark[1][8] == 1:
        gain = np.polyval(dark[1], radii)
        if np.all((gain > .9) & (gain < 100 / lens_profile.LIMIT_LIGHT)):
            if np.any(np.abs(gain - 1) > 1e-3):
                shown = 100 / np.maximum(gain, 1.) ** NIKON_SHARE

                def light(sensor_radii):
                    return np.interp(sensor_radii, radii, shown)

                off += ['vignetting'] if dark[0] == 2 else []
    return _Found('Nikon', float(np.hypot(*size)) / 2, radii, factor, light=light, off=tuple(off))


def _panasonic(first, exif):
    data = (first.raw(PANASONIC_DISTORTION) or (0, 0, b''))[2]
    if len(data) != 32:
        return None

    def checksum(part):
        value = 0
        for byte in part:
            value = (73 * value + byte) % 0xFFEF
        return value

    if checksum(data[4:16]) != struct.unpack('<H', data[2:4])[0] or checksum(data[16:28]) != struct.unpack('<H', data[28:30])[0]:
        return None
    values = struct.unpack('<16h', data)
    a, b, c, k, reference = (values[8] / 32768, values[4] / 32768, values[11] / 32768, values[5] / 32768,
                             struct.unpack('<H', data[24:26])[0])
    if k <= -.5 or not reference:
        return None
    sensor = np.linspace(0., 1.6, 8001)
    picture = sensor * np.polyval([c, b, a, 1.], np.square(sensor)) / (1 + k)
    rising = np.diff(picture) > 0
    end = len(picture) if rising.all() else int(np.argmin(rising)) + 1
    radii = _radii()
    if picture[end - 1] < NEEDED:
        return None
    factor = np.empty_like(radii)
    factor[1:] = np.interp(radii[1:], picture[:end], sensor[:end]) / radii[1:]
    factor[0] = 1 + k
    beyond = radii > picture[end - 1]
    factor[beyond] = sensor[end - 1] / picture[end - 1]
    return _Found('Panasonic', float(reference), radii, factor, off=() if values[7] & 15 else ('distortion',))


_MAKERS = (('SONY', b'II*\0', _sony), ('NIKON', b'II*\0', _nikon), ('NIKON', b'MM\0*', _nikon),
           ('PANASONIC', b'IIU\0', _panasonic), ('LEICA', b'IIU\0', _panasonic))


def _of_32(file, magic, known):
    """(`_Found` or None, the lens's name) of the makers that came with 3.2 (`known`: `RawOptions.lens_known`)."""
    from . import lens_canon_olympus
    if magic in _ORF:
        from .eyes_camera import _note
        first = _tiff(file, 0, (magic,))
        exif = next(iter(_below(first, _EXIF)), None)
        maker, note = _note(file, file.bytes(0, 16)) or ('', None)
        if maker != 'olympus':
            return None, ''
        found, camera, lens = lens_canon_olympus.olympus(first, exif, note), first.text(_MODEL), _lens_name(exif)
    else:
        found, camera, lens = lens_canon_olympus.canon(file)
    if found is None:
        return None, ''
    fits = lens_checked.parts('file:' + found.maker, camera, lens, known)
    return replace(found, unchecked=tuple(part for part in ('distortion', 'vignetting') if part not in fits)), lens


def _of_31(file, magic, name):
    """(`_Found` or None, the lens's name) of Sony, Nikon and Panasonic."""
    if not any(magic == start for _, start, _ in _MAKERS):
        return None, ''
    first = _tiff(file, 0, (magic,))
    if _DNG in first.entries:
        return None, ''
    make = first.text(_MAKE).upper()
    for maker, start, understand in _MAKERS:
        if magic == start and make.startswith(maker):
            break
    else:
        return None, ''
    exif = next(iter(_below(first, _EXIF)), None)
    found, lens = understand(first, exif), ''
    if name and found is not None:
        try:
            lens = _lens_name(exif)
            if not lens and first.place(_JPEG_IN_RW2):
                lens = _lens_name(_exif_of_jpeg(file, first.place(_JPEG_IN_RW2)[0]))
        except (ValueError, struct.error):
            pass
    return found, lens


def _look(path, name=False, known=lens_checked.NOW):
    """(`_Found`, the lens's name) of a file; (None, '') for one of another maker, for one without such numbers and for
    one that is not built as expected. The name is looked for only when it is asked for."""
    try:
        with open(path, 'rb') as opened:
            file = _File(opened)
            magic = file.bytes(0, 4)
            late = magic in _ORF or magic == b'\0\0\0\x18' and file.bytes(4, 8) == b'ftypcrx '
            found, lens = _of_32(file, magic, known) if late else _of_31(file, magic, name)
    except (OSError, ValueError, KeyError, struct.error, ArithmeticError, MemoryError):
        return None, ''
    if found is None or not PICTURE[0] <= found.reference <= PICTURE[1]:
        return None, ''
    factor = None if found.factor is None else _usable(found.radii, found.factor)
    if factor is not None and not np.any(np.abs(factor / factor[0] - 1) > 1e-5):
        factor = None                                   # a lens that asks for nothing

    def there(names):
        return tuple(which for which in names if (which == 'distortion' and factor is not None)
                     or (which == 'vignetting' and found.light is not None))
    return replace(found, factor=factor, off=there(found.off), unchecked=there(found.unchecked)), lens


def _fujifilm(path):
    """`LensInfo` of a RAF, or None."""
    try:
        found = lens_profile._fuji_tables(path)
        if found is None:
            return None
        distortion, light = lens_profile._understood(found)
        lens = ''
        try:
            with open(path, 'rb') as opened:
                file = _File(opened)
                lens = _lens_name(_exif_of_jpeg(file, struct.unpack('>I', file.bytes(84, 4))[0]))
        except (ValueError, struct.error):
            pass
    except (OSError, ValueError, struct.error):
        return None
    if distortion is None and light is None:
        return None
    return LensInfo('Fujifilm', lens, distortion is not None, light is not None)


def info(path, known=lens_checked.NOW):
    """The `LensInfo` of the RAW file at `path`, or None when it carries nothing that is understood. Reads a few
    kilobytes; never raises for a damaged or missing file. Whatever `read` gives for a file, in any mode, is announced
    here."""
    found, lens = _look(path, True, known)
    if found is None:
        return _fujifilm(path)
    if found.factor is None and found.light is None:
        return None
    return LensInfo(found.maker, lens, found.factor is not None, found.light is not None, found.off, found.unchecked)


def read(path, mode='embedded', known=lens_checked.NOW):
    """`lens_profile.LensTables` for a file of these makers and a mode other than 'off', or None. Only 'embedded' leaves
    out what was switched off in the camera, and what nobody has checked for this lens: whoever chooses 'always' or
    'vignetting' asks for it. `known`: `RawOptions.lens_known`."""
    if mode == 'off':
        return None
    found, _ = _look(path, known=known)
    if found is None:
        return None
    factor, light = found.factor, found.light
    left = found.off + found.unchecked if mode == 'embedded' else ()
    if mode == 'vignetting' or 'distortion' in left:
        factor = None
    if 'vignetting' in left:
        light = None
    if factor is None and light is None:
        return None
    sensor = found.radii if factor is None else found.radii * factor
    knots = np.linspace(0., sensor[-1], KNOTS + 1)[1:]
    if factor is not None and len(found.bends):
        knots = np.union1d(knots, sensor[found.bends])
    percent = None if factor is None else 100 * (np.interp(knots, sensor, factor) / factor[0] - 1)
    return lens_profile.LensTables(
        tuple(float(v) for v in knots), None if percent is None else tuple(float(v) for v in percent),
        None if light is None else tuple(float(v) for v in light(knots)),
        found.maker in FRINGES and mode in ('embedded', 'always') and lens_profile.fringes_enabled(),
        reference=found.reference, drawn=0. if factor is None else float(1 / factor[0]))

