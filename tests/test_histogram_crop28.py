"""Studio 2.8 (2026-12-24): the histogram is of the picture as it is shown.

Ledger geometry_25, "not done": "the histogram shows the uncropped, unturned picture". The histogram was given
the settled preview, the whole developed frame. It now counts that frame through the photo's geometry and
inside its crop, and follows a crop, a turn or a Geometry slider at once: none of them makes a new preview.
While the crop tool is open the whole frame is on screen; the histogram is then of the window being drawn, of
what will be kept.
"""
from dataclasses import replace
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic, sleep
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402
from PySide6.QtCore import QSettings  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from tone_relay import look_thumbnail  # noqa: E402
from tone_relay.geometry import Geometry  # noqa: E402

DARK, LIGHT = 40, 215           # the left and the right half of the test picture (8-bit grey)


def halves(width=600, height=400):
    """Dark on the left, light on the right; a mid-grey bar along the top quarter of the right half."""
    picture = np.full((height, width, 3), DARK, np.uint8)
    picture[:, width // 2:] = LIGHT
    picture[:height // 4, width // 2:] = 128
    return picture


def share(counts, low, high):
    """The share of the red channel's pixels in the bins of 8-bit values low..high (bins are 4 values wide)."""
    red = counts[0].astype(np.float64) ** 2             # (the widget keeps square roots)
    return float(red[low // 4:high // 4 + 1].sum() / red.sum())


class Shown(unittest.TestCase):
    """look_thumbnail.shown: what the histogram counts."""

    def test_neither_crop_nor_geometry_is_the_frame_itself(self):
        frame = np.zeros((40, 60, 3), np.uint16)
        self.assertIs(look_thumbnail.shown(frame, Geometry(), (0., 0., 1., 1.)), frame)

    def test_the_crop_is_a_window_of_the_turned_picture(self):
        frame = (halves(60, 40).astype(np.uint16)) * 257
        left = look_thumbnail.shown(frame, Geometry(), (0., 0., .5, 1.))
        self.assertEqual(left.shape, (40, 30, 3))
        self.assertTrue((left == DARK * 257).all())
        turned = look_thumbnail.shown(frame, Geometry(turns=1), (0., 0., 1., 1.))
        self.assertEqual(turned.shape, (60, 40, 3))
        # A quarter turn clockwise puts the dark left half on top; the top half of that is all dark.
        top = look_thumbnail.shown(frame, Geometry(turns=1), (0., 0., 1., .5))
        self.assertEqual(top.shape, (30, 40, 3))
        self.assertTrue((top == DARK * 257).all())
        self.assertEqual(np.sort(turned.reshape(-1)).tolist(), np.sort(frame.reshape(-1)).tolist())   # same pixels


class Window(unittest.TestCase):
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

    def spin(self, seconds=.2):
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
        self.folder = Path(folder.name).resolve()
        os.environ['XDG_DATA_HOME'] = os.environ['XDG_CONFIG_HOME'] = folder.name
        names = []
        for index in range(2):
            picture = halves() if index == 0 else halves()[:, ::-1]
            Image.fromarray(np.ascontiguousarray(picture)).save(self.folder / f'p{index}.png')
            names.append(str(self.folder / f'p{index}.png'))
        self.w = w = desktop.MainWindow(settings=QSettings(str(self.folder / 'p.ini'), QSettings.Format.IniFormat),
                                        data_dir=folder.name)
        w.background_looks = False
        w._alert = lambda title, error: self.fail(f'{title}: {error}')
        w.show()
        self.addCleanup(self.close_window)
        w.add_files(names)
        self.wait(lambda: len(w.photos) == 2, 'photos listed')
        w.list.setCurrentRow(0)
        self.wait(lambda: w.current is w.photos[0], 'first photo')
        self.settled()
        self.spin()
        self.previews = []
        start = w._start_preview
        w._start_preview = lambda: (self.previews.append(w.preview_revision), start())[1]

    def close_window(self):
        w = self.w
        w._finish_drag_edit()
        w.warm_timer.stop()
        w._save_catalog()
        self.wait(lambda: not w.pending_saves and not w.jobs and not w.thumbnail_running, 'jobs')
        w.close()
        self.wait(lambda: not w.isVisible(), 'close')
        w.deleteLater()

    def dark(self):
        return share(self.w.histogram.counts, DARK - 8, DARK + 8)

    def light(self):
        return share(self.w.histogram.counts, LIGHT - 8, LIGHT + 8)

    def crop(self, window):
        """Draw a crop with the tool and keep it."""
        w = self.w
        w.key_actions['crop'].trigger()
        self.spin(.05)
        self.assertIsNotNone(w.canvas.crop_edit)
        w.canvas.edit_crop(window)
        w._finish_crop(True, leave=True)
        self.spin()
        self.assertEqual(tuple(w.current.crop), tuple(window))
        self.assertIsNone(w.canvas.crop_edit)

    def test_the_whole_picture_at_first(self):
        self.assertAlmostEqual(self.dark(), .5, delta=.02)
        self.assertAlmostEqual(self.light(), .375, delta=.02)

    def test_a_crop_is_followed_without_a_new_preview(self):
        w = self.w
        self.crop((0., 0., .5, 1.))                                 # the dark half is kept
        self.assertGreater(self.dark(), .97)
        self.assertLess(self.light(), .01)
        self.crop((.5, .25, 1., 1.))                                # the light part below the bar
        self.assertGreater(self.light(), .97)
        self.assertLess(self.dark(), .01)
        self.assertEqual(self.previews, [])                         # no crop rendered the photo again
        w.undo_action.trigger()                                     # undo: the crop before, and its histogram
        self.spin()
        self.assertEqual(tuple(w.current.crop), (0., 0., .5, 1.))
        self.settled()
        self.spin()
        self.assertGreater(self.dark(), .97)
        w.undo_action.trigger()
        self.settled()
        self.spin()
        self.assertAlmostEqual(self.dark(), .5, delta=.02)

    def test_a_new_preview_keeps_the_crop(self):
        w = self.w
        self.crop((0., 0., .5, 1.))
        self.assertTrue(w._change_photo('test', grade=replace(w.current.grade, exposure=4.)))
        w._queue_preview(1)
        self.settled()
        self.spin()
        self.assertTrue(self.previews)
        counts = w.histogram.counts
        self.assertLess(share(counts, DARK - 8, DARK + 8), .05)     # brighter now
        red = counts[0].astype(np.float64) ** 2
        self.assertGreater(red.max() / red.sum(), .97)              # and still one tone: only the dark half
        self.assertLess(share(counts, 236, 255), .01)               # (the light half would be up here)

    def test_while_the_crop_tool_is_open_it_is_of_the_window_being_drawn(self):
        w = self.w
        w.key_actions['crop'].trigger()
        self.spin()
        self.assertIsNotNone(w.canvas.crop_edit)
        self.assertAlmostEqual(self.dark(), .5, delta=.02)          # the window is the whole frame at first
        w.canvas.edit_crop((0., 0., .25, 1.))                       # as dragging a handle: before it is kept
        self.spin()
        self.assertGreater(self.dark(), .97)
        w.canvas.edit_crop((.5, .25, 1., 1.))
        self.spin()
        self.assertGreater(self.light(), .97)
        w._finish_crop(False, leave=True)                           # cancelled: the photo's own crop again
        self.spin()
        self.assertEqual(tuple(w.current.crop), (0., 0., 1., 1.))
        self.assertAlmostEqual(self.dark(), .5, delta=.02)
        self.assertEqual(self.previews, [])

    def test_a_turn_moves_the_crop_with_the_picture_and_a_mirror_changes_what_it_keeps(self):
        w = self.w
        self.crop((0., 0., .5, 1.))                                 # the dark half
        w._turn_photo(1)                                            # the crop turns with the picture
        self.spin()
        self.assertEqual(w.current.geometry.turns % 4, 1)
        self.assertGreater(self.dark(), .97)
        # The same window on the mirrored picture is the other half.
        g = w.current.geometry
        self.assertTrue(w._change_photo('test', geometry=replace(g, flip=not g.flip)))
        w._sync()
        self.spin()
        self.assertLess(self.dark(), .01)
        self.assertEqual(self.previews, [])

    def test_a_geometry_slider_is_followed_during_the_drag(self):
        w = self.w
        # Straightened without the crop following: the corners the turn leaves empty are white in the picture.
        self.assertLess(share(w.histogram.counts, 248, 255), .001)
        gesture = object()
        g = replace(w.current.geometry, rotate=10.)
        self.assertTrue(w._change_photo('幾何', gesture=gesture, geometry=g))    # as a tick of the slider
        w.canvas.set_geometry(w.current.geometry)
        self.assertIsNotNone(w.drag_edit)
        self.spin()
        white = share(w.histogram.counts, 248, 255)
        self.assertGreater(white, .02)                              # followed before the slider is let go
        self.assertLess(white, .2)
        self.assertEqual(self.previews, [])                         # and without a render
        w._finish_drag_edit()
        self.settled()
        self.spin()
        self.assertAlmostEqual(share(w.histogram.counts, 248, 255), white, delta=.005)

    def test_another_photo_does_not_take_this_photos_crop(self):
        w = self.w
        self.crop((0., 0., .5, 1.))
        self.assertGreater(self.dark(), .97)
        before = w.histogram.counts.copy()
        w.list.setCurrentRow(1)
        self.wait(lambda: w.current is w.photos[1], 'second photo')
        # Until the new photo's preview has settled the histogram is left as it was (not the old frame through
        # the new photo's crop).
        if w.histogram_frame[0] is not w.current:
            self.assertTrue(np.array_equal(w.histogram.counts, before))
        self.settled()
        self.spin()
        self.assertIs(w.histogram_frame[0], w.current)
        self.assertAlmostEqual(self.dark(), .5, delta=.02)          # its own whole picture
        w.list.setCurrentRow(0)
        self.wait(lambda: w.current is w.photos[0], 'first photo again')
        self.settled()
        self.spin()
        self.assertGreater(self.dark(), .97)                        # and the first photo's crop when it is back

    def test_a_colour_drag_keeps_the_crop(self):
        w = self.w
        self.crop((0., 0., .5, 1.))
        frame = w.histogram_frame[1]
        whole = np.ascontiguousarray(frame)
        w._show_histogram(w.current, whole)                         # as a drag's frame arriving (the whole frame)
        self.assertGreater(self.dark(), .97)
        self.assertEqual(w.histogram_key[1], (0., 0., .5, 1.))

    def test_a_repaint_that_changes_nothing_counts_nothing(self):
        w = self.w
        calls = []
        counted = w.histogram.set_samples
        w.histogram.set_samples = lambda samples: (calls.append(1), counted(samples))[1]
        for _ in range(5):
            w.canvas.update()
            self.spin(.03)
        self.assertEqual(calls, [])
        w.canvas.set_crop((0., 0., .5, 1.))
        self.spin(.05)
        self.assertEqual(calls, [1])


if __name__ == '__main__':
    unittest.main()
