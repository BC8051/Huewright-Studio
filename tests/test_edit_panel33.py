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
