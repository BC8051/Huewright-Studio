"""Huewright 3.1, the three features together in the real window: what the QA of 2026-12-28 found there."""
import os
from time import time_ns
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import test_edit_qa28 as qa
from tone_relay import desktop
from tone_relay.edit_state import EditSettings, EditStore, file_signature
from tone_relay.retouch import METHOD, Retouch, Stroke

HEAL = Stroke('heal', ((.4, .4), (.45, .5)), .06, 1.)


class FormerRetouch(qa.Driven):
    """A photo that was retouched before method 2 existed (`Retouch.method` 1)."""

    def reopen(self, state):
        """The first photo with settings from the catalog, as after a start of the program."""
        shot = self.w.photos[0]
        EditStore(self.folder / 'photo-edits.sqlite3').save_many([(shot.path, file_signature(shot.path), time_ns(), state)])
        self.close_window()
        self.w = desktop.MainWindow(settings=self.w.settings, data_dir=str(self.folder))
        self.w._alert = lambda title, error: self.fail(f'{title}: {error}')
        self.w.show()
        self.canvas = self.w.canvas
        self.w.add_files([str(path) for path in self.paths])
        self.settled()
        return self.w.current

    def noted(self):
        note, renew = (not item.isHidden() for item in (self.w.method_note, self.w.method_renew))
        self.assertEqual(note, renew)
        return note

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


if __name__ == '__main__':
    unittest.main()
