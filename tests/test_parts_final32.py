"""3.2: a match on parts of the person, in the window as the file has it (tone_relay/parts_final.py). The preview laid the match on
the reduced photo, the file reduces nothing: in patterns a pixel or two wide they were apart. Numbers from photos:
docs/studio/PORTRAIT-3.2.md."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic, sleep
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import cv2  # noqa: E402
import numpy as np  # noqa: E402
import tifffile  # noqa: E402
from PySide6.QtCore import QSettings  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from test_match_region33 import MODELS, PERSON, recoloured  # noqa: E402
from tone_relay import desktop, match_region as M, parts_final as F  # noqa: E402
from tone_relay.color import Color, fit_match  # noqa: E402
from tone_relay.film import Film  # noqa: E402
from tone_relay.imaging import Optics, Photo, load_photo, resize_photo  # noqa: E402
from tone_relay.preview import PreviewRenderer  # noqa: E402
from tone_relay.retouch import Retouch  # noqa: E402


def braided(side=3600):
    """The person of the tests, large, in a costume with gold and dark threads a pixel or two wide."""
    photo = cv2.resize(load_photo(PERSON).image, (side, side), interpolation=cv2.INTER_CUBIC).astype(np.float32) / 65535
    y, x = np.mgrid[:side, :side]
    threads = (((x + y) // 2 % 3 == 0) ^ (x // 3 % 4 == 0))[..., None]
    below = np.clip((y - .62 * side) / (.02 * side), 0, 1)[..., None]
    pattern = np.where(threads, np.float32((.95, .74, .22)), np.float32((.10, .04, .16)))
    return np.uint16(np.clip(photo * (1 - .8 * below) + pattern * .8 * below, 0, 1) * 65535 + .5)


def apart(first, second):
    """The share of the pixels that are more than 4 of 255 apart."""
    return float((np.abs(first.astype(int) - second).max(-1) > 4 * 257).mean())


@MODELS
class Picture(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.full = braided()
        cls.frame = resize_photo(cls.full, 1560)
        reference = recoloured(load_photo(PERSON).image)
        parts = M.on_photo(cls.frame, Retouch(), (), None)
        match = M.fit(fit_match(cls.frame, reference, 'scene'), parts, M.Reference((reference,)), 'scene')
        colour = match, .65, .85, .4, Color(), None, ('clothes', 'hair')
        cls.settings = colour, Optics(), Retouch(), (), None, Film()

    def test_it_is_nearer_to_the_file(self):
        view = PreviewRenderer(gpu=False, scopes=False).render(self.full, *self.settings, origin=self.frame)[0]     # (= the file)
        file = resize_photo(view, 1560)
        preview = PreviewRenderer(gpu=False, scopes=False).render(self.frame, *self.settings)[0]
        photo = Photo('a', self.frame, self.full.shape[1::-1], False)
        larger = F.larger_frame(photo, None, (None, None), self.full)
        self.assertEqual(larger.shape, (3120, 3120, 3))
        final = F.as_the_file(PreviewRenderer(gpu=False, scopes=False), larger, self.frame, self.settings, self.full.shape[:2])
        self.assertEqual((final.shape, final.dtype), (preview.shape, preview.dtype))
        before, after = apart(preview, file), apart(final, file)
        self.assertGreater(before, .005)
        self.assertLess(after, .7 * before)              # (threads of one pixel; on photos a tenth)

    def test_a_frame_that_is_there_is_used(self):
        half = resize_photo(self.full, 2600)
        photo = Photo('a', self.frame, self.full.shape[1::-1], True, wide=half, wide_shape=half.shape[:2])
        self.assertIs(F.larger_frame(photo, None, (None, None)), half)                     # (no file is read: there is none)

    def test_reducing_in_two_steps_is_reducing_in_one(self):
        noise = np.random.default_rng(5).integers(0, 65536, (4856 // 2, 3239 // 2, 3), np.uint16)      # (sides that do not divide)
        frame = resize_photo(noise, 780)
        photo = Photo('a', frame, noise.shape[1::-1], False)
        twice = F.larger_frame(photo, None, (None, None), noise)
        self.assertEqual(twice.shape, (2 * frame.shape[0], 2 * frame.shape[1], 3))
        again = cv2.resize(twice, frame.shape[1::-1], interpolation=cv2.INTER_AREA)
        self.assertLess(np.abs(again.astype(int) - frame).max(), 40)


@MODELS
class Window(unittest.TestCase):
    def wait(self, predicate, message, seconds=240):
        end = monotonic() + seconds
        while monotonic() < end:
            self.app.processEvents()
            if predicate():
                return
            sleep(.004)
        self.fail(message)

    def settled(self):
        w = self.w
        self.wait(lambda: (w.current is not None and w.current.photo is not None and w.preview_pixels is not None
                           and not w.preview_running and w.last_preview == w.preview_revision
                           and not w.matching and not w.reference_loading), 'settled preview')

    def setUp(self):
        self.app = QApplication.instance() or QApplication([])
        self.app.setQuitOnLastWindowClosed(False)
        folder = TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name).resolve()
        tifffile.imwrite(self.folder / 'a.tif', braided(), photometric='rgb')
        tifffile.imwrite(self.folder / 'reference.tif', recoloured(load_photo(PERSON).image), photometric='rgb')
        self.w = desktop.MainWindow(settings=QSettings(str(self.folder / 'p.ini'), QSettings.Format.IniFormat), data_dir=self.folder / 'data')
        self.w._alert = lambda *said: self.fail(said)
        self.w.warm_full = False
        self.addCleanup(self.close)
        self.w.show()
        self.w.same_scene_toggle.setChecked(False)
        self.w.add_files([str(self.folder / 'a.tif')])
        self.settled()

    def close(self):
        w = self.w
        w._save_catalog()
        self.wait(lambda: not w.pending_saves and not w.jobs and not w.thumbnail_running, 'jobs')
        w.close()
        self.wait(lambda: not w.isVisible(), 'close')
        w.deleteLater()

    def test_the_preview_is_there_first_and_the_file_s_follows(self):
        w = self.w
        w._load_reference(self.folder / 'reference.tif', paths=(), weights=())
        self.wait(lambda: not w.reference_loading, 'reference')
        w.match_button.click()
        self.settled()
        self.assertFalse(w._parts_wanted())                 # (a match of the whole photo: as before)
        w.region_row.group.button(3).click()
        self.settled()
        first = w.preview_pixels.copy()
        self.wait(lambda: w.parts_shown == (w.current, w.preview_revision), 'the picture as in the file')
        final = w.preview_pixels
        self.assertEqual(final.shape, first.shape)
        self.assertGreater(apart(first, final), .001)
        self.assertLess(np.abs(first.astype(int) - final).mean(), 257 * 6)
        self.assertEqual(w.current.photo.image.shape, final.shape)
        frame = w.parts_kept[2]
        # A slider: the preview at once, then again the file's, from the frame that is there.
        revision = w.preview_revision
        w._change_photo('強度', tone=40)
        w._queue_preview()
        self.wait(lambda: w.preview_revision != revision, 'the change')
        self.wait(lambda: w.parts_shown == (w.current, w.preview_revision), 'the picture as in the file, once more')
        self.assertIs(w.parts_kept[2], frame)
        w.region_row.group.button(0).click()                # the whole photo again: nothing is drawn behind it
        self.settled()
        self.assertFalse(w._parts_wanted())
        self.assertIsNone(w.parts_kept)

    def test_closing_while_it_is_drawn(self):
        w = self.w
        w._load_reference(self.folder / 'reference.tif', paths=(), weights=())
        self.wait(lambda: not w.reference_loading, 'reference')
        w.match_button.click()
        self.settled()
        w.region_row.group.button(3).click()
        self.wait(lambda: w.parts_stop is not None, 'under way')


if __name__ == '__main__':
    unittest.main()
