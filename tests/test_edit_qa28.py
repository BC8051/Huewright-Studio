"""Studio 2.8, QA round of 2026-12-25: editing in the interface, driven with the mouse and the keys of a real window.

The events go to the window, not to a widget, so that Qt decides who gets them (a widget hidden under a held button
is never told that the button was let go). An exception in a slot does not stop Qt: every test fails on one.
"""
import ast
from dataclasses import replace
import json
from pathlib import Path
import re
import sys
import unittest

import numpy as np
from PIL import Image
from PySide6.QtCore import QEvent, QObject, QPoint, QPointF, QSettings, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import (QAbstractButton, QComboBox, QLabel, QMessageBox, QScrollArea, QStyle,
                               QStyleOptionSlider, QWidget)
from shiboken6 import isValid

import test_shortcuts25 as keys
from tone_relay.crop import crop_pixels
from tone_relay.geometry import Geometry, apply_pixels, mirror_crop, turn_crop
from tone_relay.i18n import set_language, tr
from tone_relay.tool_search import matching_tools

LEFT, RIGHT, PLAIN = Qt.MouseButton.LeftButton, Qt.MouseButton.RightButton, Qt.KeyboardModifier.NoModifier
CTRL = Qt.KeyboardModifier.ControlModifier


class Driven(unittest.TestCase):
    setUpClass = classmethod(keys.Window.setUpClass.__func__)
    settled, show, key, close_window = keys.Window.settled, keys.Window.show, keys.Window.key, keys.Window.close_window

    def wait(self, predicate, message, seconds=60):
        keys.Window.wait(self, predicate, message, seconds)

    def setUp(self):
        self.raised = []
        hook, sys.excepthook = sys.excepthook, lambda kind, value, trace: self.raised.append(f'{kind.__name__}: {value}')
        self.addCleanup(setattr, sys, 'excepthook', hook)
        self.addCleanup(lambda: self.assertEqual(self.raised, []))
        keys.Window.setUp(self)
        self.w.activateWindow()
        self.show(0)
        self.canvas = self.w.canvas
        self.pointer = QPoint()
        self.native()

    # --- the mouse and the keys, on the window ---
    def pump(self, times=3):
        for _ in range(times):
            self.app.processEvents()

    def native(self):
        """The QWindow of the window, asked for once: on the Windows host `windowHandle()` once gave the Python object of something
        freed whose address it had (a QWidgetItem; run 53301189990). The one that is held keeps its address."""
        held = getattr(self, '_native', None)
        if held is None or held[0] is not self.w or not isValid(held[1]):
            held = self._native = self.w, self.w.windowHandle()
        return held[1]

    def press(self, at, button=LEFT, modifiers=PLAIN):
        self.pointer = at
        QTest.mousePress(self.native(), button, modifiers, at)
        self.pump()

    def move(self, at):
        self.pointer = at
        QTest.mouseMove(self.native(), at)
        self.pump()

    def release(self, button=LEFT, modifiers=PLAIN):
        QTest.mouseRelease(self.native(), button, modifiers, self.pointer)
        self.pump()

    def click(self, at, modifiers=PLAIN):
        self.press(at, LEFT, modifiers)
        self.release(LEFT, modifiers)

    def type(self, key, modifiers=PLAIN):
        QTest.keyClick(self.native(), key, modifiers)
        self.pump()

    def place(self, widget, pos=None):
        """A position of a widget in the window, scrolled into view."""
        self.pump()
        parent = widget.parentWidget()
        while parent is not None:
            if isinstance(parent, QScrollArea):
                parent.ensureWidgetVisible(widget, 4, 4)
                if pos is not None:         # (a widget wider than the panel, on a host with wide letters: the place itself)
                    inside = widget.mapTo(parent.widget(), pos)
                    parent.ensureVisible(inside.x(), inside.y(), 4, 4)
            parent = parent.parentWidget()
        self.pump()
        at = widget.mapTo(self.w, widget.rect().center() if pos is None else pos)
        self.assertIs(self.w.childAt(at), widget)
        return at

    def on_photo(self, x, y):
        """The window position of a place in the frame (fractions)."""
        box = self.canvas.photo_rect()
        return self.canvas.mapTo(self.w, QPoint(round(box.x() + x * box.width()), round(box.y() + y * box.height())))

    def handle(self, slider):
        option = QStyleOptionSlider()
        slider.initStyleOption(option)
        return self.place(slider, slider.style().subControlRect(QStyle.ComplexControl.CC_Slider, option,
                                                               QStyle.SubControl.SC_SliderHandle, slider).center())

    def gradient(self, start=(.3, .3), end=(.6, .6)):
        self.key('linear')
        self.press(self.on_photo(*start))
        self.move(self.on_photo(*end))
        self.release()
        self.settled()

    def lines(self, row):
        return [(mask.start, mask.end) for mask in self.w.photos[row].optics.masks]


class HeldWhileThePhotoChanges(Driven):
    """A key can change the photo while the mouse button is down. What was held ends on the photo it was on."""

    def test_a_handle_of_a_gradient(self):
        self.show(1)
        self.gradient((.2, .2), (.7, .4))
        self.show(0)
        self.gradient()
        first, second = self.lines(0), self.lines(1)
        self.press(self.on_photo(.45, .45))
        self.assertEqual(self.canvas.drag_kind, 'light_edit')
        self.move(self.pointer + QPoint(30, 10))
        moved = self.lines(0)
        self.assertNotEqual(moved, first)
        self.type(Qt.Key.Key_Right)
        self.assertIs(self.w.current, self.w.photos[1])
        self.move(self.pointer + QPoint(40, 40))
        self.release()
        self.settled()
        self.assertEqual((self.lines(0), self.lines(1)), (moved, second))
        self.assertIsNone(self.canvas.drag_kind)
        self.type(Qt.Key.Key_Right)                         # and a photo without a mask (this raised an error)
        self.show(1)
        self.press(self.on_photo(.45, .3))
        self.move(self.pointer + QPoint(5, 5))
        self.type(Qt.Key.Key_Right)
        self.move(self.pointer + QPoint(40, 40))
        self.release()
        self.assertEqual(self.lines(2), [])

    def test_a_retouch_stroke(self):
        w = self.w
        w._change_page(2)
        w.portrait_tabs.button(3).click()
        w.brush_picker.setCurrentIndex(next(i for i in range(w.brush_picker.count())
                                            if w.brush_picker.setCurrentIndex(i) or self.canvas.brush == 'dodge'))
        self.settled()
        self.press(self.on_photo(.3, .3))
        self.move(self.on_photo(.4, .4))
        self.type(Qt.Key.Key_Right)
        self.settled()
        self.move(self.on_photo(.6, .6))
        self.release()
        self.assertEqual([len(shot.strokes) for shot in w.photos], [1, 0, 0])
        self.assertLess(w.photos[0].strokes[0].points[-1][0], .45)

    def test_a_slider_a_curve_point_and_a_colour_wheel(self):
        w = self.w
        w._open_fine('light')
        self.press(self.handle(w.grade_knobs['exposure'].slider))
        self.move(self.pointer + QPoint(25, 0))
        exposure = w.current.grade.exposure
        self.assertGreater(exposure, 0)
        self.type(Qt.Key.Key_Right)
        self.move(self.pointer + QPoint(25, 0))
        self.release()
        self.assertEqual([shot.grade.exposure for shot in w.photos], [exposure, 0., 0.])
        self.show(0)
        w._open_fine('curve')
        plot = w.curve_editor.plot()
        self.press(self.place(w.curve_editor, plot.center().toPoint()))
        self.move(self.pointer + QPoint(0, -20))
        self.assertTrue(w.curve_editor.dragging)
        points = w.current.grade.curves
        self.type(Qt.Key.Key_Right)
        self.move(self.pointer + QPoint(0, -20))
        self.release()
        self.assertEqual(w.photos[0].grade.curves, points)
        self.assertEqual(w.photos[1].grade, w.photos[2].grade)
        self.show(0)
        w._open_fine('grading')
        self.press(self.place(w.color_wheel, w.color_wheel.rect().center() + QPoint(20, 0)))
        self.move(self.pointer + QPoint(10, 10))
        wheels = w.current.grade.wheels
        self.type(Qt.Key.Key_Right)
        self.move(self.pointer + QPoint(10, 10))
        self.release()
        self.assertEqual(w.photos[0].grade.wheels, wheels)
        self.assertEqual(w.photos[1].grade, w.photos[2].grade)

    def test_a_slider_hidden_under_the_button_is_not_down_afterwards(self):
        w = self.w
        w._open_fine('light')
        knob = w.grade_knobs['exposure']
        self.press(self.handle(knob.slider))
        self.move(self.pointer + QPoint(25, 0))
        self.type(Qt.Key.Key_F8)                            # the adjustment panel goes away
        self.release()
        self.assertFalse(knob.slider.isSliderDown())
        self.assertIsNone(w.drag_edit)
        self.type(Qt.Key.Key_F8)
        steps = len(w.undo_history)
        knob.box.setValue(1.5)                              # (a value typed later was taken for a step of that drag)
        self.assertEqual(len(w.undo_history), steps + 1)


class ADialogDuringADrag(Driven):
    def test_the_drag_ends_when_a_dialog_comes_up(self):
        """As when an export that was started before has finished."""
        w = self.w
        w._open_fine('light')
        knob = w.grade_knobs['exposure']
        self.press(self.handle(knob.slider))
        self.move(self.pointer + QPoint(25, 0))
        box = QMessageBox(w)
        box.open()                                          # window-modal: the window behind it gets no mouse
        self.pump()
        self.release()
        box.close()
        self.pump()
        self.assertFalse(knob.slider.isSliderDown())
        self.assertIsNone(w.drag_edit)
        self.assertEqual(w.undo_history[-1].title, '曝光度')
        self.assertGreater(w.current.grade.exposure, 0.)


class SecondButton(Driven):
    def test_another_button_neither_ends_nor_replaces_a_drag(self):
        w = self.w
        w._open_fine('mask')
        w.light_kind.setCurrentIndex(w.light_kind.findData('brush'))
        w.add_light_button.click()
        self.canvas.zoom_to(1.5)                            # (with the photo enlarged the right button moves the view)
        self.pump()
        self.press(self.on_photo(.45, .45))
        self.move(self.on_photo(.5, .5))
        pan = QPointF(self.canvas.pan)
        self.press(self.pointer, RIGHT)
        self.release(RIGHT)
        self.move(self.on_photo(.55, .5))
        self.release()
        self.assertEqual(self.canvas.pan, pan)
        self.assertIsNone(w.light_drag)
        self.assertIsNone(w.drag_edit)
        (stroke,) = w.current.optics.masks[0].strokes
        self.assertAlmostEqual(stroke[2][-1][0], .55, places=2)
        self.press(self.on_photo(.4, .6))                   # (the next stroke replaced the one that was broken off)
        self.release()
        self.assertEqual(len(w.current.optics.masks[0].strokes), 2)


class Escape(Driven):
    def test_esc_puts_the_tool_down_wherever_the_keyboard_is(self):
        w, canvas = self.w, self.canvas
        w.search_button.setFocus()
        self.type(Qt.Key.Key_L)
        self.assertEqual(canvas.draw_light, 'linear')
        self.type(Qt.Key.Key_Escape)
        self.assertIsNone(canvas.draw_light)
        w._open_fine('color')
        self.pump()
        self.type(Qt.Key.Key_W)
        self.assertEqual(canvas.pick_color, 'neutral')
        self.type(Qt.Key.Key_Escape)
        self.assertFalse(canvas.pick_color or w.neutral_button.isChecked())
        w._open_fine('mask')
        self.click(self.place(w.mask_page.kind_buttons['brush']))       # (3.3: the row 筆刷 of the mask page)
        self.assertEqual(canvas.brush, 'light')
        self.type(Qt.Key.Key_Escape)
        self.assertIsNone(canvas.brush)
        self.assertFalse(w.light_brush_button.isChecked())

    def test_esc_takes_back_a_handle_that_is_held(self):
        self.gradient()
        before, steps = self.lines(0), len(self.w.undo_history)
        self.press(self.on_photo(.45, .45))
        self.move(self.pointer + QPoint(40, 0))
        self.assertNotEqual(self.lines(0), before)
        self.type(Qt.Key.Key_Escape)
        self.assertEqual(self.lines(0), before)
        self.move(self.pointer + QPoint(40, 0))
        self.release()
        self.assertEqual((self.lines(0), len(self.w.undo_history)), (before, steps))
        self.assertIs(self.canvas.light_outline, self.w.current.optics.masks[0])

    def test_esc_leaves_the_full_screen(self):
        self.type(Qt.Key.Key_F)
        self.assertTrue(self.w.isFullScreen())
        self.type(Qt.Key.Key_Escape)
        self.assertFalse(self.w.isFullScreen())
        self.assertTrue(self.w.editor_panel.isVisibleTo(self.w))


class Selection(Driven):
    def test_the_photo_on_screen_is_one_of_the_selected_ones(self):
        w = self.w

        def strip(row):
            item = w.list.item(row)
            return self.place(w.list.viewport(), w.list.visualItemRect(item).center())
        self.click(strip(0))
        self.click(strip(1), CTRL)
        self.assertIs(w.current, w.photos[1])
        self.click(strip(1), CTRL)                          # out of the selection again: Lightroom shows another one
        self.assertEqual(w._selected_photos(), [w.photos[0]])
        self.wait(lambda: w.current is w.photos[0], 'the photo that is still selected')
        asked = []
        w._ask_export = lambda shot, *args, **more: asked.append(shot)
        self.settled()
        w._export()
        self.assertEqual(asked, [w.photos[0]])
        self.click(strip(2), CTRL)
        self.click(strip(0), CTRL)
        self.assertEqual(w._selected_photos(), [w.photos[2]])
        self.wait(lambda: w.current is w.photos[2], 'the photo that is still selected')
        w.list.clearSelection()                             # nothing selected: the photo stays on screen
        self.pump()
        self.assertIs(w.current, w.photos[2])


class Marks(Driven):
    """Ratings, flags and tags of several photos."""

    def marks(self):
        return [(shot.catalog_mark.rating, shot.catalog_mark.flag) for shot in
                sorted(self.w.photo_index.values(), key=lambda shot: shot.path)]

    def test_rating_with_a_filter_on_keeps_the_selection(self):
        w = self.w
        w.list.selectAll()
        self.key('rate2')
        w.rating_filter.setCurrentIndex(1)
        self.assertEqual(len(w._selected_photos()), 3)
        self.key('rate3')                                   # (only the photo on screen was selected afterwards)
        self.key('rate4')
        self.assertEqual(self.marks(), [(4, 0)] * 3)
        w.list.clearSelection()
        for row in (1, 2):
            w.list.item(row).setSelected(True)
        self.pump()
        self.key('rate1')
        w.rating_filter.setCurrentIndex(3)                  # the two rated 1 leave
        self.pump()
        self.assertEqual([shot.path.name for shot in w.photos], ['photo0.jpg'])
        w.rating_filter.setCurrentIndex(0)
        w.list.selectAll()
        w.rating_filter.setCurrentIndex(4)
        self.assertEqual(len(w._selected_photos()), 1)

    def test_a_filter_that_lets_nothing_through_can_be_changed_again(self):
        w = self.w
        for _ in (1,):
            for grid in (False, True):
                w._set_gallery(grid)
                self.pump()
                w.rating_filter.setCurrentIndex(5)
                self.pump()
                self.assertEqual((w.photos, w.current), ([], None))
                self.assertTrue(w.rating_filter.isVisible(), grid)      # (it was hidden with the photos)
                w.rating_filter.setCurrentIndex(0)
                self.pump()
                self.assertEqual(len(w.photos), 3)
                self.assertIsNotNone(w.current)
        w._set_gallery(False)
        self.settled()

    def test_undo_takes_a_flag_or_rating_back_from_every_photo(self):
        w = self.w
        w.grade_knobs['contrast'].slider.setValue(30)
        w.list.selectAll()
        self.key('reject')
        self.key('rate5')
        self.assertEqual(self.marks(), [(5, -1)] * 3)
        w._undo()
        self.assertEqual(self.marks(), [(0, -1)] * 3)
        w._undo()
        self.assertEqual((self.marks(), w.current.grade.contrast), ([(0, 0)] * 3, .3))   # (the adjustment stays)
        self.assertEqual(w.photos[1].entry.text(), 'photo1.jpg')
        w._redo()
        self.assertEqual(self.marks(), [(0, -1)] * 3)
        w._save_catalog()
        self.wait(lambda: not w.jobs, 'saved')
        self.assertEqual({mark.flag for mark in w.catalog.read_marks(self.paths).values()}, {-1})
        w._undo()
        w._undo()
        self.assertEqual(w.current.grade.contrast, 0.)


class SeveralPhotos(Driven):
    def test_undoing_a_paste_keeps_the_selection(self):
        w = self.w
        w.grade_knobs['contrast'].slider.setValue(30)
        w._copy_photo_settings()
        w.list.selectAll()
        w._paste_photo_settings()                           # (the photo on screen has the settings already)
        self.assertEqual([shot.grade.contrast for shot in w.photos], [.3] * 3)
        w._undo()
        self.assertEqual([shot.grade.contrast for shot in w.photos], [.3, 0., 0.])
        self.assertEqual((len(w._selected_photos()), w.current), (3, w.photos[0]))
        w._redo()
        self.assertEqual(([shot.grade.contrast for shot in w.photos], len(w._selected_photos())), ([.3] * 3, 3))

    def test_a_turn_in_the_grid_is_for_the_selected_photos(self):
        w = self.w
        w.photos[1].crop = (.1, .2, .5, .9)
        w._set_gallery(True)
        w.list.selectAll()
        self.pump()
        self.key('rotate_right')
        self.assertEqual([shot.geometry.turns for shot in w.photos], [1, 1, 1])
        for value, wanted in zip(w.photos[1].crop, (.1, .1, .8, .5)):
            self.assertAlmostEqual(value, wanted)
        w._undo()
        self.assertEqual([shot.geometry.turns for shot in w.photos], [0, 0, 0])

    def test_the_grid_does_not_measure_a_photo_by_the_one_shown_before(self):
        w = self.w
        wide = keys.photo(self.folder / 'z.jpg')
        with Image.open(wide) as image:
            image.crop((0, 0, 800, 200)).save(wide)
        w.add_files([str(wide)])
        row = next(row for row, shot in enumerate(w.photos) if shot.path == wide)
        self.show(row)
        self.show(0)
        w._set_gallery(True)
        w.list.setCurrentRow(row)
        self.pump()
        self.assertEqual(w._frame(), (800, 200))


class CropOpen(Driven):
    """Commands that set the crop while the crop tool is open on the photo."""

    def draw_crop(self, dx, dy):
        self.w._change_page(8)
        self.pump()
        corner = self.canvas.crop_rect().topLeft().toPoint()
        self.press(self.canvas.mapTo(self.w, corner + QPoint(2, 2)))
        self.move(self.pointer + QPoint(dx, dy))
        self.release()
        self.assertGreater(self.canvas.crop_edit[0], .01)

    def test_a_reset_takes_the_crop_away(self):
        w = self.w
        self.draw_crop(60, 40)
        w._finish_crop(True, leave=True)
        self.assertNotEqual(w.current.crop, (0., 0., 1., 1.))
        w._change_page(8)
        self.pump()
        w._reset_selected_photos()
        self.pump()
        self.assertEqual(w.current.crop, (0., 0., 1., 1.))
        self.assertEqual(self.canvas.crop_edit, (0., 0., 1., 1.))      # and the open tool shows it
        self.draw_crop(60, 40)                                          # one that was only drawn so far
        w._reset_selected_photos()
        self.pump()
        self.assertEqual(w.current.crop, (0., 0., 1., 1.))
        w._change_page(1)
        self.assertEqual(w.current.crop, (0., 0., 1., 1.))

    def test_a_turn_with_the_tool_open_is_taken_back_or_cancelled_whole(self):
        w, crop = self.w, (.02, .05, .9, .95)
        w._change_photo('t', crop=crop)
        w._change_page(8)
        self.pump()
        steps = len(w.undo_history)
        w.turn_buttons['right'].click()
        w.turn_buttons['mirror'].click()
        self.assertEqual(len(w.undo_history), steps + 2)
        turned = mirror_crop(turn_crop(crop, 1))
        self.assertEqual((w.current.crop, self.canvas.crop_edit), (turned, turned))
        self.type(Qt.Key.Key_Escape)                        # (the photo stayed turned, with a crop of the photo before)
        self.assertEqual((w.current.geometry.turns, w.current.crop), (3, turned))
        w._change_page(8)
        self.pump()
        w._undo()                                           # (took back a crop nobody had made, the turn stayed)
        self.pump()
        w._undo()
        self.pump()
        self.assertEqual((w.current.geometry, w.current.crop, self.canvas.crop_edit), (Geometry(), crop, crop))
        w.geometry_knobs['angle'].slider.setValue(80)
        tight = w.current.crop
        self.assertLess(tight[2] - tight[0], crop[2] - crop[0])
        self.draw_crop(20, 20)
        self.type(Qt.Key.Key_Escape)                        # the window that was drawn goes, no white corner comes
        self.assertEqual((w.current.geometry.angle, w.current.crop, self.canvas.crop), (8., tight, tight))
        w._undo()
        self.assertEqual((w.current.geometry.angle, w.current.crop), (0., crop))

    def test_a_handle_stops_at_the_edge_of_a_straightened_photo(self):
        w = self.w
        w._change_page(8)
        self.pump()
        w.geometry_knobs['angle'].slider.setValue(100)
        w.crop_bar.aspect.setCurrentIndex(w.crop_bar.aspect.findData(None))
        self.pump()
        frame = w._frame()

        def white():
            whole = np.zeros((*frame[::-1], 3), np.uint16)
            return int(np.count_nonzero(crop_pixels(apply_pixels(whole, w.current.geometry), self.canvas.crop_edit) > 30000))
        for corner, step in (('bottomRight', QPoint(-200, -160)), ('topLeft', QPoint(150, 100)), ('topLeft', QPoint(-300, -30)),
                             ('bottomRight', QPoint(400, 250)), ('topLeft', QPoint(200, 200)), ('center', QPoint(90, -260))):
            before = self.canvas.crop_edit
            self.press(self.canvas.mapTo(w, getattr(self.canvas.crop_rect(), corner)().toPoint()))
            self.move(self.pointer + step)
            self.release()
            self.assertNotEqual(self.canvas.crop_edit, before)
            self.assertLess(white(), 40)                    # (the edge itself is resampled)

    def test_a_crop_is_kept_when_the_photo_leaves_the_list(self):
        w, shot = self.w, self.w.photos[0]
        w.list.selectAll()
        self.key('rate3')
        w.list.setCurrentRow(0)
        w.rating_filter.setCurrentIndex(2)
        self.draw_crop(60, 40)
        drawn = self.canvas.crop_edit
        self.key('rate1')
        self.assertNotIn(shot, w.photos)
        self.assertEqual(shot.crop, drawn)
        self.assertEqual(w.current.crop, (0., 0., 1., 1.))

    def test_a_paste_wins_over_a_crop_being_drawn(self):
        w = self.w
        w._copy_photo_settings()
        self.draw_crop(60, 40)
        w._paste_photo_settings()
        self.pump()
        w._change_page(1)
        self.assertEqual(w.current.crop, (0., 0., 1., 1.))
        w._undo()
        self.assertNotEqual(w.current.crop, (0., 0., 1., 1.))


class Controls(Driven):
    def test_the_profile_list_follows_a_reset(self):
        w = self.w
        w.profile_picker.setCurrentIndex(3)
        w._profile_chosen(3)
        self.assertIsNotNone(w.current.film.preset)
        w._clear_film()
        self.assertIsNone(w.current.film.preset)
        self.assertEqual(w.profile_picker.currentIndex(), 0)
        self.assertFalse(w.profile_amount.isEnabled())

    def test_the_profile_list_follows_the_preset_page(self):
        w = self.w
        w._change_page(3)
        w.film_list.setCurrentRow(2)
        w.film_apply.click()
        self.assertEqual(w.profile_picker.currentData(), w.current.film.preset.key)
        self.assertTrue(w.profile_amount.isEnabled())
        w.film_knobs['amount'].slider.setValue(60)
        self.assertEqual((w.current.film.amount, w.profile_amount.value), (.6, 60))
        w.profile_amount.slider.setValue(30)
        self.assertEqual((w.current.film.amount, w.film_knobs['amount'].value), (.3, 30))

    def test_one_geometry_slider_leaves_the_others_and_upright_alone(self):
        w, line = self.w, ((.1, .1), (.12, .9))
        g = Geometry(vertical=54.4, horizontal=-3.4, rotate=.1, upright='guided', guides=(line, line))
        w._change_page(8)
        w._set_geometry('t', g)
        w.geometry_knobs['scale'].slider.setValue(110)
        self.assertEqual(w.current.geometry, replace(g, scale=110.))
        w.geometry_knobs['angle'].slider.setValue(12)
        self.assertEqual(w.current.geometry, replace(g, scale=110., angle=1.2))
        w.geometry_knobs['vertical'].slider.setValue(60)    # one of the sliders Upright sets: no longer its result
        self.assertEqual(w.current.geometry, replace(g, scale=110., angle=1.2, vertical=60., upright='off', guides=()))

    def test_a_number_being_typed_stays_when_a_job_ends(self):
        w = self.w
        w._open_fine('light')
        knob = w.grade_knobs['exposure']
        self.click(self.place(knob.box.lineEdit()))
        self.type(Qt.Key.Key_A, CTRL)
        for key in (Qt.Key.Key_1, Qt.Key.Key_Period, Qt.Key.Key_2):
            self.type(key)
        w._sync()                                           # as when the next photo has loaded in the background
        self.assertEqual(knob.box.text(), '1.2')
        self.type(Qt.Key.Key_Return)
        self.assertEqual(w.current.grade.exposure, 1.2)
        self.assertEqual(knob.box.text(), '1.20')
        w._undo()
        self.assertEqual((knob.box.value(), knob.slider.value()), (0., 0))

    def test_a_number_being_typed_is_the_photos_it_was_typed_for(self):
        w = self.w
        w._open_fine('light')
        knob = w.grade_knobs['exposure']
        w.list.selectAll()
        w._set_photo_mark(rating=2)
        w.rating_filter.setCurrentIndex(2)
        self.show(0)
        first = w.current
        self.click(self.place(knob.box.lineEdit()))
        self.type(Qt.Key.Key_A, CTRL)
        for key in (Qt.Key.Key_1, Qt.Key.Key_Period, Qt.Key.Key_2):
            self.type(key)
        w._set_photo_mark(rating=1)                         # (from the menu: the photo leaves the list)
        self.assertIsNot(w.current, first)
        self.assertEqual((first.grade.exposure, w.current.grade.exposure), (1.2, 0.))
        self.assertEqual(knob.box.text(), '0.00')
        self.type(Qt.Key.Key_Return)
        self.assertEqual(w.current.grade.exposure, 0.)

    def test_the_view_buttons_follow_the_key_for_the_original(self):
        w = self.w
        self.type(Qt.Key.Key_Backslash)
        self.assertEqual((self.canvas.mode, w.modes.checkedId()), ('before', 0))
        self.type(Qt.Key.Key_Backslash)
        self.assertEqual((self.canvas.mode, w.modes.checkedId()), ('after', 2))

    def test_the_histogram_key_on_the_edit_page(self):
        w = self.w
        w._open_fine('light')
        self.pump()
        self.assertTrue(w.scopes.isVisible())
        self.type(Qt.Key.Key_0, CTRL)
        self.assertFalse(w.scopes.isVisible() or w.scope_picker.isVisible())
        self.type(Qt.Key.Key_0, CTRL)
        self.assertTrue(w.scopes.isVisible() and w.scope_picker.isVisible())

    def test_b_is_the_mask_brush(self):
        w, canvas = self.w, self.canvas
        self.type(Qt.Key.Key_B)
        self.assertEqual(([mask.kind for mask in w.current.optics.masks], canvas.brush), (['brush'], 'light'))
        self.type(Qt.Key.Key_Escape)
        self.assertIsNone(canvas.brush)
        self.type(Qt.Key.Key_B)                             # the brush mask that is selected: painted on
        self.assertEqual((len(w.current.optics.masks), canvas.brush), (1, 'light'))
        self.gradient()
        self.type(Qt.Key.Key_B)                             # a gradient is selected: another mask
        self.assertEqual([mask.kind for mask in w.current.optics.masks], ['brush', 'linear', 'brush'])

    def test_w_takes_the_picker_up_wherever_the_panel_is(self):
        w, canvas = self.w, self.canvas
        w._open_fine('mask')
        w.fine_folds['color'].set_expanded(False)
        self.type(Qt.Key.Key_W)
        self.assertEqual(canvas.pick_color, 'neutral')
        self.type(Qt.Key.Key_Escape)
        w._change_page(5)
        self.type(Qt.Key.Key_W)
        self.assertEqual((canvas.pick_color, w.pages.currentIndex()), ('neutral', 1))

    def test_a_tool_key_pressed_while_the_photo_is_being_opened(self):
        w, canvas = self.w, self.canvas
        for key, armed in ((Qt.Key.Key_L, lambda: canvas.draw_light == 'linear'), (Qt.Key.Key_W, lambda: canvas.pick_color),
                           (Qt.Key.Key_B, lambda: canvas.brush == 'light')):
            w._set_gallery(True)
            shot = w.current
            shot.photo = shot.compare_photo = None              # (as one that was not opened yet)
            self.type(key)
            self.wait(armed, 'the tool in hand', 20)
            self.settled()
            self.type(Qt.Key.Key_Escape)
        w._set_gallery(True)
        w.current.photo = None
        self.type(Qt.Key.Key_L)
        self.type(Qt.Key.Key_Escape)                            # thought better of it
        self.settled()
        self.pump(6)
        self.assertIsNone(canvas.draw_light)

    def test_delete_takes_the_mask_that_is_worked_on_not_the_photo(self):
        w, canvas = self.w, self.canvas
        w.settings.setValue('delete/confirm', False)
        self.gradient()                                     # (drawn on the photo: the canvas has the keyboard)
        self.type(Qt.Key.Key_Delete)
        self.assertEqual((w.current.optics.masks, len(w.photos)), ((), 3))
        w._undo()
        self.assertEqual(len(w.current.optics.masks), 1)
        w._add_light_part('subtract', 'brush')              # the mask brush in hand: the component goes
        self.assertEqual(canvas.brush, 'light')
        self.type(Qt.Key.Key_Backspace)
        self.assertEqual((w.current.optics.masks[0].parts, len(w.photos)), ((), 3))
        self.assertIsNone(canvas.brush)
        item = w.list.item(0)                               # the photo in the strip was touched last: the photo
        self.click(self.place(w.list.viewport(), w.list.visualItemRect(item).center()))
        self.type(Qt.Key.Key_Delete)
        self.assertEqual(len(w.photos), 2)

    def test_the_selected_mask_stays_selected_when_the_photo_is_developed_again(self):
        w = self.w
        self.gradient()
        self.gradient((.2, .2), (.5, .5))
        self.assertEqual(w.light_picker.currentRow(), 1)
        shot = w.current
        shot.photo = replace(shot.photo, image=shot.photo.image.copy())     # (as after a RAW white balance)
        w._sync()
        self.assertEqual(w.light_picker.currentRow(), 1)
        w.light_picker.setCurrentRow(0)
        self.show(1)
        self.assertEqual(w.light_picker.count(), 0)
        self.show(0)
        self.assertEqual(w.light_picker.currentRow(), 0)

    def test_a_double_click_on_the_name_of_a_slider_resets_it(self):
        w = self.w
        w._open_fine('light')
        knob = w.grade_knobs['contrast']
        knob.slider.setValue(40)
        at = self.place(knob.findChild(QLabel))
        self.click(at)
        self.assertEqual(w.current.grade.contrast, .4)
        QTest.mouseDClick(w.windowHandle(), LEFT, PLAIN, at)
        self.pump()
        self.assertEqual((w.current.grade.contrast, w.undo_history[-1].title), (0., '對比'))

    def test_enter_and_esc_in_a_number_field(self):
        w = self.w

        def write(knob, *digits):
            self.click(self.place(knob.box.lineEdit()))
            self.type(Qt.Key.Key_A, CTRL)
            for key in digits:
                self.type(key)
        w._open_fine('light')
        knob = w.grade_knobs['exposure']
        write(knob, Qt.Key.Key_3)
        self.type(Qt.Key.Key_Escape)                        # given up: nothing is entered, now or later
        self.assertEqual((knob.box.text(), w.current.grade.exposure), ('0.00', 0.))
        w.setFocus()
        self.assertEqual(w.current.grade.exposure, 0.)
        write(knob, Qt.Key.Key_1)
        self.type(Qt.Key.Key_Return)
        self.assertEqual(w.current.grade.exposure, 1.)
        self.type(Qt.Key.Key_Right)                         # entered: the keys are the window's again
        self.assertIs(w.current, w.photos[1])
        w._change_page(8)
        # (the tool opens once the photo is there: on a slow runner that is later than a few rounds of events)
        self.wait(lambda: self.canvas.crop_edit is not None, 'the crop tool is open on the photo that was come to')
        self.pump()
        angle = w.geometry_knobs['angle']
        write(angle, Qt.Key.Key_2)
        self.type(Qt.Key.Key_Return)                        # the crop tool stays open (Enter finished it)
        self.assertEqual(w.current.geometry.angle, 2.)
        self.assertEqual(w.pages.currentIndex(), 8)
        self.assertIsNotNone(self.canvas.crop_edit)
        write(angle, Qt.Key.Key_5)
        self.type(Qt.Key.Key_Escape)
        self.assertEqual((w.current.geometry.angle, w.pages.currentIndex()), (2., 8))
        self.type(Qt.Key.Key_Return)                        # and with nothing being typed it does finish
        self.assertEqual(w.pages.currentIndex(), 1)
        self.assertIsNone(self.canvas.crop_edit)

    def test_the_shown_mask_follows_the_feather_slider(self):
        w = self.w
        self.gradient((.5, .3), (.5, .7))
        w.show_light_range.setChecked(True)
        slider = w.light_feather.slider

        def edge():                                         # the tint a little past the middle of the gradient
            image = self.canvas.grade_overlay.toImage()
            return image.pixelColor(image.width() // 2, round(image.height() * .54)).alpha()
        wide = edge()
        self.press(self.handle(slider))
        self.move(self.pointer - QPoint(200, 0))
        self.assertTrue(slider.isSliderDown())
        self.assertLess(w.current.optics.masks[0].feather, .05)
        self.assertLess(edge(), wide - 20)
        self.release()

    def test_the_mask_that_is_held_stays_shown_when_a_job_ends(self):
        self.gradient()
        self.press(self.on_photo(.45, .45))
        self.move(self.pointer + QPoint(20, 0))
        shown = self.canvas.grade_overlay.cacheKey(), self.canvas.light_outline
        self.assertFalse(self.canvas.grade_overlay.isNull())
        self.w._sync()
        self.assertEqual((self.canvas.grade_overlay.cacheKey(), self.canvas.light_outline), shown)
        self.release()
        self.assertTrue(self.canvas.grade_overlay.isNull())     # (顯示遮罩 is off)

    def test_a_drag_that_ends_before_its_last_frame(self):
        """The frame of a drag the settled base cannot serve (AI noise reduction, retouch) that came after the
        button was let go: `complete` asked for a name only the other drags had."""
        w = self.w
        w._open_fine('detail')
        self.press(self.handle(w.optical_knobs['denoise'].slider))
        for _ in range(3):
            self.pointer += QPoint(12, 0)
            QTest.mouseMove(w.windowHandle(), self.pointer)
            self.wait(lambda: w.live_running, 'a drag frame under way')
        QTest.mouseRelease(w.windowHandle(), LEFT, PLAIN, self.pointer)
        self.wait(lambda: not w.live_running, 'the frame has come')
        self.settled()


class Compare(Driven):
    def test_the_dividing_line_lies_in_the_shown_part_of_the_photo(self):
        w, canvas = self.w, self.canvas
        w._change_photo('t', crop=(.6, .1, .95, .9), grade=replace(w.current.grade, exposure=2.))
        w._sync()
        w._view_chosen(2)                                   # compare: half original, half edited
        self.assertEqual(canvas.mode, 'split')
        self.assertTrue(.6 < canvas.split < .95, canvas.split)
        w._change_photo('t', crop=(0., 0., .4, 1.))
        w._sync()
        self.assertTrue(0. < canvas.split < .4, canvas.split)
        self.settled()
        self.press(self.on_photo(.3, .5))                   # and it goes where it is dragged
        self.move(self.on_photo(.2, .5))
        self.release()
        self.assertAlmostEqual(canvas.split, .2, places=2)
        w._change_photo('t', crop=(.1, 0., .5, 1.))
        w._sync()
        self.assertAlmostEqual(canvas.split, .2, places=2)  # (it stays while it is in the picture)


class Idle(Driven):
    def test_an_idle_window_does_not_lay_itself_out_again_and_again(self):
        w, seen = self.w, []
        self.wait(lambda: not w.jobs and not w.thumbnail_running, 'jobs')

        class Watch(QObject):
            def eventFilter(self, watched, event):
                if event.type() == QEvent.Type.LayoutRequest:
                    seen.append(watched)
                return False
        watch = Watch()
        for width, language in ((1500, 'zh-Hant'), (1100, 'en')):
            self.addCleanup(set_language, 'zh-Hant')
            w.resize(width, 850)
            w._select_language(language)
            self.pump(30)
            seen.clear()
            self.app.installEventFilter(watch)
            self.pump(60)
            self.app.removeEventFilter(watch)
            self.assertLess(len(seen), 12)
        w.resize(2200, 850)                                 # (and it is still fitted when there is room again)
        self.pump(10)
        self.assertFalse(w.toolbar_undo.isHidden() or w.brand_label.isHidden())


class Beams(Driven):
    """創意光束: what is taken hold of on the photo, and the number fields of a light."""

    def start_beam(self, geometry=Geometry()):
        w = self.w
        w._change_photo('t', geometry=geometry)
        w._change_page(7)
        w.rays_panel.apply.click()
        w.rays_panel._set_light('t', x=.42, y=.6)
        self.settled()
        return w.current.optics.rays.parsed().lights[0]

    def drawn(self, x, y):
        """Where a place of the frame is on screen."""
        canvas = self.canvas
        at = canvas._view_point((x, y), canvas.photo_rect())
        warp = canvas._warp()
        return canvas.mapTo(self.w, (at if warp is None else warp.map(at)).toPoint())

    def test_a_light_on_a_turned_photo_is_taken_where_it_is_seen(self):
        self.start_beam(Geometry(turns=1))
        self.canvas.zoom_to(3.)
        self.canvas.pan = QPointF(150, 0)
        self.pump()
        at = self.drawn(.42, .6)                            # (in view; it was pinned to an edge it is not near)
        self.press(at)
        self.assertEqual(self.w.rays_panel.drag, (0, 'origin'))
        self.move(at + QPoint(30, -20))
        self.press(self.pointer, RIGHT)                     # (another button does not end the drag)
        self.release(RIGHT)
        self.move(at + QPoint(60, -40))
        self.release()
        light = self.w.current.optics.rays.parsed().lights[0]
        self.assertLess((self.drawn(light.x, light.y) - at - QPoint(60, -40)).manhattanLength(), 4)

    def test_a_number_being_typed_for_a_light_stays_when_a_job_ends(self):
        self.start_beam()
        panel = self.w.rays_panel
        panel._set_light('t', color_mode='custom', light_hue=10., light_sat=.5)
        self.click(self.place(panel.hue_box.lineEdit()))
        self.type(Qt.Key.Key_A, CTRL)
        for key in (Qt.Key.Key_7, Qt.Key.Key_5):
            self.type(key)
        self.w._sync()
        self.assertEqual(panel.hue_box.lineEdit().text().rstrip('°'), '75')
        self.type(Qt.Key.Key_Return)
        self.assertEqual(self.w.current.optics.rays.parsed().lights[0].light_hue, 75.)


class Texts(Driven):
    def test_english_names_with_an_ampersand_and_the_preset_list(self):
        w = self.w
        self.addCleanup(set_language, 'zh-Hant')
        w._select_language('en')
        self.assertEqual(w.nav.button(5).text(), 'AI Removal && Repair')    # (a single & is an access key to Qt)
        w._change_photo('AI 移除與修復', tone=50)
        self.assertEqual(w.undo_action.text(), 'Undo “AI Removal && Repair”')
        self.assertTrue(w.toolbar_undo.toolTip().startswith('Undo “AI Removal & Repair”'), w.toolbar_undo.toolTip())
        names = [w.film_list.item(row).text() for row in range(w.film_list.count())]
        self.assertFalse([name for name in names if any('\u3400' <= char <= '\u9fff' for char in name)])
        w._select_language('zh-Hant')
        self.assertEqual(w.nav.button(5).text(), 'AI 移除與修復')
        self.assertIn('CineStill 800T 風格', [w.film_list.item(row).text() for row in range(w.film_list.count())])

    def test_the_history_calls_a_category_what_its_header_says(self):
        w = self.w
        self.addCleanup(set_language, 'zh-Hant')
        for language, wanted in (('zh-Hant', '重設效果'), ('en', 'Reset Effects')):     # ('Reset Edited')
            w._select_language(language)
            w._open_fine('effects')
            w.optical_knobs['texture'].slider.setValue(30)
            self.click(self.place(w.fine_folds['effects'].reset_button))
            self.assertEqual((w.current.optics.texture, w.undo_history[-1].title), (0., wanted))

    def test_a_double_click_on_a_section_resets_it_and_leaves_it_open(self):
        w = self.w
        w._open_fine('light')
        w.grade_knobs['contrast'].slider.setValue(30)
        steps = len(w.undo_history)
        QTest.mouseDClick(w.windowHandle(), LEFT, PLAIN, self.place(w.fine_folds['light'].header))
        self.pump()
        self.assertEqual((w.current.grade.contrast, len(w.undo_history)), (0., steps + 1))
        self.assertTrue(w.fine_folds['light'].expanded)

    def test_the_tool_search_finds_the_tools_by_what_they_do(self):
        w = self.w
        for word, page, open_section in (('裁切', 8, None), ('upright', 8, None), ('旋轉', 8, None), ('漸層', 9, None),
                                         ('筆刷', 9, None), ('暗角', 1, 'effects'), ('色輪', 1, 'grading'),
                                         ('銳利化', 1, 'detail'), ('陰影', 1, 'light')):
            keys_found = [tool.key for tool in matching_tools(word)]
            wanted = next(key for key in keys_found if key not in ('rays', 'brush', 'heal'))
            w._change_page(0)
            w._open_tool(wanted)
            self.assertEqual(w.pages.currentIndex(), page, word)
            if open_section:
                self.assertTrue(w.fine_folds[open_section].expanded, word)

    def test_a_window_started_in_one_language_is_all_in_the_next(self):
        self.addCleanup(set_language, 'zh-Hant')
        settings = QSettings(str(self.folder / 'other.ini'), QSettings.Format.IniFormat)
        settings.setValue('ui_language', 'en')
        w = self.desktop.MainWindow(settings=settings, data_dir=self.folder / 'other')
        self.addCleanup(w.deleteLater)
        self.addCleanup(w.close)

        def shown():
            for item in w.findChildren(QWidget):
                yield item.toolTip()
                if isinstance(item, (QLabel, QAbstractButton)):
                    yield item.text()
                if isinstance(item, QComboBox):
                    yield from (item.itemText(row) for row in range(item.count()))
        han = re.compile('[\u3400-\u9fff]')
        self.assertEqual({text for text in shown() if han.search(text)} - {'繁體中文', '简体中文'}, set())
        english = {tr(source): source for source in json.loads(
            (Path(self.desktop.__file__).parent / 'ui_strings.json').read_text(encoding='utf-8'))['en'] if '{' not in source}
        for language in ('zh-Hans', 'zh-Hant'):
            w._select_language(language)
            left = {text for text in shown() if english.get(text, text) != text}
            self.assertEqual(left, set())
        simplified = [text for text in shown() if set(text) & set('张个档资设画图调滤镜显预览选变应无这里开关导转换误')]
        self.assertEqual([text for text in simplified if text != '简体中文'], [])


class Messages(unittest.TestCase):
    """Every text of the program has its translations: also the messages, which no window shows by itself."""
    HAN = re.compile('[\u3400-\u9fff]')
    # (have their texts in three languages themselves; match_report's sentences are put together and are
    # checked whole by test_match_ui28)
    OWN = ('model_dialog.py', 'i18n.py', 'match_report.py', 'client_words.py')
    # Never shown: words the tool search finds, and errors of records nobody typed (the edit is then left out).
    # (client_proof.py: the patterns a client's answer is read with, all of them with a backslash; its messages are shown)
    HIDDEN = {'tool_search.py': r'^[a-z]', 'edit_state.py': '', 'same_scene.py': '^(不支援的|無效的)同場景',
              'content_guard.py': '^(不支援的|無效的)內容保護', 'film_negative.py': '^(底片轉正參數|片基取樣)',
              'raw_engine.py': '^(RAW 調整需|未辨識的 RAW 顯影方式)', 'model_store.py': r'^U²-Net-P · ',
              'denoise.py': '^等待運算$', 'former_name.py': '', 'desktop.py': '^(7色|視窗正在關閉)$',
              'failures.py': r'^\[', 'client_proof.py': r'\\',
              # (3.2: what is drawn into the picture, in the language chosen for it, whatever that of the program is)
              'social_window.py': '^(修圖前／修圖後|修图前|修图后|修图前／修图后)$',
              'photoshop.py': '^(編輯|编辑)$'}               # (in the name of a file)
    # Pieces: the message they are part of is in PUT_TOGETHER.
    PIECES = ('載入底片預設失敗 · ', '7（7 張）', '約 ', '；估算值，可能與 Lightroom 不同。', '；相機記錄的色溫設定。',
              ' 已保留舊版暖度；第一次修改色溫時會移除舊暖度。', ' 滴管／色調仍屬額外顯影後校色。', '原尺寸 · ',
              ' · 本階段約剩 7 秒', ' · AI RAW 降噪未套用（模型未安裝）', '全解析預覽無法載入 · ', '已忽略不同場景的參考。',
              '已7「7」', '預覽失敗 · ', '，共匯出 7 個檔案', '\n另有 7 張尚未處理。', ' 張', '完成 · ', ' 線性插值', ' 邊緣／色差',
              '黑／白電平 77\n7', '\n碰到白電平的原始取樣 7', 'RAW 轉檔失敗。\n', ' · Native F 未套用', '（軟體轉譯，僅供測試）',
              '；上次回退：7', '；7 塊記憶體不足，已單獨重算', '；按兩下標題重設此區', '評分 7 星',
              ' · 未套用 · ', '未套用 · ', 'AI 打光：', '鏡頭模糊：', 'AI 移除：', '部位追色：', '換天空：', '場景特效：',
              ' · ⚠️ AI 遮罩改用較粗略的模型（精細主體模型損壞或遺失，請到模型庫修復）')      # (3.0: an effect left out of the preview)
    PUT_TOGETHER = (
        '預覽處理完成 · ⚠️ AI 遮罩改用較粗略的模型（精細主體模型損壞或遺失，請到模型庫修復）',
        '預覽處理完成 · 未套用 · AI 打光：請先在模型庫安裝 Depth Anything V2 Small',
        '預覽處理完成 · 未套用 · 鏡頭模糊需要深度模型，請在模型庫安裝或修復', '未套用 · 鏡頭模糊需要主體模型，請在模型庫安裝或修復',
        '預覽處理完成 · 未套用 · 場景特效：深度模型回傳格式無效', '預覽處理完成 · 未套用 · 換天空：這張照片找不到天空，所以沒有換。', '預覽處理完成 · 未套用 · 換天空：換天空需要場景模型 EoMT Small。請在模型庫下載。',
        '預覽處理完成 · 未套用 · 鏡頭模糊：深度模型回傳格式無效', '預覽處理完成 · 未套用 · AI 移除：深度模型回傳格式無效', '預覽處理完成 · 未套用 · 部位追色：人物分割模型回傳的尺寸不符合預期。', '預覽處理完成 · 未套用 · AI 天空遮罩：需要下載 EoMT Small',
        '載入底片預設失敗 · 此 XMP 檔案無法解析。', '重設所有設定（3 張）', '拍攝時色溫（As Shot）：約 5200 K',
        'Fujifilm MakerNote（相機 K 設定）；相機記錄的色溫設定。', 'LibRaw 拍攝白平衡係數＋相機色彩矩陣；估算值，可能與 Lightroom 不同。',
        '拖曳：快速色溫預覽（近似）；放開：RAW 精確重新顯影。',
        '拖曳：快速色溫預覽（近似）；放開：RAW 精確重新顯影。 已保留舊版暖度；第一次修改色溫時會移除舊暖度。',
        '拖曳：快速色溫預覽（近似）；放開：RAW 精確重新顯影。 滴管／色調仍屬額外顯影後校色。',
        '拖曳：快速色溫預覽（近似）；放開：RAW 精確重新顯影。 已保留舊版暖度；第一次修改色溫時會移除舊暖度。 滴管／色調仍屬額外顯影後校色。',
        '原尺寸 · 解碼來源照片… · 本階段約剩 12 秒', '全解析預覽無法載入 · 暫不支援 .x。', '預覽失敗 · 無法執行 FFDNet 降噪。',
        '已復原「陰影顏色分級」', '已重做「建立AI 主體遮罩」', '復原「照片旗標」', '重做「亮度曲線」', '批次匯出完成 · 3 張',
        '9 / 12 張已完成，共匯出 9 個檔案。\n1 張有格式或處理錯誤，詳情可展開查看。\n另有 2 張尚未處理。',
        '9 / 12 張已完成。\n另有 2 張尚未處理。', '3 / 3 張已完成，共匯出 6 個檔案', '批次匯出已停止', '批次追色完成', '批次匯出失敗',
        'FP32 線性插值', 'Native F 邊緣／色差', 'FP32 邊緣／色差 · Native F 未套用', '黑／白電平 1024→16383', '碰到白電平的原始取樣 0.01%',
        'RAW 轉檔失敗。\nexit 3', 'GPU · Metal · M4（軟體轉譯，僅供測試）', '小核心與小區塊仍用 CPU；上次回退：lost',
        '可用記憶體 3.2 GB；2 塊記憶體不足，已單獨重算', '按一下展開或收合；按兩下標題重設此區', '評分 3 星')

    def test_every_message_is_translated(self):
        self.addCleanup(set_language, 'zh-Hant')
        texts = {}
        folder = Path(sys.modules[tr.__module__].__file__).parent
        for path in sorted(folder.glob('*.py')):
            if path.name in self.OWN:
                continue
            tree = ast.parse(path.read_text(encoding='utf-8'))
            skipped = {id(node.body[0].value) for node in ast.walk(tree)            # the docstrings
                       if isinstance(node, (ast.Module, ast.FunctionDef, ast.ClassDef)) and isinstance(node.body[0], ast.Expr)}
            for node in ast.walk(tree):
                if isinstance(node, ast.JoinedStr):
                    skipped |= {id(value) for value in node.values}
            for node in ast.walk(tree):
                if id(node) in skipped:
                    continue
                if isinstance(node, ast.JoinedStr):         # (what is put into it stands as a 7)
                    text = ''.join(value.value if isinstance(value, ast.Constant) else '7' for value in node.values)
                elif isinstance(node, ast.Constant) and isinstance(node.value, str):
                    text = node.value
                else:
                    continue
                hidden = self.HIDDEN.get(path.name)
                if (self.HAN.search(text) and '{size:' not in text and not any(piece in (text, text.lstrip('7')) for piece in self.PIECES)
                        and (hidden is None or not re.search(hidden, text))):
                    texts.setdefault(text, f'{path.name}:{node.lineno}')
        self.assertGreater(len(texts), 1000)
        set_language('en')
        self.assertEqual([(where, text) for text, where in texts.items() if self.HAN.search(tr(text))], [])
        self.assertEqual([text for text in self.PUT_TOGETHER if self.HAN.search(tr(text))], [])
        chinese = {text: tr(text) for text in (*texts, *self.PUT_TOGETHER)}
        set_language('zh-Hans')
        self.assertEqual([text for text in chinese if set(tr(text)) & set('張個檔資設畫圖調濾鏡顯預覽選變應無這裡開關匯轉換誤')], [])


if __name__ == '__main__':
    unittest.main()
