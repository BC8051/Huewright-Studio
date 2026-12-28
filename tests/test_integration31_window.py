"""Huewright 3.1, the three features together in the real window: what the QA of 2026-12-28 found there."""
from dataclasses import replace
import os
from time import time_ns
import unittest
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import numpy as np
from PySide6.QtWidgets import QApplication, QMessageBox

import test_edit_qa28 as qa
from tone_relay import desktop, look_thumbnail, raw_denoise_ui
from tone_relay.edit_state import EditSettings, EditStore, file_signature
from tone_relay.i18n import set_language
from tone_relay.model_store import RAWNIND
from tone_relay.preview import PreviewRenderer
from tone_relay.retouch import METHOD, Retouch, Stroke

HEAL = Stroke('heal', ((.4, .4), (.45, .5)), .06, 1.)


def plain_colour(shot):
    return None, shot.tone / 100, shot.chroma / 100, shot.skin / 100, shot.grade, None


class FormerRetouch(qa.Driven):
    """A photo that was retouched before method 2 existed (`Retouch.method` 1)."""

    def setUp(self):
        self.analyses = []
        analyze = desktop.analyze
        patcher = patch.object(desktop, 'analyze', lambda image: self.analyses.append(1) or analyze(image))
        patcher.start()
        self.addCleanup(patcher.stop)
        super().setUp()

    def reopen(self, state):
        """The first photo with settings from the catalog, as after a start of the program."""
        shot = self.w.photos[0]
        EditStore(self.folder / 'photo-edits.sqlite3').save_many([(shot.path, file_signature(shot.path), time_ns(), state)])
        self.close_window()
        self.w = desktop.MainWindow(settings=self.w.settings, data_dir=str(self.folder))
        self.w._alert = lambda title, error: self.fail(f'{title}: {error}')
        self.w.show()
        self.canvas = self.w.canvas
        self.analyses.clear()
        self.w.add_files([str(path) for path in self.paths])
        self.settled()
        return self.w.current

    def noted(self):
        note, renew = (not item.isHidden() for item in (self.w.method_note, self.w.method_renew))
        self.assertEqual(note, renew)
        return note

    def test_a_photo_with_healed_spots_only_is_not_analysed_and_keeps_its_method(self):
        shot = self.reopen(EditSettings(portrait=Retouch(method=1), strokes=(HEAL,)))
        self.assertEqual((shot.portrait.method, len(shot.strokes)), (1, 1))
        self.assertEqual(self.analyses, [])                 # (3.0.1 does not look for faces for a healed spot)
        self.assertIsNone(shot.analysis)
        before, after = (PreviewRenderer(scopes=False).render(shot.photo.image, plain_colour(shot), shot.optics,
                                                              Retouch(method=method), shot.strokes, None)[0]
                         for method in (1, METHOD))
        self.assertFalse(np.array_equal(before, after))
        np.testing.assert_array_equal(self.w.preview_pixels, before)
        self.assertTrue(self.noted())
        # The thumbnail made in the background is of the same steps.
        drawn = look_thumbnail.render(shot.path, EditSettings.from_edit(shot), source_side=desktop.PREVIEW)
        np.testing.assert_array_equal(drawn, look_thumbnail.view(before, shot.geometry, shot.crop))

    def test_the_note_follows_every_change_of_the_retouching(self):
        shot = self.reopen(EditSettings(portrait=Retouch(smooth=.3, method=1)))
        smooth = self.w.retouch_knobs['smooth'].slider
        self.assertTrue(self.noted())
        smooth.setValue(0)
        self.assertFalse(self.noted())                      # nothing is retouched: there is nothing to renew
        smooth.setValue(20)
        self.assertEqual(shot.portrait.method, 1)
        self.assertTrue(self.noted())
        smooth.setValue(0)
        self.w._change_photo('修復筆刷', strokes=(HEAL,))
        self.assertTrue(self.noted())
        self.settled()
        self.w.method_renew.click()
        self.assertEqual(shot.portrait.method, METHOD)
        self.assertFalse(self.noted())
        self.w._undo()
        self.assertTrue(self.noted())
        self.settled()


class Consent(unittest.TestCase):
    """The terms of a model Huewright does not ship. Up to 3.0.1 they never came up in English and Simplified Chinese:
    the text has a number with a format ({size:.0f}), and its translation was filled in too early."""

    def test_the_terms_are_shown_in_every_language(self):
        QApplication.instance() or QApplication([])
        self.addCleanup(set_language, 'zh-Hant')
        for language, word in (('zh-Hant', '下載大小'), ('zh-Hans', '下载大小'), ('en', 'Download size')):
            shown = []

            def answer(box):
                shown.append(box.text())
                return QMessageBox.StandardButton.Yes
            set_language(language)
            with self.subTest(language), patch.object(QMessageBox, 'exec', answer):
                self.assertTrue(raw_denoise_ui.ask_consent(None, RAWNIND))
                self.assertRegex(shown[0], word + r'.*\d+ MB')
                self.assertNotIn('{', shown[0])
                self.assertIn(RAWNIND.license, shown[0])


if __name__ == '__main__':
    unittest.main()
