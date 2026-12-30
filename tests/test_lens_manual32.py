"""3.2: manual vignetting (編輯 › 細節 › 手動暗角) and the manual distortion beside it, for any photo.

At 0 nothing is stored and no pixel differs from 3.1. The lift gives way near white. The window, the 100 % view, the file and the batch
show the same; the canvas follows a held slider without the photo being loaded again."""
from dataclasses import replace
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic, sleep
import unittest
from unittest.mock import patch
import zlib

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import numpy as np  # noqa: E402
import tifffile  # noqa: E402
from PySide6.QtCore import QSettings  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from tone_relay import copy_settings, desktop, lens_manual  # noqa: E402
from tone_relay.batch import process_batch  # noqa: E402
from tone_relay.edit_state import EditSettings, decode_state, encode_state, newer_features  # noqa: E402
from tone_relay.exports import Formats  # noqa: E402
from tone_relay.film_negative import Negative  # noqa: E402
from tone_relay.imaging import load_photo  # noqa: E402
from tone_relay.raw_engine import LEGACY, RawOptions  # noqa: E402
from tone_relay.same_scene import decode_digest  # noqa: E402


def picture():
    """A sky that goes from blue to nearly white, over darker ground."""
    y, x = np.mgrid[:300, :450].astype(np.float32)
    light = np.where(y < 170, .55 + .44 * x / 450, .12 + .2 * (np.sin(x / 9) + 1))
    return np.rint(np.stack([light * .82, light * .92, light], -1) * 65535).astype(np.uint16)


class Shade(unittest.TestCase):
    def test_nothing_at_0(self):
        frame = picture()
        self.assertIs(lens_manual.shade(frame, 0.), frame)
        self.assertIs(lens_manual.shade(frame, 0., 20.), frame)

    def test_the_corners_get_lighter_or_darker_and_the_middle_stays(self):
        grey = np.full((401, 601, 3), 20000, np.uint16)
        linear = lambda code: ((code / 65535 + .055) / 1.055) ** 2.4            # noqa: E731
        for amount, stops in ((50, 1.), (-50, -1.), (-100, -2.)):
            shaded = lens_manual.shade(grey, amount)
            self.assertLessEqual(abs(int(shaded[200, 300, 0]) - 20000), 1)
            self.assertAlmostEqual(np.log2(linear(shaded[0, 0, 0] / 1) / linear(20000)), stops, places=2)
            self.assertAlmostEqual(np.log2(linear(shaded[200, 0, 0] / 1) / linear(20000)), stops * (300 / np.hypot(200, 300)) ** 2, places=2)
            np.testing.assert_array_equal(shaded, shaded[::-1, ::-1])
        near, far = (lens_manual.shade(grey, 60, midpoint)[200, 100, 0] for midpoint in (0, 100))
        self.assertGreater(near, far)

    def test_what_is_below_white_stays_below_and_keeps_its_hue(self):
        frame = picture()
        shaded = lens_manual.shade(frame, 100)
        self.assertEqual(int((shaded == 65535).sum()), int((frame == 65535).sum()))
        self.assertTrue((shaded.astype(int) >= frame.astype(int) - 1).all())
        plain = lens_manual._tables()[0]
        ratio = plain[shaded] / plain[frame]
        self.assertLess(np.ptp(ratio, axis=-1).max(), .004 * ratio.max())       # (all three channels by one factor)
        white = np.full((90, 120, 3), 65535, np.uint16)
        np.testing.assert_array_equal(lens_manual.shade(white, 100), white)
        steps = np.repeat(np.arange(0, 65536, 5, dtype=np.uint16)[None, :, None], 3, -1)
        same_place = lens_manual._shaded(np.tile(steps, (2, 1, 1)), np.full(lens_manual.STEPS, 3.))[0, :, 0].astype(int)
        self.assertTrue((np.diff(same_place) >= 0).all())

    def test_several_threads_make_the_same(self):
        frame = np.random.default_rng(2).integers(0, 65536, (333, 512, 3), dtype=np.uint16)
        np.testing.assert_array_equal(lens_manual.shade(frame, 70, 30, 4), lens_manual.shade(frame, 70, 30, 1))

    def test_the_canvas_while_the_slider_is_held(self):
        frame = picture()
        shown = lens_manual.shade(frame, 30, 40)
        for wanted in ((70., 40.), (-40., 60.), (30., 40.)):
            dragged = lens_manual.Held(shown, (30., 40.)).as_with(wanted)
            self.assertEqual(dragged.dtype, np.uint16)
            apart = np.abs(dragged.astype(int) - lens_manual.shade(frame, *wanted).astype(int)) / 257
            self.assertLess((apart.mean(), apart.max()), (4., 30.))


class Records(unittest.TestCase):
    def settings(self, state):
        return json.loads(zlib.decompress(encode_state(state)))['settings']

    def test_nothing_is_stored_at_0(self):
        data = self.settings(EditSettings())
        self.assertFalse({'vignetting', 'vignetting_midpoint'} & set(data['raw']))
        self.assertNotIn('features', data)
        self.assertEqual(decode_digest(LEGACY, Negative()), decode_digest(replace(LEGACY, vignetting=0.), Negative()))

    def test_it_is_stored_and_read(self):
        state = EditSettings(raw=replace(LEGACY, vignetting=-35., vignetting_midpoint=70.))
        data = self.settings(state)
        self.assertEqual((data['raw']['vignetting'], data['raw']['vignetting_midpoint'], data['features']), (-35., 70., {'lens_manual': 1}))
        self.assertEqual(decode_state(encode_state(state)).raw, state.raw)
        self.assertEqual(newer_features(data), {})
        self.assertEqual(copy_settings.modified(state), {'detail'})
        self.assertEqual(copy_settings.chosen(state, EditSettings(), {'detail'})['raw'].vignetting, -35.)
        self.assertNotEqual(decode_digest(LEGACY, Negative()), decode_digest(state.raw, Negative()))

    def test_odd_numbers(self):
        for bad in (dict(vignetting=101.), dict(vignetting=float('nan')), dict(vignetting_midpoint=-1.)):
            with self.assertRaises(ValueError):
                RawOptions(**bad)
        payload = json.loads(zlib.decompress(encode_state(EditSettings(raw=replace(LEGACY, vignetting=20.)))))
        payload['settings']['raw'].update(vignetting=900, vignetting_midpoint=-4)
        read = decode_state(zlib.compress(json.dumps(payload).encode())).raw
        self.assertEqual((read.vignetting, read.vignetting_midpoint), (100., 0.))


class Window(unittest.TestCase):
    def setUp(self):
        self.app = QApplication.instance() or QApplication([])
        self.app.setQuitOnLastWindowClosed(False)
        folder = TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name).resolve()
        tifffile.imwrite(self.folder / 'a.tif', picture(), photometric='rgb')
        self.w = desktop.MainWindow(settings=QSettings(str(self.folder / 'p.ini'), QSettings.Format.IniFormat), data_dir=self.folder / 'data')
        self.w._alert = lambda *said: self.fail(said)
        self.addCleanup(self.close)
        self.w.show()
        self.w.add_files([str(self.folder / 'a.tif')])
        self.settle()

    def close(self):
        self.w.close()
        self.wait(lambda: self.w.closed, 'closed')
        self.w.deleteLater()

    def wait(self, ready, what):
        end = monotonic() + 60
        while not ready():
            self.assertLess(monotonic(), end, what)
            self.app.processEvents()
            sleep(.003)

    def settle(self):
        w = self.w
        self.wait(lambda: (w.current is not None and w.current.photo is not None and w.preview_pixels is not None and not w.loading
                           and not w.preview_running and not w.preview_timer.isActive() and w.last_preview == w.preview_revision), 'settled')

    def file(self):
        done, = process_batch([self.w._snapshot(self.w.current)], None, destination=self.folder, suffix='_x', formats=Formats(tiff=True))
        self.assertEqual(done.problems, [])
        image = load_photo(done.outputs[0]).image
        done.outputs[0].unlink()
        return image

    def test_window_file_and_a_photo_that_was_never_opened(self):
        w, knobs = self.w, self.w.lens_knobs
        self.assertTrue(knobs['vignetting'].isEnabled() and knobs['distortion'].isEnabled())
        self.assertFalse(knobs['vignetting_midpoint'].isEnabled() or w.lens_combo.isEnabled())        # (no RAW; nothing to reach in to)
        before = w.preview_pixels.copy()
        knobs['vignetting'].slider.setValue(60)
        self.settle()
        self.assertEqual(w.current.raw.vignetting, 60.)
        self.assertTrue(knobs['vignetting_midpoint'].isEnabled())
        knobs['vignetting_midpoint'].slider.setValue(30)
        knobs['distortion'].slider.setValue(-20)
        self.settle()
        self.assertEqual(w.geometry_knobs['distortion'].value, -20)
        self.assertGreater(int(w.preview_pixels[5, 5, 2]), int(before[5, 5, 2]))
        np.testing.assert_array_equal(w.preview_pixels, self.file())
        np.testing.assert_array_equal(load_photo(self.folder / 'a.tif', raw_options=w.current.raw).image, w.current.photo.image)
        for _ in range(3):
            w._undo()
        self.settle()
        np.testing.assert_array_equal(w.preview_pixels, before)
        self.assertEqual((w.current.raw, knobs['vignetting'].value, knobs['distortion'].value), (LEGACY, 0, 0))
        self.assertEqual(copy_settings.modified(EditSettings.from_edit(w.current)), frozenset())

    def test_at_0_the_midpoint_goes_back_too(self):
        w, knobs = self.w, self.w.lens_knobs
        knobs['vignetting'].slider.setValue(40)
        self.settle()
        knobs['vignetting_midpoint'].slider.setValue(80)
        self.settle()
        knobs['vignetting'].slider.setValue(0)
        self.settle()
        self.assertEqual((w.current.raw, knobs['vignetting_midpoint'].value), (LEGACY, 50))
        self.assertFalse(knobs['vignetting_midpoint'].isEnabled())
        w._reset_grade_group('detail')

    def test_a_held_slider_draws_on_what_is_there(self):
        w, slider, loads = self.w, self.w.lens_knobs['vignetting'].slider, []
        real = desktop.load_photo

        def counted(*arguments, **options):
            loads.append(arguments)
            return real(*arguments, **options)
        with patch.object(desktop, 'load_photo', counted):
            slider.setSliderDown(True)
            spent = []
            for value in range(5, 65, 5):
                began = monotonic()
                slider.setValue(value)
                spent.append(monotonic() - began)
                self.app.processEvents()
            self.assertEqual(loads, [])
            corner = w.canvas.after.pixelColor(3, 3).blueF()
            self.assertGreater(corner, picture()[3, 3, 2] / 65535 + .05)
            slider.setSliderDown(False)
            self.settle()
        self.assertGreater(len(loads), 0)
        self.assertEqual(w.current.raw.vignetting, 60.)
        self.assertAlmostEqual(w.preview_pixels[3, 3, 2] / 65535, corner, delta=.06)
        self.assertLess(sorted(spent)[len(spent) // 2], .25)
        w._undo()                                        # one step for the whole drag
        self.assertEqual(w.current.raw, LEGACY)
        self.settle()

    def test_reset_and_three_languages(self):
        from tone_relay.i18n import _catalog
        w = self.w
        w._change_photo('x', raw=replace(w.current.raw, vignetting=30.))
        w._reset_grade_group('detail')
        self.settle()
        self.assertEqual(w.current.raw, LEGACY)
        for knob in w.lens_knobs.values():
            for language in ('en', 'zh-Hans'):
                for text in (knob.name, knob.toolTip()):
                    self.assertIn(text, _catalog()[language])


if __name__ == '__main__':
    unittest.main()
