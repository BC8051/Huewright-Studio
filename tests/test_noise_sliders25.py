"""Studio 2.5 (2026-12-23): 細節 › 顯影風格, 銳利化, 亮度雜訊減少, 顏色雜訊減少, 偽色抑制 and 熱點去除, the
settings of the RAW develop.

Owner: "add colour noise reduction and luminance noise reduction, like Lightroom", and a strength for the hot-pixel
repair (as Capture One's Single Pixel). The amounts are RAW develop settings (`RawOptions.luma_noise`,
`colour_noise`, `hot_pixels`), so the photo is developed again when a slider is let go; the canvas, zoom and
analysis stay as they are, as for a change of the RAW white balance.

Later the same day, after his comparison with Lightroom: the develop's look ('standard', or the one before 2.5)
and its capture sharpening (`RawOptions.look`, `sharpen`; 40 by default as Lightroom's) sit above them; and after
his question about the cord on the chest, the false-colour amount (`false_colour`, 50) among them. That evening,
after his full-size comparison: the lens correction (`lens_correction`), a selector below the look.

2.8 (2026-12-24): the selector also has the scene looks to choose, 'scene' and its two variants
(tests/test_scene_look28.py); a photo starts with 'standard' as before.
"""
import os
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
from time import monotonic, sleep
import unittest
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402
from PySide6.QtCore import QSettings  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from tone_relay import raw_clean  # noqa: E402
from dataclasses import replace  # noqa: E402
from tone_relay.raw_engine import LEGACY  # noqa: E402

QA = Path(os.environ.get('TR_RAW_QA', '/nonexistent'))


class Sliders(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setQuitOnLastWindowClosed(False)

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
                           and w.current.decoded_options == (w.current.raw, w.current.negative)), 'settled preview')

    def setUp(self):
        import tone_relay.desktop as desktop
        self.desktop = desktop
        folder = TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        os.environ['XDG_DATA_HOME'] = os.environ['XDG_CONFIG_HOME'] = folder.name
        self.loads = []
        real = desktop.load_photo

        def counted(path, preview_side=None, **options):
            self.loads.append((preview_side or 'full', options.get('raw_options', LEGACY)))
            return real(path, preview_side, **options)
        patcher = patch.object(desktop, 'load_photo', counted)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.w = desktop.MainWindow(settings=QSettings(str(self.folder / 'p.ini'), QSettings.Format.IniFormat),
                                    data_dir=folder.name)
        self.w._alert = lambda title, error: self.fail(f'{title}: {error}')
        self.w.show()
        self.addCleanup(self.close_window)

    def close_window(self):
        w = self.w
        w.warm_timer.stop()
        w._save_catalog()
        self.wait(lambda: not w.pending_saves and not w.jobs and not w.thumbnail_running, 'jobs')
        w.close()
        self.wait(lambda: not w.isVisible(), 'close')
        w.deleteLater()

    def open_raw(self):
        target = self.folder / 'DSCF0001.RAF'
        shutil.copyfile(QA / 'X-T5.RAF', target)
        self.w.add_files([str(target)])
        self.settled()

    def let_go_at(self, knob, value):
        knob.slider.setSliderDown(True)
        knob.slider.setValue(value)
        knob.slider.setSliderDown(False)            # emits sliderReleased

    def test_without_a_photo_they_are_there_and_disabled(self):
        knobs = self.w.noise_knobs
        self.assertEqual(list(knobs), ['adaptive', 'sharpen', 'ai_denoise', 'luma_noise', 'colour_noise', 'false_colour',
                                       'hot_pixels'])
        self.assertEqual([knob.default for knob in knobs.values()], [100, 40, 0, 0, 25, 50, 25])
        self.assertEqual(knobs['sharpen'].slider.maximum(), 150)
        self.assertFalse(any(knob.isEnabled() for knob in knobs.values()))
        looks = self.w.look_combo
        self.assertEqual([looks.itemData(index) for index in range(looks.count())],
                         ['standard', 'adaptive', 'scene', 'scene_soft', 'scene_wide', 'camera'])
        self.assertFalse(looks.isEnabled())
        self.assertTrue(knobs['adaptive'].isHidden())
        lens = self.w.lens_combo
        self.assertEqual([lens.itemData(index) for index in range(lens.count())], ['embedded', 'always', 'vignetting', 'off'])
        self.assertFalse(lens.isEnabled())

    def test_a_photo_that_is_not_a_camera_raw_has_them_disabled(self):
        target = self.folder / 'plain.jpg'
        Image.fromarray(np.full((600, 800, 3), 120, np.uint8)).save(target)
        self.w.add_files([str(target)])
        self.settled()
        self.assertFalse(any(knob.isEnabled() for knob in self.w.noise_knobs.values()))
        self.assertFalse(self.w.look_combo.isEnabled())
        self.assertFalse(self.w.lens_combo.isEnabled())
        self.assertFalse(self.w.noise_note.isHidden())

    @unittest.skipUnless((QA / 'X-T5.RAF').is_file(), 'needs TR_RAW_QA/X-T5.RAF (scripts/fetch_raw_qa.py)')
    def test_a_raw_shows_lightrooms_defaults_and_develops_again_when_a_slider_is_let_go(self):
        w = self.w
        self.open_raw()
        shot, knobs = w.current, w.noise_knobs
        self.assertTrue(all(knob.isEnabled() for knob in knobs.values()))
        self.assertTrue(w.noise_note.isHidden())
        self.assertTrue(w.look_combo.isEnabled())
        self.assertEqual(w.look_combo.currentData(), 'standard')
        self.assertTrue(w.lens_combo.isEnabled())
        self.assertEqual(w.lens_combo.currentData(), 'embedded')
        self.assertEqual([knob.value for knob in knobs.values()], [100, 40, 0, 0, 25, 50, 25])
        first, selected = shot.photo, []
        with patch.object(w, '_show_photo', side_effect=lambda *a, **k: selected.append(a)):
            before = len(self.loads)
            knobs['luma_noise'].slider.setSliderDown(True)
            knobs['luma_noise'].slider.setValue(40)
            for _ in range(40):
                self.app.processEvents()
            self.assertEqual(shot.raw, LEGACY)                              # still held: nothing is developed
            self.assertEqual(len(self.loads), before)
            knobs['luma_noise'].slider.setSliderDown(False)
            self.assertEqual(shot.raw.luma_noise, .4)
            self.settled()
        self.assertEqual(selected, [])                                      # the canvas was not rebuilt
        self.assertEqual(self.loads[before:], [(self.desktop.PREVIEW, shot.raw)])
        self.assertIsNot(shot.photo, first)
        self.assertIs(shot.compare_photo, shot.photo)                       # as shot: the comparison frame too
        luminance = [frame.image.astype(np.float64) @ (.2126, .7152, .0722) for frame in (first, shot.photo)]
        fine = [float(np.median(np.abs(y[1:] - y[:-1]))) for y in luminance]
        self.assertLess(fine[1], fine[0])                                   # and the frame did lose grain

        # undo puts the amount back and develops again; redo likewise
        w._undo()
        self.assertEqual(shot.raw, LEGACY)
        self.settled()
        self.assertEqual(knobs['luma_noise'].value, 0)
        self.assertEqual(self.loads[-1], (self.desktop.PREVIEW, LEGACY))

        # an entered value applies at once; the category's reset restores both defaults
        knobs['colour_noise'].box.setValue(60)
        self.assertEqual(shot.raw.colour_noise, .6)
        self.settled()
        self.let_go_at(knobs['luma_noise'], 30)
        self.settled()
        # the hot-pixel strength is a develop setting too: it reaches the develop, and the canvas stays
        strengths = []
        with patch.object(raw_clean, 'repair_outliers',
                          side_effect=lambda raw, strength: strengths.append(strength) or 0), \
                patch.object(w, '_show_photo', side_effect=lambda *a, **k: selected.append(a)):
            self.let_go_at(knobs['hot_pixels'], 80)
            self.assertEqual(shot.raw.hot_pixels, .8)
            self.settled()
        self.assertEqual((set(strengths), selected), ({.8}, []))
        self.assertEqual(self.loads[-1], (self.desktop.PREVIEW, shot.raw))
        # the sharpening, the false-colour amount and the look are develop settings as well
        self.let_go_at(knobs['sharpen'], 90)
        self.assertEqual(shot.raw.sharpen, .9)
        self.settled()
        amounts = []
        real = raw_clean.suppress_false_colour
        with patch.object(raw_clean, 'suppress_false_colour',
                          side_effect=lambda image, amount, **k: amounts.append(amount) or real(image, amount, **k)), \
                patch.object(w, '_show_photo', side_effect=lambda *a, **k: selected.append(a)):
            self.let_go_at(knobs['false_colour'], 80)
            self.assertEqual(shot.raw.false_colour, .8)
            self.settled()
            self.let_go_at(knobs['false_colour'], 0)                        # off: the step is not run at all
            self.settled()
        self.assertEqual((amounts, selected), ([.8], []))
        self.let_go_at(knobs['false_colour'], 80)
        self.settled()
        w.look_combo.setCurrentIndex(w.look_combo.findData('camera'))
        with patch.object(w, '_show_photo', side_effect=lambda *a, **k: selected.append(a)):
            w.look_combo.activated.emit(w.look_combo.currentIndex())
            self.assertEqual(shot.raw.look, 'camera')
            self.settled()
        self.assertEqual(selected, [])
        self.assertEqual(self.loads[-1], (self.desktop.PREVIEW, shot.raw))
        self.assertEqual((self.loads[-1][1].look, self.loads[-1][1].sharpen, self.loads[-1][1].false_colour),
                         ('camera', .9, .8))
        w._undo()                                                           # back to the standard look
        self.assertEqual(shot.raw.look, 'standard')
        self.settled()
        self.assertEqual(w.look_combo.currentData(), 'standard')
        w._redo()
        self.assertEqual(shot.raw.look, 'camera')
        self.settled()
        self.assertEqual(w.look_combo.currentData(), 'camera')
        w._reset_grade_group('detail')
        # (3.3, owner 2027-01-02: the look is in 設定檔 and is reset by that fold's reset, no longer by 細節's)
        self.assertEqual(shot.raw, replace(LEGACY, look='camera'))
        self.settled()
        self.assertEqual([knob.value for knob in knobs.values()], [100, 40, 0, 0, 25, 50, 25])
        self.assertEqual(w.look_combo.currentData(), 'camera')
        w._reset_profile()
        self.assertEqual(shot.raw, LEGACY)
        self.settled()
        self.assertEqual(w.look_combo.currentData(), 'standard')

    @unittest.skipUnless((QA / 'X-T5.RAF').is_file(), 'needs TR_RAW_QA/X-T5.RAF (scripts/fetch_raw_qa.py)')
    def test_the_two_looks_give_different_previews_and_the_former_one_comes_back(self):
        w = self.w
        self.open_raw()
        shot = w.current
        standard = shot.photo.image.copy()
        w.look_combo.setCurrentIndex(w.look_combo.findData('camera'))
        w.look_combo.activated.emit(w.look_combo.currentIndex())
        self.settled()
        former = shot.photo.image.copy()
        self.assertEqual(standard.shape, former.shape)
        self.assertGreater(float(np.abs(standard.astype(np.int32) - former).mean()), 200.)      # of 65535
        w.look_combo.setCurrentIndex(w.look_combo.findData('standard'))
        w.look_combo.activated.emit(w.look_combo.currentIndex())
        self.settled()
        again = shot.photo.image
        # the same look again: the same picture (the X-Trans develop on several threads is not bit-exact)
        self.assertLess(float(np.abs(again.astype(np.int32) - standard).mean()), 20.)

    @unittest.skipUnless((QA / 'X-T5.RAF').is_file(), 'needs TR_RAW_QA/X-T5.RAF (scripts/fetch_raw_qa.py)')
    def test_the_scene_look_of_2_8_is_chosen_like_the_others_and_undone(self):
        w = self.w
        self.open_raw()
        shot = w.current
        self.assertEqual((shot.raw.look, w.look_combo.currentData()), ('standard', 'standard'))
        standard = shot.photo.image.copy()
        w.look_combo.setCurrentIndex(w.look_combo.findData('scene'))
        w.look_combo.activated.emit(w.look_combo.currentIndex())
        self.assertEqual(shot.raw.look, 'scene')
        self.settled()
        self.assertEqual(self.loads[-1], (self.desktop.PREVIEW, shot.raw))
        self.assertEqual(self.loads[-1][1].look, 'scene')
        self.assertEqual(w.look_combo.currentData(), 'scene')
        self.assertEqual(shot.photo.image.shape, standard.shape)
        self.assertGreater(float(np.abs(shot.photo.image.astype(np.int32) - standard).mean()), 150.)     # of 65535
        w._undo()
        self.assertEqual(shot.raw.look, 'standard')
        self.settled()
        self.assertEqual(w.look_combo.currentData(), 'standard')
        self.assertLess(float(np.abs(shot.photo.image.astype(np.int32) - standard).mean()), 20.)

    @unittest.skipUnless((QA / 'X-T5.RAF').is_file(), 'needs TR_RAW_QA/X-T5.RAF (scripts/fetch_raw_qa.py)')
    def test_the_develop_dialog_keeps_the_amounts(self):
        from tone_relay.develop_dialog import DevelopDialog
        w = self.w
        self.open_raw()
        self.let_go_at(w.noise_knobs['colour_noise'], 70)
        self.settled()
        self.let_go_at(w.noise_knobs['hot_pixels'], 60)
        self.settled()
        self.let_go_at(w.noise_knobs['sharpen'], 110)
        self.settled()
        self.let_go_at(w.noise_knobs['false_colour'], 30)
        self.settled()
        w.look_combo.setCurrentIndex(w.look_combo.findData('camera'))
        w.look_combo.activated.emit(w.look_combo.currentIndex())
        self.settled()
        w.lens_combo.setCurrentIndex(w.lens_combo.findData('vignetting'))
        w.lens_combo.activated.emit(w.lens_combo.currentIndex())
        self.settled()
        dialog = DevelopDialog(w, w.current, 1)
        self.addCleanup(dialog.deleteLater)
        raw, _ = dialog.changes()
        self.assertEqual((raw.colour_noise, raw.luma_noise, raw.hot_pixels), (.7, 0., .6))
        self.assertEqual((raw.sharpen, raw.look, raw.false_colour), (1.1, 'camera', .3))
        self.assertEqual(raw.lens_correction, 'vignetting')

    @unittest.skipUnless((QA / 'X-T5.RAF').is_file(), 'needs TR_RAW_QA/X-T5.RAF (scripts/fetch_raw_qa.py)')
    def test_the_lens_correction_is_a_develop_setting_and_off_comes_back_to_the_same_picture(self):
        w = self.w
        self.open_raw()
        shot = w.current
        corrected = shot.photo.image.copy()
        self.assertEqual(self.loads[-1][1].lens_correction, 'embedded')
        w.lens_combo.setCurrentIndex(w.lens_combo.findData('off'))
        w.lens_combo.activated.emit(w.lens_combo.currentIndex())
        self.settled()
        self.assertEqual(shot.raw.lens_correction, 'off')
        self.assertEqual(self.loads[-1][1].lens_correction, 'off')
        plain = shot.photo.image.copy()
        self.assertEqual(plain.shape, corrected.shape)
        self.assertGreater(float(np.abs(plain.astype(np.int32) - corrected).mean()), 200.)      # of 65535
        w.lens_combo.setCurrentIndex(w.lens_combo.findData('embedded'))
        w.lens_combo.activated.emit(w.lens_combo.currentIndex())
        self.settled()
        self.assertLess(float(np.abs(shot.photo.image.astype(np.int32) - corrected).mean()), 20.)
        self.assertEqual(w.lens_combo.currentData(), 'embedded')


if __name__ == '__main__':
    unittest.main()
