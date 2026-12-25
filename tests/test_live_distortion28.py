"""Studio 2.8 (2026-12-24): the Distortion slider follows the drag.

`RawOptions.distortion` bends the loaded frame, so the photo is loaded again when the slider is let go; until then
the canvas showed nothing of the drag. Now the picture on the canvas follows at once: the settled preview, bent
from the distortion it has to the one the slider says (`geometry.redistort`), an approximation that the loaded
photo replaces when the slider is let go.
"""
from dataclasses import replace
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic, sleep
import unittest
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402
from PySide6.QtCore import QSettings  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from tone_relay import geometry as geo  # noqa: E402
from tone_relay.raw_engine import LEGACY  # noqa: E402


def waves(height=420, width=640, dtype=np.uint16):
    """A smooth picture with structure everywhere (so that a bend shows everywhere)."""
    y, x = np.mgrid[:height, :width].astype(np.float32)
    light = 30000 + 14000 * np.sin(x / 23.) * np.cos(y / 19.)
    frame = light[..., None] * np.array([1., .9, .8], np.float32)
    return frame.astype(np.uint16) if dtype == np.uint16 else (frame / 257).astype(np.uint8)


def pixels_of(image):
    """A canvas image (RGBX64) as an array of its three colours."""
    rows = np.frombuffer(image.constBits(), np.uint16).reshape(image.height(), image.bytesPerLine() // 2)
    return rows[:, :image.width() * 4].reshape(image.height(), image.width(), 4)[..., :3].copy()


class Bend(unittest.TestCase):
    def inner(self, frame, share=.12):
        edge = max(8, round(share * min(frame.shape[:2])))
        return frame[edge:-edge, edge:-edge].astype(np.int64)

    def test_a_bent_frame_bent_again_is_the_frame_bent_once(self):
        frame = waves()
        for shown, wanted in ((0, 40), (0, -60), (30, 70), (70, 30), (-50, 20), (20, -50), (-80, -15), (100, -100)):
            again = geo.redistort(geo.distort(frame, shown), shown, wanted)
            once = geo.distort(frame, wanted)
            self.assertEqual((again.shape, again.dtype), (once.shape, once.dtype))
            apart = np.abs(self.inner(again) - self.inner(once))
            moved = np.abs(self.inner(geo.distort(frame, shown)) - self.inner(once)).mean()
            # Away from the border the two differ by what interpolating twice costs (measured: 13 to 17 on
            # average and 92 at most, of a swing of 28000), a small part of what the bend itself moves (454 to 5987).
            self.assertLess(apart.mean(), 40, (shown, wanted))
            self.assertLess(apart.max(), 300, (shown, wanted))
            self.assertLess(apart.mean(), .08 * moved, (shown, wanted))

    def test_the_same_amount_is_the_frame_itself_and_any_frame_keeps_its_shape(self):
        frame = waves()
        self.assertIs(geo.redistort(frame, 35, 35), frame)
        self.assertIs(geo.redistort(frame, 0, 0), frame)
        grey = waves(dtype=np.uint8)[..., 0]
        self.assertEqual((geo.redistort(grey, 0, 50).shape, geo.redistort(grey, 0, 50).dtype), (grey.shape, np.uint8))
        tall = np.random.default_rng(3).integers(0, 255, (700, 90, 3), dtype=np.uint8)      # more rows than one pass
        self.assertEqual(geo.redistort(tall, 10, -40).shape, tall.shape)
        flat = np.full((300, 500, 3), 30000, np.uint16)
        for shown, wanted in ((0, 100), (100, -100), (-100, 100), (-40, 0)):                # nothing comes in from outside
            bent = geo.redistort(flat, shown, wanted)
            self.assertEqual((int(bent.min()), int(bent.max())), (30000, 30000), (shown, wanted))
        marked = np.zeros((301, 501), np.uint8)
        marked[150, 250] = 255
        self.assertEqual(np.unravel_index(geo.redistort(marked, 30, 80).argmax(), marked.shape), (150, 250))   # the centre stays

    def test_from_the_unbent_frame_it_is_the_bend_itself(self):
        frame = waves()
        for amount in (-70, 45):
            apart = np.abs(geo.redistort(frame, 0, amount).astype(np.int64) - geo.distort(frame, amount))
            self.assertLess(apart.mean(), 40, amount)               # (linear against cubic interpolation)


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

    def settled(self):
        w = self.w
        self.wait(lambda: (w.current is not None and w.current.photo is not None and w.preview_pixels is not None
                           and not w.preview_running and not w.preview_timer.isActive()
                           and w.last_preview == w.preview_revision
                           and w.current.decoded_options == (w.current.raw, w.current.negative)), 'settled preview')

    def setUp(self):
        import tone_relay.desktop as desktop
        self.desktop = desktop
        folder = TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name).resolve()
        os.environ['XDG_DATA_HOME'] = os.environ['XDG_CONFIG_HOME'] = folder.name
        self.loads = []
        real = desktop.load_photo

        def counted(path, preview_side=None, **options):
            self.loads.append(options.get('raw_options', LEGACY).distortion)
            return real(path, preview_side, **options)
        patcher = patch.object(desktop, 'load_photo', counted)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.w = w = desktop.MainWindow(settings=QSettings(str(self.folder / 'p.ini'), QSettings.Format.IniFormat),
                                        data_dir=folder.name)
        w._alert = lambda title, error: self.fail(f'{title}: {error}')
        w.resize(1300, 850)
        w.show()
        self.addCleanup(self.close_window)
        self.path = self.folder / 'p.png'
        Image.fromarray(waves(800, 1200, np.uint8)).save(self.path)
        w.add_files([str(self.path)])
        self.settled()
        self.shot, self.canvas = w.current, w.canvas
        w.key_actions['crop'].trigger()
        self.app.processEvents()
        self.knob = w.geometry_knobs['distortion']

    def close_window(self):
        w = self.w
        self.knob.slider.setSliderDown(False)
        w.warm_timer.stop()
        w._save_catalog()
        self.wait(lambda: not w.pending_saves and not w.jobs and not w.thumbnail_running, 'jobs')
        w.close()
        self.wait(lambda: not w.isVisible(), 'close')
        w.deleteLater()

    def pump(self, ms=150):
        end = monotonic() + ms / 1000
        while monotonic() < end:
            self.app.processEvents()
            sleep(.004)

    def test_the_picture_follows_the_drag_and_the_loaded_photo_replaces_it(self):
        w, shot, canvas, knob = self.w, self.shot, self.canvas, self.knob
        settled, photo, loads, steps = w.preview_pixels.copy(), shot.photo, len(self.loads), len(w.undo_history)
        first = pixels_of(canvas.after)
        np.testing.assert_array_equal(first, settled)
        knob.slider.setSliderDown(True)
        shown = []
        for value in (20, 45, 60):
            knob.slider.setValue(value)
            # At once, in the call itself: the canvas has the picture bent that far.
            now = pixels_of(canvas.after)
            np.testing.assert_array_equal(now, geo.redistort(settled, 0., float(value)))
            shown.append(now)
            self.pump(60)                       # and nothing replaces it meanwhile (no drag frame of the unbent picture)
            np.testing.assert_array_equal(pixels_of(canvas.after), now)
            self.assertIsNone(canvas.live_after)
        self.assertGreater(np.abs(shown[0].astype(int) - first).mean(), 300)
        self.assertGreater(np.abs(shown[2].astype(int) - shown[0]).mean(), 300)
        # Nothing beyond what a drag records: no load, no step in the history yet, the photo's frame as it was.
        self.assertEqual((len(self.loads), len(w.undo_history)), (loads, steps))
        self.assertIs(shot.photo, photo)
        self.assertEqual((shot.raw.distortion, shot.decoded_options[0].distortion), (60., 0.))
        np.testing.assert_array_equal(w.preview_pixels, settled)
        self.assertEqual(w.preview_caption.text(), '快速預覽 · 鬆開後處理')

        knob.slider.setSliderDown(False)        # let go: one step, and the photo is loaded again
        self.assertEqual((shot.raw.distortion, len(w.undo_history)), (60., steps + 1))
        self.assertIs(w.stage_stack.currentWidget(), canvas)        # the bent picture stays until it is there
        np.testing.assert_array_equal(pixels_of(canvas.after), shown[2])
        self.settled()
        fresh = self.desktop.load_photo(self.path, self.desktop.PREVIEW, raw_options=shot.raw, negative=shot.negative)
        np.testing.assert_array_equal(shot.photo.image, fresh.image)            # the real bend, not the approximation
        np.testing.assert_array_equal(pixels_of(canvas.after), w.preview_pixels)
        # What was shown during the drag was close to it away from the border.
        edge = 120
        apart = np.abs(shown[2][edge:-edge, edge:-edge].astype(int) - w.preview_pixels[edge:-edge, edge:-edge])
        moved = np.abs(settled[edge:-edge, edge:-edge].astype(int) - w.preview_pixels[edge:-edge, edge:-edge])
        self.assertLess(apart.mean(), .05 * moved.mean())

        # A second drag starts from the bent photo.
        settled = w.preview_pixels.copy()
        knob.slider.setSliderDown(True)
        knob.slider.setValue(-30)
        np.testing.assert_array_equal(pixels_of(canvas.after), geo.redistort(settled, 60., -30.))
        knob.slider.setSliderDown(False)
        self.settled()
        self.assertEqual((shot.raw.distortion, len(w.undo_history)), (-30., steps + 2))
        w._undo()
        self.wait(lambda: shot.raw.distortion == 60. and shot.photo is not None, 'undone')
        self.settled()
        np.testing.assert_array_equal(shot.photo.image, fresh.image)

    def test_a_drag_that_ends_where_it_began_leaves_everything_as_it_was(self):
        w, shot, canvas, knob = self.w, self.shot, self.canvas, self.knob
        settled, before, photo, loads, steps = w.preview_pixels.copy(), canvas.before, shot.photo, len(self.loads), len(w.undo_history)
        original = pixels_of(before)
        knob.slider.setSliderDown(True)
        knob.slider.setValue(35)
        if canvas.mode != 'after':                                  # the other side of a comparison bends with it
            self.assertGreater(np.abs(pixels_of(canvas.before).astype(int) - original).mean(), 300)
        knob.slider.setValue(0)
        np.testing.assert_array_equal(pixels_of(canvas.after), settled)
        knob.slider.setSliderDown(False)
        self.settled()
        self.assertEqual((len(self.loads), len(w.undo_history), shot.raw.distortion), (loads, steps, 0.))
        self.assertIs(shot.photo, photo)
        np.testing.assert_array_equal(pixels_of(canvas.before), original)
        np.testing.assert_array_equal(pixels_of(canvas.after), settled)
        np.testing.assert_array_equal(w.preview_pixels, settled)

    def test_a_value_set_without_a_drag_loads_the_photo_as_before(self):
        w, shot, knob = self.w, self.shot, self.knob
        steps = len(w.undo_history)
        with patch.object(geo, 'redistort', side_effect=AssertionError('no drag')):
            knob.slider.setValue(25)
            self.wait(lambda: shot.photo is not None and shot.decoded_options == (shot.raw, shot.negative), 'loaded')
            self.settled()
        self.assertEqual((shot.raw, len(w.undo_history)), (replace(LEGACY, distortion=25.), steps + 1))


if __name__ == '__main__':
    unittest.main()
