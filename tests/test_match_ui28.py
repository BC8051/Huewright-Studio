"""Studio 2.8 QA (2026-12-25, M2): the reference match (追色) between the choice of a reference and the picture.

Owner: "someone reported that the effect of 追色 seems not very noticeable". Measured through the window: the picture
on screen, the 100 % view and the export all carry the match; what made it look like nothing was the conservative
cross-scene mode (the default), the strength sliders below 100 % and a status that said 已套用參考色調 whatever the
match did. The sentence under 分析並追色 now gives the measured change and names the control that makes it stronger
(tone_relay/match_report.py).
"""
import json
import os
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from time import monotonic, sleep
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402
from PySide6.QtCore import QSettings  # noqa: E402
from PySide6.QtWidgets import QApplication, QDialog  # noqa: E402

from tone_relay import i18n, match_report  # noqa: E402
from tone_relay.color import fit_match  # noqa: E402
from tone_relay.content_guard import ContentGuard  # noqa: E402

HAN = re.compile('[\u3400-\u9fff]')


def scene(seed, size=(240, 360)):
    """A photo-like frame: soft patches of many colours with neutral ground, 16 bit."""
    rng = np.random.default_rng(seed)
    small = rng.uniform(.08, .92, (6, 9, 3))
    small[::2, ::2] = small[::2, ::2].mean(axis=-1, keepdims=True)         # neutral patches
    rows = np.linspace(0, 5, size[0]).round().astype(int)
    cols = np.linspace(0, 8, size[1]).round().astype(int)
    frame = small[rows][:, cols] + rng.normal(0, .012, (*size, 3))
    return (np.clip(frame, 0, 1) * 65535).astype(np.uint16)


def warm(frame):
    """The same frame with a strong warm grade."""
    values = (frame / 65535 * [1.18, 1., .72]) ** .85
    return (np.clip(values, 0, 1) * 65535).astype(np.uint16)


class Report(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.photo = scene(1)
        cls.reference = warm(scene(2))
        cls.fits = {mode: fit_match(cls.photo, cls.reference, mode) for mode in ('scene', 'distribution')}

    def note(self, mode, tone=.65, chroma=.85, protect=.4, **more):
        return match_report.note(self.fits[mode], self.photo, tone, chroma, protect, mode=mode, **more)

    def test_the_amount_is_the_distance_the_match_moves_the_photo(self):
        fit = self.fits['distribution']
        full, usual, half = (match_report.effect(fit, self.photo, *s) for s in ((1, 1, 0), (.65, .85, .4), (.3, .3, 0)))
        self.assertGreater(full, usual)
        self.assertGreater(usual, half)
        self.assertGreater(half, 0)
        self.assertEqual(match_report.effect(fit, self.photo, 0, 0, 0), 0)
        self.assertEqual(match_report.effect(None, self.photo, 1, 1, 0), 0)
        same = fit_match(self.photo, self.photo, 'distribution')
        self.assertLess(match_report.effect(same, self.photo, 1, 1, 0), .3)

    def test_a_cross_scene_match_that_hardly_shows_says_so_and_names_the_other_mode(self):
        amount = match_report.effect(self.fits['scene'], self.photo, .65, .85, .4)
        self.assertLess(amount, match_report.SLIGHT)                       # the case the owner reported
        text = self.note('scene')
        self.assertNotIn('已套用參考色調。', text)                           # 2.8.0 said just this
        self.assertIn(f'{amount:.1f}', text)
        self.assertIn('整體色盤', text)
        self.assertIn('分析並追色', text)

    def test_a_match_that_shows_is_reported_with_its_amount(self):
        amount = match_report.effect(self.fits['distribution'], self.photo, .65, .85, .4)
        self.assertGreater(amount, match_report.SLIGHT)
        self.assertEqual(self.note('distribution'), match_report.APPLIED.format(now=f'{amount:.1f}'))

    def test_low_sliders_are_named_with_what_full_strength_gives(self):
        text = self.note('distribution', .2, .2, .4)
        full = match_report.effect(self.fits['distribution'], self.photo, 1, 1, 0)
        self.assertIn('亮度匹配', text)
        self.assertIn(f'{full:.1f}', text)

    def test_sliders_at_zero_say_the_match_does_nothing(self):
        self.assertEqual(self.note('distribution', 0, 0, .4), match_report.OFF)
        self.assertEqual(self.note('scene', 0, 0, 0), match_report.OFF)

    def test_the_soft_suggestion_and_a_group_of_references_are_named(self):
        self.assertIn('柔和風格建議', self.note('distribution', .5, .5, 0, guard=ContentGuard(strength=.3)))
        self.assertIn('亮度匹配', self.note('distribution', .1, .1, 0, guard=ContentGuard(strength=.9)))
        self.assertIn('多張參考照', self.note('scene', group=True))

    def test_a_reference_like_the_photo_is_not_blamed_on_a_control(self):
        same = fit_match(self.photo, self.photo, 'distribution')
        text = match_report.note(same, self.photo, 1, 1, 0, mode='distribution')
        self.assertIn('原本就接近', text)
        scene_fit = fit_match(self.photo, self.photo, 'scene')             # cross-scene, the other mode tried too:
        text = match_report.note(scene_fit, self.photo, 1, 1, 0, mode='scene',
                                 other=match_report.alternative(self.photo, self.photo))
        self.assertIn('原本就接近', text)                                   # it is not sent to a mode that gives nothing
        self.assertNotIn('整體色盤', text)

    def test_a_cross_scene_match_says_what_the_other_mode_gives_for_this_photo(self):
        other = match_report.alternative(self.photo, self.reference)
        more = match_report.effect(other, self.photo, .65, .85, .4)
        text = self.note('scene', other=other)
        self.assertIn(f'約可到 {more:.1f}', text)
        self.assertIsNone(match_report.alternative(self.photo, np.zeros((0, 0, 3), np.uint16)))

    def test_the_soft_suggestion_gives_an_upper_bound_and_its_switch(self):
        text = self.note('distribution', 1, 1, 0, guard=ContentGuard())
        self.assertIn('柔和風格建議', text)
        self.assertIn('以下', text)

    def test_every_sentence_is_in_english_and_simplified_chinese(self):
        self.addCleanup(i18n.set_language, i18n.DEFAULT_LANGUAGE)
        sentences = [match_report.APPLIED.format(now='4.7'), match_report.APPLIED_SOFT.format(now='4.7'), match_report.OFF]
        sentences += [text.format(level=level, now='0.9', full='3.1', other='5.2')
                      for text in match_report.WEAK.values() for level in match_report.LEVELS]
        for language in ('en', 'zh-Hans'):
            i18n.set_language(language)
            for sentence in sentences:
                shown = i18n.tr(sentence)
                self.assertNotEqual(shown, sentence, (language, sentence))
                self.assertTrue('0.9' in shown or '4.7' in shown or sentence == match_report.OFF)
                if language == 'en':
                    self.assertIsNone(HAN.search(shown), shown)
        catalog = json.loads(Path(i18n.__file__).with_name('ui_strings.json').read_text(encoding='utf-8'))
        for level in match_report.LEVELS:
            self.assertIn(level, catalog['en'])


def save(path, frame):
    Image.fromarray((frame >> 8).astype(np.uint8)).save(path, quality=95)
    return path


class Window(unittest.TestCase):
    """The real main window, offscreen: a photo, a reference, the button, and what the user is told and given."""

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
                           and not w.matching and not w.reference_loading), 'settled preview')

    def setUp(self):
        import tone_relay.desktop as desktop
        self.desktop = desktop
        self.addCleanup(i18n.set_language, i18n.DEFAULT_LANGUAGE)
        folder = TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name).resolve()
        os.environ['XDG_DATA_HOME'] = os.environ['XDG_CONFIG_HOME'] = folder.name
        self.w = desktop.MainWindow(settings=QSettings(str(self.folder / 'p.ini'), QSettings.Format.IniFormat),
                                    data_dir=folder.name)
        self.w._alert = lambda title, error: self.fail(f'{title}: {error}')
        self.w.show()
        self.addCleanup(self.close_window)
        self.paths = [save(self.folder / f'photo{seed}.jpg', scene(seed)) for seed in (1, 3)]
        self.references = [save(self.folder / f'reference{seed}.jpg', warm(scene(seed))) for seed in (2, 4)]
        self.w.add_files([str(path) for path in self.paths])
        self.settled()
        self.w.list.setCurrentRow(0)
        self.settled()

    def close_window(self):
        w = self.w
        w.warm_timer.stop()
        w._save_catalog()
        self.wait(lambda: not w.pending_saves and not w.jobs and not w.thumbnail_running, 'jobs')
        w.close()
        self.wait(lambda: not w.isVisible(), 'close')
        w.deleteLater()

    def reference(self, *paths, weights=()):
        if len(paths) == 1:
            self.w._load_reference(paths[0])
        else:
            self.w._load_reference(paths[0], paths=tuple(paths), weights=weights or (100,) * len(paths))
        self.wait(lambda: not self.w.reference_loading, 'reference')

    def match(self):
        self.assertTrue(self.w.match_button.isEnabled())
        self.w.match_button.click()
        self.settled()

    def mode(self, name):
        self.w.mode_combo.setCurrentIndex(self.w.mode_combo.findData(name))
        self.app.processEvents()

    def pixels(self):
        self.settled()
        return np.array(self.w.preview_pixels, copy=True)

    @staticmethod
    def distance(a, b):
        from tone_relay.color import as_float, rgb_to_lab
        return float(np.linalg.norm(rgb_to_lab(as_float(a).reshape(-1, 3)) - rgb_to_lab(as_float(b).reshape(-1, 3)),
                                    axis=1).mean() * 100)

    def test_the_sentence_under_the_button_gives_the_amount_and_the_way_to_more(self):
        w = self.w
        plain = self.pixels()
        self.reference(self.references[0])
        self.assertEqual(w.current.match_mode, 'scene')                    # the default mode
        self.match()
        seen = self.distance(plain, self.pixels())
        self.assertLess(seen, match_report.SLIGHT)                         # what the owner was shown: next to nothing
        note = w.match_note.text()
        self.assertIn('整體色盤', note)                                     # ... and now told, with the way out
        promised = float(re.search(r'約可到 ([\d.]+)', note).group(1))      # ... and what that way gives here
        self.assertEqual(w.status.text(), note)
        told = float(re.search(r'變化量 ([\d.]+)', note).group(1))
        self.assertAlmostEqual(told, seen, delta=.25)                      # the number is what the screen shows
        self.mode('distribution')
        self.assertEqual(w.match_note.text(), '按「分析並追色」重新擬合。')
        self.match()
        seen = self.distance(plain, self.pixels())
        self.assertGreater(seen, match_report.SLIGHT)
        told = float(re.fullmatch(match_report.APPLIED.replace('（', '\\（').replace('）', '\\）')
                                  .format(now=r'([\d.]+)'), w.match_note.text()).group(1))
        self.assertAlmostEqual(told, seen, delta=.25)                      # (the sentence samples the pixels)
        self.assertAlmostEqual(promised, seen, delta=.25)                  # the promise was kept
        for knob in (w.tone, w.chroma):
            knob.slider.setValue(0)
        self.assertEqual(w.match_note.text(), match_report.OFF)
        self.assertLess(self.distance(plain, self.pixels()), .05)
        w.tone.slider.setValue(30)
        w.chroma.slider.setValue(30)
        self.assertIn('亮度匹配', w.match_note.text())
        w._select_language('en')
        self.assertIsNone(HAN.search(w.match_note.text()), w.match_note.text())

    def test_several_references_do_not_ask_for_another_fit_for_ever(self):
        w = self.w
        self.mode('distribution')                                          # the photo's mode before the group
        self.reference(*self.references)
        self.assertEqual(w.mode_combo.currentData(), 'scene')              # a group is fitted cross-scene
        self.match()
        self.assertEqual(w.current.fitted_mode, 'scene')
        note = w.match_note.text()
        self.assertNotEqual(note, '按「分析並追色」重新擬合。')              # 2.8.0: this, while the button said
        self.assertIn('變化量', note)                                       #        the match was already applied
        w.match_button.click()
        self.app.processEvents()
        self.assertEqual(w.status.text(), '這張照片已套用目前的參考色調。')

    def test_a_press_while_the_photo_is_developed_again_is_answered(self):
        w = self.w
        self.reference(self.references[0])
        shot = w.current
        decoded = shot.decoded_options
        shot.decoded_options = None                                        # as during a new white balance
        try:
            w.match_button.click()
            self.app.processEvents()
            self.assertEqual(w.status.text(), self.desktop.REDEVELOPING_NOTE)
            self.assertFalse(w.matching)
        finally:
            shot.decoded_options = decoded

    def test_a_matched_photo_without_a_reference_loaded_still_says_what_its_match_does(self):
        w = self.w
        self.reference(self.references[0])
        self.mode('distribution')
        self.match()
        note = w.match_note.text()
        w.reference = None                                                 # as after a restart: no reference is kept
        w._sync()
        self.assertEqual(w.match_note.text(), note)                        # 2.8.0: 先載入來源與參考照片。

    def test_the_export_and_the_other_photo_carry_what_the_screen_shows(self):
        w, desktop = self.w, self.desktop
        plain = self.pixels()
        self.reference(self.references[0])
        self.mode('distribution')
        self.match()
        shown = self.pixels()
        out = self.folder / 'out'
        out.mkdir()

        def ask(shot, folder, converter, **more):
            dialog = desktop.ExportDialog(w, shot, str(out), converter, **more)
            for box in (dialog.raw, dialog.linear, dialog.tiff, dialog.cube_box, dialog.editable, dialog.jpeg,
                        dialog.webp, dialog.psd):
                box.setChecked(False)
            dialog.png.setChecked(True)
            dialog.check()
            self.assertEqual(dialog.result(), QDialog.DialogCode.Accepted)
            return dialog
        w._ask_export = ask
        boxes = []
        desktop_exec, desktop.exec_localized = desktop.exec_localized, lambda dialog, *a: boxes.append(dialog)
        self.addCleanup(setattr, desktop, 'exec_localized', desktop_exec)
        w._export()
        self.wait(lambda: w.export_job is None and boxes, 'export')
        files = sorted(out.glob('*.png'))
        self.assertEqual(len(files), 1)
        exported = np.asarray(Image.open(files[0]).convert('RGB'))
        self.assertEqual(exported.shape, shown.shape)
        self.assertLess(self.distance(shown, exported), .3)                # the file is the picture on screen
        self.assertGreater(self.distance(plain, exported), match_report.SLIGHT)
        # the other photo has no match of its own; coming back, this one still has its match
        w.list.setCurrentRow(1)
        self.wait(lambda: w.current is w.photos[1], 'other photo')
        self.settled()
        self.assertIsNone(w.current.match)
        self.assertEqual(w.match_note.text(), '按「分析並追色」開始。')
        w.list.setCurrentRow(0)
        self.wait(lambda: w.current is w.photos[0], 'back')
        self.assertLess(self.distance(shown, self.pixels()), .01)
        w._undo()
        self.assertLess(self.distance(plain, self.pixels()), .01)
        w._redo()
        self.assertLess(self.distance(shown, self.pixels()), .01)


if __name__ == '__main__':
    unittest.main()


class TheNoteAfterARestart(unittest.TestCase):
    """3.0: with no reference loaded (a new session) a precise match of the same photo was called 已套用 LUT."""

    def test_a_precise_match_is_called_what_it_is(self):
        from types import SimpleNamespace
        from tone_relay import match_report
        from tone_relay.desktop import MainWindow
        window = SimpleNamespace(_same_scene_note=MainWindow._same_scene_note)
        precise = {'status': 'same-scene-paired', 'reasons': ()}
        shot = SimpleNamespace(match=SimpleNamespace(lut=object()), match_p1=precise, tone=65, chroma=85, photo=None, match_regions=())
        self.assertIn('同一張照片', MainWindow._fit_note(window, shot))
        shot.tone = shot.chroma = 0                                          # both sliders at nothing: said as before
        self.assertEqual(MainWindow._fit_note(window, shot), match_report.OFF)
        shot.tone, shot.match_p1 = 65, None                                  # a LUT as the reference
        self.assertIn('LUT', MainWindow._fit_note(window, shot))
        shot.match_p1 = {'status': 'cross-scene', 'reasons': ()}
        self.assertNotIn('同一張照片', MainWindow._fit_note(window, shot))
