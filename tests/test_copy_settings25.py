"""Studio 2.5 (2026-12-23): copy a photo's settings by group, paste them onto other photos (`copy_settings`).

Owner: "add a shortcut like Ctrl C / Ctrl V (Command C / Command V) to copy the edits I made on this photo, as
in Lightroom: when I press it, it asks which ones to copy, and they are pasted onto other photos."
Ctrl+C opens the chooser, Ctrl+V pastes what was chosen onto the selected photos; Ctrl+Shift+C still copies
everything without asking and Ctrl+Shift+V still pastes.
"""
from dataclasses import fields, replace
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic, sleep
import unittest
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402
from PySide6.QtCore import QEvent, QSettings, Qt  # noqa: E402
from PySide6.QtGui import QKeyEvent, QKeySequence  # noqa: E402
from PySide6.QtWidgets import QApplication, QDialog  # noqa: E402

from tone_relay import copy_settings  # noqa: E402
from tone_relay.copy_settings import DEFAULT, IDS, CopySettingsDialog, chosen, stored  # noqa: E402
from tone_relay.edit_state import EditSettings  # noqa: E402
from tone_relay.film import Film  # noqa: E402
from tone_relay.film_negative import Negative  # noqa: E402
from tone_relay.imaging import LightMask, Optics  # noqa: E402
from tone_relay.raw_engine import LEGACY, RawOptions  # noqa: E402
from tone_relay.retouch import Retouch, Stroke  # noqa: E402


def edited():
    """A photo's settings with something set in every group."""
    plain = EditSettings()
    return EditSettings(
        grade=replace(plain.grade, exposure=.3, contrast=.2, warmth=.15, tint=-.1, saturation=.25, vibrance=.1,
                      blending=.7, whites=.05),
        optics=replace(Optics(), glow=.4, vignette=-.3, grain=.2, clarity=.15, denoise=.5, relight=.6,
                       masks=(LightMask('radial', (.5, .5), (.8, .5), exposure=.4),)),
        portrait=replace(Retouch(), smooth=.5),
        strokes=(Stroke('heal', ((.50, .4), (.50, .68)), .055, 1.),),
        tone=30, chroma=40, skin=50,
        film=replace(Film(), amount=.6),
        raw=RawOptions(wb_kelvin=5200, sharpen=.9, colour_noise=.6, look='camera', lens_correction='vignetting'),
        negative=Negative('color', (.2, .3), .5, 1.2))


class Groups(unittest.TestCase):
    def test_every_setting_belongs_to_exactly_one_group(self):
        self.assertEqual(copy_settings.complete(), [])

    def test_all_groups_are_everything(self):
        source, target = edited(), EditSettings()
        self.assertEqual(chosen(source, target, IDS), source.changes())

    def test_no_group_is_nothing(self):
        self.assertEqual(chosen(edited(), EditSettings(), ()), {})

    def test_tone_alone(self):
        source, target = edited(), EditSettings(grade=replace(EditSettings().grade, saturation=-.4, exposure=-1.))
        got = chosen(source, target, {'tone'})
        self.assertEqual(list(got), ['grade'])
        grade = got['grade']
        self.assertEqual((grade.exposure, grade.contrast, grade.whites), (.3, .2, .05))
        self.assertEqual((grade.saturation, grade.warmth, grade.tint, grade.blending), (-.4, 0., 0., target.grade.blending))

    def test_white_balance_takes_the_raw_colour_temperature_and_nothing_else_of_the_develop(self):
        source, target = edited(), EditSettings(raw=replace(LEGACY, sharpen=.2))
        got = chosen(source, target, {'white_balance'})
        self.assertEqual(sorted(got), ['grade', 'raw'])
        self.assertEqual((got['grade'].warmth, got['grade'].tint, got['grade'].exposure), (.15, -.1, 0.))
        self.assertEqual(got['raw'], replace(LEGACY, sharpen=.2, wb_kelvin=5200))

    def test_detail_takes_the_develop_but_not_its_colour_temperature(self):
        source, target = edited(), EditSettings(raw=replace(LEGACY, wb_kelvin=3000), optics=replace(Optics(), glow=.9))
        got = chosen(source, target, {'detail'})
        self.assertEqual(sorted(got), ['lens_kept', 'optics', 'raw'])
        self.assertEqual(got['raw'], replace(source.raw, wb_kelvin=3000))
        self.assertEqual((got['optics'].denoise, got['optics'].glow, got['optics'].masks), (.5, .9, ()))

    def test_effects_masks_and_lighting_are_separate_parts_of_the_same_object(self):
        source, target = edited(), EditSettings()
        effects = chosen(source, target, {'effects'})['optics']
        self.assertEqual((effects.glow, effects.vignette, effects.grain, effects.clarity), (.4, -.3, .2, .15))
        self.assertEqual((effects.masks, effects.relight, effects.denoise), ((), 0., 0.))
        masks = chosen(source, target, {'masks'})['optics']
        self.assertEqual((masks.masks, masks.glow, masks.relight), (source.optics.masks, 0., 0.))
        self.assertEqual(chosen(source, target, {'lighting'})['optics'].relight, .6)

    def test_whole_settings(self):
        source, target = edited(), EditSettings()
        self.assertEqual(chosen(source, target, {'film'}), {'film': source.film})
        self.assertEqual(chosen(source, target, {'portrait'}), {'portrait': source.portrait})
        self.assertEqual(chosen(source, target, {'strokes'}), {'strokes': source.strokes})
        self.assertEqual(chosen(source, target, {'negative'}), {'negative': source.negative})
        match = chosen(source, target, {'match'})
        self.assertEqual(sorted(match), sorted(('match', 'tone', 'chroma', 'skin', 'match_mode', 'fitted_mode', 'match_p1',
                                                'match_guard', 'match_regions')))
        self.assertEqual((match['tone'], match['chroma'], match['skin']), (30, 40, 50))

    def test_an_unknown_group_is_refused(self):
        with self.assertRaises(ValueError):
            chosen(edited(), EditSettings(), {'tone', 'no_such_group'})

    def test_what_is_placed_on_one_picture_is_off_at_first(self):
        self.assertEqual(set(IDS) - DEFAULT, {'sky', 'scene_effects', 'crop', 'geometry', 'lighting', 'masks', 'strokes', 'negative'})
        self.assertEqual(len(IDS), len(set(IDS)))

    def test_the_groups_a_photo_was_edited_in(self):
        self.assertEqual(copy_settings.modified(EditSettings()), frozenset())
        self.assertEqual(copy_settings.modified(edited()), set(IDS) - {'curves', 'lens_blur', 'rays', 'sky', 'scene_effects', 'crop', 'geometry'})
        plain = EditSettings()
        self.assertEqual(copy_settings.modified(replace(plain, grade=replace(plain.grade, exposure=.1))), {'tone'})
        self.assertEqual(copy_settings.modified(replace(plain, raw=replace(LEGACY, wb_kelvin=5200))), {'white_balance'})
        self.assertEqual(copy_settings.modified(replace(plain, raw=replace(LEGACY, sharpen=.9))), {'detail'})
        self.assertEqual(copy_settings.modified(replace(plain, optics=replace(Optics(), denoise=.3))), {'detail'})
        self.assertEqual(copy_settings.modified(replace(plain, tone=50)), {'match'})
        # Against another starting point: only what differs from it.
        self.assertEqual(copy_settings.modified(edited(), edited()), frozenset())

    def test_a_colour_match_with_arrays_counts_as_edited(self):
        from tone_relay.color import Match
        import inspect
        names = list(inspect.signature(Match).parameters)
        match = Match(*(np.zeros((4, 3), np.float32) for _ in names))          # arrays in every place
        self.assertEqual(copy_settings.modified(replace(EditSettings(), match=match)), {'match'})
        both = replace(EditSettings(), match=match)
        self.assertEqual(copy_settings.modified(both, both), frozenset())       # the same object: not a change

    def test_the_stored_choice(self):
        self.assertEqual(stored(''), DEFAULT)
        self.assertEqual(stored(None), DEFAULT)
        self.assertEqual(stored('tone,colour'), {'tone', 'colour'})
        self.assertEqual(stored('tone,no_such_group,,masks'), {'tone', 'masks'})
        self.assertEqual(stored('no_such_group'), DEFAULT)


class Dialog(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_it_shows_every_group_with_the_given_choice(self):
        dialog = CopySettingsDialog(None, {'tone', 'masks'})
        self.addCleanup(dialog.deleteLater)
        self.assertEqual(list(dialog.boxes), list(IDS))
        self.assertEqual(dialog.groups(), {'tone', 'masks'})
        self.assertTrue(dialog.copy_button.isEnabled())

    def test_all_none_and_defaults(self):
        dialog = CopySettingsDialog(None)
        self.addCleanup(dialog.deleteLater)
        self.assertEqual(dialog.groups(), DEFAULT)
        dialog._all(False)
        self.assertEqual(dialog.groups(), frozenset())
        self.assertFalse(dialog.copy_button.isEnabled())           # nothing to copy
        dialog._all(True)
        self.assertEqual(dialog.groups(), set(IDS))
        dialog._set(DEFAULT)
        self.assertEqual(dialog.groups(), DEFAULT)
        dialog.boxes['tone'].setChecked(False)
        self.assertEqual(dialog.groups(), DEFAULT - {'tone'})

    def test_modified_only_checks_what_the_photo_was_edited_in(self):
        dialog = CopySettingsDialog(None, DEFAULT, {'tone', 'masks'})
        self.addCleanup(dialog.deleteLater)
        self.assertEqual(dialog.groups(), DEFAULT)                  # opens with the kept choice, as before
        self.assertTrue(dialog.modified_button.isEnabled())
        dialog.modified_button.click()
        self.assertEqual(dialog.groups(), {'tone', 'masks'})
        self.assertTrue(dialog.copy_button.isEnabled())

    def test_modified_only_is_off_for_an_unedited_photo(self):
        dialog = CopySettingsDialog(None, DEFAULT)
        self.addCleanup(dialog.deleteLater)
        self.assertFalse(dialog.modified_button.isEnabled())

    def test_every_title_has_both_translations(self):
        import json
        catalog = json.loads((Path(copy_settings.__file__).with_name('ui_strings.json')).read_text(encoding='utf-8'))
        for _, title, _ in copy_settings.GROUPS:
            for language in ('en', 'zh-Hans'):
                self.assertIn(title, catalog[language], (title, language))


class Window(unittest.TestCase):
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
                           and not w.preview_running and w.last_preview == w.preview_revision), 'settled preview')

    def setUp(self):
        import tone_relay.desktop as desktop
        self.desktop = desktop
        folder = TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        os.environ['XDG_DATA_HOME'] = os.environ['XDG_CONFIG_HOME'] = folder.name
        self.w = desktop.MainWindow(settings=QSettings(str(self.folder / 'p.ini'), QSettings.Format.IniFormat),
                                    data_dir=folder.name)
        self.w._alert = lambda title, error: self.fail(f'{title}: {error}')
        self.w.show()
        self.addCleanup(self.close_window)
        rng = np.random.default_rng(5)
        names = []
        for index in range(3):
            target = self.folder / f'photo{index}.jpg'
            Image.fromarray(rng.integers(40, 200, (600, 800, 3), dtype=np.uint8)).save(target)
            names.append(str(target))
        self.w.add_files(names)
        self.settled()

    def close_window(self):
        w = self.w
        w.warm_timer.stop()
        w._save_catalog()
        self.wait(lambda: not w.pending_saves and not w.jobs and not w.thumbnail_running, 'jobs')
        w.close()
        self.wait(lambda: not w.isVisible(), 'close')
        w.deleteLater()

    def show(self, row):
        self.w.list.setCurrentRow(row)
        self.wait(lambda: self.w.current is self.w.photos[row], 'photo shown')
        self.settled()

    def edit_first(self):
        self.show(0)
        shot = self.w.current
        self.assertTrue(self.w._change_photo('測試', grade=replace(shot.grade, exposure=.3, saturation=.25, warmth=.15),
                                             optics=replace(shot.optics, glow=.4,
                                                            masks=(LightMask('radial', (.5, .5), (.8, .5), exposure=.4),))))
        self.settled()
        return shot

    def test_the_shortcuts(self):
        w = self.w
        self.assertEqual(w.copy_some_action.shortcut(), QKeySequence('Ctrl+C'))
        self.assertEqual(w.paste_action.shortcuts(), [QKeySequence('Ctrl+V'), QKeySequence('Ctrl+Shift+V')])
        self.assertEqual(w.copy_action.shortcut(), QKeySequence('Ctrl+Shift+C'))          # as before: everything
        self.assertTrue(w.copy_some_action.isEnabled())
        self.assertFalse(w.paste_action.isEnabled())                                     # nothing copied yet

    def test_ctrl_c_asks_and_ctrl_v_pastes_what_was_chosen(self):
        w, desktop = self.w, self.desktop
        first = self.edit_first()
        seen = []

        def answer(dialog):
            seen.append(dialog.groups())
            self.assertEqual(dialog.changed, {'tone', 'white_balance', 'colour', 'effects', 'masks'})      # what edit_first set
            dialog.boxes['colour'].setChecked(False)
            return QDialog.DialogCode.Accepted
        with patch.object(desktop, 'exec_localized', answer):
            w.copy_some_action.trigger()
        self.assertEqual(seen, [DEFAULT])
        self.assertEqual(w.clipboard_groups, DEFAULT - {'colour'})
        self.assertTrue(w.paste_action.isEnabled())
        self.show(1)
        second = w.current
        w.paste_action.trigger()
        self.settled()
        self.assertEqual((second.grade.exposure, second.grade.warmth, second.optics.glow), (.3, .15, .4))
        self.assertEqual(second.grade.saturation, 0.)                     # colour was not chosen
        self.assertEqual(second.optics.masks, ())                         # masks are off unless asked for
        self.assertEqual(first.grade.saturation, .25)
        w.undo_action.trigger()
        self.settled()
        self.assertEqual((second.grade.exposure, second.optics.glow), (0., 0.))
        # The choice is kept for the next time.
        with patch.object(desktop, 'exec_localized', lambda dialog: seen.append(dialog.groups()) or QDialog.DialogCode.Rejected):
            w.copy_some_action.trigger()
        self.assertEqual(seen[-1], DEFAULT - {'colour'})
        self.assertEqual(w.clipboard_groups, DEFAULT - {'colour'})          # cancelled: the clipboard stays

    def test_pasting_onto_several_selected_photos(self):
        w = self.w
        self.edit_first()
        w._copy_photo_settings({'tone', 'masks'})
        w.list.clearSelection()
        for row in (1, 2):
            w.list.item(row).setSelected(True)
        self.app.processEvents()
        w._paste_photo_settings()
        self.settled()
        for row in (1, 2):
            shot = w.photos[row]
            self.assertEqual((shot.grade.exposure, shot.grade.saturation, shot.grade.warmth), (.3, 0., 0.), row)
            self.assertEqual(len(shot.optics.masks), 1, row)
            self.assertEqual(shot.optics.glow, 0., row)

    def test_copying_everything_still_works_as_before(self):
        w = self.w
        first = self.edit_first()
        w.copy_action.trigger()
        self.assertIsNone(w.clipboard_groups)
        self.show(1)
        w.paste_action.trigger()
        self.settled()
        second = w.current
        self.assertEqual((second.grade, second.optics.glow, second.optics.masks), (first.grade, .4, first.optics.masks))

    def test_a_text_field_keeps_ctrl_c_for_its_text(self):
        """Qt asks the focused control first (ShortcutOverride); a text field claims copy and paste."""
        field = next(iter(self.w.grade_knobs.values())).box.lineEdit()
        for key in (Qt.Key.Key_C, Qt.Key.Key_V):
            event = QKeyEvent(QEvent.Type.ShortcutOverride, key, Qt.KeyboardModifier.ControlModifier)
            event.ignore()
            QApplication.sendEvent(field, event)
            self.assertTrue(event.isAccepted(), key)


if __name__ == '__main__':
    unittest.main()
