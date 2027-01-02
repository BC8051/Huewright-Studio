"""Studio 2.5 (2026-12-24): the read-ahead of the neighbouring photos does not ask again for a photo that failed.

Found through hosted run 51391853616: `test_smooth_drag25.Editor.test_zoomed_in_effect_drag_shows_full_size_pixels`
failed on the Windows and the Intel Mac runner. Windows of earlier test modules, closed but still alive in the
one test process, kept asking for a neighbouring photo whose folder had been removed: every failure started the
read-ahead again at once, without end, and the interface thread of the window under test was kept busy (drag
frames took 130 to 195 ms instead of 23 to 45 here). The same loop ran in the editor itself beside any photo
that could not be opened.
"""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic, sleep
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402
from PySide6.QtCore import QSettings  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402


class ReadAhead(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setQuitOnLastWindowClosed(False)

    def wait(self, predicate, message, seconds=120):
        end = monotonic() + seconds
        while monotonic() < end:
            self.app.processEvents()
            if predicate():
                return
            sleep(.004)
        self.fail(message)

    def spin(self, seconds):
        end = monotonic() + seconds
        while monotonic() < end:
            self.app.processEvents()
            sleep(.004)

    def settled(self):
        w = self.w
        self.wait(lambda: (w.current is not None and w.current.photo is not None and w.preview_pixels is not None
                           and not w.preview_running and w.last_preview == w.preview_revision), 'settled preview')

    def setUp(self):
        import tone_relay.desktop as desktop
        folder = TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        os.environ['XDG_DATA_HOME'] = os.environ['XDG_CONFIG_HOME'] = folder.name
        self.w = desktop.MainWindow(settings=QSettings(str(self.folder / 'p.ini'), QSettings.Format.IniFormat),
                                    data_dir=folder.name)
        self.alerts = []
        self.w._alert = lambda title, error: self.alerts.append(title)
        self.w.show()
        self.addCleanup(self.close_window)
        self.asked = []
        load = self.w._load_source
        self.w._load_source = lambda shot: (self.asked.append(shot.path.name), load(shot))[1]

    def close_window(self):
        w = self.w
        w.warm_timer.stop()
        w._save_catalog()
        self.wait(lambda: not w.pending_saves and not w.jobs and not w.thumbnail_running, 'jobs')
        w.close()
        self.wait(lambda: not w.isVisible(), 'close')
        w.deleteLater()

    def photo(self, name, seed=0):
        Image.fromarray(np.random.default_rng(seed).integers(40, 200, (300, 400, 3), dtype=np.uint8)).save(self.folder / name)
        return str(self.folder / name)

    def test_a_neighbour_that_cannot_be_opened_is_asked_for_once(self):
        w = self.w
        good = self.photo('a.jpg')
        broken = self.folder / 'b.jpg'
        broken.write_bytes(b'not a picture')
        w.add_files([good, str(broken)])
        self.wait(lambda: len(w.photos) == 2, 'two photos listed')
        w.list.setCurrentRow(0)
        self.wait(lambda: w.current is w.photos[0], 'first photo')
        self.settled()
        other = w.photos[1]
        self.wait(lambda: other in w.load_failed and other not in w.loading, 'the read-ahead tried the neighbour')
        self.spin(.8)
        self.assertEqual(self.asked.count('b.jpg'), 1)              # before: again and again, as fast as it failed
        self.assertEqual(self.alerts, [])                           # nothing is reported for a photo not on screen
        self.assertIsNone(other.photo)
        w.list.setCurrentRow(1)                                     # choosing it tries again, and says why it failed
        self.wait(lambda: self.alerts, 'the failure is reported once the photo is chosen')
        self.assertEqual(self.asked.count('b.jpg'), 2)
        self.spin(.4)
        self.assertEqual(self.asked.count('b.jpg'), 2)
        w.list.setCurrentRow(0)                                     # back on the good photo: still left alone
        self.wait(lambda: w.current is w.photos[0], 'first photo again')
        self.settled()
        self.spin(.5)
        self.assertEqual(self.asked.count('b.jpg'), 2)

    def test_a_photo_that_opens_later_is_read_ahead_again(self):
        w = self.w
        good = self.photo('a.jpg')
        later = self.folder / 'b.jpg'
        later.write_bytes(b'not yet')
        w.add_files([good, str(later)])
        self.wait(lambda: len(w.photos) == 2, 'two photos listed')
        w.list.setCurrentRow(0)
        self.settled()
        other = w.photos[1]
        self.wait(lambda: other in w.load_failed and other not in w.loading, 'the read-ahead tried the neighbour')
        self.photo('b.jpg', 3)
        w.list.setCurrentRow(1)
        self.wait(lambda: other.photo is not None, 'the photo opens once it can be read')
        self.assertNotIn(other, w.load_failed)

    def test_a_closed_window_reads_nothing_ahead(self):
        w = self.w
        w.add_files([self.photo(f'p{index}.jpg', index) for index in range(3)])
        self.wait(lambda: len(w.photos) == 3, 'three photos listed')
        w.list.setCurrentRow(1)
        self.wait(lambda: w.current is w.photos[1] and w.current.photo is not None, 'the middle photo')
        self.wait(lambda: not w.jobs and not w.thumbnail_running, 'jobs')
        w.close()
        self.wait(lambda: not w.isVisible(), 'close')
        self.assertTrue(w.closed)
        asked = len(self.asked)
        for shot in w.photos:                                       # as when the photos have gone with their folder
            if shot is not w.current:
                shot.photo = None
        w._prefetch_neighbours()
        self.spin(.3)
        self.assertEqual(len(self.asked), asked)

    def flip(self, count, rest):
        """`count` photos gone through from the last to the first, `rest` seconds on each, each 0.5 s of development; gives (the seconds
        until the one he stops at is there, the names that were begun)."""
        import tone_relay.desktop as desktop
        w = self.w
        w.add_files([self.photo(f'f{index:02}.jpg', index) for index in range(count)])
        self.wait(lambda: len(w.photos) == count, 'listed')
        w.list.setCurrentRow(count - 1)
        self.settled()
        self.wait(lambda: not w.jobs and not w.thumbnail_running, 'jobs')
        w.loaded_previews.clear()
        for shot in w.photos:
            shot.photo = shot.compare_photo = shot.decoded_options = shot.analysis = None
        begun, load = [], desktop.load_photo

        def slow(path, *more, progress=None, **named):
            begun.append(Path(path).name)
            for step in range(5):
                sleep(.1)
                if progress is not None:
                    progress('x', step, 5)
            return load(path, *more, progress=progress, **named)
        with mock.patch.object(desktop, 'load_photo', slow):
            for row in range(count - 2, -1, -1):
                w.list.setCurrentRow(row)
                self.spin(rest)
            chosen, began = w.current, monotonic()
            self.assertEqual(chosen.path.name, 'f00.jpg')
            self.wait(lambda: chosen.photo is not None, 'the photo he stopped at')
            waited = monotonic() - began
            self.settled()
            self.wait(lambda: not w.jobs and not w.loading, 'the rest')
        self.assertEqual(self.alerts, [])
        self.assertEqual(w.load_failed, set())
        return waited, begun

    def test_photos_that_are_only_passed_do_not_stand_in_the_way(self):
        """Owner, 2027-01-02, 3.2.0: going from the last photo to the first, the one he stopped at took some 20 s: each photo on the way
        was developed first."""
        waited, begun = self.flip(16, .05)
        self.assertLess(waited, 2.)                                 # (before: 16 x 0.5 s on two threads, 4 s)
        self.assertLess(len(begun), 6)
        # At a slower pace each is begun and given up.
        for shot in self.w.photos:
            self.assertNotIn(shot, self.w.load_stops)

    def test_a_photo_that_is_passed_and_chosen_again_is_shown(self):
        w = self.w
        self.flip(4, .05)
        for shot in w.photos:
            shot.photo = shot.compare_photo = shot.decoded_options = None
        w.loaded_previews.clear()
        for row in (2, 1, 2, 3, 2):
            w.list.setCurrentRow(row)
            self.spin(.02)
        self.wait(lambda: w.current.photo is not None, 'the photo that was passed twice')
        self.assertEqual(w.current.path.name, 'f02.jpg')
        self.settled()


if __name__ == '__main__':
    unittest.main()
