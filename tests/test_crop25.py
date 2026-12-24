"""Studio 2.5 (2026-12-24): crop (`crop`, `crop_tool`, the canvas's window on the photo).

Owner: all three batches of the Lightroom plan; the third is Lightroom's C. A crop is a window on the finished
picture, kept in the photo's settings: the canvas shows it, an export cuts it out, and every position the other
tools keep stays a position in the whole frame. Rotating and straightening are not in this version.
"""
from dataclasses import replace
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic, sleep
import unittest
import zlib

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402
from PySide6.QtCore import QPointF, QSettings  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from tone_relay import copy_settings, crop, edit_state  # noqa: E402
from tone_relay.crop import FULL, LEAST, crop_pixels, cropped_size, drag, to_ratio, valid  # noqa: E402
from tone_relay.edit_state import EditSettings  # noqa: E402


class Geometry(unittest.TestCase):
    def test_a_stored_crop_is_made_safe(self):
        self.assertEqual(valid((.1, .2, .9, .8)), (.1, .2, .9, .8))
        self.assertEqual(valid([.1, .2, .9, .8]), (.1, .2, .9, .8))
        self.assertEqual(valid((-.5, .2, 1.4, .8)), (0., .2, 1., .8))
        for bad in (None, 'x', (.1, .2, .3), (.5, .5, .5, .5), (.9, .1, .1, .9), (float('nan'), 0, 1, 1), (0, 0, 1, 'a')):
            self.assertEqual(valid(bad), FULL, bad)

    def test_the_pixels_of_a_crop(self):
        frame = np.arange(100 * 200 * 3, dtype=np.uint16).reshape(100, 200, 3)
        self.assertIs(crop_pixels(frame, FULL), frame)
        cut = crop_pixels(frame, (.25, .1, .75, .6))
        self.assertEqual(cut.shape, (50, 100, 3))
        np.testing.assert_array_equal(cut, frame[10:60, 50:150])
        self.assertTrue(cut.flags['C_CONTIGUOUS'])
        self.assertEqual(cropped_size((200, 100), (.25, .1, .75, .6)), (100, 50))
        self.assertEqual(crop_pixels(frame, (0., 0., LEAST, LEAST)).shape[:2], (3, 6))

    def test_the_largest_window_of_a_ratio(self):
        x0, y0, x1, y1 = to_ratio(FULL, .5)
        self.assertAlmostEqual((x1 - x0) / (y1 - y0), .5)
        self.assertAlmostEqual((x0 + x1) / 2, .5)
        self.assertEqual((y0, y1), (0., 1.))
        x0, y0, x1, y1 = to_ratio((.2, .2, .8, .4), 1.)
        self.assertAlmostEqual(x1 - x0, .2)
        self.assertAlmostEqual((x0 + x1) / 2, .5)

    def test_dragging_stays_inside_the_frame_and_above_the_smallest_size(self):
        start = (.2, .2, .8, .8)
        near = lambda got, wanted: [self.assertAlmostEqual(a, b) for a, b in zip(got, wanted)]
        near(drag(start, 'move', .5, -.5), (.4, 0., 1., .6))
        near(drag(start, 'l', -.5, 0), (0., .2, .8, .8))
        self.assertAlmostEqual(drag(start, 'l', .9, 0)[0], .8 - LEAST)
        moved = drag(start, 'br', .1, .05)
        for got, wanted in zip(moved, (.2, .2, .9, .85)):
            self.assertAlmostEqual(got, wanted)
        near(drag(start, 'tr', .9, -.9), (.2, 0., 1., .8))
        for handle in ('l', 'r', 't', 'b', 'tl', 'tr', 'bl', 'br', 'move'):
            for dx, dy in ((.7, .7), (-.7, -.7), (.7, -.7), (.01, .02)):
                x0, y0, x1, y1 = drag(start, handle, dx, dy)
                self.assertTrue(0 <= x0 < x1 <= 1 and 0 <= y0 < y1 <= 1, (handle, dx, dy))
                self.assertGreaterEqual(min(x1 - x0, y1 - y0), LEAST - 1e-9)

    def test_dragging_holds_a_ratio(self):
        start = to_ratio(FULL, .75)
        for handle in ('l', 'r', 't', 'b', 'tl', 'tr', 'bl', 'br'):
            for dx, dy in ((.1, .1), (-.2, .05), (.6, .6), (-.6, -.6)):
                x0, y0, x1, y1 = drag(start, handle, dx, dy, .75)
                self.assertTrue(-1e-9 <= x0 < x1 <= 1 + 1e-9 and -1e-9 <= y0 < y1 <= 1 + 1e-9, (handle, dx, dy))
                self.assertAlmostEqual((x1 - x0) / (y1 - y0), .75, places=6, msg=(handle, dx, dy))
        # A corner keeps the opposite corner where it is.
        x0, y0, x1, y1 = drag((.2, .2, .5, .6), 'br', .1, .3, .75)
        self.assertEqual((x0, y0), (.2, .2))


class Records(unittest.TestCase):
    def test_a_crop_is_kept_and_an_earlier_record_has_none(self):
        state = EditSettings(crop=(.1, .2, .9, .8))
        self.assertEqual(edit_state.decode_state(edit_state.encode_state(state)).crop, (.1, .2, .9, .8))
        data = json.loads(zlib.decompress(edit_state.encode_state(state)))
        del data['settings']['crop']
        self.assertEqual(edit_state.decode_state(zlib.compress(json.dumps(data).encode())).crop, FULL)
        data['settings']['crop'] = [3, 'x']
        self.assertEqual(edit_state.decode_state(zlib.compress(json.dumps(data).encode())).crop, FULL)
        self.assertEqual(EditSettings().crop, FULL)

    def test_it_is_a_group_of_its_own_when_settings_are_copied_and_off_at_first(self):
        self.assertEqual(copy_settings.complete(), [])
        self.assertIn('crop', copy_settings.IDS)
        self.assertNotIn('crop', copy_settings.DEFAULT)
        source = EditSettings(crop=(.1, .2, .9, .8))
        self.assertEqual(copy_settings.chosen(source, EditSettings(), {'crop'}), {'crop': (.1, .2, .9, .8)})
        self.assertEqual(copy_settings.modified(source), {'crop'})

    def test_an_export_is_cut_to_the_crop(self):
        from tone_relay.color import build_cube
        from tone_relay.exports import Formats, export_photo
        with TemporaryDirectory() as folder:
            folder = Path(folder)
            Image.fromarray(np.random.default_rng(2).integers(30, 220, (400, 600, 3), dtype=np.uint8)).save(folder / 'a.png')
            whole = export_photo(folder / 'a.png', folder, 'whole', Formats(png=True), build_cube(), state=EditSettings())
            cut = export_photo(folder / 'a.png', folder, 'cut', Formats(png=True), build_cube(),
                               state=EditSettings(crop=(.25, .1, .75, .6)))
            with Image.open(whole[0]) as a, Image.open(cut[0]) as b:
                self.assertEqual(a.size, (600, 400))
                self.assertEqual(b.size, (300, 200))
                np.testing.assert_array_equal(np.asarray(b), np.asarray(a)[40:240, 150:450])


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
                           and not w.preview_running and w.last_preview == w.preview_revision), 'settled preview')

    def setUp(self):
        import tone_relay.desktop as desktop
        folder = TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        os.environ['XDG_DATA_HOME'] = os.environ['XDG_CONFIG_HOME'] = folder.name
        self.w = desktop.MainWindow(settings=QSettings(str(self.folder / 'p.ini'), QSettings.Format.IniFormat),
                                    data_dir=folder.name)
        self.w._alert = lambda title, error: self.fail(f'{title}: {error}')
        self.w.show()
        self.addCleanup(self.close_window)
        names = []
        for index in range(2):
            Image.fromarray(np.random.default_rng(index).integers(40, 200, (600, 800, 3), dtype=np.uint8)).save(self.folder / f'p{index}.jpg')
            names.append(str(self.folder / f'p{index}.jpg'))
        self.w.add_files(names)
        self.settled()
        self.w.list.setCurrentRow(0)
        self.wait(lambda: self.w.current is self.w.photos[0], 'first photo')
        self.settled()

    def close_window(self):
        w = self.w
        w.warm_timer.stop()
        w._save_catalog()
        self.wait(lambda: not w.pending_saves and not w.jobs and not w.thumbnail_running, 'jobs')
        w.close()
        self.wait(lambda: not w.isVisible(), 'close')
        w.deleteLater()

    def key(self, name):
        self.w.key_actions[name].trigger()
        self.app.processEvents()

    def test_the_view_shows_the_crop_and_positions_stay_those_of_the_frame(self):
        canvas = self.w.canvas
        whole = canvas.photo_rect()
        canvas.set_crop((.25, .25, .75, .75))
        shown, frame = canvas.crop_rect(), canvas.photo_rect()
        # The window fills the place the whole photo had (the same shape here), the frame is twice as large.
        for got, wanted in zip(shown.getRect(), whole.getRect()):
            self.assertAlmostEqual(got, wanted, delta=1.)
        self.assertAlmostEqual(frame.width(), 2 * whole.width(), delta=1.)
        centre = QPointF(canvas.width() / 2, canvas.height() / 2)
        for got, wanted in zip(canvas.image_point(centre), (.5, .5)):
            self.assertAlmostEqual(got, wanted, places=3)
        corner = canvas.image_point(QPointF(shown.left() + 1, shown.top() + 1))
        self.assertAlmostEqual(corner[0], .25, places=2)
        self.assertAlmostEqual(corner[1], .25, places=2)
        self.assertIsNone(canvas.image_point(QPointF(shown.left() - 6, canvas.height() / 2)))      # outside the crop
        canvas.set_crop(FULL)
        self.assertEqual(canvas.photo_rect(), whole)

    def test_c_opens_the_tool_and_done_keeps_the_crop_with_undo(self):
        w, canvas = self.w, self.w.canvas
        shot = w.current
        self.key('crop')
        self.assertEqual(canvas.crop_edit, FULL)
        self.assertTrue(w.crop_bar.isVisible())
        whole = canvas.photo_rect()
        canvas.edit_crop((.1, .2, .7, .9))
        self.assertEqual(canvas.photo_rect(), whole)                # the whole frame stays in view while cropping
        self.key('crop')                                            # C again: done
        self.assertIsNone(canvas.crop_edit)
        self.assertFalse(w.crop_bar.isVisible())
        self.assertEqual(shot.crop, (.1, .2, .7, .9))
        self.assertEqual(canvas.crop, (.1, .2, .7, .9))
        w.undo_action.trigger()
        self.app.processEvents()
        self.assertEqual((shot.crop, canvas.crop), (FULL, FULL))
        w.redo_action.trigger()
        self.app.processEvents()
        self.assertEqual(canvas.crop, (.1, .2, .7, .9))

    def test_cancel_keeps_the_photo_as_it_was_and_each_photo_has_its_own_crop(self):
        w, canvas = self.w, self.w.canvas
        self.key('crop')
        canvas.edit_crop((.3, .3, .6, .6))
        w._finish_crop(False, leave=True)                           # Esc / Cancel
        self.assertEqual((w.current.crop, canvas.crop, canvas.crop_edit), (FULL, FULL, None))
        self.assertNotEqual(w.pages.currentIndex(), 8)
        self.key('crop')
        canvas.edit_crop((.3, .3, .6, .6))
        w._finish_crop(True, leave=True)                            # Enter / Done
        w.list.setCurrentRow(1)
        self.wait(lambda: w.current is w.photos[1], 'second photo')
        self.settled()
        self.assertEqual(canvas.crop, FULL)
        w.list.setCurrentRow(0)
        self.wait(lambda: w.current is w.photos[0], 'first photo again')
        self.settled()
        self.assertEqual(canvas.crop, (.3, .3, .6, .6))

    def test_another_photo_tool_or_undo_keeps_the_crop_being_made_and_closes_the_tool(self):
        w, canvas = self.w, self.w.canvas
        first = w.current
        self.key('crop')
        canvas.edit_crop((.2, .2, .8, .8))
        w.list.setCurrentRow(1)                                     # another photo
        self.wait(lambda: w.current is w.photos[1], 'second photo')
        self.settled()
        # The first photo keeps what was drawn; on the tool's page the tool is open on the photo now shown.
        self.assertEqual((first.crop, w.current.crop), ((.2, .2, .8, .8), FULL))
        self.assertEqual(canvas.crop_edit, FULL)
        self.assertTrue(w.crop_bar.isVisible())
        canvas.edit_crop((.1, .1, .5, .5))
        w.undo_action.trigger()                                     # Ctrl+Z takes back the crop just made
        self.app.processEvents()
        self.assertEqual((w.current.crop, canvas.crop_edit), (FULL, FULL))
        w.redo_action.trigger()
        self.app.processEvents()
        self.assertEqual((w.current.crop, canvas.crop_edit), ((.1, .1, .5, .5), (.1, .1, .5, .5)))
        canvas.edit_crop((.3, .1, .9, .5))
        self.key('linear')                                          # a mask is about to be drawn: another page
        self.assertIsNone(canvas.crop_edit)
        self.assertFalse(w.crop_bar.isVisible())
        self.assertEqual(w.current.crop, (.3, .1, .9, .5))
        self.assertEqual(canvas.draw_light, 'linear')
        w._cancel_grade_tool()
        self.key('crop')
        canvas.edit_crop((.3, .1, .9, .6))
        w._set_gallery(True)                                        # the grid
        self.app.processEvents()
        self.assertIsNone(canvas.crop_edit)
        self.assertEqual(w.current.crop, (.3, .1, .9, .6))
        w._set_gallery(False)
        self.wait(lambda: canvas.crop_edit == (.3, .1, .9, .6), 'back from the grid, the tool is open again')

    def test_opening_the_crop_puts_an_armed_sampler_away_and_the_ratio_choice_is_kept(self):
        from tone_relay.crop_tool import _stored_aspect
        w = self.w
        self.key('linear')
        self.assertEqual(w.canvas.draw_light, 'linear')
        self.key('crop')
        self.assertIsNone(w.canvas.draw_light)
        self.assertEqual(w.crop_bar.aspect.currentData(), 'original')       # Lightroom starts with the photo's ratio
        self.assertAlmostEqual(w.canvas.crop_ratio, 1.)
        w.crop_bar.aspect.setCurrentIndex(w.crop_bar.aspect.findData(1.5))
        self.assertEqual(crop.ASPECTS[_stored_aspect(w.settings.value('crop/aspect'))][1], 1.5)
        w.crop_bar.aspect.setCurrentIndex(w.crop_bar.aspect.findData(None))
        self.assertIsNone(crop.ASPECTS[_stored_aspect(w.settings.value('crop/aspect'))][1])
        self.assertEqual([_stored_aspect(text) for text in ('original', 'free', '1.0', 'x', '', None)], [0, 1, 2, 0, 0, 0])
        w._finish_crop(False)

    def test_the_ratio_is_held_while_the_tool_is_open(self):
        w, canvas = self.w, self.w.canvas
        self.key('crop')
        bar = w.crop_bar
        bar.aspect.setCurrentIndex(bar.aspect.findData(1.))                 # 1 : 1 of an 800 x 600 photo
        x0, y0, x1, y1 = canvas.crop_edit
        self.assertAlmostEqual((x1 - x0) * 800, (y1 - y0) * 600, delta=1.)
        self.assertAlmostEqual(canvas.crop_ratio, 600 / 800)
        bar.aspect.setCurrentIndex(bar.aspect.findData(None))               # free
        self.assertIsNone(canvas.crop_ratio)
        bar.reset.click()
        self.assertEqual(canvas.crop_edit, FULL)
        w._finish_crop(False)


if __name__ == '__main__':
    unittest.main()
