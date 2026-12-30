"""3.2 (1-3): a photo of fewer than 8 pixels a side could not be exported with the content guard (柔和風格建議).

`content_guard.region_planes` raised its working size to at least 8 pixels a side and left the photo as it was, so that
the two did not fit together (6 x 9 against 8 x 9). A photo that need not be made smaller is worked on in its own size."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402

from tone_relay import content_guard  # noqa: E402
from tone_relay.color import Color, build_cube, fit_match  # noqa: E402
from tone_relay.edit_state import EditSettings  # noqa: E402
from tone_relay.exports import Formats, export_photo  # noqa: E402
from tone_relay.imaging import Optics, load_photo  # noqa: E402
from tone_relay.preview import PreviewRenderer  # noqa: E402
from tone_relay.retouch import Retouch  # noqa: E402

SMALL = (1, 1), (1, 9), (6, 9), (9, 6)          # height, width


def pixels(shape, seed=5):
    return np.random.default_rng(seed).integers(3000, 60000, (*shape, 3), dtype=np.uint16)


MATCH = fit_match(pixels((60, 80), 1), pixels((60, 80), 2) // 2, 'scene')


class SmallPhotos(unittest.TestCase):
    def test_the_planes_have_the_size_of_the_photo(self):
        guard = content_guard.ContentGuard()
        for shape in ((1, 1), (6, 9), (8, 11)):
            with self.subTest(shape):
                image = pixels(shape)
                planes, work = content_guard.region_planes(image)
                self.assertIs(work, image)
                self.assertEqual({plane.shape for plane in planes.values()}, {shape})
                weight = content_guard.spatial_weight(image, guard)
                self.assertEqual(weight.shape, shape)
                self.assertTrue(np.isfinite(weight).all())

    def test_a_large_one_is_still_made_smaller(self):
        """Also one that is a line: its working size has at least 8 pixels a side, and the picture has that size too."""
        limit, content_guard.GUARD_MAX_PIXELS = content_guard.GUARD_MAX_PIXELS, 3000
        self.addCleanup(setattr, content_guard, 'GUARD_MAX_PIXELS', limit)
        for shape, wanted in (((90, 120), (47, 63)), ((3, 4000), (8, 2000))):
            planes, work = content_guard.region_planes(pixels(shape))
            self.assertEqual((work.shape[:2], {plane.shape for plane in planes.values()}), (wanted, {wanted}))

    def test_they_are_exported_and_shown(self):
        guard = content_guard.ContentGuard(neutral=.4, dark=.3, saturated=.2)
        state = EditSettings(match=MATCH, match_guard=guard)
        cube = build_cube(MATCH, state.tone / 100, state.chroma / 100, state.skin / 100, state.grade)
        with TemporaryDirectory(ignore_cleanup_errors=True) as name:
            folder = Path(name).resolve()
            for shape in SMALL:
                with self.subTest(shape):
                    source = folder / f'{shape[0]}x{shape[1]}.png'
                    Image.fromarray((pixels(shape) >> 8).astype(np.uint8)).save(source)
                    files = export_photo(source, folder, source.stem, Formats(jpeg=True, tiff=True), cube,
                                         state=state)
                    self.assertEqual(len(files), 2)
                    for file in files:
                        self.assertEqual(load_photo(file).image.shape[:2], shape, file.name)
            shown = PreviewRenderer(scopes=False).render(
                load_photo(folder / '6x9.png', 1560).image,
                (MATCH, state.tone / 100, state.chroma / 100, state.skin / 100, Color(), guard),
                Optics(), Retouch(), (), None, state.film)
            self.assertEqual(shown[0].shape[:2], (6, 9))


if __name__ == '__main__':
    unittest.main()
