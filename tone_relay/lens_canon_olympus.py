"""Lens corrections in the RAW files of Canon (CR3) and of Olympus and OM System (ORF, ORI), for `lens_makers` (3.2).

What the numbers mean, and how sure that is: docs/studio/LENS-CORRECTION-3.2.md. o: a radius in the corrected picture, s: the one
at which the sensor has the point, both as a share of half the diagonal of the camera's picture.

  Olympus  ImageProcessing (0x2040) of the maker's note, 0x150A: four numbers a, b, c, z:
           s = o z (1 + a (o z)^2 + b (o z)^4 + c (o z)^6). With z = 1 (the only one seen) laid on the JPEG of an OM-3: 0.12 px of
           13.96 left, nothing fitted. A file with another z is not used until one has been measured.
  Canon    the packet 0x4015 in the notes of a CR3's track of timed data: radii in units of 21.63 mm / 4095 on the sensor (the
           corner of the 36 x 24 mm frame is 4095, on a smaller sensor less) and s / o x 16384 at each. The value for the centre is
           always 16384 and no part of the curve. No file at hand has a JPEG with the camera's correction switched on: the two
           curves here agree with Lensfun's measurements of the same lenses to 1.1 px of 22.6 and to 0.95 of 10.6.

Not used: Canon's curve of the light in the same packet (the JPEGs show 0.35 times what it says on one camera and five times on
another), and Olympus' 0x0801 (the JPEG shows nothing of it: the camera's own shading compensation was off)."""
import struct

import numpy as np

from .lens_makers import _below, _directory, _Found, _lens_name, _radii, _tiff

CORNER = 4095, 21.6333                          # Canon's unit of length: so many are the half diagonal of 36 x 24 mm, in mm
UNITY = 16384
PACKET = 0x4015
# Where a packet has the axis and the curve, in 16-bit numbers from its beginning, by how it is built: (what identifies it, axis,
# curve, the most points). Seen in files: the first (R6 Mark III, PowerShot V1) and the last (R8). The other is ExifTool's reading
# of the R3, R5 and R7 (13.71, Canon.pm, SetupVignettingCorr), with the same test: the curve's first number is unity.
LAYOUTS = ((lambda n, size: n[2] == 352, 523, 545, 22),
           (lambda n, size: n[1] == size and n[8] != 0, 183, 366, 40),
           (lambda n, size: n[1] == size and n[8] == 0, 185, 368, 16))
RECORDS, PIECES = 64, 16                        # of a track of timed data; of one of its records, at most
TRACK = 262144                                  # bytes of it, at most (12 to 50 kB in the files seen)
CORRECTIONS, DISTORTION_ON = 0x4016, 28         # what the camera did to its JPEG: a block of 32-bit numbers, and where that one is


def _curve(packet):
    """(radii in the camera's unit, s / o at each) of a packet 0x4015, or None."""
    n = struct.unpack(f'<{len(packet) // 2}H', packet[:len(packet) // 2 * 2])
    if len(n) < 200:
        return None
    for fits, axis, curve, most in LAYOUTS:
        if len(n) > curve + 5 and fits(n, len(packet)) and n[curve] == UNITY:
            break
    else:
        return None
    count = 0
    while count < min(most, len(n) - curve - 1) and n[axis + count] > (n[axis + count - 1] if count else 0):
        count += 1
    if count < 5:
        return None
    return np.array(n[axis:axis + count], np.float64), np.array(n[curve + 1:curve + 1 + count], np.float64) / UNITY


def _timed(file, place):
    """The directories of the maker's note inside a CR3's timed data (`place`: its first byte and length)."""
    start, length = place
    at, found = start, []
    for _ in range(RECORDS):
        if at + 12 > start + length:
            break
        size, kind = struct.unpack('<IH', file.bytes(at, 6))
        if size < 12 or at + size > start + length:
            break
        inside = at + 12
        for _ in range(PIECES if kind in (7, 8, 9) else 0):
            if inside + 8 >= at + size:
                break
            piece, tag = struct.unpack('<II', file.bytes(inside, 8))
            if piece < 8 or inside + piece > at + size:
                break
            if tag == 0x927C:
                try:
                    found.append(_tiff(file, inside + 8))
                except (ValueError, struct.error):
                    pass
            inside += piece
        at += size
    return found


def canon(file):
    """(`_Found` or None, the camera, the lens) of a CR3."""
    from .eyes_camera import _cr3_parts
    boxes = _cr3_parts(file)
    exif = _tiff(file, boxes[b'CMT2'])
    camera = _tiff(file, boxes[b'CMT1']).text(272)
    lens = _lens_name(exif)
    width, height = (exif.numbers(tag)[:1] for tag in (0xA002, 0xA003))
    density = exif.raw(0xA20E)
    if not width or not height or density is None or density[0] != 5 or exif.numbers(0xA210)[:1] != (2,):
        return None, camera, lens
    dots, per = struct.unpack(exif.order + '2I', density[2][:8])
    if not dots or not per:
        return None, camera, lens
    half = float(np.hypot(width[0], height[0])) / 2
    corner = half / (dots / per / 25.4)                                         # mm on the sensor
    for place in boxes['tracks']:
        if not 0 < place[1] <= TRACK or file.bytes(place[0], 2) == b'\xff\xd8':
            continue
        notes = _timed(file, place)
        packet = next((note.raw(PACKET)[2] for note in notes if note.raw(PACKET)), b'')
        read = _curve(packet)
        if read is None:
            continue
        axis, ratio = read[0] / CORNER[0] * CORNER[1] / corner, read[1]
        # The first point is not the centre: the curve is taken on to it over the squared radius, as it begins.
        square = np.square(axis)
        centre = ratio[0] - (ratio[1] - ratio[0]) / (square[1] - square[0]) * square[0]
        radii = _radii()
        factor = np.interp(np.square(radii), np.r_[0., square], np.r_[centre, ratio])
        done = next((note.raw(CORRECTIONS)[2] for note in notes if note.raw(CORRECTIONS)), b'')
        off = () if done[DISTORTION_ON:DISTORTION_ON + 4] == b'\1\0\0\0' else ('distortion',)
        # (how much smaller the camera draws a corrected picture is not known: as much as leaves no empty edge)
        return _Found('Canon', half, radii, factor / centre, off=off), camera, lens
    return None, camera, lens


def olympus(first, exif, note):
    """`_Found` of an ORF, or None. `note`: the directory of its maker's note."""
    for tags in _below(note, 0x2040) or _whole(note, 0x2040):
        found, width, height = tags.raw(0x150A), tags.numbers(0x0614)[:1], tags.numbers(0x0615)[:1]
        if found is None or found[0] not in (11, 12) or found[1] != 4 or not width or not height:
            continue
        a, b, c, z = struct.unpack(tags.order + '4' + ('f' if found[0] == 11 else 'd'), found[2])
        if not np.all(np.isfinite((a, b, c, z))) or abs(z - 1) > 1e-6:
            return None
        radii = _radii()
        square = np.square(radii)
        return _Found('Olympus', float(np.hypot(width[0], height[0])) / 2, radii, 1 + square * (a + square * (b + square * c)))
    return None


def _whole(note, tag):
    """The directory below `tag` where the file has it as a block of bytes (some older cameras)."""
    place = note.place(tag)
    return [_directory(note.file, note.order, note.base, place[0] - note.base)] if place is not None else []
