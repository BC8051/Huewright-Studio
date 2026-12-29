"""Huewright 3.1, all branches of 2026-12-29 in one window: what the deep test found there."""
from dataclasses import replace
import os
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import test_beside31 as beside31
from tone_relay.edit_state import EditSettings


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


if __name__ == '__main__':
    unittest.main()
