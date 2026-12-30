"""TIFF files as Photoshop saves them (3.2): every kind of them opens, and its colours are the ones that were put into it.

All files are made here, from one chart whose colours are known. No file of Photoshop itself is at hand."""
import os
from pathlib import Path
import struct
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import numpy as np  # noqa: E402
import tifffile  # noqa: E402

from tone_relay import colour_spaces, tiff_photos  # noqa: E402
from tone_relay.imaging import load_photo, thumbnail_photo  # noqa: E402

HIGH, WIDE = 48, 72
SRGB_D50 = np.array([[.4360747, .3850649, .1430804], [.2225045, .7168786, .0606169], [.0139322, .0971045, .7141733]])
# red, green and blue of ProPhoto in the connection space, whose white is its own
PROPHOTO = (.7977, .2880, 0.), (.1352, .7119, 0.), (.0313, .0001, .8249)


def chart():
    """sRGB, 0 to 1: a grey ramp, a colour ramp, pure and mixed patches."""
    y, x = np.mgrid[0:HIGH, 0:WIDE]
    made = np.stack([x / (WIDE - 1), y / (HIGH - 1), 1 - x / (WIDE - 1)], -1) * .8 + .1
    made[:12] = np.linspace(0, 1, WIDE)[None, :, None]
    for index, colour in enumerate(((1, 0, 0), (0, 1, 0), (0, 0, 1), (1, 1, 0), (.9, .6, .5), (.2, .35, .6))):
        made[16:26, index * 12:(index + 1) * 12] = colour
    return made


def rgb_profile(columns, gamma):
    """The Adobe RGB profile with other primaries (as they are in the connection space) and another gamma."""
    made = bytearray(colour_spaces.profile('adobe'))
    place = lambda name: struct.unpack('>I', made[made.index(name, 128) + 4:][:4])[0]
    for name, column in zip((b'rXYZ', b'gXYZ', b'bXYZ'), columns):
        made[place(name) + 8:place(name) + 20] = struct.pack('>3i', *(round(value * 65536) for value in column))
    made[place(b'rTRC') + 12:place(b'rTRC') + 14] = struct.pack('>H', round(gamma * 256))
    return bytes(made)


class Case(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.chart = chart()
        cls.deep = np.rint(cls.chart * 65535).astype(np.uint16)
        cls.light = colour_spaces.decode(cls.chart)

    def setUp(self):
        folder = TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)

    def write(self, pixels, photometric='rgb', icc=None, tags=(), **more):
        path = self.folder / 'a.tif'
        tifffile.imwrite(path, pixels, photometric=photometric, metadata=None,
                         extratags=[*(((34675, 7, len(icc), icc, True),) if icc else ()), *tags], **more)
        return path

    def opens_as(self, path, wanted, within=1.5, what=None):
        """The photo and its thumbnail show these colours (0 to 1); `within` in 255ths."""
        found = load_photo(path).image
        self.assertEqual(found.dtype, np.uint16)
        self.assertLess(np.abs(found / 65535 - wanted).max() * 255, within, what)
        small = thumbnail_photo(path, max(wanted.shape[:2])).astype(float) / 65535
        self.assertEqual(small.shape, wanted.shape)
        self.assertLess(np.abs(small - wanted).mean() * 255, max(3., within), what)


class Usual(Case):
    """What was read before 3.2: the same way as ever, and none of it by the new code."""

    def setUp(self):
        super().setUp()
        patched = patch.object(tiff_photos, 'read', side_effect=AssertionError('the new reader was asked'))
        patched.start()
        self.addCleanup(patched.stop)

    def test_packed_in_every_way(self):
        layers = (37724, 7, 100, b'Adobe Photoshop Document Data Block\0' + bytes(64), True)
        for more in ({}, {'compression': 'lzw', 'predictor': True}, {'compression': 'deflate', 'predictor': True}, {'compression': 'lzw', 'byteorder': '>'},
                     {'bigtiff': True}, {'tags': (layers,)}, {'planar': True}, {'planar': True, 'compression': 'deflate'}):
            more = dict(more)
            pixels = np.moveaxis(self.deep, -1, 0) if more.pop('planar', False) else self.deep
            if pixels is not self.deep:
                more['planarconfig'] = 'separate'
            np.testing.assert_array_equal(load_photo(self.write(pixels, **more)).image, self.deep, str(more))

    def test_the_spaces_of_photoshop(self):
        for name, icc, columns in (('adobe', colour_spaces.profile('adobe'), None), ('p3', colour_spaces.profile('p3'), None),
                                   ('prophoto', rgb_profile(PROPHOTO, 1.8), PROPHOTO)):
            if columns is None:
                pixels = colour_spaces.convert(self.deep, name)
            else:
                pixels = np.rint(np.clip(self.light @ np.linalg.solve(np.array(columns).T, SRGB_D50).T, 0, 1) ** (1 / 1.8) * 65535).astype(np.uint16)
            self.opens_as(self.write(pixels, icc=icc), self.chart, what=name)
            self.assertGreater(np.abs(pixels.astype(int) - self.deep).max(), 3000)       # (not the same numbers)

    def test_floats_are_linear_where_the_profile_says_so(self):
        icc = rgb_profile(SRGB_D50.T, 1.)
        for more in ({}, {'compression': 'deflate', 'predictor': 3}):
            self.opens_as(self.write(self.light.astype(np.float32), icc=icc, **more), self.chart)
        bright = self.light * 3                             # (a picture of 32 bits goes beyond white)
        self.opens_as(self.write(bright.astype(np.float32), icc=icc), colour_spaces.encode(np.clip(bright, 0, 1)))

    def test_grey_indexed_and_one_selection(self):
        grey = self.deep[:, :, :1].repeat(3, 2)
        self.opens_as(self.write(grey[..., 0], 'minisblack'), grey / 65535)
        self.opens_as(self.write((255 - grey[..., 0] // 257).astype(np.uint8), 'miniswhite'), grey / 65535)
        np.testing.assert_array_equal(load_photo(self.write(np.dstack([grey[..., 0], self.deep[..., 1]]), 'minisblack', planarconfig='contig',
                                                            extrasamples=['unspecified'])).image, grey)
        ramp = np.arange(256, dtype=np.uint16) * 257
        self.opens_as(self.write((grey[..., 0] // 257).astype(np.uint8), 'palette', colormap=np.stack([ramp] * 3)), grey / 65535)
        # a saved selection, or transparency that leaves the colours whole: the colours are shown
        for kind in ('unspecified', 'unassalpha'):
            np.testing.assert_array_equal(load_photo(self.write(np.dstack([self.deep, self.deep[..., 0]]), extrasamples=[kind])).image, self.deep)


class AsBefore(Case):
    """Two kinds that 3.1 opens and shows wrongly. A photo may have been edited like that: the pixels stay, and the window says it."""

    def test_grey_with_selections(self):
        for count in (2, 3):
            pixels = np.dstack([self.deep, self.deep[..., 0]])[..., :count + 1]
            path = self.write(pixels, 'minisblack', planarconfig='contig', extrasamples=['unspecified'] * count)
            photo = load_photo(path)
            np.testing.assert_array_equal(photo.image, self.deep)               # (as if the selections were green and blue)
            self.assertIn('選取範圍', photo.camera_note)

    def test_premultiplied_transparency(self):
        for alpha, said in ((65535, False), (40000, True), (0, True)):
            pixels = np.dstack([self.deep, np.full((HIGH, WIDE), 65535, np.uint16)])
            pixels[30:, :20, 3] = alpha
            for more in ({}, {'planarconfig': 'separate'}):
                photo = load_photo(self.write(np.moveaxis(pixels, -1, 0) if more else pixels, extrasamples=['assocalpha'], **more))
                np.testing.assert_array_equal(photo.image, self.deep)
                self.assertEqual('透明' in photo.camera_note, said)

    def test_nothing_is_said_of_the_others(self):
        for pixels, kind, more in ((self.deep, 'rgb', {}), (self.deep[..., 0], 'minisblack', {}), (np.dstack([self.deep, self.deep[..., 0]]), 'rgb', {'extrasamples': ['unspecified']})):
            self.assertEqual(load_photo(self.write(pixels, kind, **more)).camera_note, '')

    def test_the_new_reader_is_only_asked_where_the_former_one_gives_up(self):
        with patch.object(tiff_photos, 'read', side_effect=AssertionError('asked')) as asked:
            for photometric, samples in (('minisblack', 1), ('minisblack', 3), ('minisblack', 4), ('rgb', 3), ('rgb', 4)):
                pixels = np.dstack([self.deep, self.deep])[..., :samples]
                more = {'planarconfig': 'contig'} if samples > 1 else {}
                load_photo(self.write(pixels if samples > 1 else pixels[..., 0], photometric, extrasamples=['unspecified'] * (samples - (3 if photometric == 'rgb' else 1)) or None, **more))
            self.assertEqual(asked.call_count, 0)


class New(Case):
    def test_lab(self):
        xyz = self.light @ SRGB_D50.T / np.array([.9642, 1., .8249])
        f = np.where(xyz > 216 / 24389, np.cbrt(xyz), (24389 / 27 * xyz + 16) / 116)
        lab = np.stack([(116 * f[..., 1] - 16) * 655.35, 500 * (f[..., 0] - f[..., 1]) * 256, 200 * (f[..., 1] - f[..., 2]) * 256], -1)
        coded = (np.rint(lab).astype(np.int64) % 65536).astype(np.uint16)
        for more in ({}, {'compression': 'lzw'}, {'byteorder': '>'}):
            self.opens_as(self.write(coded, 'cielab', **more), self.chart, what=more)
        self.opens_as(self.write(np.moveaxis(coded, -1, 0), 'cielab', planarconfig='separate'), self.chart)

    def test_saved_selections(self):
        more = [self.deep[..., 1], self.deep[..., 2], self.deep[..., 0]]
        for count in (2, 3):
            for kind in ('unspecified', 'assocalpha'):
                pixels = np.dstack([self.deep, *(np.full((HIGH, WIDE), 65535, np.uint16) if kind == 'assocalpha' and not index else one for index, one in enumerate(more[:count]))])
                path = self.write(pixels, extrasamples=[kind, *['unspecified'] * (count - 1)])
                np.testing.assert_array_equal(load_photo(path).image, self.deep)
        small = (np.dstack([self.deep, *more[:2]]) // 257).astype(np.uint8)
        np.testing.assert_array_equal(load_photo(self.write(small, extrasamples=['unspecified'] * 2)).image, self.deep // 257 * 257)

    def test_inks(self):
        inks = np.dstack([1 - self.chart, .2 * self.chart[..., 0]])
        small, deep = np.rint(inks * 255).astype(np.uint8), np.rint(inks * 255).astype(np.uint16) * 257
        plain = load_photo(self.write(small, 'separated')).image
        for pixels in (np.dstack([deep, deep[..., 0]]), np.dstack([deep, deep[..., 0], deep[..., 1]])):       # (a spot colour more, or two)
            path = self.write(pixels, 'separated', extrasamples=['unspecified'] * (pixels.shape[2] - 4))
            np.testing.assert_array_equal(load_photo(path).image, plain)

    def test_turned(self):
        for kind in ('cielab', 'rgb'):
            pixels = np.zeros((20, 30, 3 if kind == 'cielab' else 5), np.uint16)
            pixels[:5, :5] = 65535
            path = self.write(pixels, kind, planarconfig='contig', extrasamples=None if kind == 'cielab' else ['unspecified'] * 2, tags=((274, 'H', 1, 6, True),))
            image = load_photo(path).image
            self.assertEqual(image.shape, (30, 20, 3))
            self.assertGreater(image[2, 17, 1], 60000)
            self.assertLess(image[2, 2, 1], 100)

    def test_what_cannot_be_read_says_what_to_do(self):
        path = self.write(self.deep, 'icclab')
        for look in (load_photo, thumbnail_photo):
            with self.assertRaisesRegex(ValueError, '色彩模式，無法開啟。請在 Photoshop'):
                look(path)
        with self.assertRaisesRegex(ValueError, 'Lab 色彩模式，位元深度'):
            load_photo(self.write(self.deep.astype(np.float32), 'cielab'))
        psd = self.folder / 'a.tif'
        psd.write_bytes(b'8BPS\0\1' + bytes(200))
        with self.assertRaisesRegex(ValueError, 'PSD'):
            load_photo(psd)


if __name__ == '__main__':
    unittest.main()
