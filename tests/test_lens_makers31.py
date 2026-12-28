"""3.1 (2026-12-28): the lens corrections in the RAW files of Sony, Nikon Z and Panasonic (`lens_makers`).

The files of the first classes are made here, tag by tag, for lenses whose drawing the test works out itself; what the
numbers of real files mean was measured against the cameras' JPEGs (docs/studio/LENS-CORRECTION-3.1.md), and the last
class measures it again on the files in TR_RAW_LENS (one folder, or several separated as in PATH).
"""
from dataclasses import replace
from io import BytesIO
import os
from pathlib import Path
import random
import struct
import sys
from tempfile import TemporaryDirectory
from time import perf_counter
import tracemalloc
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, patch

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_lateral_ca28 import TO_CAMERA, frame as aberrated, in_camera     # noqa: E402
from test_lens_correction25 import BARREL, KNOTS, LIGHT, raf, scene      # noqa: E402
from tone_relay import lens_makers, lens_profile, raw_clean, raw_denoise, raw_develop     # noqa: E402

SAMPLES = [Path(folder) for folder in os.environ.get('TR_RAW_LENS', '').split(os.pathsep) if folder]
FRAME, PICTURE = (1224, 824), (1200, 800)           # the frame a develop gives, and the camera's picture in it
HALF = float(np.hypot(*PICTURE)) / 2
MODES = 'embedded', 'always', 'vignetting'


# ---- files --------------------------------------------------------------------------------------------------------------

class Tiff:
    """Writes a TIFF: `directory` puts one in the file and gives its place; the last one is the first of the file."""
    LETTERS = {1: 'B', 3: 'H', 4: 'I', 7: 'B', 8: 'h'}

    def __init__(self, magic=b'II*\0'):
        self.order = '<' if magic[:2] == b'II' else '>'
        self.data = bytearray(magic + bytes(4))

    def directory(self, entries):
        written = b''
        for tag, kind, value in sorted(entries):
            if kind == 2:
                value = value.encode() + b'\0'
                count, raw = len(value), value
            elif kind in (5, 10):
                count, raw = len(value), b''.join(struct.pack(self.order + 'ii', *pair) for pair in value)
            else:
                count, raw = len(value), struct.pack(self.order + self.LETTERS[kind] * len(value), *value)
            if len(raw) > 4:
                place = len(self.data)
                self.data += raw + bytes(len(raw) % 2)
                raw = struct.pack(self.order + 'I', place)
            written += struct.pack(self.order + 'HHI', tag, kind, count) + raw.ljust(4, b'\0')
        place = len(self.data)
        self.data += struct.pack(self.order + 'H', len(entries)) + written + bytes(4)
        self.data[4:8] = struct.pack(self.order + 'I', place)
        return place


SONY_PINCUSHION = [0, 20, 80, 190, 340, 540, 800, 1110, 1480, 1900, 2150]       # / 2^14, at the radii 0, .1 ... 1
SONY_BARREL = [0, -30, -120, -270, -470, -690, -900, -1120, -1390, -1630, -1830]


def sony(values=SONY_PINCUSHION, switch=17, model='ILCE-9000', size=PICTURE, make='SONY', lens='FE 20mm F1', more=(), magic=b'II*\0'):
    file = Tiff(magic)
    numbers = [len(values), *values] + [0] * (16 - len(values))
    tags = [(256, 3, (FRAME[0],)), (257, 3, (FRAME[1],)), (0x7037, 8, numbers), (0x7032, 8, [16, *range(0, 16000, 1000)])]
    tags += [(0x7036, 3, (switch,))] if switch is not None else []
    tags += [(0xC620, 4, size)] if size else []
    sensor = file.directory(tags)
    exif = file.directory([(0xA002, 4, (PICTURE[0],)), (0xA003, 4, (PICTURE[1],))] + ([(0xA434, 2, lens)] if lens else []))
    file.directory([(271, 2, make), (272, 2, model), (330, 4, (sensor,)), (34665, 4, (exif,)), *more])
    return bytes(file.data)


NIKON_BENDS = (.0190, -.0123, .0415)                # of the fourth, third and second power of the radius
NIKON_DARK = (.8, 0, -.64, 0, .12, 0, .43, 0)       # of the eighth power down to the first


def crc(data):
    value = 0xFFFF
    for byte in data:
        value ^= byte << 8
        for _ in range(8):
            value = ((value << 1) ^ 0x1021 if value & 0x8000 else value << 1) & 0xFFFF
    return data + struct.pack('<H', value)


def nikon(bends=NIKON_BENDS, scale=.0646, switch=1, dark=NIKON_DARK, dark_switch=1, size=PICTURE, break_sum=False, magic=b'II*\0'):
    def rational(value, under=1 << 20):
        return struct.pack('<ii', round(value * under), under)
    inner = Tiff()
    head = struct.pack('<3I', 0x1599A, 4096, 4)
    bent = b'0100' + bytes((switch, 1, 0, 0)) + head + b''.join(map(rational, bends)) + struct.pack('<4i', 0, 1, 0, 1)
    bent += bytes(4) + rational(scale) + bytes(10)
    lost = b'0100' + bytes((dark_switch, 1, 0, 0)) + struct.pack('<3I', 0x1599A, 4096, 8) + b''.join(map(rational, dark))
    lost += struct.pack('<ii', 1, 1) + bytes(22)
    blocks = [crc(bent), crc(lost)]
    if break_sum:
        blocks = [block[:30] + bytes((block[30] ^ 1,)) + block[31:] for block in blocks]
    inner.directory([(5, 7, blocks[0]), (6, 7, blocks[1])])
    note = Tiff()
    note.directory([(0x45, 3, (12, 12, *size))])
    file = Tiff(magic)
    preview = file.directory([(259, 3, (6,))])
    sensor = file.directory([(256, 4, (FRAME[0],)), (257, 4, (FRAME[1],)),
                             (0xC7D5, 7, b'Nikon\0\x01\x01\0\0' + bytes(inner.data))])
    exif = file.directory([(0xA434, 2, 'NIKKOR Z 24mm f/1'), (37500, 7, b'Nikon\0\x02\x11\0\0' + bytes(note.data))])
    file.directory([(271, 2, 'NIKON CORPORATION'), (272, 2, 'NIKON Z 90'), (330, 4, (preview, sensor)), (34665, 4, (exif,))])
    return bytes(file.data)


PANASONIC_BENDS = 5036, -660, -1108, 200                    # a, b, c and k, each / 32768


def panasonic(bends=PANASONIC_BENDS, on=1, reference=round(HALF), make='Panasonic', break_sum=False):
    def checksum(part):
        value = 0
        for byte in part:
            value = (73 * value + byte) % 0xFFEF
        return value
    a, b, c, k = bends
    numbers = [0, 0, 245, 0, b, k, 432, on - 4096, a, 370, 434, c, reference, 870, 0, 0]
    data = bytearray(struct.pack('<16h', *numbers))
    data[2:4], data[28:30] = struct.pack('<H', checksum(data[4:16])), struct.pack('<H', checksum(data[16:28]))
    if break_sum:
        data[9] ^= 4
    file = Tiff(b'IIU\0')
    exif = file.directory([(0xA434, 2, 'LUMIX S 20-60mm')])
    file.directory([(271, 2, make), (272, 2, 'DC-S9000'), (0x119, 7, bytes(data)), (34665, 4, (exif,))])
    return bytes(file.data)


# ---- what these lenses do, worked out apart from the module: radius in the corrected picture -> radius on the sensor ----

def sony_drawn(values, camera=True):
    knots, table = np.arange(len(values)) / (len(values) - 1), 1 + np.array(values) / 16384
    z = 1.
    if camera:
        # as large as leaves the border of the picture inside it: tried in small steps from above
        y = np.linspace(0, PICTURE[1] / 2, 200)
        x = np.linspace(0, PICTURE[0] / 2, 200)
        border = np.r_[np.hypot(PICTURE[0] / 2, y), np.hypot(x, PICTURE[1] / 2)] / HALF
        z = next(z for z in np.arange(1.2, .7, -1e-5) if np.max(z * np.interp(border * max(z, 1), knots, table)) <= 1)
    return lambda r: r * z * np.interp(r * max(z, 1), knots, table)


def nikon_drawn(bends, scale):
    return lambda r: r * (1 + bends[0] * r ** 4 + bends[1] * r ** 3 + bends[2] * r ** 2) / (1 + scale)


def panasonic_drawn(bends):
    a, b, c, k = (value / 32768 for value in bends)
    sensor = np.linspace(0, 1.3, 200001)
    picture = (sensor + a * sensor ** 3 + b * sensor ** 5 + c * sensor ** 7) / (1 + k)
    return lambda r: np.interp(r, picture, sensor)


LENSES = {'sony pincushion': (sony, dict(), sony_drawn(SONY_PINCUSHION)),
          'sony barrel': (sony, dict(values=SONY_BARREL), sony_drawn(SONY_BARREL)),
          'sony fixed lens': (sony, dict(values=[300 + v for v in SONY_BARREL], model='DSC-RX9'),
                              sony_drawn([300 + v for v in SONY_BARREL], camera=False)),
          'nikon pincushion': (nikon, dict(), nikon_drawn(NIKON_BENDS, .0646)),
          'nikon barrel': (nikon, dict(bends=(.0415, .0188, -.1286), scale=-.0316), nikon_drawn((.0415, .0188, -.1286), -.0316)),
          'panasonic': (panasonic, dict(), panasonic_drawn(PANASONIC_BENDS))}


class Files(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)

    def file(self, data, name='a.ARW'):
        path = self.folder / name
        path.write_bytes(data)
        return path

    def nothing(self, data, said='', name='a.ARW'):
        path = self.file(data, name)
        self.assertIsNone(lens_makers.info(path), said)
        for mode in MODES:
            self.assertIsNone(lens_profile.read(path, mode), (said, mode))


class Reading(Files):
    def test_the_points_lie_where_the_file_says(self):
        """Within a tenth of a pixel of a 60-megapixel frame, whichever way the maker writes it."""
        for name, (make, options, drawn) in LENSES.items():
            with self.subTest(name):
                tables = lens_profile.read(self.file(make(**options)))
                self.assertAlmostEqual(tables.reference, HALF, delta=1)
                placed = lens_profile.placed(tables, FRAME, *FRAME)
                smaller = lens_profile.scale(placed, *FRAME)
                self.assertAlmostEqual(smaller, tables.drawn, places=6)
                radii = np.linspace(.02, 1., 400)
                found = radii * lens_profile.source_factor(placed, *FRAME, np.square(radii * tables.reference))
                self.assertLess(np.abs(found - drawn(radii)).max() * 5700, .1)

    def test_what_the_window_is_told(self):
        said = lens_makers.info(self.file(sony()))
        self.assertEqual(said, lens_makers.LensInfo('Sony', 'FE 20mm F1', True, False, ()))
        said = lens_makers.info(self.file(sony(switch=0, lens='----')))
        self.assertEqual(said, lens_makers.LensInfo('Sony', '', True, False, ('distortion',)))
        said = lens_makers.info(self.file(nikon()))
        self.assertEqual(said, lens_makers.LensInfo('Nikon', 'NIKKOR Z 24mm f/1', True, True, ()))
        said = lens_makers.info(self.file(nikon(switch=2, dark_switch=2)))
        self.assertEqual(said.off, ('distortion', 'vignetting'))
        said = lens_makers.info(self.file(nikon(bends=(0, 0, 0), dark_switch=2)))
        self.assertEqual((said.distortion, said.vignetting, said.off), (False, True, ('vignetting',)))
        said = lens_makers.info(self.file(panasonic(on=0)))
        self.assertEqual(said, lens_makers.LensInfo('Panasonic', 'LUMIX S 20-60mm', True, False, ('distortion',)))
        said = lens_makers.info(raf(self.folder))
        self.assertEqual(said, lens_makers.LensInfo('Fujifilm', '', True, True, ()))
        self.assertIsNone(lens_makers.info(raf(self.folder, distortion=None, light=None)))
        self.assertFalse(lens_makers.info(raf(self.folder, distortion=[0.] * 9)).distortion)

    def test_the_cameras_switches_and_the_modes(self):
        def has(data, mode):
            tables = lens_profile.read(self.file(data), mode)
            return tables and (tables.distortion is not None, tables.vignetting is not None)
        self.assertEqual([has(sony(), mode) for mode in MODES], [(True, False), (True, False), None])
        self.assertEqual([has(sony(switch=1), mode) for mode in MODES], [(True, False), (True, False), None])
        self.assertEqual([has(sony(switch=0), mode) for mode in MODES], [None, (True, False), None])
        self.assertEqual([has(panasonic(on=0), mode) for mode in MODES], [None, (True, False), None])
        self.assertEqual([has(nikon(), mode) for mode in MODES], [(True, True), (True, True), (False, True)])
        self.assertEqual([has(nikon(switch=3), mode) for mode in MODES], [(True, True), (True, True), (False, True)])
        self.assertEqual([has(nikon(switch=2), mode) for mode in MODES], [(False, True), (True, True), (False, True)])
        self.assertEqual([has(nikon(dark_switch=2), mode) for mode in MODES], [(True, False), (True, True), (False, True)])
        self.assertEqual([has(nikon(switch=2, dark_switch=2), mode) for mode in MODES], [None, (True, True), (False, True)])
        self.assertIsNone(lens_profile.read(self.file(nikon()), 'off'))
        with patch.dict(os.environ, {'TONERELAY_LENS_CORR': '0'}):
            self.assertIsNone(lens_profile.read(self.file(nikon())))

    def test_fringes_are_measured_where_pixels_move_anyway(self):
        for data in (sony(), nikon(), panasonic()):
            path = self.file(data)
            self.assertTrue(lens_profile.read(path).fringes)
            self.assertTrue(lens_profile.read(path, 'always').fringes)
            with patch.dict(os.environ, {'TONERELAY_LENS_CA': '0'}):
                self.assertFalse(lens_profile.read(path).fringes)
        self.assertFalse(lens_profile.read(self.file(nikon()), 'vignetting').fringes)

    def test_nikons_light(self):
        """The file's polynomial is what the lens loses; half of it, in stops, comes back."""
        tables = lens_profile.read(self.file(nikon()), 'vignetting')
        radii = np.array(tables.knots)
        lost = 1 + sum(value * radii ** (8 - index) for index, value in enumerate(NIKON_DARK))
        np.testing.assert_allclose(100 / np.array(tables.vignetting), np.sqrt(lost), rtol=2e-4)

    def test_nothing_is_read_that_is_not_announced(self):
        for data in (sony(), sony(switch=0), nikon(), nikon(switch=2), nikon(dark_switch=2), nikon(bends=(0, 0, 0)),
                     nikon(dark=(0,) * 8), panasonic(), panasonic(on=0)):
            path = self.file(data)
            said = lens_makers.info(path)
            read = lens_profile.read(path, 'always')
            self.assertEqual((read.distortion is not None, read.vignetting is not None), (said.distortion, said.vignetting))
            light = lens_profile.read(path, 'vignetting')
            self.assertEqual(light is not None, said.vignetting)
        self.nothing(sony(values=[0] * 11), 'a lens that asks for nothing')
        self.nothing(nikon(bends=(0, 0, 0), dark=(0,) * 8), 'a lens that asks for nothing')
        self.nothing(panasonic(bends=(0, 0, 0, 0)), 'a lens that asks for nothing')

    def test_older_sony_files_without_the_pictures_size(self):
        whole = lens_profile.read(self.file(sony()))
        self.assertEqual(lens_profile.read(self.file(sony(size=None))), whole)
        # the photo was taken at 16:9: the table is still the one of the whole picture
        wide = sony(size=None).replace(struct.pack('<HHII', 0xA003, 4, 1, PICTURE[1]), struct.pack('<HHII', 0xA003, 4, 1, 675))
        self.assertAlmostEqual(lens_profile.read(self.file(wide)).reference, HALF, delta=5)

    def test_a_nikon_file_in_the_other_byte_order(self):
        self.assertEqual(lens_profile.read(self.file(nikon(magic=b'MM\0*'))), lens_profile.read(self.file(nikon())))

    def test_files_of_others_give_nothing(self):
        self.nothing(sony(make='Canon'), 'Canon', 'a.CR2')
        self.nothing(sony(magic=b'IIRO'), 'Olympus', 'a.ORF')
        self.nothing(sony(more=[(50706, 1, (1, 4, 0, 0))]), 'a DNG', 'a.DNG')
        self.nothing(b'\xff\xd8\xff\xe1\0\x10Exif\0\0' + sony(), 'a JPEG', 'a.JPG')
        self.nothing(panasonic(make='SONY'), 'another maker in this kind of file')
        self.nothing(b'', 'empty')
        self.nothing(b'II*\0', 'four bytes')
        self.assertIsNone(lens_makers.info(self.folder / 'missing.ARW'))
        self.assertIsNone(lens_profile.read(self.folder / 'missing.ARW'))
        self.assertIsNone(lens_makers.info(self.folder))
        self.assertTrue(lens_profile.read(self.file(panasonic(make='LEICA'), 'a.RWL')))     # the same camera

    def test_a_raf_is_read_as_before(self):
        tables = lens_profile.read(raf(self.folder))
        np.testing.assert_allclose(tables.knots, KNOTS, atol=1e-4)
        np.testing.assert_allclose(tables.distortion, BARREL, atol=1e-4)
        np.testing.assert_allclose(tables.vignetting, LIGHT, atol=1e-4)
        self.assertEqual((tables.reference, tables.drawn), (0., 0.))
        self.assertIs(lens_profile.placed(tables, (1, 1), 7752, 5178), tables)

    def test_numbers_no_lens_has_are_left_alone(self):
        self.nothing(sony(values=[v * 5 for v in SONY_PINCUSHION]), 'over the limit')
        self.nothing(sony(values=[0, 0, 0, 0, 0, 0, 0, 4000, 0, -4000, 0]), 'folds the picture')
        self.nothing(sony(values=[0, 5, 9]), 'too few')
        self.nothing(sony(switch=255), 'the camera says there are none')
        self.nothing(sony(switch=None), 'no switch')
        self.nothing(sony(size=(0, 0)), 'no picture')
        self.nothing(sony(size=(4_000_000_000, 4_000_000_000)), 'no picture there is')
        self.nothing(sony(size=(20, 10)), 'a picture too small')
        self.nothing(nikon(break_sum=True), 'the checksums')
        self.nothing(nikon(bends=(.9, 0, 0), dark=(0,) * 8), 'over the limit')
        self.nothing(nikon(scale=30., dark=(0,) * 8), 'the scale')
        self.assertFalse(lens_makers.info(self.file(nikon(dark=(0, 0, 0, 0, 0, 0, 400, 0)))).vignetting)
        self.assertFalse(lens_makers.info(self.file(nikon(dark=(0, 0, 0, 0, 0, 0, -3, 0)))).vignetting)
        self.nothing(panasonic(break_sum=True), 'the checksum')
        self.nothing(panasonic(bends=(-32768, 0, 0, 0)), 'folds the picture')
        self.nothing(panasonic(reference=0), 'no picture')
        self.nothing(panasonic(bends=(5000, 0, 0, -32768)), 'no scale')

    def test_a_table_for_another_picture_than_the_one_developed(self):
        tables = lens_profile.read(self.file(sony()))
        for full in ((4 * FRAME[0], 4 * FRAME[1]), (300, 200), (0, 0)):
            self.assertIsNone(lens_profile.placed(tables, full, *FRAME))
        self.assertIsNone(lens_profile.placed(None, FRAME, *FRAME))
        self.assertAlmostEqual(lens_profile.placed(tables, FRAME, *FRAME[::-1]).reference, HALF, delta=.1)
        self.assertAlmostEqual(lens_profile.placed(tables, FRAME, FRAME[0] // 2, FRAME[1] // 2).reference, HALF / 2, delta=.1)


class Damage(Files):
    def fine(self, path, said):
        """Whatever it answers, it does so without an error, soon, and says the same in `info` and `read`."""
        began = perf_counter()
        told = lens_makers.info(path)
        for mode in MODES:
            read = lens_profile.read(path, mode)
            if read is not None:
                self.assertTrue(told.distortion if read.distortion is not None else told.vignetting, said)
                values = np.array([v for part in (read.knots, read.distortion, read.vignetting) if part for v in part])
                self.assertTrue(np.all(np.isfinite(values)), said)
                self.assertTrue(np.all(np.diff(read.knots) > 0), said)
                self.assertLessEqual(len(read.knots), 400)
        self.assertLess(perf_counter() - began, 1., said)

    def test_files_cut_short(self):
        for make in (sony, nikon, panasonic):
            whole = make()
            for cut in range(0, len(whole), 7):
                self.fine(self.file(whole[:cut]), (make.__name__, cut))

    def test_files_with_wrong_bytes(self):
        dice = random.Random(31)
        for make in (sony, nikon, panasonic):
            whole = make()
            for turn in range(400):
                bad = bytearray(whole)
                for _ in range(dice.choice((1, 1, 2, 8))):
                    bad[dice.randrange(8, len(bad))] = dice.choice((0, 1, 255, 127, 128, dice.randrange(256)))
                self.fine(self.file(bytes(bad)), (make.__name__, turn))

    def test_a_width_of_nothing(self):
        """Older Sony files state no crop, and the shape of the picture is worked out from its sizes: a 0 there was a
        division by zero, which left `info` and `read`."""
        for size in ((0, FRAME[1]), (FRAME[0], 0), (0, 0)):
            whole = sony(size=None)
            for tag, value in zip((256, 257), size):
                whole = whole.replace(struct.pack('<HHIHH', tag, 3, 1, FRAME[tag - 256], 0), struct.pack('<HHIHH', tag, 3, 1, value, 0))
            self.assertIsNotNone(lens_makers.info(self.file(sony(size=None))))
            self.nothing(whole, size)

    def test_a_long_nikon_block_is_not_summed_up(self):
        """The checksum is worked out byte by byte: over a block as long as a value may be it took 25 ms, and there are two."""
        counted = []

        def count(data, checksum=lens_makers._checksum):
            counted.append(len(data))
            return checksum(data)

        whole = nikon()
        with patch.object(lens_makers, '_checksum', count):
            self.assertIsNotNone(lens_makers.info(self.file(whole)))
            self.assertEqual(counted, [82, 114])
            at = whole.index(struct.pack('<HHI', 6, 7, 116))
            long = whole[:at + 4] + struct.pack('<I', 16000) + whole[at + 8:] + bytes(20000)
            self.assertFalse(lens_makers.info(self.file(long)).vignetting)
        self.assertLess(max(counted), 300)

    def test_directories_that_point_at_themselves(self):
        for make in (sony, nikon, panasonic):
            data = bytearray(make())
            first, = struct.unpack('<I', data[4:8])
            count, = struct.unpack('<H', data[first:first + 2])
            for index in range(count):
                at = first + 2 + 12 * index
                if struct.unpack('<H', data[at:at + 2])[0] in (330, 34665):
                    for many in (1, 1 << 12, 0xFFFFFFFF):
                        bad = bytearray(data)
                        bad[at + 4:at + 12] = struct.pack('<II', many, first)
                        self.fine(self.file(bytes(bad)), (make.__name__, many))

    def test_a_large_file_is_not_read(self):
        """Counts of four thousand million, in a file with room for many: a few hundred kilobytes at most are used."""
        for make in (sony, nikon, panasonic):
            data = bytearray(make())
            first, = struct.unpack('<I', data[4:8])
            count, = struct.unpack('<H', data[first:first + 2])
            for index in range(count):
                at = first + 2 + 12 * index
                data[at + 4:at + 8] = struct.pack('<I', 0x7FFFFFFF)
            path = self.file(bytes(data))
            with open(path, 'r+b') as file:
                file.truncate(400_000_000)                  # a sparse file
            tracemalloc.start()
            self.fine(path, make.__name__)
            peak = tracemalloc.get_traced_memory()[1]
            tracemalloc.stop()
            self.assertLess(peak, 2_000_000)


class Geometry(Files):
    def tables(self, name):
        make, options, drawn = LENSES[name]
        tables = lens_profile.read(self.file(make(**options)))
        return replace(tables, vignetting=None, fringes=False), drawn

    @staticmethod
    def on_the_sensor(true, drawn):
        """What the lens puts on the sensor of a scene whose corrected picture is `true`: the point at the sensor's
        radius drawn(r) shows the one at r."""
        height, width = true.shape[:2]
        r = np.linspace(0, 1.3, 40001)
        y, x = np.mgrid[0:height, 0:width].astype(np.float64)
        x, y = x - (width - 1) / 2, y - (height - 1) / 2
        radius = np.maximum(np.hypot(x, y) / HALF, 1e-9)
        share = np.interp(radius, np.maximum.accumulate(drawn(r)), r) / radius
        return cv2.remap(true, (x * share + (width - 1) / 2).astype(np.float32), (y * share + (height - 1) / 2).astype(np.float32),
                         cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE)

    def test_a_frame_comes_back_as_the_scene_was(self):
        true = scene(*FRAME)
        inner = (slice(40, -40), slice(40, -40))
        for name in LENSES:
            with self.subTest(name):
                tables, drawn = self.tables(name)
                placed = lens_profile.placed(tables, FRAME, *FRAME)
                drawn_frame = self.on_the_sensor(true, drawn)
                fixed = lens_profile.apply(drawn_frame, placed)
                difference = np.abs(fixed[inner].astype(np.int32) - true[inner])
                before = np.abs(drawn_frame[inner].astype(np.int32) - true[inner])
                # As in test_lens_correction25: a dot half a pixel out of place would be 3000 off.
                self.assertLess(np.percentile(difference, 99.9), 700)
                self.assertLess(difference.mean(), 15)
                self.assertGreater(np.percentile(before, 99.9), 4000)

    def test_no_border_point_comes_from_outside(self):
        for name in LENSES:
            tables, _ = self.tables(name)
            for width, height in (FRAME, FRAME[::-1], (FRAME[0] // 2, FRAME[1] // 2)):
                placed = lens_profile.placed(tables, FRAME, width, height)
                x = np.r_[np.linspace(0, width / 2, 300), np.full(300, width / 2)]
                y = np.r_[np.full(300, height / 2), np.linspace(0, height / 2, 300)]
                factor = lens_profile.source_factor(placed, width, height, x * x + y * y)
                self.assertLess(max(np.max(x * factor) / width, np.max(y * factor) / height), .5 + 2e-5, (name, width))

    def test_a_scale_that_would_leave_an_empty_edge_is_not_followed(self):
        tables, _ = self.tables('nikon pincushion')
        placed = lens_profile.placed(replace(tables, drawn=1.), FRAME, *FRAME)
        self.assertGreater(lens_profile.scale(placed, *FRAME), 1.04)
        placed = lens_profile.placed(replace(tables, drawn=1.2), FRAME, *FRAME)
        self.assertEqual(lens_profile.scale(placed, *FRAME), 1.2)

    def test_the_preview_and_the_export_show_the_same(self):
        for name in LENSES:
            tables, _ = self.tables(name)
            shares = np.linspace(.01, 1., 200)              # of half the frame's diagonal
            factors = [lens_profile.source_factor(lens_profile.placed(tables, FRAME, w, h), w, h, np.square(shares * np.hypot(w, h) / 2))
                       for w, h in (FRAME, (FRAME[0] // 2, FRAME[1] // 2), FRAME[::-1])]
            np.testing.assert_allclose(factors[1], factors[0], atol=1e-7)
            np.testing.assert_allclose(factors[2], factors[0], atol=1e-7)


class Fringes(unittest.TestCase):
    """The colour fringes of these makers come out before the colour is cleaned. The cleaning gives the fine detail of red
    and blue the place green has: taken out after it, the whole displacement put the fringes on the other side."""
    WIDTH, HEIGHT = 2400, 1600

    def tables(self, **fields):
        # nothing but the fringes: a light of 100 percent everywhere
        return replace(lens_profile.LensTables((.5, 1.), None, (100., 100.), True, float(np.hypot(self.WIDTH, self.HEIGHT)) / 2 * .996), **fields)

    def develop(self, image, lens, half_size, **patches):
        """The frame as the lens step hands it on, developed with the cleaning a new photo gets."""
        frames, raw = [], MagicMock()
        raw.postprocess.return_value = image.copy()
        raw.sizes = SimpleNamespace(width=self.WIDTH, height=self.HEIGHT)
        apply = lens_profile.apply

        def lens_step(*args):
            frames.append(apply(*args).copy())
            return frames[-1].copy()

        with patch.object(raw_develop, '_embedded_preview', return_value=None), \
                patch.object(raw_develop, 'deterministic'), \
                patch.object(raw_develop, 'demosaic_options', return_value={}), \
                patch.object(raw_clean, 'repair_outliers', return_value=0), \
                patch.object(raw_clean, 'lift_darks', return_value=None), \
                patch.object(raw_clean, 'to_camera', return_value=TO_CAMERA), \
                patch.object(lens_profile, 'apply', side_effect=lens_step):
            raw_develop.develop_camera_raw(raw, half_size, lens=lens, false_colour=.5, colour_noise=.25)
        return in_camera(frames[-1])[100:-100, 100:-100]

    def test_less_of_them_is_left_than_without(self):
        planted = 1.0e-3, 0.                                # 1.4 pixels at the corner
        for half_size in (True, False):
            with self.subTest(half_size=half_size):
                wanted = self.develop(aberrated(), self.tables(fringes=False), half_size)
                before = self.develop(aberrated(planted), self.tables(fringes=False), half_size)
                after = self.develop(aberrated(planted), self.tables(), half_size)
                self.assertIsNotNone(raw_develop.last_fringes())
                off = [float(np.sqrt(np.mean(np.square((frame - frame[..., 1:2] * .75) - (wanted - wanted[..., 1:2] * .75))[..., 0])))
                       for frame in (before, after)]        # red against green, which stays where it is
                self.assertLess(off[1], .7 * off[0], off)

    def order(self, lens):
        done, raw = [], MagicMock()
        raw.postprocess.return_value = np.full((60, 90, 3), 9000, np.uint16)
        raw.sizes = SimpleNamespace(width=90, height=60)
        with patch.object(raw_develop, '_embedded_preview', return_value=None), \
                patch.object(raw_develop, 'deterministic'), \
                patch.object(raw_develop, 'demosaic_options', return_value={}), \
                patch.object(raw_clean, 'repair_outliers', return_value=0), \
                patch.object(raw_clean, 'lift_darks', return_value=None), \
                patch.object(raw_clean, 'to_camera', return_value=TO_CAMERA), \
                patch.object(raw_denoise, 'clean', side_effect=lambda image, **_: done.append('network') or image), \
                patch.object(raw_denoise, 'mix'), \
                patch.object(raw_clean, 'suppress_false_colour', side_effect=lambda *a, **k: done.append('false colour')), \
                patch.object(raw_clean, 'finish', side_effect=lambda *a, **k: done.append('noise')), \
                patch.object(lens_profile, 'find_fringes', side_effect=lambda *a: done.append('measured') or 'fringes'), \
                patch.object(lens_profile, 'apply', side_effect=lambda image, tables, workers, fringes=None: done.append(
                    ' + '.join(('lens',) * bool(tables) + ('fringes',) * bool(fringes))) or image):
            raw_develop.develop_camera_raw(raw, False, lens=lens, false_colour=.5, ai_denoise=.5)
        return done

    def test_the_place_in_the_develop(self):
        half = float(np.hypot(90, 60)) / 2
        self.assertEqual(self.order(self.tables(reference=half)),
                         ['measured', 'network', 'fringes', 'false colour', 'noise', 'lens'])
        # A RAF keeps the order it has had since 2.8, and with it every pixel.
        self.assertEqual(self.order(self.tables(reference=0.)),
                         ['measured', 'network', 'false colour', 'noise', 'lens + fringes'])


# ---- real files ----------------------------------------------------------------------------------------------------------

def _shifts(ours, camera):
    """How far (x, y, in pixels) the content of the camera's picture lies from ours, tile by tile in the outer frame."""
    a, b = (np.log(cv2.cvtColor(p, cv2.COLOR_RGB2GRAY).astype(np.float32) + 4) for p in (ours, camera))
    height, width = a.shape
    size, found = 96, []
    window = cv2.createHanningWindow((size, size), cv2.CV_32F)
    for y in range(0, height - size + 1, size // 2):
        for x in range(0, width - size + 1, size // 2):
            if np.hypot(x + size / 2 - width / 2, y + size / 2 - height / 2) < .55 * np.hypot(width, height) / 2:
                continue
            p, q = (g[y:y + size, x:x + size] for g in (a, b))
            if min(p.std(), q.std()) < .06:
                continue
            shift, sharp = cv2.phaseCorrelate(p - p.mean(), q - q.mean(), window)
            if sharp > .25:
                found.append(shift)
    return np.array(found).reshape(-1, 2)


def _against_the_jpeg(path, mode):
    """(median distance between the develop and the camera's JPEG in the outer frame, tiles), in pixels of a JPEG 1200
    wide; None where the two cannot be compared."""
    from PIL import Image
    from tone_relay import imaging, raw_container
    from tone_relay.raw_engine import LEGACY
    photo = imaging.load_photo(path, 1600, raw_options=replace(LEGACY, lens_correction=mode))
    ours, (width, height) = (photo.image >> 8).astype(np.uint8), photo.size     # (the frame, without an empty margin)
    data = raw_container.embedded_jpeg(path)
    left = top = wide = high = 0
    try:
        with imaging.open_raw(path) as raw:
            data = data or raw.extract_thumb().data
            sizes = raw.sizes
            left, top = sizes.crop_left_margin - sizes.left_margin, sizes.crop_top_margin - sizes.top_margin
            wide, high = sizes.crop_width, sizes.crop_height
            if sizes.flip:
                return None
    except Exception:       # noqa: BLE001 - a packing LibRaw does not know: such files are compared by hand
        return None
    camera = Image.open(BytesIO(data)).convert('RGB')
    shape = camera.width / camera.height
    if not wide or abs(wide / high / shape - 1) > .01:      # the JPEG shows the whole sensor's picture
        wide, high = min(width - 16, (height - 16) * shape), min(height - 16, (width - 16) / shape)
        left, top = (width - wide) / 2, (height - high) / 2
    left = left or (width - wide) / 2                       # LibRaw leaves the margins of older Sony files out
    top = top or (height - high) / 2
    share = ours.shape[1] / width
    size = 1200, round(1200 / shape)
    camera = np.asarray(camera.resize(size, Image.Resampling.LANCZOS))
    step = wide / size[0] * share
    ours = cv2.warpAffine(ours, np.float32([[step, 0, (left * share + step / 2) - .5], [0, step, (top * share + step / 2) - .5]]),
                          size, flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP, borderMode=cv2.BORDER_REPLICATE)
    found = _shifts(ours, camera)
    if len(found) < 8:
        return None
    # A shift of the whole picture is that of this comparison (some cameras' JPEGs lie a few pixels beside the frame
    # LibRaw states; the same shift is there without the correction), not one of the lens.
    found = found - np.median(found, 0)
    return float(np.median(np.hypot(*found.T))), len(found)


# Where the camera draws a little smaller than the rule of `lens_makers._sony_scale` says (0.3 % at this lens's long end).
WIDER = {'ILCE-6300': 2., 'ILCE-6400': 2.}
LIMIT = 1.3


class Samples(unittest.TestCase):
    def test_the_develop_lies_on_the_cameras_jpeg(self):
        from tone_relay import raw_container
        compared = 0
        for path in sorted(p for folder in SAMPLES for p in folder.iterdir() if p.suffix.lower() in ('.arw', '.nef', '.rw2')):
            told = lens_makers.info(path)
            if told is None:
                continue
            with self.subTest(path.name):
                result = _against_the_jpeg(path, 'embedded')
                if result is None:
                    continue
                compared += 1
                limit = WIDER.get(raw_container.identity(path)[1], LIMIT)
                self.assertLess(result[0], limit, f'{path.name}: {result[0]:.2f} px in {result[1]} tiles, {told}')
        self.assertGreater(compared, 0, 'no file in TR_RAW_LENS could be compared')
        print(f'{compared} files compared with their JPEGs')


if not any(folder.is_dir() for folder in SAMPLES):
    del Samples         # not there, rather than skipped: the run of the whole suite takes a skipped test for one that did not pass


if __name__ == '__main__':
    unittest.main()
