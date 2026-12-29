"""Huewright 3.1, all branches of 2026-12-29 in one window: what the deep test found there."""
from concurrent.futures import CancelledError
from dataclasses import replace
import os
import unittest
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import numpy as np
from PySide6.QtCore import Qt
from PySide6.QtGui import QFontMetrics
from PySide6.QtWidgets import QApplication

import test_beside31 as beside31
from tone_relay import creative_rays, shortcuts
from tone_relay.edit_state import EditSettings
from tone_relay.film import Film
from tone_relay.removal import Selection
from tone_relay.retouch import Stroke


class RatedWhileASliderIsPulled(beside31.Window):
    """A rating is stored half a second later; by then a slider may be held. The file beside the photo had its half-way value,
    and kept it when the slider was let go where it had been."""

    def test_the_file_has_the_edits_of_before_the_drag(self):
        self.photo('a.jpg')
        w = self.window()
        shot = self.edit(w, 'a.jpg', .5)
        w._set_photo_mark(rating=4)
        slider = w.grade_knobs['exposure'].slider
        slider.setSliderDown(True)
        slider.setValue(180)
        self.assertEqual(beside31.exposure(shot), 1.8)
        self.wait(lambda: not (w.pending_marks or w.save_jobs or w.sidecar_waiting or w.sidecar_busy), 'the rating is stored')
        self.assertEqual((beside31.exposure(self.beside('a.jpg').state), self.beside('a.jpg').rating), (.5, 4))
        slider.setValue(50)
        slider.setSliderDown(False)
        self.quiet(w)
        self.assertEqual(beside31.exposure(shot), .5)
        self.assertTrue(self.beside('a.jpg').state.says_the_same(EditSettings.from_edit(shot)))


class AFilmLookOnSeveralPhotos(beside31.Window):
    def test_the_note_about_the_former_glow_is_there_at_once(self):
        for seed, name in enumerate(('a.jpg', 'b.jpg')):
            self.photo(name, seed)
        w = self.window()
        shot = self.select(w, 'a.jpg', 'b.jpg')
        shot.optics = replace(shot.optics, bloom=.5)                    # (glow of 3.0.1)
        w._change_page(3)
        note = next(note for note, _, film in w.glow_notes if film)
        self.assertTrue(note.isHidden())
        look = next(row for row in range(w.film_list.count())
                    if Film.for_preset(w.film_list.item(row).data(Qt.ItemDataRole.UserRole)).halation > 0)
        w.film_list.setCurrentRow(look)
        w.film_apply_batch.click()
        self.quiet(w)
        self.assertGreater(shot.film.halation, 0)
        self.assertEqual((shot.optics.glow_model, w.photo_index[self.folder / 'b.jpg'].optics.glow_model), (1, 2))
        self.assertFalse(note.isHidden())


class DeleteWhileTheEyeIsShown(beside31.Window):
    def test_a_repair_chosen_before_stays_and_the_photo_goes(self):
        self.photo('a.jpg')
        w = self.window()
        shot = self.select(w, 'a.jpg')
        mask = np.zeros((150, 200), np.uint8)
        mask[60:70, 80:95] = 255
        w._change_photo('修復筆刷', strokes=(Stroke('region', ((.4, .4),), .03, 1., selection=Selection.make(mask, 'heal')),))
        w._open_tool('heal')
        self.quiet(w)
        w.removal.history.setCurrentIndex(0)
        w.removal.history.activated.emit(0)
        self.assertTrue(w._region_has_keys())                           # (in the normal view Delete is for the region)
        w.eyes.toggle()
        self.assertTrue(w.eyes.single)
        asked = []
        with patch.object(w, '_delete_photos', lambda: asked.append(1)):
            w._delete_pressed()
        self.assertEqual((len(asked), len(shot.strokes)), (1, 1))


class TheOverviewOfTheKeys(beside31.Window):
    def test_no_command_is_cut_off(self):
        metrics = QFontMetrics(QApplication.font())
        if metrics.horizontalAdvance('iiii') == metrics.horizontalAdvance('WWWW'):
            return              # (Qt's offscreen platform on Windows has no fonts, a box for every letter: nothing to measure)
        w = self.window(folder=False)
        for language in ('zh-Hant', 'zh-Hans', 'en'):
            w._select_language(language)
            dialog = shortcuts.ShortcutsDialog(w)
            dialog.show()
            self.app.processEvents()
            table = dialog.table
            self.assertGreaterEqual(table.columnWidth(1), table.sizeHintForColumn(1), language)
            self.assertLess(dialog.width(), 900, language)
            dialog.close()
            dialog.deleteLater()


class RaysOfAPreviewThatWasGivenUp(unittest.TestCase):
    """Whoever moves a slider while the depth or the subject for the rays is looked for gives that preview up. That was
    kept as "there is none": from then on the preview had rays without them, the file had them."""

    def test_is_not_kept_as_an_answer(self):
        image, cache = np.zeros((40, 60, 3), np.uint16), {}
        depth, subject = np.full((20, 30), .25, np.float32), np.full((20, 30), .75, np.float32)
        with (patch('tone_relay.depth.depth_map', lambda *_, **__: (depth, 'CPU')),
              patch('tone_relay.ai_masks.subject_probability', lambda *_, **__: (subject, 'CPU', None))):
            for stage in ('創意光束 · 估計深度', '創意光束 · 主體遮罩'):
                def progress(text):
                    if text == stage:
                        raise CancelledError
                with self.assertRaises(CancelledError):
                    creative_rays.analysis_inputs(image, cache, progress=progress)
            found = creative_rays.analysis_inputs(image, cache, progress=lambda _: None)
        self.assertEqual([round(float(part.mean()), 2) for part in found], [.25, .75])


if __name__ == '__main__':
    unittest.main()
