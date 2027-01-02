"""Studio 3.3, the edit panel (docs/studio/EDIT-PANEL-3.3.md): driven in a real window with mouse, wheel and keys.

1. 重設所有設定 (before: 還原原始設定) is also in the menu of the large photo; one undo step brings everything back.
"""
from dataclasses import replace
import json
from pathlib import Path
from unittest.mock import patch

from PySide6.QtCore import Qt

import test_edit_qa28 as qa
from tone_relay import i18n
from tone_relay.edit_state import CatalogMark, EditSettings

RIGHT = Qt.MouseButton.RightButton
STRINGS = json.loads((Path(i18n.__file__).with_name('ui_strings.json')).read_text(encoding='utf-8'))


class ResetAllSettings(qa.Driven):
    def menu_of_the_photo(self, choose=None, at=(.4, .5)):
        """A real right click on the large photo. Gives the texts of its menu; `choose`: the entry that is taken."""
        shown = []

        def opened(menu, _position):
            shown.append([action.text() for action in menu.actions() if not action.isSeparator()])
            for action in menu.actions():
                if choose is not None and action.text().startswith(choose):
                    self.assertTrue(action.isEnabled(), choose)
                    action.trigger()

        with patch('tone_relay.eye_view.exec_localized', opened):
            self.press(self.on_photo(*at), RIGHT)
            self.release(RIGHT)
            self.wait(lambda: shown, 'the menu of the photo')
        self.pump()
        return shown[0]

    def test_the_name_in_three_languages_and_no_old_name_left(self):
        self.assertEqual(self.desktop.RESET_PHOTO_TITLE, '重設所有設定')
        self.assertEqual(self.w.reset_photo_action.text(), '重設所有設定')
        self.assertEqual(STRINGS['en']['重設所有設定'], 'Reset All Settings')
        self.assertEqual(STRINGS['zh-Hans']['重設所有設定'], '重置所有设置')
        for language in ('en', 'zh-Hans'):
            self.assertIn('重設所有設定（{count} 張）', STRINGS[language])
            self.assertIn('已重設 {count} 張照片的所有設定', STRINGS[language])
            self.assertFalse([key for key in STRINGS[language] if '還原原始設定' in key or '照片的原始設定' in key])
        for name in ('desktop.py', 'eye_view.py', 'shortcuts.py', 'tool_search.py'):
            self.assertNotIn('還原原始設定', Path(i18n.__file__).with_name(name).read_text(encoding='utf-8'), name)

    def test_the_right_click_on_the_photo_resets_everything_and_one_undo_brings_it_back(self):
        w = self.w
        shot = w.current
        w._change_photo('t', crop=(.1, .2, .8, .9), grade=replace(shot.grade, exposure=1.25, saturation=.3))
        self.key('rate4')
        self.key('pick')
        w._set_photo_mark(tag='紅')
        self.settled()
        mark = shot.catalog_mark
        self.assertEqual(mark, CatalogMark(4, '紅', 1))
        edited = EditSettings.from_edit(shot)
        steps = len(w.undo_history)

        texts = self.menu_of_the_photo('重設所有設定')
        self.assertIn('重設所有設定', texts)
        self.assertIn('眼睛在這裡', texts)                                  # (what the menu had stays)
        self.settled()
        plain = EditSettings()
        self.assertEqual(shot.crop, plain.crop)                             # the crop too
        self.assertEqual(shot.grade, plain.grade)
        self.assertTrue(EditSettings.from_edit(shot).says_the_same(plain))
        self.assertEqual(len(w.undo_history), steps + 1)                    # one step
        self.assertEqual(w.undo_history[-1].title, '重設所有設定')
        # Rating, flag and label are not settings of the picture: they stay.
        self.assertEqual(shot.catalog_mark, mark)
        self.assertIsInstance(mark, CatalogMark)

        w._undo()
        self.settled()
        self.assertEqual(shot.crop, (.1, .2, .8, .9))
        self.assertEqual((shot.grade.exposure, shot.grade.saturation), (1.25, .3))
        self.assertTrue(EditSettings.from_edit(shot).says_the_same(edited))
        self.assertEqual(shot.catalog_mark, mark)
        w._redo()
        self.settled()
        self.assertTrue(EditSettings.from_edit(shot).says_the_same(plain))

    def test_the_entry_of_the_photos_menu_names_how_many_and_the_strip_has_the_same_action(self):
        w = self.w
        w.list.selectAll()
        self.pump()
        texts = self.menu_of_the_photo()
        self.assertIn('重設所有設定（3 張）', texts)
        shown = []
        with patch('tone_relay.desktop.exec_localized', lambda menu, _where: shown.append(menu.actions())):
            w._photo_context_menu(w.list.visualItemRect(w.list.item(0)).center(), w.list)
        self.assertIn(w.reset_photo_action, shown[0])

    def test_no_menu_while_a_brush_is_held(self):
        self.key('brush')
        shown = []
        with patch('tone_relay.eye_view.exec_localized', lambda menu, _where: shown.append(menu)):
            self.press(self.on_photo(.4, .5), RIGHT)
            self.release(RIGHT)
            self.pump(10)
        self.assertEqual(shown, [])


# ---------------------------------------------------------------------------------------------------------------------
# 2. Brushes as in Lightroom (tone_relay/brush_wheel.py)
from PySide6.QtCore import QPoint  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402

from tone_relay import brush_wheel  # noqa: E402

SHIFT, NONE = Qt.KeyboardModifier.ShiftModifier, Qt.KeyboardModifier.NoModifier


class Brushes(qa.Driven):
    """Wheel events as the window system sends them (to the window, at the pointer), and real key presses."""

    def turn(self, notches=1, modifiers=NONE, at=(.5, .5), sideways=False):
        delta = QPoint(120 * notches, 0) if sideways else QPoint(0, 120 * notches)
        QTest.wheelEvent(self.w.windowHandle(), self.on_photo(*at), delta, QPoint(), modifiers)
        self.pump(6)

    def slide(self, x, y, at=(.5, .5)):
        """Two fingers on a Mac touchpad: a wheel event with a phase and pixels."""
        # (In two parts, begun and ended: Qt sends all wheel events to the widget where a slide began until that slide
        # ends, also those of the next test's window. QTest sends no event without a distance.)
        first = QPoint(x // 2, y // 2)
        for part, phase in ((first, Qt.ScrollPhase.ScrollBegin), (QPoint(x, y) - first, Qt.ScrollPhase.ScrollEnd)):
            QTest.wheelEvent(self.w.windowHandle(), self.on_photo(*at), part * 2, part, NONE, phase)
            self.pump(6)

    def view(self):
        canvas = self.canvas
        return canvas.zoom, canvas.one_to_one, canvas.pan.x(), canvas.pan.y()

    # --- each brush: how it is taken up, and what shows its outline ---
    def mask(self):
        self.key('brush')
        self.settled()
        self.assertEqual(self.canvas.brush, 'light')
        w = self.w
        return w.light_brush_size, w.light_feather, lambda: round(self.canvas.radius * 1000)

    def portrait(self, row=3):
        w = self.w
        w._rail_tool('portrait')
        w.portrait_tabs.button(3).click()
        w.brush_picker.setCurrentIndex(row)
        self.pump()
        self.assertEqual(self.canvas.brush, self.desktop.BRUSHES[row][1])
        return w.brush_radius, None, lambda: round(self.canvas.radius * 1000)

    def removal(self):
        w = self.w
        w._rail_tool('remove')
        self.pump()
        self.assertTrue(w.removal.active)
        self.assertEqual(w.removal.overlay.shape, 'brush')
        return w.removal.radius, w.removal.feather, lambda: round(w.removal.overlay.radius * 1000)

    def lens(self, tool='blur'):
        w = self.w
        w._rail_tool('blur')
        self.pump()
        w.lens_panel.tools[tool].click()
        self.pump()
        self.assertEqual(w.lens_panel.tool, tool)
        return w.lens_panel.params['size'], w.lens_panel.params['feather'], lambda: w.lens_panel.params['size'].value

    def check(self, size, feather, outline, feather_step):
        """What every brush does with the wheel and the keys."""
        w, canvas = self.w, self.canvas
        self.move(self.on_photo(.5, .5))
        view, steps = self.view(), len(w.undo_history)
        start = size.value
        step = max(1, round(start * .12))
        self.turn(1)
        self.assertEqual(size.value, start + step)
        self.assertEqual(outline(), size.value)                     # the outline on the photo, at once
        self.assertEqual(size.box.value(), size.value / size.divisor)       # the number in the panel
        self.turn(-1)
        self.assertEqual(size.value, start + step - max(1, round((start + step) * .12)))
        self.turn(3)
        self.assertGreater(size.value, start)
        self.assertEqual(self.view(), view)                         # the photo stays as large as it was
        large = size.value
        if feather is None:
            self.turn(2, SHIFT)                                     # no feather: nothing, and not the size
            self.turn(2, SHIFT, sideways=True)
            self.assertEqual((size.value, self.view()), (large, view))
        else:
            soft = feather.value
            self.turn(1, SHIFT)
            self.assertEqual(feather.value, min(feather.slider.maximum(), soft + feather_step))
            self.turn(-2, SHIFT, sideways=True)                     # (macOS reports Shift+wheel sideways)
            self.assertEqual(feather.value, max(0, min(feather.slider.maximum(), soft + feather_step) - 2 * feather_step))
            self.assertEqual((size.value, self.view()), (large, view))
        # `]` `[` and with Shift
        self.type(Qt.Key.Key_BracketRight)
        self.assertGreater(size.value, large)
        self.assertEqual(outline(), size.value)
        self.type(Qt.Key.Key_BracketLeft)
        self.type(Qt.Key.Key_BracketLeft)
        self.assertLess(size.value, large)
        if feather is not None:
            soft = feather.value
            self.type(Qt.Key.Key_BracketRight, SHIFT)
            self.assertEqual(feather.value, soft + feather_step)
            self.type(Qt.Key.Key_BracketLeft, SHIFT)
            self.assertEqual(feather.value, soft)
        # Ctrl (Command) + wheel zooms and leaves the brush
        kept = size.value
        self.turn(2, qa.CTRL)
        self.assertAlmostEqual(canvas.zoom, view[0] * 1.19 ** 2, places=6)
        self.assertEqual(size.value, kept)
        # two fingers on a Mac touchpad move the photo (now larger than the view) and leave the brush
        self.turn(6, qa.CTRL)
        pan = canvas.pan.x(), canvas.pan.y()
        self.slide(-30, -20)
        self.assertEqual((canvas.pan.x(), canvas.pan.y()), (pan[0] - 30, pan[1] - 20))
        self.assertEqual(size.value, kept)
        # the ends of the slider hold
        for _ in range(4):
            self.turn(-20)
        self.assertEqual(size.value, size.slider.minimum())
        for _ in range(5):
            self.turn(20)
        self.assertEqual(size.value, size.slider.maximum())
        return steps

    def test_without_a_brush_the_wheel_zooms_as_before(self):
        w, canvas = self.w, self.canvas
        knobs = (w.light_brush_size, w.light_feather, w.brush_radius, w.removal.radius, w.removal.feather,
                 w.lens_panel.params['size'], w.lens_panel.params['feather'])
        values = [knob.value for knob in knobs]
        self.assertIsNone(brush_wheel.held(w))
        for modifiers in (NONE, SHIFT, qa.CTRL):
            zoom = canvas.zoom
            self.turn(1, modifiers)
            self.assertAlmostEqual(canvas.zoom, zoom * 1.19, places=9, msg=str(modifiers))
            self.turn(-1, modifiers)
            self.assertAlmostEqual(canvas.zoom, zoom, places=9, msg=str(modifiers))
        self.type(Qt.Key.Key_BracketRight)
        self.type(Qt.Key.Key_BracketRight, SHIFT)
        self.assertEqual([knob.value for knob in knobs], values)
        self.assertEqual(len(w.undo_history), 0)

    def test_the_mask_brush(self):
        w = self.w
        size, feather, outline = self.mask()
        steps = len(w.undo_history)                                 # (the new mask is a step)
        self.move(self.on_photo(.5, .5))
        self.turn(2)
        self.turn(-1)
        self.assertEqual(len(w.undo_history), steps)                # the size is the tool's: no step
        # The feather is the brush component's, in the photo's record: one turn of the wheel is one step.
        soft = w.current.optics.masks[0].feather
        for _ in range(4):
            self.turn(-1, SHIFT)
        self.assertAlmostEqual(w.current.optics.masks[0].feather, soft - .2)
        self.assertEqual(feather.value, round(soft * 100) - 20)
        self.assertEqual(len(w.undo_history), steps)                # (still turning)
        self.wait(lambda: len(w.undo_history) == steps + 1, 'the turn of the wheel became a step')
        self.assertIsNone(w.drag_edit)
        self.turn(1, SHIFT)
        w._undo()                                                   # (an undo right after a notch takes that turn back)
        self.settled()
        self.assertAlmostEqual(w.current.optics.masks[0].feather, soft - .2)
        w._undo()
        self.settled()
        self.assertAlmostEqual(w.current.optics.masks[0].feather, soft)
        self.assertEqual(self.canvas.brush, 'light')
        self.check(size, feather, outline, 5)

    def test_every_portrait_brush(self):
        for row, (_, key, _) in enumerate(self.desktop.BRUSHES):
            if key is None:
                continue
            with self.subTest(key):
                size, feather, outline = self.portrait(row)
                self.assertEqual(brush_wheel.held(self.w)[:3], ('portrait', size, None))
                self.move(self.on_photo(.5, .5))
                zoom, start = self.canvas.zoom, size.value
                self.turn(1)
                self.assertGreater(size.value, start)
                self.assertEqual((outline(), self.canvas.zoom), (size.value, zoom))
                self.turn(-1)
        steps = self.check(*self.portrait(3), 0)
        self.assertEqual(len(self.w.undo_history), steps)
        self.w.brush_picker.setCurrentIndex(0)                      # 瀏覽與比較: no brush, the wheel zooms
        self.pump()
        self.canvas.fit() if hasattr(self.canvas, 'fit') else None
        zoom, radius = self.canvas.zoom, self.w.brush_radius.value
        self.turn(1)
        self.assertAlmostEqual(self.canvas.zoom, zoom * 1.19, places=6)
        self.assertEqual(self.w.brush_radius.value, radius)

    def test_the_removal_brush(self):
        w = self.w
        size, feather, outline = self.removal()
        # 向內羽化 is under 遮罩選項: while that is closed the brush has no feather to show, and Shift+wheel does nothing.
        self.move(self.on_photo(.5, .5))
        before = feather.value, size.value, self.view()
        self.assertFalse(feather.isVisibleTo(w))
        self.turn(1, SHIFT)
        self.type(Qt.Key.Key_BracketRight, SHIFT)
        self.assertEqual((feather.value, size.value, self.view()), before)
        w.removal.advanced.click()
        self.pump()
        self.assertTrue(feather.isVisibleTo(w))
        steps = self.check(size, feather, outline, 1)
        self.assertEqual(len(w.undo_history), steps)
        for form in ('box', 'lasso'):                               # no brush: the wheel zooms
            w.removal.form.setCurrentIndex(w.removal.form.findData(form))
            self.pump()
            self.assertIsNone(brush_wheel.held(w))
            zoom, radius = self.canvas.zoom, size.value
            self.turn(-1)
            self.assertAlmostEqual(self.canvas.zoom, zoom / 1.19, places=6)
            self.assertEqual(size.value, radius)

    def test_the_lens_blur_brushes(self):
        w = self.w
        size, feather, outline = self.lens('focus')
        for tool in ('erase', 'blur'):
            self.assertEqual(brush_wheel.held(w)[:3], ('lens', size, feather))
            w.lens_panel.tools[tool].click()
            self.pump()
        self.assertEqual(w.lens_panel.tool, 'blur')
        self.settled()
        steps = self.check(size, feather, outline, 5)
        self.assertEqual(len(w.undo_history), steps)
        w.lens_panel.choose('area')                                 # a box, not a brush: the wheel zooms
        zoom, value = self.canvas.zoom, size.value
        self.turn(-1)
        self.assertAlmostEqual(self.canvas.zoom, zoom / 1.19, places=6)
        self.assertEqual(size.value, value)

    def test_a_fine_wheel_adds_up_to_notches(self):
        size, _, _ = self.removal()
        self.move(self.on_photo(.5, .5))
        start = size.value
        for _ in range(3):
            QTest.wheelEvent(self.w.windowHandle(), self.on_photo(.5, .5), QPoint(0, 30), QPoint(), NONE)
            self.pump()
        self.assertEqual(size.value, start)
        QTest.wheelEvent(self.w.windowHandle(), self.on_photo(.5, .5), QPoint(0, 30), QPoint(), NONE)
        self.pump()
        self.assertEqual(size.value, start + max(1, round(start * .12)))


# ---------------------------------------------------------------------------------------------------------------------
# 3. The look of the RAW develop is in the fold 設定檔 (before: 細節 › 顯影). Only the place is new.
import hashlib  # noqa: E402
from unittest import mock  # noqa: E402

import numpy as np  # noqa: E402
from PySide6.QtCore import QPoint as _QPoint  # noqa: E402,F401

from synthetic_raw301 import jpeg_of, mosaic, scene, write_raw  # noqa: E402
from tone_relay import adaptive_tone  # noqa: E402
from tone_relay.edit_state import encode_state  # noqa: E402
from tone_relay.film import Film  # noqa: E402
from tone_relay.raw_engine import LEGACY  # noqa: E402
from tone_relay.tool_search import matching_tools  # noqa: E402



def nothing_found():
    """自適應色彩 without the models that find the subject and the sky (they are not part of the source)."""
    return mock.patch.object(adaptive_tone, '_find', side_effect=lambda picture: (None, None))


def cube(path, size=9):
    """A 3D LUT that can be seen: warmer, with less contrast. (The films of the program are not part of the source.)"""
    steps = np.linspace(0, 1, size)
    blue, green, red = np.meshgrid(steps, steps, steps, indexing='ij')
    table = np.stack([red ** .8 * .95 + .05, green * .9 + .04, blue ** 1.2 * .8], -1).reshape(-1, 3)
    path.write_text(f'TITLE "Warm 33"\nLUT_3D_SIZE {size}\n' + '\n'.join('%.6f %.6f %.6f' % tuple(row) for row in table) + '\n')
    return path


def import_profile(test):
    """An imported profile (設定檔 › 瀏覽…, without the file dialog). Gives its preset."""
    w = test.w
    w._load_film_files((cube(test.folder / 'warm33.cube'),), keep_copy=True)
    test.wait(lambda: w.user_films, 'the imported profile')
    return next(iter(w.user_films.values()))


def through_the_panel(test, film, look='adaptive', strength=140, amount=60):
    """Choose a look, its strength, a film and its amount with the controls of the panel. (Also run, as it is, on the
    commit before the move: docs/studio/EDIT-PANEL-3.3.md has the digests of both.)"""
    w = test.w
    w.look_combo.setCurrentIndex(w.look_combo.findData(look))
    w.look_combo.activated.emit(w.look_combo.currentIndex())
    test.settled()
    if look == 'adaptive':
        w.adaptive_knob.slider.setSliderDown(True)
        w.adaptive_knob.slider.setValue(strength)
        w.adaptive_knob.slider.setSliderDown(False)
        test.settled()
    test.assertGreater(w.profile_picker.findData(film.key), 0)
    w.profile_picker.setCurrentIndex(w.profile_picker.findData(film.key))
    w.profile_picker.activated.emit(w.profile_picker.currentIndex())
    test.settled()
    w.profile_amount.slider.setSliderDown(True)
    w.profile_amount.slider.setValue(amount)
    w.profile_amount.slider.setSliderDown(False)
    test.settled()


def digests(w):
    shot = w.current
    return {'record': hashlib.sha256(encode_state(EditSettings.from_edit(shot), frame=False)).hexdigest(),
            'developed': hashlib.sha256(np.ascontiguousarray(shot.photo.image).tobytes()).hexdigest(),
            'preview': hashlib.sha256(np.ascontiguousarray(w.preview_pixels).tobytes()).hexdigest()}


class LookInTheProfileFold(qa.Driven):
    def setUp(self):
        super().setUp()
        self.enterContext(nothing_found())
        picture = scene(480, 320)
        self.raw = write_raw(self.folder / 'DSC00001.ARW', sensor=mosaic(picture), jpeg=jpeg_of(picture))
        self.w.add_files([str(self.raw)])
        self.wait(lambda: len(self.w.photos) == 4, 'the RAW in the list')
        self.film = import_profile(self)

    def show_raw(self):
        row = next(index for index, shot in enumerate(self.w.photos) if shot.path == self.raw)
        self.show(row)
        self.assertTrue(self.w.current.photo.is_raw)
        return self.w.current

    def test_where_it_is(self):
        w = self.w
        self.show_raw()
        profile, detail = w.fine_folds['profile'], w.fine_folds['detail']
        profile.set_expanded(True)
        detail.set_expanded(True)
        self.pump()
        for widget in (w.look_combo, w.adaptive_knob, w.look_note):
            self.assertTrue(profile.body.isAncestorOf(widget))
            self.assertFalse(detail.isAncestorOf(widget))
        heads = [head.text() for head in profile.body.findChildren(type(w.fine_folds['detail'].body.findChildren(
            self.desktop.SubHead)[0])) if not head.isHidden()]
        self.assertEqual(heads[:2], ['顯影與自適應色彩', '底片與匯入的設定檔'])

        def top(widget):
            return widget.mapTo(profile, QPoint(0, 0)).y()
        through_the_panel(self, self.film)
        self.assertFalse(w.adaptive_knob.isHidden())
        # the look, its strength, then the film or imported profile and its amount
        self.assertLess(top(w.look_combo), top(w.adaptive_knob))
        self.assertLess(top(w.adaptive_knob), top(w.profile_picker))
        self.assertLess(top(w.profile_picker), top(w.profile_amount))
        self.assertTrue(w.look_note.isHidden())
        self.assertTrue(w.look_combo.isEnabled())
        # what stays in 細節: the camera's note, the lens correction, sharpening and the noise sliders
        for widget in (w.camera_note, w.lens_combo, w.noise_knobs['sharpen'], w.noise_knobs['ai_denoise'], w.noise_note):
            self.assertTrue(detail.isAncestorOf(widget))
        self.assertEqual(list(w.noise_knobs), ['adaptive', 'sharpen', 'ai_denoise', 'luma_noise', 'colour_noise',
                                               'false_colour', 'hot_pixels'])

    def test_records_and_pixels_are_what_the_settings_alone_give(self):
        """The look and the film set in the panel, and the same two set without the panel: one record, one picture."""
        w = self.w
        shot = self.show_raw()
        through_the_panel(self, self.film)
        self.assertEqual((shot.raw.look, shot.raw.adaptive), ('adaptive', 1.4))
        self.assertEqual((shot.film.preset.key, shot.film.amount), (self.film.key, .6))
        self.assertEqual(shot.raw, replace(LEGACY, look='adaptive', adaptive=1.4, lens_settled=shot.raw.lens_settled))
        self.assertFalse(w.preview_failed)
        by_panel = digests(w)
        self.assertNotEqual(by_panel['preview'], by_panel['developed'])        # (the profile is seen)
        record = EditSettings.from_edit(shot)
        w._reset_selected_photos()
        self.settled()
        self.assertEqual(shot.raw.look, 'standard')
        plain = digests(w)
        self.assertNotEqual(plain['preview'], by_panel['preview'])
        self.assertNotEqual(plain['developed'], by_panel['developed'])
        w._change_photo('t', raw=replace(shot.raw, look='adaptive', adaptive=1.4),
                        film=replace(Film.for_preset(self.film), amount=.6))
        w._sync()
        w._queue_preview(1)
        self.wait(lambda: not w.loading, 'developed again')
        self.settled()
        self.assertTrue(EditSettings.from_edit(shot).says_the_same(record))
        self.assertFalse(w.preview_failed)
        self.assertEqual(digests(w), by_panel)
        self.assertEqual(w.look_combo.currentData(), 'adaptive')
        self.assertEqual((w.adaptive_knob.value, w.profile_amount.value), (140, 60))
        # the film is on top of the look: without it the developed frame is the same and the preview is not
        w._clear_film()
        self.settled()
        bare = digests(w)
        self.assertEqual(bare['developed'], by_panel['developed'])
        self.assertNotEqual(bare['preview'], by_panel['preview'])

    def test_a_photo_that_is_not_raw_has_it_disabled_and_says_why(self):
        w = self.w
        self.show(0)                                                # a JPEG
        w.fine_folds['profile'].set_expanded(True)
        self.pump()
        self.assertFalse(w.current.photo.is_raw)
        self.assertFalse(w.look_combo.isEnabled())
        self.assertTrue(w.adaptive_knob.isHidden())
        self.assertFalse(w.look_note.isHidden())
        self.assertEqual(w.look_note.text(), self.desktop.LOOK_NOT_RAW)
        self.assertIn('RAW', w.look_note.text())
        self.assertTrue(w.profile_picker.isEnabled())               # the film and imported profiles are for every photo
        self.assertTrue(w.fine_folds['profile'].body.isAncestorOf(w.look_note))
        self.show_raw()
        self.assertTrue(w.look_combo.isEnabled())
        self.assertTrue(w.look_note.isHidden())
        for language in ('en', 'zh-Hans'):
            for text in (self.desktop.LOOK_NOT_RAW, self.desktop.LOOK_OTHER_ENGINE, '顯影與自適應色彩', '底片與匯入的設定檔',
                         '顯影風格與自適應色彩'):
                self.assertIn(text, STRINGS[language])

    def test_the_resets(self):
        """Owner, 2027-01-02 12:09: 設定檔's reset takes the look with the profile, 細節's leaves the look; 重設細部調色 as before."""
        w = self.w
        shot = self.show_raw()
        key = self.film.key

        def state():
            return shot.raw.look, shot.raw.adaptive, shot.film.preset.key if shot.film.preset else None

        def again():
            w._reset_selected_photos()
            self.settled()
            through_the_panel(self, self.film)
            w._change_photo('t', grade=replace(shot.grade, exposure=.5), raw=replace(shot.raw, sharpen=.9))
            w._sync()
            self.assertEqual(state(), ('adaptive', 1.4, key))
            return len(w.undo_history)

        # 設定檔's reset: the profile and the look with its strength, one step; nothing else
        steps = again()
        edited = EditSettings.from_edit(shot)
        w.fine_folds['profile'].set_expanded(True)
        self.click(self.place(w.fine_folds['profile'].reset_button))
        self.wait(lambda: not w.loading, 'developed again')
        self.settled()
        self.assertEqual(state(), ('standard', 1., None))
        self.assertEqual((shot.grade.exposure, shot.raw.sharpen), (.5, .9))
        self.assertEqual(len(w.undo_history), steps + 1)
        self.assertEqual(w.undo_history[-1].title, '重設設定檔')
        self.assertEqual(w.look_combo.currentData(), 'standard')
        self.assertTrue(w.adaptive_knob.isHidden())
        self.assertEqual(w.profile_picker.currentData(), None)
        w._undo()
        self.wait(lambda: not w.loading, 'developed again')
        self.settled()
        self.assertEqual(state(), ('adaptive', 1.4, key))
        self.assertTrue(EditSettings.from_edit(shot).says_the_same(edited))
        self.assertEqual((w.look_combo.currentData(), w.adaptive_knob.value), ('adaptive', 140))
        # ... and with nothing of its own to reset it is no step
        w._change_photo('t', film=Film(), raw=replace(shot.raw, look='standard', adaptive=1.))
        w._sync()
        steps = len(w.undo_history)
        self.click(self.place(w.fine_folds['profile'].reset_button))
        self.assertEqual(len(w.undo_history), steps)
        # 細節's reset: the settings of the develop that are shown there, not the look, not the profile
        steps = again()
        w.fine_folds['detail'].set_expanded(True)
        self.click(self.place(w.fine_folds['detail'].reset_button))
        self.wait(lambda: not w.loading, 'developed again')
        self.settled()
        self.assertEqual(state(), ('adaptive', 1.4, key))
        self.assertEqual((shot.grade.exposure, shot.raw.sharpen), (.5, LEGACY.sharpen))
        self.assertEqual(shot.raw, replace(LEGACY, look='adaptive', adaptive=1.4, lens_settled=shot.raw.lens_settled))
        self.assertEqual(len(w.undo_history), steps + 1)
        # 清除底片效果 and the entry 無 of the list: the profile only, as before
        w._clear_film()
        self.settled()
        self.assertEqual(state(), ('adaptive', 1.4, None))
        # 重設細部調色 (as before): the look too, not the profile
        again()
        w._reset_grade()
        self.settled()
        self.assertEqual(state(), ('standard', 1., key))
        self.assertEqual((shot.grade.exposure, shot.raw.sharpen), (0., LEGACY.sharpen))
        # 重設所有設定: everything
        w._reset_selected_photos()
        self.settled()
        self.assertEqual(state(), ('standard', 1., None))

    def test_the_tool_search_and_the_keys(self):
        w = self.w
        self.show_raw()
        for words in ('顯影風格', '自適應色彩', '自適應強度', 'adaptive colour', '显影风格', '場景曝光'):
            found = [tool.key for tool in matching_tools(words)]
            self.assertEqual(found[0], 'look', words)
            self.assertNotIn('denoise', found, words)
        self.assertEqual(matching_tools('設定檔')[0].key, 'film')        # (as before)
        self.assertIn('denoise', [tool.key for tool in matching_tools('鏡頭校正')])
        w.fine_folds['profile'].set_expanded(False)
        w._change_page(0)
        w._open_tool('look')
        self.pump()
        self.assertEqual(w.pages.currentIndex(), 1)
        self.assertTrue(w.fine_folds['profile'].expanded)
        self.assertFalse(w.look_combo.visibleRegion().isEmpty())
        w.fine_folds['detail'].set_expanded(False)
        self.type(Qt.Key.Key_4, qa.CTRL)                               # Ctrl+4 is 細節, as before
        self.assertTrue(w.fine_folds['detail'].expanded)


# ---------------------------------------------------------------------------------------------------------------------
# 4. Small leftovers of 3.2
from PySide6.QtWidgets import QComboBox  # noqa: E402

from tone_relay import studio_controls  # noqa: E402


class Leftovers(qa.Driven):
    def setUp(self):
        super().setUp()
        desktop = self.desktop
        self.addCleanup(self.app.setStyleSheet, self.app.styleSheet())
        self.addCleanup(i18n.set_language, i18n.current_language())
        self.app.setStyleSheet(desktop.STYLE + desktop.WORKSPACE_STYLE + desktop.WORKSPACE_MODE_STYLE)     # (the program's own)

    def smallest(self, language):
        """The smallest window, with the filter row and a panel open at the left: the narrowest the middle gets."""
        w = self.w
        w._select_language(language)
        w.resize(1030, 670)
        w._set_filter_shown(True)
        w._show_albums()
        self.pump(30)
        self.settled()
        self.assertEqual((w.width(), w.height()), (1030, 670))

    def room(self, widget):
        """How many pixels a list or a field has more than its words need (as benchmarks/integration32/looks.py asks)."""
        if isinstance(widget, QComboBox):
            return widget.width() - 26 - widget.fontMetrics().horizontalAdvance(widget.currentText())
        return widget.width() - 10 - widget.fontMetrics().horizontalAdvance(widget.placeholderText())

    def test_the_range_of_the_diffusion_is_the_whole_photo_not_fit(self):
        w = self.w
        self.assertEqual(STRINGS['en']['整張照片'], 'Whole Photo')
        self.assertEqual(STRINGS['zh-Hans']['整張照片'], '整张照片')
        self.assertEqual(STRINGS['en']['全圖'], 'Fit')                      # (the zoom of 兩張並排 keeps it)
        self.assertEqual(w.diffusion_scope.itemData(0), '')                 # the stored value is what it was
        self.assertEqual(studio_controls._SCOPES[0], ('整張照片', 'all'))
        for language, words in (('zh-Hant', '整張照片'), ('en', 'Whole Photo'), ('zh-Hans', '整张照片')):
            w._select_language(language)
            self.pump()
            self.assertEqual(w.diffusion_scope.itemText(0), words, language)
        self.assertNotIn('Fit', [w.diffusion_scope.itemText(index) for index in range(w.diffusion_scope.count())])

    def test_the_filter_row_under_the_photo_is_not_cut_in_the_smallest_window(self):
        w = self.w
        for language in ('zh-Hant', 'en', 'zh-Hans'):
            with self.subTest(language):
                self.smallest(language)
                self.assertTrue(w.catalog_bar.isVisible())
                # (Where the letters are wide — the boxes of the Windows host, DejaVu on the Linux one — the English words of the four
                # are wider than the whole row. They share it, none leaves the bar — tests/test_suite33.py — and only then may a
                # word be cut: until then the four lay over each other.)
                fit = w.filter_fit
                shared = lambda: fit.most() is not None and sum(fit.needed(widget) for widget in fit.widgets) > fit.most()      # noqa: E731
                for widget in (w.flag_filter, w.edit_filter, w.rating_filter, w.tag_filter):
                    self.assertTrue(widget.isVisible())
                    if not (shared() and fit.cut(widget)):
                        self.assertGreaterEqual(self.room(widget), 0, (language, widget.accessibleName() or 'tag'))
                # every entry of the edit-state list, and the row stays inside its bar
                for index in range(w.edit_filter.count()):
                    w.edit_filter.setCurrentIndex(index)
                    self.pump(10)
                    for widget in (w.edit_filter, w.tag_filter):
                        if not (shared() and fit.cut(widget)):
                            self.assertGreaterEqual(self.room(widget), 0, (language, w.edit_filter.currentText(), index))
                    row = [widget.geometry() for widget in fit.widgets]
                    self.assertTrue(all(one.right() < other.left() for one, other in zip(row, row[1:])), (language, index))
                    right = max(widget.geometry().right() for widget in (w.flag_filter, w.edit_filter, w.rating_filter, w.tag_filter))
                    self.assertLessEqual(right, w.catalog_bar.width(), (language, index))
                w.edit_filter.setCurrentIndex(0)
                self.pump(10)
                right = max(widget.geometry().right() for widget in (w.flag_filter, w.edit_filter, w.rating_filter, w.tag_filter))
                self.assertLessEqual(right, w.catalog_bar.width())

    def test_the_profile_list_in_english_and_the_edit_page_are_not_cut(self):
        w = self.w
        self.smallest('en')
        w._change_page(1)
        for key in ('profile', 'light', 'color', 'effects', 'detail'):       # (遮罩 is the mask page's: see the account)
            w.fine_folds[key].set_expanded(True)
        if 'mask' in w.fine_folds:              # (3.3: the masks have a page of their own)
            w.fine_folds['mask'].set_expanded(False)
        self.pump(30)
        self.assertEqual(w.profile_picker.currentText(), 'None (original)')
        letters = w.profile_picker.fontMetrics()
        if letters.horizontalAdvance('iiii') == letters.horizontalAdvance('MMMM'):
            # (A host without fonts, every letter a box as wide as an M: the English edit page is wider than the narrowest panel
            # there, and was in 3.2.0 — by the same 192 px, rows older than these. Nothing to measure; see docs/studio/SUITE-3.3.md.)
            return
        self.assertGreaterEqual(self.room(w.profile_picker), 0)
        self.assertGreaterEqual(self.room(w.look_combo), 0)
        self.assertEqual(w.pages.currentWidget().horizontalScrollBar().maximum(), 0)
