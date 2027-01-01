"""3.0.1: Sony Compressed HQ and Nikon HE / HE* through the helper (tone_relay/raw_unpack.py).

The files here are made by the test: a TIFF with a camera's name and a sensor directory in the packing, and in place
of the helper a few lines of Python that answer as it does. The real helper runs on real photos in
tests/raw_unpack_smoke.py, and here too where TR_RAW_PACKED or TR_RAW_QA names a folder with them."""
import os
from pathlib import Path
import re
import struct
import sys
import tempfile
import unittest
from unittest.mock import patch

import numpy as np
import rawpy

from tone_relay import cameras, failures, imaging, native_f, raw_container, raw_unpack
from tone_relay.raw_engine import RawOptions

WIDTH, HEIGHT = 96, 80
PACKED = Path(os.environ.get('TR_RAW_PACKED') or os.environ.get('TR_RAW_QA') or 'fixtures-packed')
READ = 'import sys\nfile = sys.stdin.buffer.read()\nout = sys.stdout.buffer\n'


def tiff(entries, at, order='<'):
    """One directory for offset `at`; `entries`: {tag: (kind, numbers or bytes)}."""
    head, tail = b'', b''
    end = at + 2 + 12 * len(entries) + 4
    for tag, (kind, value) in sorted(entries.items()):
        data = value if isinstance(value, bytes) else struct.pack(order + {1: 'B', 3: 'H', 4: 'I'}[kind] * len(value), *value)
        if len(data) > 4:
            place = struct.pack(order + 'I', end + len(tail))
            tail += data + b'\0' * (len(data) % 2)
        else:
            place = data.ljust(4, b'\0')
        head += struct.pack(order + 'HHI', tag, kind, len(value)) + place
    return struct.pack(order + 'H', len(entries)) + head + bytes(4) + tail


def packed_file(folder, make, model, compression, name, *, extra=None, data=b'\xff\x10\xff\x50\0\0 INTOPIX ' + bytes(4000)):
    """A RAW file of that camera with `data` as its packed sensor data."""
    start = 4096
    sensor = {254: (4, (0,)), 256: (4, (WIDTH,)), 257: (4, (HEIGHT,)), 258: (3, (14,)), 259: (3, (compression,)),
              262: (3, (32803,)), 273: (4, (start,)), 277: (3, (1,)), 278: (4, (HEIGHT,)), 279: (4, (len(data),)),
              284: (3, (1,)), 33421: (3, (2, 2)), 33422: (1, bytes((0, 1, 1, 2))), **(extra or {})}
    root = {254: (4, (1,)), 271: (2, make.encode() + b'\0'), 272: (2, model.encode() + b'\0'), 274: (3, (1,)), 330: (4, (1024,))}
    file = b'II*\0' + struct.pack('<I', 8) + tiff(root, 8)
    file = file.ljust(1024, b'\0') + tiff(sensor, 1024)
    path = Path(folder) / name
    path.write_bytes(file.ljust(start, b'\0') + data)
    return path


def scene(black, white):
    """A mosaic (RGGB) with something in it, between black and nearly white."""
    y, x = np.mgrid[0:HEIGHT, 0:WIDTH]
    light = .1 + .8 * ((x // 12 + y // 10) % 2) * x / WIDTH
    return (black + light * (white - black) * .9).astype('<u2')


class PackedFiles(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        cameras.take_used()

    def nikon(self, **options):
        return packed_file(self.folder, 'NIKON CORPORATION', 'NIKON Z 8', 34713, 'a.NEF', **options)

    def sony(self, **options):
        return packed_file(self.folder, 'SONY', 'ILCE-7M5', 32766, 'a.ARW',
                           extra={0x7310: (3, (512, 512, 512, 512))}, **options)

    def helper(self, code):
        """`code` in place of the helper's program."""
        started = patch.object(raw_unpack, '_command', lambda: [sys.executable, '-I', '-c', READ + code])
        started.start()
        self.addCleanup(started.stop)
        there = patch.object(raw_unpack, 'HELPER', Path(sys.executable))
        there.start()
        self.addCleanup(there.stop)

    def answer(self, mosaic, black, width=WIDTH, height=HEIGHT):
        (self.folder / 'mosaic').write_bytes(mosaic.tobytes())
        head = f'{{"width": {width}, "height": {height}, "black": {black}, "white": 16383, "decoder": "test"}}\n'
        self.helper(f'out.write({head.encode()!r} + open({str(self.folder / "mosaic")!r}, "rb").read())')

    def test_the_names_of_the_two_packings(self):
        self.assertEqual(raw_container.packing(self.nikon()), 'nikon-he')
        self.assertEqual(raw_container.packing(self.sony()), 'sony-hq')

    def test_a_nikon_file_opens_with_the_very_data_the_helper_gave(self):
        path, mosaic = self.nikon(), scene(1008, 16383)
        whole = path.read_bytes()
        self.answer(mosaic, 1008)
        with imaging._unpacked_raw(path) as raw:
            np.testing.assert_array_equal(raw.raw_image, mosaic)
            self.assertTrue(raw.calibration.unsure)             # its picture is compared with the camera's JPEG
            self.assertEqual(raw.calibration.model, 'NIKON Z 8')
        file = raw_unpack.uncompressed(path)
        self.assertEqual(path.read_bytes(), whole)              # nothing is written into the photo
        changed = np.flatnonzero(np.frombuffer(bytes(file[:len(whole)]), np.uint8) != np.frombuffer(whole, np.uint8))
        at = raw_container.sensor_directory(path).at
        self.assertTrue(len(changed) and changed.min() >= at and changed.max() < at + 2 + 12 * 13)

    def test_sony_data_are_brought_to_the_units_of_the_other_files(self):
        path, mosaic = self.sony(), scene(1024, 39002)
        mosaic[0, :8] = 1024, 1025, 1026, 1027, 1029, 32765, 32767, 39002
        self.answer(mosaic, 1024)
        with imaging._unpacked_raw(path) as raw:
            values = raw.raw_image.copy()
        self.assertEqual(values[0, :8].tolist(), [512, 512, 513, 514, 514, 16382, 16383, 16383])   # halves to the even
        np.testing.assert_array_equal(values, np.minimum(np.rint(mosaic / 2), 16383).astype(np.uint16))

    def test_sony_data_of_another_scale_are_not_guessed_at(self):
        self.answer(scene(512, 16383), 512)
        with self.assertLogs(raw_unpack._LOG, 'WARNING'):
            self.assertIsNone(raw_unpack.uncompressed(self.sony()))

    def test_whatever_goes_wrong_in_the_helper_the_photo_is_an_unsupported_raw(self):
        path = self.nikon()
        head = f'{{"width": {WIDTH}, "height": {HEIGHT}, "black": 1008, "white": 16383, "decoder": "test"}}\n'.encode()
        size = 2 * WIDTH * HEIGHT
        # Ended by a signal that leaves no crash report: os.abort() made macOS show "Python quit unexpectedly" at every run of
        # the suite on a Mac with a screen (the owner's M4, 2026-12-31), which read as a fault of the program. Windows has no such signal.
        crash = 'import os; os.abort()' if os.name == 'nt' else 'import os, signal; os.kill(os.getpid(), signal.SIGKILL)'
        cases = {'nothing': 'pass', 'an exit code': 'sys.exit(4)', 'a crash': crash,
                 'too little': f'out.write({head!r} + bytes({size - 1}))', 'too much': f'out.write({head!r} + bytes({size + 1}))',
                 'all of it, and an exit code': f'out.write({head!r} + bytes({size})); out.flush(); sys.exit(4)',
                 'no JSON': f'out.write(b"hello\\n" + bytes({size}))',
                 'no line': f'out.write(bytes({size}))',
                 'another size': f'out.write({head.replace(b"96", b"80")!r} + bytes({size}))'}
        for name, code in cases.items():
            with self.subTest(name):
                self.helper(code)
                with self.assertLogs(raw_unpack._LOG, 'WARNING'), self.assertRaises(failures.UnsupportedRaw) as told:
                    imaging.load_photo(path, 60)
                self.assertIn('Nikon HE', str(told.exception))

    def test_no_test_asks_macos_for_a_crash_report(self):
        """A process that a test ends on purpose by abort or a fault brings up the system's crash window on a Mac."""
        asks = re.compile(r'os\.abort\(\)|faulthandler\._(read_null|sigsegv|sigabrt|fatal_error|stack_overflow)|SIGABRT|SIGSEGV|SIGBUS')
        allowed = {('test_crash_log28.py', 'faulthandler._read_null()')}             # in a session of ctypes.WinDLL: Windows alone
        here = Path(__file__)                   # (this file names them above and here; its one use is for Windows alone)
        found = {(path.name, line.strip()) for path in here.parent.glob('*.py') if path != here
                 for line in path.read_text(encoding='utf-8').splitlines() if asks.search(line)}
        self.assertEqual({(name, line) for name, line in found if not any(name == file and line.startswith(start) for file, start in allowed)}, set())

    def test_a_helper_that_does_not_end_is_ended(self):
        self.helper('import time; time.sleep(60)')
        with patch.object(raw_unpack, 'LIMIT', .5), self.assertLogs(raw_unpack._LOG, 'WARNING'):
            self.assertIsNone(raw_unpack.uncompressed(self.nikon()))

    def test_a_helper_that_cannot_start(self):
        program = self.folder / 'raw_unpack'
        program.write_bytes(b'not a program')
        with patch.object(raw_unpack, 'HELPER', program), self.assertLogs(raw_unpack._LOG, 'WARNING'):
            self.assertIsNone(raw_unpack.uncompressed(self.nikon()))

    def test_without_the_helper_and_switched_off(self):
        path = self.nikon()
        with patch.object(raw_unpack, 'HELPER', self.folder / 'none'), self.assertRaises(failures.UnsupportedRaw):
            imaging.load_photo(path, 60)
        self.answer(scene(1008, 16383), 1008)
        with patch.dict(os.environ, TONERELAY_RAW_UNPACK='0'), self.assertRaises(failures.UnsupportedRaw):
            imaging.load_photo(path, 60)

    def test_a_directory_that_lies_starts_nothing(self):
        for name, extra in (('no sites', {256: (4, (0,))}), ('4 gigapixels', {256: (4, (65535,)), 257: (4, (65535,))}),
                            ('12 bits', {258: (3, (12,))})):
            with self.subTest(name), patch.object(raw_unpack.subprocess, 'Popen') as started, \
                    patch.object(raw_unpack, 'HELPER', Path(sys.executable)):
                self.assertIsNone(raw_unpack.uncompressed(self.nikon(extra=extra)))
                started.assert_not_called()

    def test_native_f_leaves_them_to_the_others(self):
        """Its own LibRaw cannot unpack them: the preview is made with FP32, and an export says so."""
        path = self.nikon()
        self.answer(scene(1008, 16383), 1008)
        with patch.object(native_f, '_run', side_effect=AssertionError):
            photo = imaging.load_photo(path, 60, raw_options=RawOptions(engine='native_f'))
            self.assertIn('Native F 未套用', photo.diagnostics.fallback)
            with self.assertRaisesRegex(ValueError, 'Native F'):
                imaging.load_photo(path, raw_options=RawOptions(engine='native_f'))

    def test_no_other_file_comes_near_it(self):
        """A file LibRaw opens, and one it refuses in a packing that is not one of the two."""
        other = packed_file(self.folder, 'NIKON CORPORATION', 'NIKON Z 8', 34713, 'b.NEF', data=bytes(4000))
        plain = packed_file(self.folder, 'NIKON CORPORATION', 'NIKON Z 8', 1, 'c.NEF', data=scene(1008, 16383).tobytes())
        with patch.object(raw_unpack.subprocess, 'Popen') as started, patch.object(raw_unpack, 'HELPER', Path(sys.executable)):
            with imaging._unpacked_raw(plain) as raw:
                np.testing.assert_array_equal(raw.raw_image, scene(1008, 16383))
                self.assertFalse(raw.calibration.unsure)
            with self.assertRaises(rawpy.LibRawError):
                imaging._unpacked_raw(other)
            started.assert_not_called()


PHOTOS = sorted(path for path in PACKED.iterdir() if raw_container.packing(path)) if PACKED.is_dir() else []


@unittest.skipUnless(raw_unpack.available() and PHOTOS,
                     'needs the helper (scripts/build_raw_unpack.py) and photos (scripts/fetch_raw_qa.py)')
class RealPhotos(unittest.TestCase):
    def test_they_open_as_the_camera_shows_them(self):
        for path in PHOTOS:
            with self.subTest(path.name):
                photo = imaging.load_photo(path, 900, raw_options=RawOptions())
                shown = imaging.quick_preview(path, 900)
                self.assertGreater(cameras.agreement(photo.image, shown), .9)
                directory = raw_container.sensor_directory(path)
                width, height = directory.number(256), directory.number(257)
                self.assertTrue(width - 16 <= photo.size[0] <= width and photo.size[1] == height, photo.size)


if __name__ == '__main__':
    unittest.main()
