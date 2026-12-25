"""Studio 2.8 (2026-12-24): one line in the Detail panel while both denoisers are on.

Measured on the owner's photo (ledger denoise_detail_25): the AI RAW denoise (RAW develop) and the AI denoise
(FFDNet, on the developed picture) together soften the picture: the 1.5 to 4 px band drops only with both on,
it looks out of focus. The owner keeps both features. The panel now says so under the AI denoise, only while
the photo on screen has both above 0. Nothing else changes: no setting, no pixel.
"""
from dataclasses import replace
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic, sleep
from types import SimpleNamespace
import unittest
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402
from PySide6.QtCore import QSettings  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from tone_relay import i18n, raw_denoise  # noqa: E402
from tone_relay.color import Color  # noqa: E402
from tone_relay.imaging import Optics  # noqa: E402
from tone_relay.raw_engine import LEGACY  # noqa: E402


class Words(unittest.TestCase):
    def test_the_line_is_in_both_other_languages(self):
        import tone_relay.desktop as desktop
        catalog = json.loads(Path(i18n.__file__).with_name('ui_strings.json').read_text(encoding='utf-8'))
        text = desktop.DENOISE_BOTH_NOTE
        self.assertIn('AI RAW 降噪', text)
        self.assertIn('AI 降噪', text)
        self.assertIn('both on', catalog['en'][text])
        self.assertIn('one at a time', catalog['en'][text])
        self.assertIn('叠加', catalog['zh-Hans'][text])
        # Directly after the anchor the four branches of this round agreed on (they merge without conflicts).
        keys = list(catalog['en'])
        self.assertEqual(keys[keys.index('細節保留') + 1], text)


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

    def setUp(self):
        import tone_relay.desktop as desktop
        folder = TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name).resolve()
        os.environ['XDG_DATA_HOME'] = os.environ['XDG_CONFIG_HOME'] = folder.name
        self.w = w = desktop.MainWindow(settings=QSettings(str(self.folder / 'p.ini'), QSettings.Format.IniFormat),
                                        data_dir=folder.name)
        w.background_looks = False
        w.show()
        self.addCleanup(self.close_window)
        self.note = w.denoise_both_note

    def close_window(self):
        w = self.w
        w.warm_timer.stop()
        w._save_catalog()
        self.wait(lambda: not w.pending_saves and not w.jobs and not w.thumbnail_running, 'jobs')
        w.close()
        self.wait(lambda: not w.isVisible(), 'close')
        w.deleteLater()

    def pretend_raw(self, raw=LEGACY, optics=Optics(), is_raw=True):
        """A RAW photo on screen, as far as the two sliders are concerned (no RAW file is in the repository)."""
        w = self.w
        shot = SimpleNamespace(raw=raw, optics=optics, grade=Color(), portrait=None,
                               photo=SimpleNamespace(is_raw=is_raw, as_shot_wb=None))
        self.changes = []

        def change(title, **new):
            self.changes.append(title)
            for name in ('raw', 'optics', 'grade'):
                if name in new:
                    setattr(shot, name, new[name])
            return True
        for name, value in (('_change_photo', change), ('_queue_preview', lambda *a: None), ('_sync', lambda *a: None)):
            patcher = patch.object(w, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        available = patch.object(raw_denoise, 'available', lambda: True)       # (the model is a download)
        available.start()
        self.addCleanup(available.stop)
        w.current = shot
        self.addCleanup(setattr, w, 'current', None)
        w.syncing = True                            # as _sync does: the controls take the photo's values
        try:
            w.noise_knobs['ai_denoise'].set_value(round(raw.ai_denoise * 100))
            w.optical_knobs['denoise'].set_value(round(optics.denoise * 100))
        finally:
            w.syncing = False
        w._sync_denoise_note()
        return shot

    def test_the_line_is_under_the_ai_denoise_and_hidden_at_first(self):
        import tone_relay.desktop as desktop
        w, note = self.w, self.note
        self.assertTrue(note.isHidden())
        self.assertEqual(note.text(), desktop.DENOISE_BOTH_NOTE)
        self.assertTrue(note.wordWrap())
        self.assertEqual(note.objectName(), 'Notice')
        layout = note.parentWidget().layout()
        places = {name: next((row for row in range(layout.count()) if layout.itemAt(row).widget() is widget), None)
                  for name, widget in (('note', note), ('detail', w.optical_knobs['denoise_detail']),
                                       ('denoise', w.optical_knobs['denoise']), ('status', w.denoise_status),
                                       ('raw', w.noise_knobs['ai_denoise']))}
        self.assertNotIn(None, places.values(), places)             # the same group as both sliders
        self.assertEqual(places['note'], places['detail'] + 1)
        self.assertEqual(places['detail'], places['denoise'] + 1)
        self.assertLess(places['raw'], places['denoise'])

    def test_it_shows_only_while_both_are_above_zero(self):
        w, note = self.w, self.note
        shot = self.pretend_raw()
        self.assertTrue(note.isHidden())
        raw, ai = w.noise_knobs['ai_denoise'], w.optical_knobs['denoise']
        raw.slider.setValue(80)                                     # the AI RAW denoise alone
        self.assertEqual(shot.raw.ai_denoise, .8)
        self.assertTrue(note.isHidden())
        ai.slider.setValue(40)                                      # and the AI denoise: both
        self.assertEqual(shot.optics.denoise, .4)
        self.assertFalse(note.isHidden())
        ai.slider.setValue(0)
        self.assertTrue(note.isHidden())
        ai.slider.setValue(1)
        self.assertFalse(note.isHidden())
        raw.slider.setValue(0)
        self.assertEqual(shot.raw.ai_denoise, 0.)
        self.assertTrue(note.isHidden())
        raw.slider.setValue(5)
        self.assertFalse(note.isHidden())
        # It only says so: the two settings are what the sliders say, nothing was changed for it.
        self.assertEqual((shot.raw.ai_denoise, shot.optics.denoise, shot.optics.denoise_detail), (.05, .01, .5))

    def test_it_goes_by_the_photo_shown_not_by_a_slider_that_was_not_applied(self):
        w, note = self.w, self.note
        both = replace(LEGACY, ai_denoise=.8), replace(Optics(), denoise=.4)
        self.pretend_raw(*both)
        self.assertFalse(note.isHidden())                           # a photo that comes with both on
        self.pretend_raw()
        self.assertTrue(note.isHidden())                            # the next photo has neither
        # A JPEG, or a RAW of another develop: the AI RAW denoise does not apply there, whatever is stored.
        self.pretend_raw(*both, is_raw=False)
        self.assertTrue(note.isHidden())
        self.pretend_raw(replace(both[0], engine='fp32'), both[1])
        self.assertTrue(note.isHidden())
        # Without the model the slider goes back to 0 and the photo stays without the AI RAW denoise.
        shot = self.pretend_raw(optics=both[1])
        with patch.object(raw_denoise, 'available', lambda: False), \
                patch.object(w.raw_denoise_row, 'get_model', lambda amount=0.: None):
            w.noise_knobs['ai_denoise'].slider.setValue(80)
        self.assertEqual(shot.raw.ai_denoise, 0.)
        self.assertTrue(note.isHidden())
        w.current = None
        w._sync_denoise_note()
        self.assertTrue(note.isHidden())

    def test_a_real_photo_follows_edits_that_do_not_come_from_the_sliders(self):
        from tone_relay.desktop import PhotoChange
        w, note = self.w, self.note
        Image.fromarray(np.full((200, 300, 3), 120, np.uint8)).save(self.folder / 'a.jpg')
        Image.fromarray(np.full((200, 300, 3), 90, np.uint8)).save(self.folder / 'b.jpg')
        w.add_files([str(self.folder / 'a.jpg'), str(self.folder / 'b.jpg')])
        self.wait(lambda: len(w.photos) == 2, 'photos listed')
        w.list.setCurrentRow(0)
        self.wait(lambda: (w.current is w.photos[0] and w.current.photo is not None and w.preview_pixels is not None
                           and not w.preview_running and w.last_preview == w.preview_revision), 'settled preview')
        shot = w.current
        # As settings pasted or undone: through _mark_saved, with no slider moved.
        self.assertIsNotNone(PhotoChange.apply(shot, raw=replace(shot.raw, ai_denoise=.8),
                                               optics=replace(shot.optics, denoise=.4)))
        w._mark_saved([shot])
        self.assertTrue(note.isHidden())                            # a JPEG: the AI RAW denoise does not apply
        shot.photo = replace(shot.photo, is_raw=True)               # (the same settings on a camera RAW)
        w._mark_saved([shot])
        self.assertFalse(note.isHidden())
        w._sync()                                                   # bringing the controls up to date keeps it
        self.assertFalse(note.isHidden())
        self.assertIsNotNone(PhotoChange.apply(shot, optics=replace(shot.optics, denoise=0.)))
        w._mark_saved([shot])
        self.assertTrue(note.isHidden())
        other = w.photos[1]                                         # another photo's settings are not this photo's
        other.raw, other.optics = replace(other.raw, ai_denoise=.8), replace(other.optics, denoise=.4)
        w._mark_edited(other)
        self.assertTrue(note.isHidden())
        shot.raw, shot.optics = LEGACY, Optics()                    # (leave nothing for the window to develop)
        other.raw, other.optics = LEGACY, Optics()


if __name__ == '__main__':
    unittest.main()
