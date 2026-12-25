"""Studio 2.8.0 QA (2026-12-25): the reshape panel says why a control cannot be used.

The window is the real one; the analysis of the photo is put in by hand (a figure from test_reshape28), so no model runs.
"""
import unittest

import numpy as np

import test_shortcuts25 as keys
from test_reshape28 import FACE, figure
from tone_relay import desktop
from tone_relay.retouch import Analysis


class ReshapePanel(keys.Window):
    def analysed(self, pose, faces=FACE):
        w = self.w
        self.show(0)
        w.current.analysis = Analysis(faces, None, None, pose, pose_checked=True)
        w._change_page(2)
        self.app.processEvents()
        return w

    def tab(self, index):
        self.w.portrait_tabs.button(index).click()
        self.app.processEvents()
        self.settled()

    def test_bust_fullness_is_off_for_a_back_and_says_why(self):
        w = self.analysed(figure(back=True), np.empty((0, 15), np.float32))
        self.tab(2)
        self.assertFalse(w.shape_knobs['bust'].isEnabled())
        self.assertEqual(w.shape_knobs['bust'].toolTip(), desktop.BACK_VIEW_TIP)
        self.assertTrue(w.shape_knobs['bust_width'].isEnabled())
        self.assertTrue(w.shape_knobs['waist'].isEnabled())

    def test_bust_fullness_is_offered_for_a_person_facing_the_camera(self):
        w = self.analysed(figure())
        self.tab(2)
        self.assertTrue(w.shape_knobs['bust'].isEnabled())
        self.assertEqual(w.shape_knobs['bust'].toolTip(), '')

    def test_without_a_face_the_face_tab_says_so(self):
        w = self.analysed(figure(back=True), np.empty((0, 15), np.float32))
        self.tab(1)
        self.assertFalse(w.shape_knobs['eyes'].isEnabled())
        self.assertEqual(w.face_status.text(), desktop.NO_FACE_NOTE)
        self.tab(2)                                         # the body tab keeps its own line
        self.assertNotEqual(w.face_status.text(), desktop.NO_FACE_NOTE)

    def test_with_a_face_the_face_tab_counts_it(self):
        w = self.analysed(figure())
        self.tab(1)
        self.assertTrue(w.shape_knobs['eyes'].isEnabled())
        self.assertIn('1', w.face_status.text())

    def test_the_new_lines_are_in_every_language(self):
        import json
        from pathlib import Path
        catalog = json.loads(Path(desktop.__file__).with_name('ui_strings.json').read_text(encoding='utf-8'))
        for text in (desktop.BACK_VIEW_TIP, desktop.NO_FACE_NOTE):
            for language in ('en', 'zh-Hans'):
                self.assertIn(text, catalog[language])


for _name in [name for name in dir(keys.Window) if name.startswith('test_')]:
    setattr(ReshapePanel, _name, None)             # the shortcut tests run in their own module


if __name__ == '__main__':
    unittest.main()
