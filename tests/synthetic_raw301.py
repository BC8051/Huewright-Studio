"""Small RAW files for the tests of 3.0.1, written byte by byte: no sample is needed, and none is in the repository.

`write_raw` makes a file built like a TIFF, as the cameras' own are: a first directory with the camera's name, how the
photo is turned and its JPEG, and one below it with the sensor's mosaic. With `mosaic` LibRaw opens it (it carries a
DNG's tags for the black level and the white balance; what the program takes it for goes by the file's ending). Without,
it states a packing no decoder knows, as the A7 V's Compressed HQ does.
"""
from io import BytesIO
from pathlib import Path
import struct

import cv2
import numpy as np
from PIL import Image

_CODES = {1: 'B', 3: 'H', 4: 'I', 5: 'II', 10: 'ii'}
SONY_HQ = 32766


def _entry(kind, value):
    if kind == 2:
        data = value.encode('ascii') + b'\0'
        return len(data), data
    values = value if isinstance(value, (tuple, list)) else (value,)
    if kind in (5, 10):
        return len(values), b''.join(struct.pack('<' + _CODES[kind], round(v * 10000), 10000) for v in values)
    return len(values), struct.pack(f'<{len(values)}{_CODES[kind]}', *values)


def _directory(entries, at):
    """The bytes of a directory that starts at `at`, the values that do not fit into it behind it."""
    entries = sorted(entries)
    data, behind = struct.pack('<H', len(entries)), b''
    end = at + 2 + 12 * len(entries) + 4
    for tag, kind, value in entries:
        count, packed = _entry(kind, value)
        if len(packed) > 4:
            place = end + len(behind)
            behind += packed + b'\0' * (len(packed) % 2)
            packed = struct.pack('<I', place)
        data += struct.pack('<HHI', tag, kind, count) + packed.ljust(4, b'\0')
    return data + b'\0' * 4 + behind


def scene(width, height, seed=1):
    """A picture with large and fine detail and some colour, float 0 to 1."""
    random = np.random.default_rng(seed)

    def cloth(rows, cols, channels):
        return cv2.resize(random.random((rows, cols, channels)).astype(np.float32), (width, height),
                          interpolation=cv2.INTER_CUBIC).reshape(height, width, channels)
    grey = cloth(6, 9, 1) * .45 + cloth(height // 14, width // 14, 1) * .35
    return (grey + cloth(5, 7, 3) * .2).clip(0, 1)


NEUTRAL = .5, 1., .65           # what the sensor records of white, for the white balance the file states


def mosaic(picture, black=512, span=9000, noise=6, seed=2):
    """The picture as an RGGB sensor of 14 bits records it."""
    height, width = picture.shape[:2]
    row, col = np.mgrid[:height, :width]
    values = np.take_along_axis(picture * np.float32(NEUTRAL), (row % 2 + col % 2)[..., None], 2)[..., 0]
    values = values * span + black + np.random.default_rng(seed).normal(0, noise, (height, width))
    return values.clip(1, 16383).astype(np.uint16)


def jpeg_of(picture, quality=92):
    file = BytesIO()
    Image.fromarray((picture ** (1 / 2.2) * 255).astype(np.uint8)).save(file, 'JPEG', quality=quality)
    return file.getvalue()


def write_raw(path, make='SONY', model='ILCE-7M9', *, sensor=None, jpeg=None, orientation=1, black=512, white=16383,
              crop=None, matrix=None, packing=SONY_HQ, cut=None):
    """`sensor`: the mosaic (uint16), or None for a packing nobody knows (`packing`). `jpeg`: the camera's own picture,
    as bytes. `crop`: (left, top, width, height) of the picture the maker states inside the frame. `cut`: the share of
    the file that was copied."""
    path = Path(path)
    data = b'\x5a' * 40000 if sensor is None else sensor.astype('<u2').tobytes()
    height, width = (640, 960) if sensor is None else sensor.shape
    first = [(271, 2, make), (272, 2, model), (274, 3, orientation), (330, 4, 0)]
    if jpeg is not None:
        first += [(513, 4, 0), (514, 4, len(jpeg))]
    below = [(254, 4, 0), (256, 4, width), (257, 4, height), (258, 3, 16), (259, 3, packing if sensor is None else 1),
             (262, 3, 32803), (273, 4, 0), (277, 3, 1), (278, 4, height), (279, 4, len(data)), (33421, 3, (2, 2)),
             (33422, 1, (0, 1, 1, 2))]
    if sensor is not None:
        first += [(50706, 1, (1, 4, 0, 0)), (50708, 2, f'{make} {model}'), (50728, 5, NEUTRAL)]
        below += [(50714, 3, black), (50717, 4, white)]
        if crop is not None:
            below += [(50719, 4, crop[:2]), (50720, 4, crop[2:])]
        if matrix is not None:
            first += [(50721, 10, [value / 10000 for value in matrix]), (50778, 3, 21)]

    def put(entries, **values):
        return [(tag, kind, values.get(f't{tag}', value)) for tag, kind, value in entries]
    start = 8
    second = start + len(_directory(first, start))
    picture = second + len(_directory(below, second))
    at = picture + len(jpeg or b'')
    whole = (b'II*\0' + struct.pack('<I', start) + _directory(put(first, t330=second, t513=picture), start)
             + _directory(put(below, t273=at), second) + (jpeg or b'') + data)
    path.write_bytes(whole if cut is None else whole[:int(len(whole) * cut)])
    return path


def turned_copy(source, target, orientation):
    """A copy of a camera's file (built like a TIFF) with another way up."""
    data = bytearray(Path(source).read_bytes())
    order = '<' if data[:2] == b'II' else '>'
    at, = struct.unpack_from(order + 'I', data, 4)
    count, = struct.unpack_from(order + 'H', data, at)
    places = [at + 2 + 12 * index for index in range(count)]
    place = next(p for p in places if struct.unpack_from(order + 'H', data, p)[0] == 274)
    struct.pack_into(order + 'H', data, place + 8, orientation)
    Path(target).write_bytes(data)
    return Path(target)


def renamed_copy(source, target, old, new):
    """A copy of a camera's file from "another" camera: its name replaced by one of the same length."""
    assert len(old) == len(new)
    data = Path(source).read_bytes()
    assert old.encode() in data
    Path(target).write_bytes(data.replace(old.encode(), new.encode()))
    return Path(target)
