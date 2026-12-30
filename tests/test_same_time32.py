"""3.2: two photos of a burst with the same size and time, whose names were exchanged, got each other's kept results.

The result of AI RAW 降噪 was kept under the path, size and time of a photo. Uncompressed RAW files of one camera are all of one
size, and a memory card keeps times to a second or two: after two names were exchanged (a series renumbered) the photo came
out as the other one. It is kept by what the sensor recorded now. Results kept by an earlier version are used where they can
only be this photo's: no other file of the folder has its size and time, and the kept frame shows this one."""
from dataclasses import replace
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import cv2  # noqa: E402
import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402

from tone_relay import capture_info, raw_denoise  # noqa: E402
from tone_relay.imaging import load_photo  # noqa: E402
from tone_relay.raw_develop import PROPHOTO_LUMINANCE  # noqa: E402
from tone_relay.raw_engine import RawOptions  # noqa: E402
from tone_relay.thumbnail_cache import ThumbnailCache, content_of  # noqa: E402
from synthetic_raw301 import mosaic as sensor_of, scene, write_raw  # noqa: E402

TIME = 1_700_000_000 * 10**9


def exchange(first, second):
    """What a program that renumbers photos does with two names."""
    aside = first.with_name('aside')
    first.rename(aside)
    second.rename(first)
    aside.rename(second)


def mosaic(seed, spot):
    """One frame of a burst: the same scene and light, other noise, and something small that moves."""
    picture = scene(800, 600).copy()
    picture[260:340, spot:spot + 80] = .95
    return sensor_of(picture, noise=60, seed=seed)


class Burst(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name).resolve()
        self.addCleanup(raw_denoise.configure_cache, raw_denoise._CACHE)
        self.cache = self.folder / 'cache'
        raw_denoise.configure_cache(self.cache)
        self.runs = []

        def infer(tile, path, gpu):                         # (the model is fetched on request: a plain blur instead)
            self.runs.append(1)
            return cv2.GaussianBlur(tile[0].transpose(1, 2, 0), (0, 0), 1.2).transpose(2, 0, 1), raw_denoise.CPU
        for name, stand_in in (('model_path', lambda: self.folder / 'm.onnx'), ('_gpu', lambda: False), ('_infer', infer),
                               ('available', lambda: True), ('SPARE_BYTES', 0)):
            self.enterContext(patch.object(raw_denoise, name, stand_in))

    def photo(self, name, seed, spot, time=TIME):
        path = write_raw(self.folder / name, sensor=mosaic(seed, spot))
        os.utime(path, ns=(time, time))
        return path

    def pair(self):
        return self.photo('a.dng', 1, 100), self.photo('b.dng', 2, 600)

    def seen(self, path, amount=1.):
        return load_photo(path, raw_options=RawOptions(ai_denoise=amount)).image

    def as_kept_by_3_1_0(self, path):
        """The photo's result under the name up to 3.1.0."""
        with patch.object(raw_denoise, 'names', lambda path, raw, **settings: raw_denoise.cache_key(path, **settings), create=True):
            return self.seen(path)

    def test_exchanged_names(self):
        first, second = self.pair()
        self.assertEqual(first.stat().st_size, second.stat().st_size)
        one, other = self.seen(first), self.seen(second)
        self.assertGreater(np.abs(one.astype(int) - other).max(), 5000)
        count = len(self.runs)
        exchange(first, second)
        np.testing.assert_array_equal(self.seen(first), other)
        np.testing.assert_array_equal(self.seen(second), one)
        self.assertEqual(len(self.runs), count)                     # (each finds its own result: nothing is computed again)

    def test_a_photo_that_is_renamed_moved_or_copied_keeps_its_result(self):
        first, _ = self.pair()
        one, count = self.seen(first), len(self.runs)
        moved = self.folder / 'elsewhere' / 'c.dng'
        moved.parent.mkdir()
        first.rename(moved)
        np.testing.assert_array_equal(self.seen(moved), one)
        self.assertEqual(len(self.runs), count)

    def test_results_of_3_1_0_go_on_being_used(self):
        first = self.photo('a.dng', 1, 100)
        self.photo('b.dng', 2, 600, TIME + 10**9)                   # (another second: no doubt)
        one, count = self.as_kept_by_3_1_0(first), len(self.runs)
        self.assertGreater(count, 0)
        np.testing.assert_array_equal(self.seen(first), one)
        self.assertEqual(len(self.runs), count)
        self.assertEqual(len(list(self.cache.glob('*.npy'))), 1)    # (under its new name: no second copy)
        first.rename(self.folder / 'z.dng')
        np.testing.assert_array_equal(self.seen(self.folder / 'z.dng'), one)
        self.assertEqual(len(self.runs), count)

    def test_and_are_not_where_they_can_be_another_photos(self):
        first, second = self.pair()
        one, other = self.as_kept_by_3_1_0(first), self.as_kept_by_3_1_0(second)
        exchange(first, second)
        np.testing.assert_array_equal(self.seen(first), other)
        np.testing.assert_array_equal(self.seen(second), one)

    def test_nor_when_the_other_photo_is_gone(self):
        """IMG_1 was deleted and IMG_2 got its name: nothing in the folder says so, the pictures do."""
        first, second = self.pair()
        self.as_kept_by_3_1_0(first)
        with patch.object(raw_denoise, 'cache_key', lambda *_, **__: None):
            other = self.seen(second)
        for file in self.cache.glob('*.npy'):
            if len(list(self.cache.glob('*.npy'))) > 1 and file.stat().st_mtime == max(f.stat().st_mtime for f in self.cache.glob('*.npy')):
                file.unlink()                                       # (what the line above has kept)
        first.unlink()
        second.rename(first)
        np.testing.assert_array_equal(self.seen(first), other)

    def test_two_photos_of_one_moment_do_not_share_a_name_even_in_noise_alone(self):
        still = [SimpleNamespace(raw_image_visible=mosaic(seed, 300)) for seed in (1, 2)]
        path = self.photo('a.dng', 1, 300)
        names = [raw_denoise.names(path, raw, half=False).name for raw in still]
        self.assertNotEqual(*names)
        self.assertEqual(names[0], raw_denoise.names(self.folder / 'other.dng', still[0], half=False).name)
        self.assertNotEqual(names[0], raw_denoise.names(path, still[0], half=True).name)
        # a file whose sensor data cannot be looked at: by a part of the file
        blind = raw_denoise.names(path, None, half=False).name
        self.assertNotEqual(blind, raw_denoise.names(self.photo('b.dng', 2, 300), None, half=False).name)

    def test_nothing_is_read_from_the_photo_for_the_name(self):
        path = self.photo('a.dng', 1, 100)
        raw = SimpleNamespace(raw_image_visible=mosaic(1, 100))
        plain = open

        def watched(file, *arguments, **named):
            self.assertNotEqual(Path(file), path, 'read')
            return plain(file, *arguments, **named)
        with patch('builtins.open', watched), patch.object(Path, 'open', watched), \
                patch.object(os, 'scandir', side_effect=AssertionError('listed')):
            key = raw_denoise.names(path, raw, half=False)
            self.assertIsNone(raw_denoise._known(key, np.zeros((600, 800, 3), np.uint16)))


class Pictures(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name).resolve()

    def jpegs(self):
        """Two files of one size and time that show something else."""
        paths = [self.folder / name for name in ('a.jpg', 'b.jpg')]
        data = []
        for path, colour in zip(paths, ((200, 40, 40), (40, 40, 200))):
            Image.new('RGB', (64, 48), colour).save(path, quality=95)
            data.append(path.read_bytes())
        for path, content in zip(paths, data):
            path.write_bytes(content + bytes(max(map(len, data)) + 9 - len(content)))
            os.utime(path, ns=(TIME, TIME))
        return paths

    def test_thumbnails(self):
        cache, (first, second) = ThumbnailCache(self.folder / 't'), self.jpegs()
        signature = first.stat().st_size, TIME
        red, blue = (np.full((8, 8, 3), colour, np.uint16) * 257 for colour in ((200, 40, 40), (40, 40, 200)))
        cache.listed({first: signature, second: signature})
        cache.put(first, signature, 168, red)
        cache.put_look(first, signature, 168, red, 'abc')
        cache.put(second, signature, 168, blue)
        exchange(first, second)
        for path, wanted in ((first, blue), (second, red)):
            self.assertLess(np.abs(cache.get(path, signature, 168).astype(int) - wanted).max(), 2000)
        self.assertIsNone(cache.get_look(first, signature, 168, 'abc'))

    def test_a_photo_that_shares_its_time_with_no_other_has_the_name_it_had(self):
        """Its picture is found again, and nothing is read from the photo to look for it."""
        cache, (first, second) = ThumbnailCache(self.folder / 't'), self.jpegs()
        size = first.stat().st_size
        picture = np.full((8, 8, 3), 30000, np.uint16)
        before = cache._file(first, (size, TIME), 168)              # (without `listed`: as up to 3.1.0)
        cache.listed({first: (size, TIME), second: (size, TIME + 1), self.folder / 'sub' / 'a.jpg': (size, TIME)})
        self.assertEqual(cache._file(first, (size, TIME), 168), before)
        cache.put(first, (size, TIME), 168, picture)
        first.unlink()
        self.assertIsNotNone(cache.get(first, (size, TIME), 168))
        cache.listed({second: (size, TIME)})
        self.assertIsNone(cache._file(first, (size, TIME), 168))    # (in doubt, and it cannot be looked at)
        self.assertIsNone(cache.get(first, (size, TIME), 168))
        cache.put(first, (size, TIME), 168, picture)
        self.assertEqual(content_of(second), content_of(second))

    def test_the_numbers_under_the_histogram(self):
        first, second = self.jpegs()
        capture_info.cached(first), capture_info.cached(second)
        with patch.object(capture_info, 'read', lambda path: replace(capture_info.EMPTY, model=content_of(path))):
            exchange(first, second)
            self.assertEqual(capture_info.cached(first).model, content_of(first))
            self.assertEqual(capture_info.cached(second).model, content_of(second))


if __name__ == '__main__':
    unittest.main()
