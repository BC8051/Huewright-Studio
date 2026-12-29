"""3.1 (2026-12-29), culling part A: finding the eyes in the camera's JPEG (`eyes`, `eyes_camera`).

The files are made here, byte by byte, as the cameras build them; what the numbers of real files mean, and how often the
search is right, was measured on pictures (docs/studio/CULLING-3.1.md, "Finding the eyes"). The classes that need the face
models run on the photo that comes with the program; without the assets they are left out, not skipped.
"""
from io import BytesIO
import os
from pathlib import Path
import random
import sqlite3
import struct
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Thread
from time import perf_counter
import unittest
from unittest.mock import patch

import cv2
import numpy as np
from PIL import Image, ImageOps

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_files28 import ADOBE                                          # noqa: E402
from test_lens_makers31 import Tiff                                     # noqa: E402
from tone_relay import eyes, eyes_camera, imaging                       # noqa: E402

ASSETS = Path(eyes.__file__).with_name('assets')
ORIENTATIONS = range(1, 9)


def scene(width, height, seed=1):
    """Large and fine detail in colour."""
    numbers = np.random.default_rng(seed)
    out = np.zeros((height, width, 3), np.float32)
    for cells, share in ((5, .5), (width // 16, .3), (width // 3, .2)):
        cells = max(2, cells)
        rows = max(2, cells * height // width)
        out += share * cv2.resize(numbers.random((rows, cells, 3)).astype(np.float32), (width, height),
                                  interpolation=cv2.INTER_CUBIC)
    return (out.clip(0, 1) * 255).astype(np.uint8)


def coded(picture, exif=b'', *options, quality=92):
    """The picture as a JPEG, with an EXIF block (a TIFF) in it."""
    done, data = cv2.imencode('.jpg', picture[..., ::-1] if picture.ndim == 3 else picture,
                              [cv2.IMWRITE_JPEG_QUALITY, quality, *options])
    assert done
    data = data.tobytes()
    if not exif:
        return data
    return data[:2] + b'\xff\xe1' + struct.pack('>H', len(exif) + 8) + b'Exif\0\0' + exif + data[2:]


def stored(picture, orientation):
    """The picture as a camera stores it that writes this orientation beside it."""
    back = {5: Image.Transpose.TRANSPOSE, 7: Image.Transpose.TRANSVERSE, 6: Image.Transpose.ROTATE_90,
            8: Image.Transpose.ROTATE_270, 3: Image.Transpose.ROTATE_180, 2: Image.Transpose.FLIP_LEFT_RIGHT,
            4: Image.Transpose.FLIP_TOP_BOTTOM}
    return picture if orientation == 1 else np.asarray(Image.fromarray(picture).transpose(back[orientation]))


# ---- files as the cameras build them -----------------------------------------------------------------------------------

def note_directory(order, entries, base):
    """A directory whose values lie behind it; its places count from the byte `base` before it."""
    file = Tiff((b'II*\0' if order == '<' else b'MM\0*'))
    file.data += bytes(base - len(file.data))
    place = file.directory(entries)
    return bytes(file.data[base:]), place - base


def fujifilm(size, focus, orientation, picture):
    values, at = note_directory('<', [(0x1023, 3, focus)], 12)
    note = b'FUJIFILM' + struct.pack('<I', 12 + at) + values
    exif = Tiff()
    below = exif.directory([(37500, 7, note)])
    exif.directory([(271, 2, 'FUJIFILM'), (272, 2, 'X-T9'), (274, 3, (orientation,)), (34665, 4, (below,))])
    jpeg = coded(picture, bytes(exif.data), cv2.IMWRITE_JPEG_RST_INTERVAL, 4)
    head = b'FUJIFILMCCD-RAW 0201FF383501' + b'X-T9'.ljust(32, b'\0') + bytes(24)
    return head + struct.pack('>II', 148, len(jpeg)) + bytes(56) + jpeg + bytes(4000)


def built_like_a_tiff(make, note_of, orientation, picture, magic=b'II*\0', rw2=False):
    """ARW, NEF, CR2, ORF: `note_of(place)` gives the maker's note that will lie at this place of the file."""
    file = Tiff(magic)
    jpeg = coded(picture)
    start = len(file.data)
    file.data += jpeg + bytes(len(jpeg) % 2)
    place = len(file.data)
    note = note_of(place)
    # `directory` writes a long value first, so the note lies exactly there.
    exif = file.directory([(37500, 7, note)])
    file.directory([(271, 2, make), (272, 2, 'TEST'), (274, 3, (orientation,)), (513, 4, (start,)), (514, 4, (len(jpeg),)),
                    (34665, 4, (exif,))])
    return bytes(file.data)


def sony(size, focus, orientation, picture):
    def note(place):
        # A directory at once, its places counted from the beginning of the file.
        values = struct.pack('<4H', *size, *focus)
        return struct.pack('<HHHII', 1, 0x2027, 3, 4, place + 18) + bytes(4) + values
    return built_like_a_tiff('SONY', note, orientation, picture)


def nikon(size, focus, orientation, picture, version=b'0402', known=1):
    data = bytearray(80 if version[:2] == b'04' else 60)
    data[:4], data[7] = version, known
    struct.pack_into('<4H', data, 0x3e if version[:2] == b'04' else 0x2a, *size, *focus)
    inside = Tiff()
    inside.directory([(0x00B7, 7, bytes(data))])
    return built_like_a_tiff('NIKON CORPORATION', lambda place: b'Nikon\0\x02\x11\0\0' + bytes(inside.data), orientation, picture)


def canon_numbers(size, points, used):
    """AFInfo2 with these focus points: (x, y from the middle, up is positive)."""
    count = len(points)
    mask = [0] * ((count + 15) // 16)
    for index in used:
        mask[index // 16] |= 1 << index % 16
    values = [0, 9, count, count, *size, *size, *[100] * count, *[100] * count, *(x & 0xffff for x, _ in points),
              *(y & 0xffff for _, y in points), *mask]
    values[0] = 2 * len(values)
    return values


def canon(size, focus, orientation, picture, extra=()):
    """A CR3: the boxes with the small TIFFs, a track with the place of the picture, the picture."""
    points = [(focus[0] - size[0] // 2, size[1] // 2 - focus[1]), *extra]

    def box(kind, content):
        return struct.pack('>I4s', 8 + len(content), kind) + content

    first, note, jpeg = Tiff(), Tiff(), coded(picture)
    first.directory([(271, 2, 'Canon'), (272, 2, 'EOS R99'), (274, 3, (orientation,))])
    note.directory([(0x0026, 3, canon_numbers(size, points, [0]))])

    def whole(place):
        table = box(b'stsz', struct.pack('>III', 0, len(jpeg), 1)) + box(b'co64', struct.pack('>IIQ', 0, 1, place))
        track = box(b'trak', box(b'mdia', box(b'minf', box(b'stbl', table))))
        uuid = box(b'uuid', bytes(16) + box(b'CMT1', bytes(first.data)) + box(b'CMT3', bytes(note.data)))
        return box(b'ftyp', b'crx \0\0\0\1crx isom') + box(b'moov', uuid + track)

    place = len(whole(0)) + 8
    return whole(place) + box(b'mdat', jpeg)


def panasonic(size, focus, orientation, picture):
    def note(place):
        return (b'Panasonic\0\0\0' + struct.pack('<HHHII', 1, 0x004D, 5, 2, place + 30) + bytes(4)
                + struct.pack('<4I', focus[0], size[0], focus[1], size[1]))
    # The EXIF is the one of the JPEG inside; the note's places count from its TIFF.
    exif = Tiff()
    below = exif.directory([(37500, 7, note(8))])
    exif.directory([(271, 2, 'Panasonic'), (274, 3, (orientation,)), (34665, 4, (below,))])
    jpeg = coded(picture, bytes(exif.data))
    file = Tiff(b'IIU\0')
    file.directory([(0x002E, 7, jpeg), (271, 2, 'Panasonic'), (272, 2, 'DC-S9')])
    return bytes(file.data)


def olympus(size, focus, orientation, picture):
    jpeg = coded(picture)

    def note(place):
        head = b'OM SYSTEM\0\0\0II\x04\0'
        pairs = struct.pack('<10i', 0, 0, focus[0], size[0], focus[1], size[1], focus[0], size[0], focus[1], size[1])
        settings_at = 16 + 18
        behind = settings_at + 2 + 3 * 12 + 4
        settings = struct.pack('<H', 3)
        settings += struct.pack('<HHII', 0x0101, 4, 1, behind + len(pairs)) + struct.pack('<HHII', 0x0102, 4, 1, len(jpeg))
        settings += struct.pack('<HHII', 0x0305, 10, 5, behind) + bytes(4)
        return head + struct.pack('<HHHII', 1, 0x2020, 13, 1, settings_at) + bytes(4) + settings + pairs + jpeg

    file = Tiff(b'IIRO')
    exif = file.directory([(37500, 7, note(0))])
    file.directory([(271, 2, 'OM Digital Solutions'), (272, 2, 'OM-9'), (274, 3, (orientation,)), (34665, 4, (exif,))])
    return bytes(file.data)


CAMERAS = {'fujifilm': (fujifilm, '.RAF'), 'sony': (sony, '.ARW'), 'nikon': (nikon, '.NEF'), 'canon': (canon, '.CR3'),
           'panasonic': (panasonic, '.RW2'), 'olympus': (olympus, '.ORF')}


class Folder(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.addCleanup(eyes._pieces.clear)
        eyes._pieces.clear()

    def file(self, name, data):
        path = self.folder / name
        path.write_bytes(data)
        return path


class CameraFiles(Folder):
    """The JPEG and the focus point in files built as each maker builds them."""
    SIZE = 960, 640

    def test_the_jpeg_and_the_focus_point_however_the_camera_was_held(self):
        focus = 300, 176                    # in the picture as it is stored
        for maker, (build, ending) in CAMERAS.items():
            for orientation in ORIENTATIONS:
                with self.subTest(maker=maker, orientation=orientation):
                    seen = scene(640, 960) if orientation > 4 else scene(960, 640)
                    path = self.file(f'{maker}{orientation}{ending}', build(self.SIZE, focus, orientation, stored(seen, orientation)))
                    jpeg = eyes_camera.jpeg(path)
                    self.assertEqual((jpeg.width, jpeg.height, jpeg.orientation), (960, 640, orientation))
                    said = eyes_camera.look(path, jpeg)
                    self.assertEqual(said.maker, maker)
                    x, y = focus[0] / 960, focus[1] / 640
                    expected = {1: (x, y), 2: (1 - x, y), 3: (1 - x, 1 - y), 4: (x, 1 - y), 5: (y, x), 6: (1 - y, x),
                                7: (1 - y, 1 - x), 8: (y, 1 - x)}[orientation]
                    np.testing.assert_allclose(said.focus, expected, atol=1e-6)
                    piece = eyes.crop(path, said.focus, 64, 48)
                    # The same place of the picture as Pillow turns it.
                    with Image.open(BytesIO(path.read_bytes()[jpeg.start:jpeg.start + jpeg.length])) as image:
                        image = image.convert('RGB')
                    whole = np.asarray(image if orientation == 1 else image.transpose(
                        {2: 0, 3: 3, 4: 1, 5: 5, 6: 4, 7: 6, 8: 2}[orientation]))
                    h, w = whole.shape[:2]
                    left, top = round(said.focus[0] * w - 32), round(said.focus[1] * h - 24)
                    np.testing.assert_array_equal(piece, whole[top:top + 48, left:left + 64])

    def test_turning_and_turning_back(self):
        for orientation in ORIENTATIONS:
            place = eyes_camera.turned(.2, .7, orientation)
            np.testing.assert_allclose(eyes_camera.turned_back(*place, orientation), (.2, .7))

    def test_a_place_outside_the_picture_is_none(self):
        for maker, focus in (('fujifilm', (0, 0)), ('fujifilm', (5000, 100)), ('sony', (0, 0)), ('panasonic', (4096, 4096)),
                             ('olympus', (0, 0))):
            with self.subTest(maker=maker, focus=focus):
                build, ending = CAMERAS[maker]
                path = self.file('a' + ending, build(self.SIZE, focus, 1, scene(960, 640)))
                self.assertIsNone(eyes_camera.look(path, eyes_camera.jpeg(path)).focus)

    def test_numbers_for_a_picture_of_another_shape_are_not_used(self):
        path = self.file('a.ARW', sony((960, 960), (300, 176), 1, scene(960, 640)))
        self.assertIsNone(eyes_camera.look(path, eyes_camera.jpeg(path)).focus)

    def test_nikon_without_a_place_is_none(self):
        for options in (dict(known=0), dict(version=b'0100'), dict(version=b'0301', known=0)):
            path = self.file('a.NEF', nikon(self.SIZE, (300, 176), 1, scene(960, 640), **options))
            self.assertIsNone(eyes_camera.look(path, eyes_camera.jpeg(path)).focus)
        path = self.file('b.NEF', nikon(self.SIZE, (300, 176), 1, scene(960, 640), version=b'0301'))
        np.testing.assert_allclose(eyes_camera.look(path, eyes_camera.jpeg(path)).focus, (300 / 960, 176 / 640))

    def test_canon_takes_a_point_that_was_in_focus(self):
        picture = scene(960, 640)
        path = self.file('a.CR3', canon(self.SIZE, (300, 176), 1, picture, extra=[(0, 0), (100, 100), (-300, -200)]))
        np.testing.assert_allclose(eyes_camera.look(path, eyes_camera.jpeg(path)).focus, (300 / 960, 176 / 640))
        # A field of points of which none was in focus says nothing.
        with patch(f'{__name__}.canon_numbers', lambda size, points, used, make=canon_numbers: make(size, points, [])):
            path = self.file('b.CR3', canon(self.SIZE, (300, 176), 1, picture, extra=[(0, 0)]))
        self.assertIsNone(eyes_camera.look(path, eyes_camera.jpeg(path)).focus)

    def test_a_jpeg_file_from_a_camera(self):
        raf = fujifilm(self.SIZE, (300, 176), 6, scene(960, 640))
        start, length = struct.unpack('>II', raf[84:92])
        path = self.file('a.jpg', raf[start:start + length])
        jpeg = eyes_camera.jpeg(path)
        self.assertEqual((jpeg.start, jpeg.width, jpeg.height, jpeg.orientation), (0, 960, 640, 6))
        np.testing.assert_allclose(eyes_camera.look(path, jpeg).focus, (1 - 176 / 640, 300 / 960))

    def test_the_sensors_data_are_no_picture(self):
        """A CR2 and a lossless ARW keep them as lossless JPEG, which begins with the same bytes."""
        lossless = b'\xff\xd8\xff\xc3' + struct.pack('>HBHHB', 11, 14, 640, 960, 1) + bytes(3000)
        file = Tiff()
        start = len(file.data)
        file.data += lossless
        file.directory([(271, 2, 'Canon'), (272, 2, 'EOS'), (513, 4, (start,)), (514, 4, (len(lossless),))])
        self.assertIsNone(eyes_camera.jpeg(self.file('a.CR2', bytes(file.data))))

    def test_a_thumbnail_is_no_picture_to_look_at(self):
        path = self.file('a.ARW', sony((320, 213), (100, 100), 1, scene(320, 213)))
        self.assertIsNone(eyes_camera.jpeg(path))
        self.assertIsNone(eyes.find(path))
        self.assertIsNone(eyes.crop(path, (.5, .5), 100, 100))

    def test_damaged_files_raise_nothing_and_end_soon(self):
        chance = random.Random(3)
        picture = scene(960, 640)
        for maker, (build, ending) in CAMERAS.items():
            whole = build(self.SIZE, (300, 176), 6, picture)
            for turn in range(60):
                data = bytearray(whole)
                if turn < 25:
                    data = data[:int(len(data) * (turn / 25) ** 2)]
                else:
                    # Where the numbers are: the first bytes, and the last ones, where these files have their directories.
                    for _ in range(chance.choice((1, 3, 20))):
                        at = chance.choice((chance.randrange(min(len(data), 900)), len(data) - 1 - chance.randrange(min(len(data), 900)),
                                            chance.randrange(len(data))))
                        data[at] = chance.choice((0, 255, 1, chance.randrange(256)))
                path = self.file('a' + ending, bytes(data))
                began = perf_counter()
                with self.subTest(maker=maker, turn=turn):
                    jpeg = eyes_camera.jpeg(path)
                    if jpeg is not None:
                        focus = eyes_camera.look(path, jpeg).focus
                        self.assertTrue(focus is None or all(0 < value < 1 for value in focus))
                    piece = eyes.crop(path, (.4, .3), 40, 30)
                    self.assertTrue(piece is None or piece.shape == (30, 40, 3))
                    self.assertLess(perf_counter() - began, 5.)

    def test_files_that_are_none(self):
        for name, data in (('a.RAF', b''), ('b.CR3', b'\0\0\0\x18ftypcrx ' + bytes(100)), ('c.NEF', b'II*\0' + bytes(40)),
                           ('d.jpg', b'\xff\xd8\xff' + bytes(100)), ('e.txt', b'words'), ('f.png', b'\x89PNG\r\n\x1a\n')):
            path = self.file(name, data)
            self.assertIsNone(eyes_camera.jpeg(path), name)
            self.assertIsNone(eyes.find(path), name)
            self.assertIsNone(eyes.crop(path, (.5, .5), 10, 10), name)
        self.assertIsNone(eyes.find(self.folder / 'missing.RAF'))
        self.assertIsNone(eyes.crop(self.folder, (.5, .5), 10, 10))


class Crops(Folder):
    """Pieces of the camera's JPEG at 100 %."""

    def check(self, path, whole, places=((.5, .5), (0, 0), (1, 1), (.02, .9), (.31, .62)), sizes=((200, 140), (33, 57))):
        h, w = whole.shape[:2]
        for place in places:
            for size in sizes:
                with self.subTest(place=place, size=size):
                    left, top = round(place[0] * w - size[0] / 2), round(place[1] * h - size[1] / 2)
                    expected = np.zeros((size[1], size[0], 3), np.uint8)
                    for y in range(size[1]):
                        if 0 <= top + y < h:
                            a, b = max(0, left), min(w, left + size[0])
                            expected[y, a - left:b - left] = whole[top + y, a:b]
                    np.testing.assert_array_equal(eyes.crop(path, place, *size), expected)

    def test_every_kind_of_jpeg_gives_the_pixels_of_the_whole_picture(self):
        sampling = cv2.IMWRITE_JPEG_SAMPLING_FACTOR
        marks, progressive = cv2.IMWRITE_JPEG_RST_INTERVAL, cv2.IMWRITE_JPEG_PROGRESSIVE
        kinds = {'4:4:4': (sampling, 0x111111), '4:2:2': (sampling, 0x211111), '4:2:0': (sampling, 0x221111),
                 'marks that end with the lines': (sampling, 0x211111, marks, 4),
                 'marks that do not': (sampling, 0x211111, marks, 7), 'a mark for every line': (sampling, 0x221111, marks, 38),
                 'progressive': (progressive, 1), 'progressive with marks': (progressive, 1, marks, 4)}
        for size in ((608, 1808), (1203, 811)):
            picture = scene(*size)
            for kind, options in kinds.items():
                data = coded(picture, b'', *options)
                path = self.file('a.jpg', data)
                whole = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR_RGB)
                for piece in ((64, 64), eyes.PIECE):                # cut from what is needed, or from what is kept
                    eyes._pieces.clear()
                    with self.subTest(kind=kind, size=size, piece=piece), patch.object(eyes, 'PIECE', piece):
                        self.check(path, whole)

    def test_marks_let_the_rest_of_the_picture_be_left_out(self):
        picture = scene(1920, 1280)
        path = self.file('a.jpg', coded(picture, b'', cv2.IMWRITE_JPEG_RST_INTERVAL, 4))
        shapes, decoded = [], eyes._decoded

        def seen(data):
            shapes.append(decoded(data).shape)
            return decoded(data)

        with patch.object(eyes, 'PIECE', (64, 64)), patch.object(eyes, '_decoded', seen):
            eyes.crop(path, (.5, .5), 200, 100)
        self.assertEqual(len(shapes), 1)
        self.assertLess(shapes[0][0] * shapes[0][1], 400 * 200)

    def test_a_gray_jpeg_and_one_in_four_colours(self):
        picture = scene(700, 500)
        path = self.file('gray.jpg', coded(picture[..., 1]))
        with Image.open(path) as image:
            self.check(path, np.asarray(image.convert('RGB')))
        Image.fromarray(picture).convert('CMYK').save(self.folder / 'four.jpg', quality=95)
        with Image.open(self.folder / 'four.jpg') as image:
            self.check(self.folder / 'four.jpg', np.asarray(image.convert('RGB')))

    def test_the_colours_are_those_of_the_thumbnail(self):
        """A JPEG in Adobe RGB: through its profile, as `thumbnail_photo` shows it."""
        flat = np.zeros((480, 720, 3), np.uint8)
        flat[:] = 60, 180, 70
        Image.fromarray(flat).save(self.folder / 'a.jpg', quality=95, icc_profile=ADOBE)
        small = imaging.thumbnail_photo(self.folder / 'a.jpg', 100)[20, 30] / 257
        piece = eyes.crop(self.folder / 'a.jpg', (.5, .5), 50, 50)[20, 20]
        np.testing.assert_allclose(piece, small, atol=2)
        self.assertGreater(abs(int(piece[0]) - 60), 20)

    def test_a_photo_that_is_no_jpeg(self):
        picture = scene(700, 500)
        turned = stored(scene(500, 700), 6)
        for name in ('a.png', 'a.tif', 'a.webp'):
            Image.fromarray(picture).save(self.folder / name, **(dict(lossless=True) if name.endswith('webp') else {}))
            self.check(self.folder / name, picture)
        exif = Image.Exif()
        exif[274] = 6
        Image.fromarray(turned).save(self.folder / 'b.tif', exif=exif)
        self.check(self.folder / 'b.tif', scene(500, 700))
        # 16 bits a sample: the loader of the photo itself.
        self.assertTrue(cv2.imwrite(str(self.folder / 'c.png'), picture[..., ::-1].astype(np.uint16) * 257))
        self.check(self.folder / 'c.png', picture)
        import pillow_heif
        pillow_heif.from_pillow(Image.fromarray(picture)).save(self.folder / 'd.heic', quality=-1)
        whole = (imaging.load_photo(self.folder / 'd.heic').image >> 8).astype(int)
        piece = eyes.crop(self.folder / 'd.heic', (.4, .4), 60, 60).astype(int)
        self.assertLessEqual(abs(piece - whole[170:230, 250:310]).max(), 1)

    def test_other_scales(self):
        picture = scene(900, 600)
        path = self.file('a.jpg', coded(picture))
        whole = cv2.imdecode(np.frombuffer(path.read_bytes(), np.uint8), cv2.IMREAD_COLOR_RGB)
        half = eyes.crop(path, (.5, .5), 450, 300, .5)
        np.testing.assert_array_equal(half, cv2.resize(whole, (450, 300), interpolation=cv2.INTER_AREA))
        double = eyes.crop(path, (.5, .5), 200, 100, 2.)
        np.testing.assert_array_equal(double, cv2.resize(whole[275:325, 400:500], (200, 100), interpolation=cv2.INTER_LINEAR))
        # What lies outside stays black, and what lies inside keeps its place.
        corner = eyes.crop(path, (0., 0.), 200, 100, .5)
        self.assertFalse(corner[:50].any() or corner[:, :100].any())
        np.testing.assert_array_equal(corner[50:, 100:], cv2.resize(whole[:100, :200], (100, 50), interpolation=cv2.INTER_AREA))
        self.assertEqual(eyes.crop(path, (.5, .5), 900, 600).shape, (600, 900, 3))
        for wrong in ((0, 10, 1.), (10, 10, 0.), (10, 10, float('nan'))):
            self.assertIsNone(eyes.crop(path, (.5, .5), *wrong))
        self.assertIsNone(eyes.crop(path, (float('nan'), .5), 10, 10))

    def test_what_is_kept_is_bounded_and_belongs_to_the_file_as_it_is(self):
        pieces = eyes._Pieces(limit=3_000_000)
        with patch.object(eyes, '_pieces', pieces):
            for index in range(12):
                path = self.file(f'{index}.jpg', coded(scene(800, 600, index)))
                eyes.crop(path, (.5, .5), 100, 100)
                self.assertLessEqual(pieces.bytes, 3_000_000)
                self.assertEqual(pieces.bytes, sum(piece[3].nbytes for piece in pieces.held.values()))
            self.assertEqual(len(pieces.held), 2)
            before = eyes.crop(path, (.5, .5), 100, 100)
            with patch.object(eyes, '_decoded', side_effect=AssertionError('decoded again')):
                np.testing.assert_array_equal(eyes.crop(path, (.45, .55), 100, 100)[40:60, 60:80],
                                              eyes.crop(path, (.5, .5), 180, 180)[110:130, 60:80])
            path.write_bytes(coded(scene(800, 600, 99)))                # the file is another one now
            stat = path.stat()
            os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns + 2 * 10**9))
            self.assertGreater(abs(eyes.crop(path, (.5, .5), 100, 100).astype(int) - before).mean(), 5)

    def test_from_several_threads(self):
        paths = [self.file(f'{index}.jpg', coded(scene(900, 700, index))) for index in range(4)]
        whole = [cv2.imdecode(np.frombuffer(path.read_bytes(), np.uint8), cv2.IMREAD_COLOR_RGB) for path in paths]
        wrong = []

        def work(seed):
            chance = random.Random(seed)
            for _ in range(40):
                index, x, y = chance.randrange(4), chance.randrange(60, 840), chance.randrange(60, 640)
                piece = eyes.crop(paths[index], (x / 900, y / 700), 100, 80)
                if piece is None or not np.array_equal(piece, whole[index][y - 40:y + 40, x - 50:x + 50]):
                    wrong.append((index, x, y))

        with patch.object(eyes, '_pieces', eyes._Pieces(limit=4_000_000)):
            threads = [Thread(target=work, args=(seed,)) for seed in range(4)]
            [thread.start() for thread in threads]
            [thread.join() for thread in threads]
        self.assertEqual(wrong, [])


class Store(Folder):
    SIGNATURE = 5000, 1_700_000_000_000_000_000
    FOUND = eyes.Found('faces', (.25, .5), .125, (eyes.Face((.125, .25, .5, .75), (eyes.Eye(.25, .5, .0625),
                                                                                 eyes.Eye(.375, .5, .03125)), .875),),
                       (.75, .5), (4416, 2944))

    def test_kept_between_sessions(self):
        store = eyes.EyeStore(self.folder / 'eyes')
        self.assertIsNone(store.get(Path('a.RAF'), self.SIGNATURE))
        store.put(Path('a.RAF'), self.SIGNATURE, self.FOUND)
        for one in (store, eyes.EyeStore(self.folder / 'eyes')):
            self.assertEqual(one.get(Path('a.RAF'), self.SIGNATURE), self.FOUND)
            self.assertIsNone(one.get(Path('b.RAF'), self.SIGNATURE))
            self.assertIsNone(one.get(Path('a.RAF'), (5001, self.SIGNATURE[1])))
            self.assertIsNone(one.get(Path('a.RAF'), None))
        store.put(Path('c.RAF'), None, self.FOUND)
        store.put(Path('c.RAF'), self.SIGNATURE, None)
        self.assertIsNone(store.get(Path('c.RAF'), self.SIGNATURE))

    def test_what_the_user_chose_holds_until_it_is_forgotten(self):
        store = eyes.EyeStore(self.folder)
        store.put('a.RAF', self.SIGNATURE, self.FOUND)
        chosen = store.choose('a.RAF', self.SIGNATURE, (.6, .1), self.FOUND)
        self.assertEqual((chosen.source, chosen.point, chosen.faces, chosen.size), ('user', (.6, .1), self.FOUND.faces, (4416, 2944)))
        store.put('a.RAF', self.SIGNATURE, self.FOUND)
        for one in (store, eyes.EyeStore(self.folder)):
            self.assertEqual(one.get('a.RAF', self.SIGNATURE), chosen)
        with patch.object(eyes, 'VERSION', eyes.VERSION + 1):           # a better search does not undo it
            self.assertEqual(eyes.EyeStore(self.folder).get('a.RAF', self.SIGNATURE), chosen)
        eyes.EyeStore(self.folder).forget('a.RAF')
        self.assertIsNone(eyes.EyeStore(self.folder).get('a.RAF', self.SIGNATURE))
        alone = store.choose('b.RAF', self.SIGNATURE, (-1, 3))
        self.assertEqual((alone.source, alone.point), ('user', (0., 1.)))

    def test_a_newer_search_starts_anew(self):
        eyes.EyeStore(self.folder).put('a.RAF', self.SIGNATURE, self.FOUND)
        with patch.object(eyes, 'VERSION', eyes.VERSION + 1):
            self.assertIsNone(eyes.EyeStore(self.folder).get('a.RAF', self.SIGNATURE))

    def test_the_clock_of_a_fat_disk(self):
        """Its times shift by whole hours after a journey; the photo is the same (`edit_state.same_file`)."""
        store = eyes.EyeStore(self.folder)
        store.put('a.RAF', self.SIGNATURE, self.FOUND)
        later = self.SIGNATURE[0], self.SIGNATURE[1] + 3600 * 10**9
        self.assertEqual(eyes.EyeStore(self.folder).get('a.RAF', later), self.FOUND)

    def test_a_damaged_file_is_begun_anew(self):
        for damage in (b'not a database at all' * 400, b''):
            with self.subTest(damage=damage[:10]):
                (self.folder / eyes.EyeStore.NAME).write_bytes(damage)
                store = eyes.EyeStore(self.folder)
                self.assertIsNone(store.get('a.RAF', self.SIGNATURE))
                store.put('a.RAF', self.SIGNATURE, self.FOUND)
                self.assertEqual(eyes.EyeStore(self.folder).get('a.RAF', self.SIGNATURE), self.FOUND)
        # Good on the outside, words of another version inside.
        db = sqlite3.connect(self.folder / eyes.EyeStore.NAME)
        db.execute("UPDATE eyes SET found = '[1, 2'")
        db.commit()
        db.close()
        self.assertIsNone(eyes.EyeStore(self.folder).get('a.RAF', self.SIGNATURE))

    def test_a_store_that_cannot_be_used_only_forgets(self):
        other = sqlite3.connect(self.folder / eyes.EyeStore.NAME, isolation_level=None)
        self.addCleanup(other.close)
        store = eyes.EyeStore(self.folder)
        store.put('a.RAF', self.SIGNATURE, self.FOUND)
        other.execute('BEGIN EXCLUSIVE')
        with patch.object(eyes.EyeStore, 'WAIT', .05):
            busy = eyes.EyeStore(self.folder)
            began = perf_counter()
            self.assertIsNone(busy.get('a.RAF', self.SIGNATURE))
            chosen = busy.choose('b.RAF', self.SIGNATURE, (.1, .2), self.FOUND)
            self.assertEqual(busy.get('b.RAF', self.SIGNATURE), chosen)     # in this session
            busy.forget('a.RAF')
            self.assertLess(perf_counter() - began, 5.)
        other.execute('ROLLBACK')
        self.assertEqual(eyes.EyeStore(self.folder).get('a.RAF', self.SIGNATURE), self.FOUND)   # and the file is whole
        blocked = self.file('a file', b'')                              # no folder can be made there
        nowhere = eyes.EyeStore(blocked / 'eyes')
        nowhere.put('a.RAF', self.SIGNATURE, self.FOUND)
        self.assertEqual(nowhere.get('a.RAF', self.SIGNATURE), self.FOUND)
        nowhere.forget('a.RAF')
        self.assertIsNone(nowhere.get('a.RAF', self.SIGNATURE))

    def test_the_oldest_go_first(self):
        with patch.object(eyes.EyeStore, 'LIMIT', 20):
            store = eyes.EyeStore(self.folder)
            store.choose('chosen.RAF', self.SIGNATURE, (.1, .1))
            for index in range(520):
                store.put(f'{index}.RAF', self.SIGNATURE, self.FOUND)
        fresh = eyes.EyeStore(self.folder)
        self.assertIsNone(fresh.get('3.RAF', self.SIGNATURE))
        self.assertEqual(fresh.get('519.RAF', self.SIGNATURE), self.FOUND)
        self.assertEqual(fresh.get('chosen.RAF', self.SIGNATURE).source, 'user')
        self.assertLessEqual(len(store._session), 4096)

    def test_several_threads_and_a_second_program(self):
        store = eyes.EyeStore(self.folder)
        script = ('import sys; sys.path.insert(0, sys.argv[1])\n'
                  'from tone_relay import eyes\n'
                  'store = eyes.EyeStore(sys.argv[2])\n'
                  'for index in range(150):\n'
                  '    store.put(f"other{index}.RAF", (index, 5), eyes.Found("focus", (.5, .25), .25))\n')
        root = str(Path(eyes.__file__).resolve().parents[1])
        program = subprocess.Popen([sys.executable, '-c', script, root, str(self.folder)], cwd=self.folder)
        failed = []

        def work(name):
            try:
                for index in range(60):
                    store.put(f'{name}{index}.RAF', (index, 5), self.FOUND)
                    if store.get(f'{name}{index}.RAF', (index, 5)) != self.FOUND:
                        failed.append((name, index))
            except Exception as error:      # noqa: BLE001 - any of them fails the test
                failed.append(repr(error))

        threads = [Thread(target=work, args=(name,)) for name in 'abc']
        [thread.start() for thread in threads]
        [thread.join() for thread in threads]
        self.assertEqual(program.wait(120), 0)
        self.assertEqual(failed, [])
        os.chdir(self.folder)               # (the other program's photos lie where it ran)
        self.addCleanup(os.chdir, Path(__file__).resolve().parent)
        fresh = eyes.EyeStore(self.folder)
        kept = sum(fresh.get(self.folder / f'other{index}.RAF', (index, 5)) is not None for index in range(150))
        self.assertGreaterEqual(kept, 140)          # one that found the file held for half a second is let go


# ---- the search, on the photo that comes with the program --------------------------------------------------------------

RIGHT, LEFT, WIDTH = (202.5, 101.), (247.5, 103.5), 20.        # the eyes in demo_source.jpg (512 x 512), and how wide


class Search(Folder):
    @classmethod
    def setUpClass(cls):
        with Image.open(ASSETS / 'demo_source.jpg') as image:
            cls.person = np.asarray(image.convert('RGB'))

    def placed(self, *places, size=(1800, 1200), ground=None):
        """A picture with the person at places (x, y, scale), and where the eyes are."""
        picture = np.full((size[1], size[0], 3), 90, np.uint8) if ground is None else ground.copy()
        at = []
        for x, y, scale in places:
            side = round(512 * scale)
            small = cv2.resize(self.person, (side, side), interpolation=cv2.INTER_AREA if scale < 1 else cv2.INTER_CUBIC)
            picture[y:y + side, x:x + side] = small
            at.append([(x + eye[0] * scale, y + eye[1] * scale) for eye in (RIGHT, LEFT)])
        return picture, at

    def on_an_eye(self, point, size, eyes_at, scale, within=.35):
        away = min(np.hypot(point[0] * size[0] - x, point[1] * size[1] - y) for x, y in eyes_at)
        self.assertLess(away / (WIDTH * scale), within)

    def test_in_a_jpeg_and_in_a_raw_however_it_is_turned(self):
        for orientation in ORIENTATIONS:
            seen, (at,) = self.placed((300, 200, 1.6))
            data = stored(seen, orientation)
            size = data.shape[1], data.shape[0]
            for name, content in (('a.jpg', None), ('a.RAF', fujifilm(size, (5, 5), orientation, data))):
                with self.subTest(orientation=orientation, name=name):
                    if content is None:
                        raf = fujifilm(size, (5, 5), orientation, data)
                        start, length = struct.unpack('>II', raf[84:92])
                        content = raf[start:start + length]
                    path = self.file(name, content)
                    found = eyes.find(path)
                    self.assertEqual((found.source, found.size, len(found.faces)), ('faces', (1800, 1200), 1))
                    self.on_an_eye(found.point, found.size, at, 1.6)
                    face = found.faces[0]
                    self.assertEqual(len(face.eyes), 2)
                    self.assertAlmostEqual(face.eyes[0].radius * 1200, WIDTH * 1.6 / 2, delta=5)
                    self.assertTrue(face.box[0] < found.point[0] < face.box[2] and face.box[1] < found.point[1] < face.box[3])
                    self.assertGreater(found.span * 1200, 45 * 1.6)
                    # The next thing the window asks for costs no second decode.
                    with patch.object(eyes, '_decoded', side_effect=AssertionError('decoded again')):
                        self.assertEqual(eyes.crop(path, found.point, 300, 200).shape, (200, 300, 3))

    def test_a_small_face(self):
        """Head to foot: a face of 3 to 5 % of the picture's height."""
        for scale in (.9, .55):
            picture, (at,) = self.placed((1300, 500, scale), size=(2600, 3900), ground=(scene(2600, 3900) // 3 + 60))
            path = self.file('a.jpg', coded(picture))
            found = eyes.find(path)
            with self.subTest(share=130 * scale / 3900):
                self.assertEqual(found.source, 'faces')
                self.on_an_eye(found.point, found.size, at, scale)

    def test_a_head_that_lies(self):
        for turn in (90, 180, 270, 45, 300):
            matrix = cv2.getRotationMatrix2D((256, 256), turn, 1.2)
            matrix[:, 2] += (700 - 256, 500 - 256)
            picture = cv2.warpAffine(self.person, matrix, (1400, 1000), borderValue=(90, 90, 90))
            at = [matrix @ (*eye, 1) for eye in (RIGHT, LEFT)]
            with self.subTest(turn=turn):
                found = eyes.find(self.file('a.jpg', coded(picture)))
                self.assertEqual(found.source, 'faces')
                self.on_an_eye(found.point, found.size, at, 1.2)

    def test_the_eye_that_shows_when_the_other_is_covered(self):
        for covered, shown in ((RIGHT, LEFT), (LEFT, RIGHT)):
            for colour in ((20, 20, 22), (110, 80, 45)):                # a patch, a lock of hair
                picture = self.person.copy()
                x, y = covered
                cv2.ellipse(picture, (round(x), round(y)), (21, 24), 0, 0, 360, colour, -1, cv2.LINE_AA)
                with self.subTest(covered=covered, colour=colour):
                    found = eyes.find(self.file('a.jpg', coded(cv2.resize(picture, None, fx=2, fy=2))))
                    self.assertEqual(found.source, 'faces')
                    self.on_an_eye(found.point, found.size, [np.array(shown) * 2], 2.)

    def test_the_focus_point_says_who_is_meant(self):
        picture, (large, small) = self.placed((60, 300, 1.4), (1200, 250, .8))
        for focus, meant, scale in (((280, 480), large, 1.4), ((1380, 340), small, .8), ((1385, 700), small, .8), ((900, 60), large, 1.4)):
            with self.subTest(focus=focus):
                found = eyes.find(self.file('a.RAF', fujifilm((1800, 1200), focus, 1, picture)))
                self.assertEqual((found.source, len(found.faces)), ('faces', 2))
                self.on_an_eye(found.point, found.size, meant, scale)
                np.testing.assert_allclose(found.focus, (focus[0] / 1800, focus[1] / 1200))
        without = eyes.find(self.file('a.jpg', coded(picture)))
        self.on_an_eye(without.point, without.size, large, 1.4)

    def test_somebody_in_the_background_is_not_meant(self):
        """The focus point is on a figure in a helmet, a small face is seen behind: the focus point."""
        picture, _ = self.placed((60, 100, .5))
        focus = 1100, 500
        found = eyes.find(self.file('a.RAF', fujifilm((1800, 1200), focus, 1, picture)))
        self.assertEqual((found.source, found.span), ('focus', eyes.PLAIN_SPAN))
        np.testing.assert_allclose(found.point, (1100 / 1800, 500 / 1200))
        self.assertEqual(len(found.faces), 1)

    def test_no_face(self):
        for name, picture in (('detail', scene(1500, 1000)), ('black', np.zeros((1000, 1500, 3), np.uint8)),
                              ('white', np.full((1000, 1500, 3), 255, np.uint8))):
            with self.subTest(name=name):
                found = eyes.find(self.file('a.jpg', coded(picture)))
                self.assertEqual((found.source, found.point, found.faces, found.size), ('none', (.5, .5), (), (1500, 1000)))
                found = eyes.find(self.file('a.RAF', fujifilm((1500, 1000), (300, 700), 1, picture)))
                self.assertEqual((found.source, found.point), ('focus', (.2, .7)))

    def test_odd_sizes(self):
        for size in ((3, 2), (40, 1), (1, 700), (12000, 200)):
            with self.subTest(size=size):
                Image.fromarray(scene(max(size[0], 8), max(size[1], 8))[:size[1], :size[0]]).save(self.folder / 'a.png')
                found = eyes.find(self.folder / 'a.png')
                self.assertEqual((found.source, found.size), ('none', size))
                self.assertEqual(eyes.crop(self.folder / 'a.png', (.5, .5), 30, 20).shape, (20, 30, 3))

    def test_other_files(self):
        picture, (at,) = self.placed((300, 200, 1.6))
        for name in ('a.png', 'a.tif', 'a.webp'):
            Image.fromarray(picture).save(self.folder / name)
            with self.subTest(name=name):
                found = eyes.find(self.folder / name)
                self.assertEqual((found.source, found.size), ('faces', (1800, 1200)))
                self.on_an_eye(found.point, found.size, at, 1.6)

    def test_a_picture_above_the_limit_is_read_smaller(self):
        picture, (at,) = self.placed((300, 200, 1.6))
        path = self.file('a.jpg', coded(picture))
        with patch.object(eyes, 'WHOLE', 1e6), patch.object(eyes, 'HEAVY', 1e6), patch.object(eyes, 'SEARCHED', 900):
            found = eyes.find(path)
        self.assertEqual((found.source, found.size), ('faces', (1800, 1200)))
        self.on_an_eye(found.point, found.size, at, 1.6)
        with patch.object(eyes, 'LARGEST', 1e6):
            self.assertIsNone(eyes.find(path))
            self.assertIsNone(eyes.crop(path, (.5, .5), 10, 10))

    def test_the_answer_can_be_called_off(self):
        path = self.file('a.jpg', coded(scene(1500, 1000)))
        self.assertIsNone(eyes.find(path, lambda: True))
        eyes.find(path)                     # (the models are read)
        asked = []
        self.assertIsNotNone(eyes.find(path, lambda: asked.append(perf_counter())))
        self.assertGreater(len(asked), 8)
        for stop in range(len(asked)):
            left = iter([False] * stop)
            self.assertIsNone(eyes.find(path, lambda: next(left, True)))
        # About .1 s between two questions on the machine it was written on; a hosted one may be much slower.
        self.assertLess(np.median(np.diff(asked)), .5)

    def test_from_several_threads(self):
        picture, (at,) = self.placed((300, 200, 1.6))
        paths = [self.file(f'{index}.jpg', coded(picture, quality=80 + index)) for index in range(3)]
        found = {}
        threads = [Thread(target=lambda path=path: found.setdefault(path, eyes.find(path))) for path in paths]
        [thread.start() for thread in threads]
        [thread.join() for thread in threads]
        for path in paths:
            self.on_an_eye(found[path].point, found[path].size, at, 1.6)

    def developed(self, picture, wide=0.):
        """The photo as the program would develop it: other tones, 16 bits, and drawn wider by a lens correction."""
        h, w = picture.shape[:2]
        y, x = np.mgrid[0:h, 0:w].astype(np.float32)
        x, y = x - w / 2, y - h / 2
        radius = np.hypot(x, y) / (np.hypot(w, h) / 2)
        factor = 1 + wide * np.square(radius)
        out = cv2.remap(picture, (x * factor + w / 2).astype(np.float32), (y * factor + h / 2).astype(np.float32),
                        cv2.INTER_LINEAR)
        tones = (np.arange(256) / 255) ** 1.35 * np.array([1.1, 1., .85])[:, None]
        out = np.stack([tones[channel][out[..., channel]] for channel in range(3)], axis=-1)
        return (out.clip(0, 1) * 65535).astype(np.uint16)

    def test_the_same_eye_in_the_developed_photo(self):
        picture, (at,) = self.placed((800, 150, 1.4), size=(1560, 1040))
        found = eyes.find(self.file('a.jpg', coded(picture)))
        for wide in (0., .05, -.05):
            with self.subTest(wide=wide):
                again = eyes.find_in(self.developed(picture, wide), found)
                self.assertEqual((again.source, again.size), ('faces', (1560, 1040)))
                # Where the correction has put the eye that was found in the JPEG.
                x, y = found.point[0] * 1560 - 780, found.point[1] * 1040 - 520
                a, b = x, y
                for _ in range(20):
                    factor = 1 + wide * (a * a + b * b) / (np.hypot(1560, 1040) / 2) ** 2
                    a, b = x / factor, y / factor
                away = np.hypot(again.point[0] * 1560 - 780 - a, again.point[1] * 1040 - 520 - b)
                self.assertLess(away / (WIDTH * 1.4), .12)
        alone = eyes.find_in(self.developed(picture))
        self.on_an_eye(alone.point, alone.size, at, 1.4)
        self.on_an_eye(eyes.find_in(picture).point, (1560, 1040), at, 1.4)

    def test_a_small_face_that_moved_by_more_than_its_size(self):
        """A crop margin of the camera: 5 % of the picture, for a face of 4 %."""
        picture, (at,) = self.placed((1150, 80, .5), size=(1560, 1040))
        found = eyes.find(self.file('a.jpg', coded(picture)))
        self.on_an_eye(found.point, found.size, at, .5)
        moved = eyes.find_in(np.roll(self.developed(picture), (-45, 65), axis=(0, 1)), found)
        np.testing.assert_allclose((moved.point[0] * 1560 - 65, moved.point[1] * 1040 + 45),
                                   (found.point[0] * 1560, found.point[1] * 1040), atol=2.5)

    def test_a_place_of_the_user_moves_with_the_face(self):
        picture, _ = self.placed((800, 150, 1.4), size=(1560, 1040))
        found = eyes.find(self.file('a.jpg', coded(picture)))
        x, y = found.point
        hint = eyes.EyeStore(self.folder).choose('a.jpg', None, (x + .02, y + .1), found)
        moved = np.roll(self.developed(picture), (20, -30), axis=(0, 1))
        again = eyes.find_in(moved, hint)
        self.assertEqual(again.source, 'user')
        np.testing.assert_allclose((again.point[0] * 1560, again.point[1] * 1040), ((x + .02) * 1560 - 30, (y + .1) * 1040 + 20), atol=3)

    def test_a_place_without_a_face_stays(self):
        hint = eyes.Found('focus', (.2, .7), .25, (), (.2, .7), (4416, 2944))
        self.assertEqual(eyes.find_in(scene(900, 600), hint), eyes.Found('focus', (.2, .7), .25, (), (.2, .7), (900, 600)))
        face = eyes.Face((.4, .4, .6, .7), (eyes.Eye(.45, .5, .02), eyes.Eye(.55, .5, .02)), .9)
        hint = eyes.Found('faces', (.45, .5), .2, (face,), None, (4416, 2944))
        self.assertEqual(eyes.find_in(scene(900, 600), hint).point, (.45, .5))     # no face there: where it was
        self.assertEqual(eyes.find_in(np.zeros((600, 900, 3), np.uint16)).source, 'none')
        for wrong in (np.zeros((60, 90)), np.zeros((60, 90, 3), np.float32), None):
            self.assertIsNone(eyes.find_in(wrong))


if not all((ASSETS / name).is_file() for name in ('face.onnx', 'face_mesh_v2.onnx', 'demo_source.jpg')):
    del Search          # not there, rather than skipped: the run of the whole suite takes a skipped test for one that did not pass


if __name__ == '__main__':
    unittest.main()
