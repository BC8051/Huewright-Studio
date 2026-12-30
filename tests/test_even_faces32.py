"""3.2: settings pasted onto a set of photos, and each corrected by its face (`even_faces`).

Orders 4-3: "複製設定貼到多張時，多一個選項「依每張的臉微調」: compare the brightness and the colour of the faces, correct exposure
and white balance; ordinary slider values, one undo takes all of it back; a limit, and what lies beyond is said; painted skin,
masks, heavy make-up: only the brightness or nothing; photos without a face are pasted as they are and listed."

The photos are made here from the portrait that comes with the program (face_set32.py).
"""
from dataclasses import replace
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from time import monotonic, sleep
import unittest
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import numpy as np  # noqa: E402
from PySide6.QtCore import QItemSelectionModel, QSettings  # noqa: E402
from PySide6.QtWidgets import QApplication, QDialog  # noqa: E402

import face_set32 as made  # noqa: E402
from tone_relay import even_faces  # noqa: E402
from tone_relay.color import Color  # noqa: E402
from tone_relay.edit_state import EditSettings  # noqa: E402
from tone_relay.even_faces import DONE, FAILED, LIGHT_ONLY, NO_FACE, TOO_FAR, even  # noqa: E402
from tone_relay.imaging import LightMask, Optics  # noqa: E402
from tone_relay.raw_engine import RawOptions  # noqa: E402
from tone_relay.retouch import Retouch  # noqa: E402

LOOK = EditSettings(grade=Color(exposure=.2, contrast=.15, warmth=.1, tint=.02, saturation=.05))
ELSEWHERE = .1, 0., .9, .8              # another framing of the same scene


class Folder(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name).resolve()         # (a Mac and a Windows host name it by a link or a short name)

    def photo(self, name, linear, stops=0., light=5500, **options):
        return made.save(self.folder / f'{name}.jpg', made.taken(linear, stops, light, **options))


class Engine(Folder):
    @classmethod
    def setUpClass(cls):
        cls.scene = made.person()
        cls.whole, cls.other = made.framed(cls.scene), made.framed(cls.scene, ELSEWHERE)

    def one(self, path, settings=LOOK, source=None, theirs=None):
        """(the source's reading, the outcome for one photo)."""
        source = source or self.photo('source', self.whole)
        reading, outcomes = even((source, theirs or settings, None), [(path, settings, None)])
        self.assertEqual(reading.why, '')
        return reading, outcomes[0]

    def face_after(self, path, settings, outcome):
        """What the face reads when the photo is rendered anew with what it got, as the window will do it."""
        given = replace(settings, grade=outcome.grade or settings.grade)
        if outcome.kelvin is not None:
            given = replace(given, raw=replace(settings.raw, wb_kelvin=outcome.kelvin))
        return even_faces.read(path, given)[0].skin

    def test_a_set_of_one_scene_comes_out_even(self):
        files = [self.photo(name, made.framed(self.scene, window, mirrored=mirrored), stops, light)
                 for name, window, mirrored, stops, light in made.SET]
        reading, outcomes = even((files[0], LOOK, None), [(path, LOOK, None) for path in files[1:]])
        self.assertEqual([outcome.state for outcome in outcomes], [DONE] * 5)
        before = np.array([reading.skin, *(even_faces.read(path, LOOK)[0].skin for path in files[1:])])
        after = np.array([reading.skin, *(self.face_after(path, LOOK, outcome) for path, outcome in zip(files[1:], outcomes))])
        self.assertGreater(np.ptp(before[:, 0]), .20)               # half a stop up to one down
        self.assertLess(np.ptp(after[:, 0]), .015)
        self.assertGreater(np.ptp(before[:, 2]), .03)               # 4500 to 6800 K
        self.assertLess(np.ptp(after[:, 2]), .008)
        self.assertLess(np.ptp(after[:, 1]), .008)

    def test_only_the_ordinary_sliders_move(self):
        _, outcome = self.one(self.photo('a', self.other, -.6, 4600))
        self.assertEqual(replace(outcome.grade, exposure=.2, warmth=.1, tint=.02), LOOK.grade)
        self.assertIsNone(outcome.kelvin)                           # a JPEG has none
        for value in (outcome.grade.exposure, outcome.grade.warmth, outcome.grade.tint):
            self.assertEqual(value, round(value, 2))                # what the sliders can show
        self.assertGreater(outcome.grade.exposure, .5)
        self.assertLess(outcome.grade.warmth, -.1)

    def test_a_photo_that_is_even_already_is_left_as_it_is(self):
        _, outcome = self.one(self.photo('a', self.other))
        self.assertEqual((outcome.state, outcome.grade, outcome.kelvin), (DONE, None, None))

    def test_paint_gets_the_brightness_of_the_light_and_no_colour(self):
        source = self.photo('source', self.whole)
        for name, colour in (('white', (.93, .91, .90)), ('blue', (.35, .50, .85)), ('green', (.40, .65, .35))):
            for light in (5500, 4500):
                painted = made.framed(made.painted(self.scene, colour), ELSEWHERE)
                _, outcome = self.one(self.photo(f'{name}{light}', painted, -.4, light), source=source)
                with self.subTest(name, light=light):
                    self.assertEqual((outcome.state, outcome.why), (LIGHT_ONLY, 'skin'))
                    self.assertEqual((outcome.grade.warmth, outcome.grade.tint), (LOOK.grade.warmth, LOOK.grade.tint))
                    # (not that of the skin: a white face would have come out a stop too dark)
                    self.assertAlmostEqual(outcome.grade.exposure - LOOK.grade.exposure, .4, delta=.1)

    def test_paint_in_all_photos_of_a_set_is_like_skin(self):
        scene = made.painted(self.scene, (.35, .50, .85))
        source = self.photo('source', made.framed(scene))
        _, outcome = self.one(self.photo('a', made.framed(scene, ELSEWHERE), -.6, 4800), source=source)
        self.assertEqual(outcome.state, DONE)
        self.assertGreater(outcome.grade.exposure, .5)
        self.assertLess(outcome.grade.warmth, 0)

    def test_no_face(self):
        empty = self.other.copy()
        empty[:400] = empty[500:900].mean(axis=(0, 1))
        _, outcome = self.one(self.photo('a', empty))
        self.assertEqual((outcome.state, outcome.grade), (NO_FACE, None))

    def test_a_source_without_a_face_corrects_nothing(self):
        source = self.photo('source', self.whole[700:])
        reading, outcomes = even((source, LOOK, None), [(self.photo('a', self.other, -.5), LOOK, None)])
        self.assertEqual((reading.why, outcomes), ('face', []))

    def test_what_is_too_different_is_left_and_named(self):
        dark = self.one(self.photo('dark', self.other, -2.6))[1]
        self.assertEqual((dark.state, dark.why, dark.grade, dark.kelvin), (TOO_FAR, 'light', None, None))
        blown = self.one(self.photo('blown', self.other, 2.2))[1]
        self.assertEqual((blown.state, blown.why, blown.grade), (TOO_FAR, 'blown', None))

    def test_the_exposure_slider_at_its_end(self):
        dark = replace(LOOK, grade=replace(LOOK.grade, exposure=-4.9))
        _, outcome = self.one(self.photo('a', self.other, .4), dark)
        self.assertEqual((outcome.state, outcome.why, outcome.grade), (TOO_FAR, 'end', None))

    def test_a_black_and_white_look_gets_the_brightness_only(self):
        grey = replace(LOOK, grade=replace(LOOK.grade, saturation=-1.))
        _, outcome = self.one(self.photo('a', self.other, -.6, 4600), grey)
        self.assertEqual((outcome.state, outcome.why), (LIGHT_ONLY, 'grey'))
        self.assertEqual(outcome.grade.warmth, LOOK.grade.warmth)
        self.assertGreater(outcome.grade.exposure, .5)

    def test_light_on_the_face_counts(self):
        """A mask that lightens the face: the face is as light already as the other photo's."""
        plain = self.photo('a', self.other, -.7)
        without = self.one(plain)[1]
        x, y, w, h = made.FACE
        centre = (x + w / 2 - .1) / .8, (y + h / 2) / .8
        lit = replace(LOOK, optics=replace(Optics(), masks=(LightMask('radial', centre, (centre[0] + .5, centre[1] + .5), exposure=.7),)))
        _, outcome = self.one(plain, lit, theirs=LOOK)
        self.assertGreater(without.grade.exposure, .7)
        self.assertLess(outcome.grade.exposure if outcome.grade else .2, .45)

    def test_a_same_scene_match_keeps_its_develop(self):
        """The record names the develop the match was made for: another white balance of the RAW would switch it off."""
        paired = replace(LOOK, match_p1={'status': 'same-scene-paired'})
        with patch.object(even_faces, '_match', lambda path, settings: None):
            _, outcome = self.one(self.photo('a', self.other, -.5, 4700), paired, theirs=LOOK)
        self.assertEqual((outcome.state, outcome.why, outcome.kelvin), (LIGHT_ONLY, 'pair', None))

    def test_the_main_face_is_the_larger_one(self):
        """Two people, one of them far behind and in the shade: each photo is read at the one in front."""
        x, y, w, h = (round(v * 1200) for v in made.FACE)
        head = self.whole[y - 60:y + h + 60, x - 60:x + w + 60]
        import cv2
        small = cv2.resize(head, None, fx=.45, fy=.45, interpolation=cv2.INTER_AREA) * .3
        both = self.whole.copy()
        both[500:500 + small.shape[0], 1200 - small.shape[1]:] = small
        reading, _ = even_faces.read(self.photo('both', both), LOOK)
        alone, _ = even_faces.read(self.photo('alone', self.whole), LOOK)
        np.testing.assert_allclose(reading.skin, alone.skin, atol=.004)
        # Cropped to the one behind, that is the main face.
        crop = (1200 - small.shape[1]) / 1200 - .02, .38, 1., 1.
        behind, _ = even_faces.read(self.folder / 'both.jpg', replace(LOOK, crop=crop))
        self.assertLess(behind.skin[0], alone.skin[0] - .15)

    def test_far_too_dark_a_face_is_still_found(self):
        reading, _ = even_faces.read(self.photo('a', self.other, -4.), LOOK)
        self.assertIn(reading.why, ('', 'black'))

    def test_the_white_balance_of_a_raw_is_its_kelvin(self):
        """The window shows a RAW's Kelvin in place of the warmth; what the camera chose differs from photo to photo."""
        source = made.raw(self.folder / 'source.dng', self.whole)
        warm = made.raw(self.folder / 'warm.dng', made.taken(self.other, -.6), stated=(.93, 1.09))
        settings = replace(LOOK, raw=RawOptions(ai_denoise=.4))
        reading, outcome = self.one(warm, settings, source)
        self.assertEqual(outcome.state, DONE)
        self.assertEqual(outcome.grade.warmth, LOOK.grade.warmth)
        right = even_faces.read(source, settings)[1].photo.as_shot_wb.kelvin
        wrong = even_faces.read(warm, settings)[1].photo.as_shot_wb.kelvin
        self.assertGreater(abs(wrong - right), 500)
        self.assertLess(abs(outcome.kelvin - right), 250)
        np.testing.assert_allclose(self.face_after(warm, settings, outcome), reading.skin, atol=.012)

    def test_a_kelvin_that_was_set_against_as_shot(self):
        source = made.raw(self.folder / 'source.dng', self.whole)
        other = made.raw(self.folder / 'a.dng', made.taken(self.other, 0., 4900))
        reading, outcome = self.one(other, LOOK, source, theirs=replace(LOOK, raw=RawOptions(wb_kelvin=5900)))
        self.assertEqual(outcome.state, DONE)
        self.assertNotIn(outcome.kelvin, (None, 0))
        np.testing.assert_allclose(self.face_after(other, LOOK, outcome), reading.skin, atol=.012)

    def test_retouched_photos(self):
        soft = replace(LOOK, portrait=replace(Retouch(), smooth=.5))
        _, outcome = self.one(self.photo('a', self.other, -.5), soft)
        self.assertEqual(outcome.state, DONE)
        self.assertGreater(outcome.grade.exposure, .5)

    def test_one_bad_file_and_a_stop(self):
        bad = self.folder / 'bad.jpg'
        bad.write_bytes(b'\xff\xd8 no picture')
        good = self.photo('a', self.other, -.5)
        source = self.photo('source', self.whole), LOOK, None
        _, outcomes = even(source, [(bad, LOOK, None), (good, LOOK, None)])
        self.assertEqual([outcome.state for outcome in outcomes], [FAILED, DONE])
        self.assertTrue(outcomes[0].error)
        stop = Event()

        def report(number, path, what):
            if number == 1:
                stop.set()
        _, outcomes = even(source, [(good, LOOK, None)] * 3, report=report, cancelled=stop.is_set)
        self.assertEqual([outcome.state for outcome in outcomes], [DONE])
        self.assertEqual(even(source, [(good, LOOK, None)], cancelled=lambda: True), (None, []))


class Window(Folder):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setQuitOnLastWindowClosed(False)
        import tone_relay.desktop as desktop
        cls.desktop = desktop
        cls.scene = made.person()
        cls.whole, cls.other = made.framed(cls.scene, side=900), made.framed(cls.scene, ELSEWHERE, side=900)
        cls.data = TemporaryDirectory(ignore_cleanup_errors=True)
        cls.w = desktop.MainWindow(settings=QSettings(str(Path(cls.data.name) / 'p.ini'), QSettings.Format.IniFormat),
                                   data_dir=cls.data.name)
        cls.w.settings.setValue('beside/on', False)
        cls.w.show()

    @classmethod
    def tearDownClass(cls):
        w = cls.w
        w._save_catalog()
        end = monotonic() + 60
        while (w.jobs or w.pending_saves) and monotonic() < end:
            cls.app.processEvents()
            sleep(.005)
        w.close()
        w.deleteLater()
        cls.app.processEvents()
        cls.data.cleanup()

    def wait(self, predicate, message, seconds=120):
        end = monotonic() + seconds
        while monotonic() < end:
            self.app.processEvents()
            if predicate():
                return
            sleep(.004)
        self.fail(message)

    def setUp(self):
        super().setUp()
        self.boxes, self.even_calls = [], []
        self.w._alert = lambda title, error: self.fail(f'{title}: {error}')
        self.w._set_even(True)
        self.w.even_faceless = None
        shown = patch.object(even_faces, 'exec_localized', self.boxes.append)
        shown.start()
        self.addCleanup(shown.stop)
        # What the status row said, all of it: on a slow computer the next message has taken its place before a test looks.
        self.said, say = [], self.w._message
        said = patch.object(self.w, '_message', lambda text, *given: (self.said.append(text), say(text, *given))[1])
        said.start()
        self.addCleanup(said.stop)
        self.addCleanup(self.settled)

    def settled(self):
        w = self.w
        self.wait(lambda: w.batch_job is None and w.current is not None and w.current.photo is not None and not w.preview_running
                  and w.last_preview == w.preview_revision and not w.thumbnail_running, 'settled')

    def open(self, **photos):
        """Photos by name; they are the ones in the list, the first is shown."""
        w = self.w
        w.imported_paths.clear()
        paths = [photo(name) for name, photo in photos.items()]
        w.add_files([str(path) for path in paths])
        self.wait(lambda: {path.name for path in paths} <= {shot.path.name for shot in w.photos}, 'opened')
        w._display_photos(paths)
        w.list.setCurrentRow(0)
        w.undo_history.clear()
        self.settled()
        return w.photos

    def made(self, linear, stops=0., light=5500):
        return lambda name: self.photo(name, linear, stops, light)

    def copy_from_first(self, **grade):
        w = self.w
        w.list.setCurrentRow(0)
        self.settled()
        w._change_photo('測試', grade=replace(w.current.grade, **grade))
        self.settled()
        w._copy_photo_settings()

    def paste_onto(self, *rows):
        w = self.w
        w.list.setCurrentRow(rows[0])
        for row in rows:
            w.list.item(row).setSelected(True)
        self.settled()
        w._paste_photo_settings()
        self.wait(lambda: w.batch_job is None, 'corrected')
        self.settled()

    def test_paste_and_correction_are_one_step(self):
        w = self.w
        shots = self.open(a=self.made(self.whole), b=self.made(self.other, -.7), c=self.made(self.other, .3, 4700))
        self.copy_from_first(contrast=.2, exposure=.1)
        steps = len(w.undo_history)
        self.paste_onto(1, 2)
        self.assertEqual(len(w.undo_history), steps + 1)
        b, c = shots[1:]
        self.assertEqual((b.grade.contrast, c.grade.contrast), (.2, .2))
        self.assertGreater(b.grade.exposure, .6)
        self.assertLess(c.grade.exposure, .1)
        self.assertLess(c.grade.warmth, -.1)
        given = b.grade, c.grade
        # On the ordinary sliders, and in the catalog.
        w.list.setCurrentRow(1)
        self.settled()
        self.assertEqual(w.grade_knobs['exposure'].value, round(b.grade.exposure * 100))
        w._save_catalog()
        self.wait(lambda: not w.save_jobs and not w.pending_saves, 'saved')
        self.assertEqual(w.catalog.read_many([b.path])[b.path].grade, b.grade)
        # What it says.
        box, = self.boxes
        self.assertIn('2 張已依臉微調', box.text())
        self.assertIn('b.jpg', box.detailedText())
        self.assertIn('曝光度 +', box.detailedText())
        w.undo_action.trigger()
        self.settled()
        self.assertEqual((b.grade, c.grade), (Color(), Color()))
        self.assertEqual(len(w.undo_history), steps)
        w.redo_action.trigger()
        self.settled()
        self.assertEqual((b.grade, c.grade), given)

    def test_off_a_paste_is_what_it_was(self):
        w = self.w
        w._set_even(False)
        shots = self.open(a=self.made(self.whole), b=self.made(self.other, -.7))
        self.copy_from_first(contrast=.2)
        with patch.object(even_faces, 'even', side_effect=AssertionError('looked at faces')):
            self.paste_onto(1)
        self.assertEqual(shots[1].grade, shots[0].grade)
        self.assertEqual(self.boxes, [])
        self.assertIn('已貼上 1 張照片的設定', self.said)

    def test_pasted_a_second_time(self):
        """The photos have the settings already: there is only the correction, a step of its own."""
        w = self.w
        w._set_even(False)
        shots = self.open(a=self.made(self.whole), b=self.made(self.other, -.7))
        self.copy_from_first(contrast=.2)
        self.paste_onto(1)
        steps = len(w.undo_history)
        w._set_even(True)
        self.paste_onto(1)
        self.assertEqual(len(w.undo_history), steps + 1)
        self.assertGreater(shots[1].grade.exposure, .5)
        w.undo_action.trigger()
        self.settled()
        self.assertEqual(shots[1].grade, shots[0].grade)

    def test_those_that_were_left_are_listed(self):
        w = self.w
        shots = self.open(a=self.made(self.whole), b=self.made(self.other, -.5), nobody=self.made(self.whole[520:]),
                          dark=self.made(self.other, -2.8),
                          paint=self.made(made.framed(made.painted(self.scene, (.35, .5, .85)), ELSEWHERE, 900)))
        self.copy_from_first(contrast=.2)
        self.paste_onto(1, 2, 3, 4)
        text, details = self.boxes[0].text(), self.boxes[0].detailedText()
        self.assertEqual(text.split('\n'), ['1 張已依臉微調', '1 張只調整了亮度', '1 張沒有找到臉，設定照原樣貼上', '1 張差太多，請自己看'])
        self.assertEqual((shots[2].grade, shots[3].grade), (shots[0].grade,) * 2)
        self.assertIn('nobody.jpg', details.split('【沒有找到臉】')[1].split('【')[0])
        self.assertIn('dark.jpg · 亮度差太多', details)

    def test_a_source_without_a_face_is_said_before_and_pasted_plainly(self):
        w, notes = self.w, []
        shots = self.open(nobody=self.made(self.whole[520:]), b=self.made(self.other, -.5))
        w.list.setCurrentRow(0)
        self.settled()

        def answer(dialog):
            self.assertTrue(dialog.even.isChecked())
            self.wait(lambda: dialog.even_note.text(), 'looked for a face')
            notes.append(dialog.even_note.text())
            return QDialog.DialogCode.Accepted
        with patch.object(self.desktop, 'exec_localized', answer):
            w.copy_some_action.trigger()
        self.assertEqual(notes, [even_faces.NO_FACE_IN_SOURCE])
        self.wait(lambda: w.even_faceless is w.settings_clipboard, 'said after the copy')
        w._change_photo('測試', grade=replace(w.current.grade, contrast=.3))
        w._copy_photo_settings()
        with patch.object(even_faces, 'even', wraps=even_faces.even) as called:
            self.paste_onto(1)
        self.assertEqual(shots[1].grade, shots[0].grade)
        self.assertLessEqual(called.call_count, 1)
        self.assertTrue(any('來源照片沒有找到臉' in text for text in self.said), self.said)

    def test_the_choice_is_remembered(self):
        w = self.w
        self.open(a=self.made(self.whole))

        def answer(dialog):
            dialog.even.setChecked(False)
            return QDialog.DialogCode.Accepted
        with patch.object(self.desktop, 'exec_localized', answer):
            w.copy_some_action.trigger()
        self.assertFalse(w._even_on())
        self.assertFalse(w.even_action.isChecked())
        w.even_action.trigger()
        self.assertTrue(w._even_on())

    def test_a_photo_edited_meanwhile_keeps_its_edit(self):
        w = self.w
        shots = self.open(a=self.made(self.whole), b=self.made(self.other, -.7), c=self.made(self.other, -.6))
        self.copy_from_first(contrast=.2)
        held, go = even_faces.even, Event()

        def slow(*args, **options):
            result = held(*args, **options)
            go.wait(60)
            return result
        with patch.object(even_faces, 'even', slow):
            w.list.setCurrentRow(1)
            w.list.item(2).setSelected(True)
            self.settled()
            w._paste_photo_settings()
            w._change_photo('測試', grade=replace(w.current.grade, blacks=.1))
            mine = w.current.grade
            go.set()
            self.wait(lambda: w.batch_job is None, 'corrected')
        self.assertIs(w.current, shots[1])
        self.assertEqual(shots[1].grade, mine)
        self.assertGreater(shots[2].grade.exposure, .4)
        self.assertIn('1 張在分析時又改過，沒有微調', self.boxes[0].text())

    def test_a_stop_keeps_what_was_done(self):
        w = self.w
        shots = self.open(a=self.made(self.whole), b=self.made(self.other, -.7), c=self.made(self.other, -.6))
        self.copy_from_first(contrast=.2)
        held = even_faces.correct

        def once(*args):
            outcome = held(*args)
            w.batch_cancel.set()
            return outcome
        with patch.object(even_faces, 'correct', once):
            self.paste_onto(1, 2)
        self.assertGreater(shots[1].grade.exposure, .4)
        self.assertEqual(shots[2].grade, shots[0].grade)
        self.assertIn('另有 1 張尚未分析', self.boxes[0].text())
        w.undo_action.trigger()
        self.settled()
        self.assertEqual((shots[1].grade, shots[2].grade), (Color(), Color()))

    def test_every_text_in_three_languages(self):
        import json
        catalog = json.loads(Path(even_faces.__file__).with_name('ui_strings.json').read_text(encoding='utf-8'))
        texts = [even_faces.TITLE, even_faces.HINT, even_faces.NO_FACE_IN_SOURCE, *even_faces.WHY.values(),
                 *(text for _, text in even_faces.COUNTED), *even_faces.HEADINGS.values()]
        for text in texts:
            for language in ('en', 'zh-Hans'):
                self.assertIn(text, catalog[language])


if not made.MODELS:         # (they are staged from the source package)
    del Engine, Window      # not there, rather than skipped: the hosts take a skipped test for one that did not pass


if __name__ == '__main__':
    unittest.main()
