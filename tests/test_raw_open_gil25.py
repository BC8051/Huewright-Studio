"""Studio 2.5: opening a RAW file must not hold Python's lock (owner's log, 2026-12-22).

On the owner's M4, browsing a folder of 130-184 RAF on an external SSD froze the window again and again (47 stalls
of 1-6 s in one session). Every stack showed a worker inside RawPy's open_file: RawPy 0.28 releases Python's lock
around LibRaw's open_file on Windows only, and LibRaw reads the file in ~600 small pieces while it opens it. The
interface thread cannot run any Python until it gets the lock back.

Three changes, all with identical pixels:
- RAF thumbnails and quick looks read the camera JPEG straight from the RAF header (the same bytes LibRaw returns);
- open_raw reads the file into memory (lock released) and lets LibRaw parse that copy (lock released) unless the
  loaded RawPy releases the lock in open_file itself;
- the macOS RawPy build carries scripts/patches/rawpy-0.28.0-open-file-nogil.patch, which does that and marks the
  module.
"""
import hashlib
import json
import os
from pathlib import Path
import struct
import sys
import tempfile
import unittest
from unittest.mock import patch

import numpy as np
import rawpy

from tone_relay import imaging, libraw_threads

ROOT = Path(__file__).resolve().parents[1]
QA = Path(os.environ.get('TR_RAW_QA', '/nonexistent'))
OPEN_PATCH = ROOT / 'scripts/patches/rawpy-0.28.0-open-file-nogil.patch'
JPEG = bytes.fromhex('ffd8ffe000104a46494600') + b'\0' * 40 + bytes.fromhex('ffd9')


def fake_raf(folder, *, magic=imaging.RAF_MAGIC, offset=0x100, length=None, payload=JPEG, size=None):
    length = len(payload) if length is None else length
    header = bytearray(0x5c)
    header[:len(magic)] = magic
    header[0x54:0x5c] = struct.pack('>II', offset, length)
    body = bytes(header) + b'\0' * (offset - 0x5c) + payload
    path = Path(folder) / 'fake.RAF'
    path.write_bytes(body if size is None else body[:size])
    return path


class RafHeader(unittest.TestCase):
    def test_reads_the_jpeg_named_by_the_header(self):
        with tempfile.TemporaryDirectory() as folder:
            self.assertEqual(imaging.raf_preview_jpeg(fake_raf(folder)), JPEG)

    def test_refuses_anything_that_is_not_a_sound_raf_jpeg(self):
        with tempfile.TemporaryDirectory() as folder:
            for case in (dict(magic=b'NOT-A-FUJI-RAW..'),               # another format with a .RAF name
                         dict(offset=0x40),                               # inside the header
                         dict(length=10 ** 9),                            # past the end of the file
                         dict(size=0x5c + 20),                            # truncated file
                         dict(length=2),                                  # too short to be a JPEG
                         dict(payload=b'\x89PNG' + JPEG[4:])):            # not a JPEG
                with self.subTest(**{k: (v if not isinstance(v, bytes) else v[:8]) for k, v in case.items()}):
                    self.assertIsNone(imaging.raf_preview_jpeg(fake_raf(folder, **case)))
            self.assertIsNone(imaging.raf_preview_jpeg(Path(folder) / 'missing.RAF'))

    def test_a_raf_whose_header_jpeg_is_unusable_still_gets_libraw_or_the_decoder(self):
        with tempfile.TemporaryDirectory() as folder:
            path = fake_raf(folder, magic=b'NOT-A-FUJI-RAW..')
            with patch.object(imaging, 'open_raw', side_effect=rawpy.LibRawFileUnsupportedError('x')) as opened, \
                    patch.object(imaging, 'load_photo') as fallback:
                fallback.return_value.image = np.zeros((2, 2, 3), np.uint16)
                imaging.thumbnail_photo(path, 168)
                self.assertIsNone(imaging.quick_preview(path))
            self.assertEqual(opened.call_count, 2)
            fallback.assert_called_once()


class Choice(unittest.TestCase):
    def check(self, environment, marked, name='posix'):
        module = type('M', (), {'TONERELAY_OPEN_FILE_NOGIL': True})() if marked else object()
        with patch.dict(os.environ, environment), patch.object(rawpy, '_rawpy', module), \
                patch.object(imaging.os, 'name', name):
            return imaging.open_file_releases_gil()

    def test_marked_rawpy_and_windows_open_by_path_otherwise_from_memory(self):
        self.assertTrue(self.check({}, marked=True))
        self.assertTrue(self.check({}, marked=False, name='nt'))      # upstream releases the lock on Windows
        self.assertFalse(self.check({}, marked=False))                # PyPI wheels on macOS and Linux

    def test_the_environment_overrides_the_choice(self):
        self.assertFalse(self.check({'TONERELAY_RAW_OPEN': 'buffer'}, marked=True))
        self.assertTrue(self.check({'TONERELAY_RAW_OPEN': 'path'}, marked=False))
        self.assertTrue(self.check({'TONERELAY_RAW_OPEN': 'nonsense'}, marked=True))

    def test_open_raw_follows_the_choice(self):
        with patch.object(imaging, 'open_file_releases_gil', return_value=False), \
                patch.object(imaging, '_open_raw_buffer') as buffer, patch.object(imaging, '_open_raw_path') as by_path:
            imaging.open_raw('/photos/a.RAF')
        buffer.assert_called_once_with('/photos/a.RAF')
        by_path.assert_not_called()
        with patch.object(imaging, 'open_file_releases_gil', return_value=True), \
                patch.object(imaging, '_open_raw_buffer') as buffer, patch.object(imaging, '_open_raw_path') as by_path:
            imaging.open_raw('/photos/a.RAF')
        by_path.assert_called_once_with('/photos/a.RAF')
        buffer.assert_not_called()

    def test_the_macos_source_build_is_marked(self):
        """The 2.5 macOS build carries both patches; the PyPI wheels carry neither."""
        marked = bool(getattr(rawpy._rawpy, 'TONERELAY_OPEN_FILE_NOGIL', False))
        if libraw_threads.wavefront():
            self.assertTrue(marked, 'the macOS RawPy build lacks the open_file patch')
        if sys.platform == 'darwin' and marked:
            self.assertTrue(imaging.open_file_releases_gil())

    def test_the_patch_is_locked_and_changes_only_open_file(self):
        lock = json.loads((ROOT / 'scripts/runtime-lock.json').read_text(encoding='utf-8'))
        digest = hashlib.sha256(OPEN_PATCH.read_bytes()).hexdigest()
        for target in ('Mac_AppleSilicon', 'Mac_Intel'):
            self.assertEqual(lock[target]['rawpy_source']['open_patch'],
                             {'filename': OPEN_PATCH.name, 'sha256': digest})
        text = OPEN_PATCH.read_text(encoding='utf-8')
        self.assertEqual([line for line in text.splitlines() if line.startswith('+++')], ['+++ b/rawpy/_rawpy.pyx'])
        added = [line[1:].strip() for line in text.splitlines() if line.startswith('+') and not line.startswith('+++')]
        self.assertIn('with nogil:', added)
        self.assertIn('res = self.p.open_file(cpath)', added)
        self.assertIn('TONERELAY_OPEN_FILE_NOGIL = True', added)


@unittest.skipUnless((QA / 'X-T5.RAF').is_file(), 'needs TR_RAW_QA (scripts/fetch_raw_qa.py)')
class Fixtures(unittest.TestCase):
    def raws(self):
        return [QA / name for name in ('X-T5.RAF', 'a7RV-lossless-large.ARW', '70D-full.CR2') if (QA / name).is_file()]

    def test_the_header_jpeg_is_libraws_thumbnail(self):
        path = QA / 'X-T5.RAF'
        with rawpy.imread(str(path)) as raw:
            thumb = raw.extract_thumb()
        self.assertEqual(thumb.format, rawpy.ThumbFormat.JPEG)
        self.assertEqual(imaging.raf_preview_jpeg(path), thumb.data)

    def test_previews_and_thumbnails_are_the_same_by_path_and_from_memory(self):
        for path in self.raws():
            results = {}
            for mode in ('path', 'buffer'):
                with patch.dict(os.environ, {'TONERELAY_RAW_OPEN': mode}), \
                        patch.object(imaging, 'raf_preview_jpeg', return_value=None):
                    results[mode] = (imaging.thumbnail_photo(path, 168), imaging.quick_preview(path))
            with self.subTest(path.name):
                np.testing.assert_array_equal(results['path'][0], results['buffer'][0])
                np.testing.assert_array_equal(results['path'][1], results['buffer'][1])
            if path.suffix.lower() == '.raf':                     # and the header shortcut gives the same pixels
                np.testing.assert_array_equal(imaging.thumbnail_photo(path, 168), results['path'][0])
                np.testing.assert_array_equal(imaging.quick_preview(path), results['path'][1])

    def test_a_raw_opened_from_memory_develops_the_same_and_keeps_its_bytes(self):
        """RawPy drops its own reference to the buffer after unpack(); LibRaw still reads it for the thumbnail."""
        path = QA / 'X-T5.RAF'
        developed = {}
        for mode in ('path', 'buffer'):
            with patch.dict(os.environ, {'TONERELAY_RAW_OPEN': mode}):
                with imaging.open_raw(path) as raw:
                    self.assertEqual(isinstance(raw, imaging._HeldRaw), mode == 'buffer')
                    with libraw_threads.deterministic(raw, half_size=True):    # RAW Lab K1: X-Trans race
                        rgb = raw.postprocess(half_size=True, use_camera_wb=True, no_auto_bright=True, output_bps=16)
                    thumb = raw.extract_thumb().data
                    developed[mode] = (hashlib.sha256(rgb.tobytes()).hexdigest(), hashlib.sha256(thumb).hexdigest())
        self.assertEqual(developed['path'], developed['buffer'])

    def test_the_original_is_untouched(self):
        path = QA / 'X-T5.RAF'
        before = hashlib.sha256(path.read_bytes()).hexdigest()
        imaging.thumbnail_photo(path, 168)
        imaging.quick_preview(path)
        with patch.dict(os.environ, {'TONERELAY_RAW_OPEN': 'buffer'}):
            with imaging.open_raw(path):
                pass
        self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(), before)


if __name__ == '__main__':
    unittest.main()
