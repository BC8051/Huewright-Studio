"""3.3, deep test of the window (QA round of 2027-01-02): faults found by using the mask page, the keys, the wheel and the
panels as a person does, each with the test that fails without its repair. A real window, real mouse, key and wheel events.

The persons of a photo and the object model are given (as in test_mask_person33 and test_mask_object33); everything else
is the program's own."""
from concurrent.futures import CancelledError
from dataclasses import replace
from unittest.mock import patch

import numpy as np
from PIL import Image
from PySide6.QtCore import QEvent, QPoint, QPointF, QRect, Qt
from PySide6.QtGui import QMouseEvent, QWheelEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QAbstractSpinBox, QApplication, QLineEdit

import test_mask_page33 as pages
import test_mask_person33 as persons
from test_object_select33 import Decoder, Encoder, FILES
from tone_relay import ai_masks, mask_people, object_select, people_select
from tone_relay.geometry import Geometry
from tone_relay.imaging import LightMask, MaskPart
from tone_relay.mask_page import KeyMark
from tone_relay.tool_search import matching_tools

NONE, SHIFT, CTRL = Qt.KeyboardModifier.NoModifier, Qt.KeyboardModifier.ShiftModifier, Qt.KeyboardModifier.ControlModifier
THREE = (LightMask('linear', (.2, .2), (.7, .6), exposure=.6, feather=.4),
         LightMask('radial', (.5, .5), (.8, .7), exposure=-.5, parts=(MaskPart('linear', 'subtract', (.4, .4), (.6, .6)),)),
         LightMask('subject', (0., 0.), (1., 1.), exposure=.3))


class Whole(persons.GivenModels, pages.Page):
    """The window with two persons in every photo and an object model that answers."""
    PEOPLE = True

    def setUp(self):
        self.give_models()
        self.encoder, self.decoder = Encoder(), Decoder()
        for name, value in (('model_files', lambda: FILES), ('_open', lambda files: (self.encoder, self.decoder))):
            patcher = patch.object(object_select, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        super().setUp()
        self.entry = self.page.object_entry
        self.said = []
        message = self.w._message
        self.w._message = lambda text, *more, **named: (self.said.append(text), message(text, *more, **named))[1]

    def open_with_people(self):
        self.open()
        self.wait(lambda: isinstance(self.page.people(), tuple), 'the persons are found')
        self.pump()

    def new_page(self):
        if not self.page.new_view.isVisibleTo(self.w):
            self.click(self.place(self.page.list_panel.new_button))

    def take_object(self):
        self.new_page()
        self.click(self.place(self.entry.button))
        self.wait(lambda: not self.page.errand.waiting, 'whether the model is there')
        self.pump()

    def wheel(self, at, delta=120, modifiers=NONE, phase=Qt.ScrollPhase.NoScrollPhase, pixels=QPoint(), sideways=False):
        """One event of a wheel (or of a touchpad, with `phase` and `pixels`) at a place of the window."""
        target = self.w.childAt(at) or self.w
        local = target.mapFrom(self.w, at)
        angle = QPoint(delta, 0) if sideways else QPoint(0, delta)
        QApplication.sendEvent(target, QWheelEvent(QPointF(local), QPointF(target.mapToGlobal(local)), pixels, angle,
                                                   Qt.MouseButton.NoButton, modifiers, phase, False))
        self.pump()


class Keys(Whole):
    def setUp(self):
        super().setUp()
        self.w.settings.setValue('delete/confirm', False)           # (a photo that is deleted is gone at once: counted)

    def kept(self):
        return len(self.w.photos), len(self.masks())

    def test_delete_is_for_the_mask_that_was_just_made_or_chosen_whatever_was_touched_on_the_page(self):
        w, page = self.w, self.page
        self.open()
        self.put(*THREE, row=2)                                     # an AI selection is the chosen mask
        self.click(self.on_photo(.5, .5))                           # a press on the photo: no handles to take
        self.type(Qt.Key.Key_Delete)
        self.assertEqual(self.kept(), (3, 2))                       # (it asked whether to delete the photo)
        self.click(self.handle(w.light_knobs['exposure'].slider))   # a slider of the mask was touched last
        self.type(Qt.Key.Key_Backspace)
        self.assertEqual(self.kept(), (3, 1))
        w.setFocus()                                                # nothing of the page has the keyboard (a button was pressed)
        self.type(Qt.Key.Key_Delete)
        self.assertEqual(self.kept(), (3, 0))
        self.type(Qt.Key.Key_Delete)                                # no mask, no tool: the photo, as on every page
        self.assertEqual(len(w.photos), 2)

    def test_delete_with_a_tool_of_the_page_in_hand_takes_neither_the_photo_nor_a_mask(self):
        w, page = self.w, self.page
        self.open_with_people()
        self.put(*THREE)

        def gradient():
            self.new_page()
            self.type(Qt.Key.Key_L)
            self.assertEqual(self.canvas.draw_light, 'linear')

        def colour():
            self.new_page()
            if not page.range_button.isChecked():
                self.click(self.place(page.range_button))
            self.click(self.place(page.colour_button))
            self.assertEqual(self.canvas.pick_color, 'range')

        def thing():
            self.take_object()
            self.assertTrue(self.entry.in_hand)

        def thing_pressed():
            thing()
            self.entry.sheet.setFocus()

        def person():
            self.new_page()
            self.click(self.place(page.people_row.buttons[0]))
            self.assertIsNotNone(page.person)
        for take in (gradient, colour, thing, thing_pressed, person):
            for key in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace):
                with self.subTest(take.__name__, key=key):
                    take()
                    self.said.clear()
                    self.type(key)
                    self.assertEqual(self.kept(), (3, 3))
                    self.assertIn('Esc', ''.join(self.said))
                    self.assertTrue(page.tool_in_hand())            # (still in hand)
                    self.type(Qt.Key.Key_Escape)
                    if page.person is not None:
                        self.type(Qt.Key.Key_Escape)
                    self.assertFalse(page.tool_in_hand())

    def test_delete_is_for_the_photo_after_a_press_on_the_strip_and_on_the_page_for_a_new_mask(self):
        w, page = self.w, self.page
        self.open()
        self.put(*THREE)
        self.new_page()                                             # the list is not shown: no mask is in hand
        self.type(Qt.Key.Key_Delete)
        self.assertEqual((len(w.photos), [len(shot.optics.masks) for shot in w.photos]), (2, [0, 0]))
        self.put(*THREE)
        item = w.list.item(0)
        self.click(self.place(w.list.viewport(), w.list.visualItemRect(item).center()))
        self.settled()
        self.type(Qt.Key.Key_Delete)
        self.assertEqual(len(w.photos), 1)

    def rename(self, row):
        """A double click on the name of a mask, as a hand does it: the first press chooses the mask."""
        panel = self.page.list_panel
        self.click(self.place(panel.items[row].name))
        QTest.mouseDClick(self.w.windowHandle(), Qt.MouseButton.LeftButton, NONE, self.place(panel.items[row].name))
        self.pump()
        self.assertIsInstance(QApplication.focusWidget(), QLineEdit)

    def test_a_name_that_is_typed_goes_on_when_the_list_is_made_again_and_can_be_typed_afterwards(self):
        w, panel = self.w, self.page.list_panel
        self.open()
        self.put(*THREE)
        self.rename(1)
        for key in (Qt.Key.Key_B, Qt.Key.Key_L, Qt.Key.Key_3, Qt.Key.Key_Delete, Qt.Key.Key_S, Qt.Key.Key_Left, Qt.Key.Key_Right):
            self.type(key)                                          # typed into the name: no mask, no rating, no other photo
        self.assertEqual((panel.editor.text(), self.kept(), w.current, w.current.catalog_mark.rating),
                         ('bl3s', (3, 3), w.photos[0], 0))
        w._select_language('en')                                    # every row of the list is made again
        self.pump()
        QApplication.sendPostedEvents(None, 52)                     # (DeferredDelete: the rows of before are gone)
        self.assertIsInstance(QApplication.focusWidget(), QLineEdit)
        self.assertEqual(panel.editor.text(), 'bl3s')
        self.type(Qt.Key.Key_X)
        self.type(Qt.Key.Key_Return)
        self.assertEqual([mask.name for mask in self.masks()], ['', 'bl3sx', ''])
        w._select_language('zh-Hant')
        self.rename(0)
        self.type(Qt.Key.Key_Q)
        w.undo_action.trigger()                                     # the name given above is taken back meanwhile
        self.pump()
        QApplication.sendPostedEvents(None, 52)
        self.assertEqual(([mask.name for mask in self.masks()], panel.editor.text()), (['', '', ''], 'q'))
        self.put(*THREE[:2])                                        # a mask fewer: what was typed is of no mask now
        QApplication.sendPostedEvents(None, 52)
        self.assertIsNone(panel.editor)
        self.assertEqual([mask.name for mask in self.masks()], ['', ''])
        self.rename(1)                                              # (it could not be opened again before)
        self.type(Qt.Key.Key_Escape)
        self.assertIs(w.pages.currentWidget(), self.page)

    def test_esc_in_a_field_of_numbers_ends_the_typing_and_the_page_stays(self):
        w = self.w
        self.open()
        self.put(*THREE)
        field = w.light_knobs['exposure'].findChild(QAbstractSpinBox)
        self.click(self.place(field.lineEdit()))
        self.assertIs(QApplication.focusWidget(), field)
        self.type(Qt.Key.Key_5)
        self.assertEqual(w.current.catalog_mark.rating, 0)          # a digit in a number is no rating
        self.type(Qt.Key.Key_Escape)
        self.assertIs(w.pages.currentWidget(), self.page)
        self.assertIsNot(QApplication.focusWidget(), field)
        self.type(Qt.Key.Key_Escape)                                # and the next one leaves, as before
        self.assertEqual(w.pages.currentIndex(), 1)

    def test_the_row_of_the_object_tool_shows_no_key_while_it_has_none(self):
        w = self.w
        self.open()
        self.assertEqual(self.entry.button.findChildren(KeyMark), [])
        self.type(Qt.Key.Key_S)                                     # S is the similar photos' (3.2)
        self.assertFalse(self.entry.in_hand)
        self.assertEqual([mark.key for row in ('brush', 'linear', 'radial')
                          for mark in self.page.kind_buttons[row].findChildren(KeyMark)], ['B', 'L', 'R'])


class Wheel(Whole):
    def test_a_notch_back_is_not_swallowed_by_what_was_left_of_a_part_of_a_notch(self):
        w = self.w
        self.open()
        self.type(Qt.Key.Key_B)
        self.settled()
        at = self.on_photo(.5, .5)
        size = w.light_brush_size.value
        self.wheel(at, 60)                                          # half a notch of a fine wheel: nothing yet
        self.assertEqual(w.light_brush_size.value, size)
        self.wheel(at, -120)                                        # a whole notch the other way
        self.assertLess(w.light_brush_size.value, size)
        size = w.light_brush_size.value
        for _ in range(8):                                          # eight eighths one way are one notch
            self.wheel(at, 15)
        self.assertEqual(w.light_brush_size.value, size + max(1, round(size * .12)))


class Floating(Whole):
    def setUp(self):
        super().setUp()
        self.open()
        self.put(*THREE)
        self.panel = self.page.list_panel
        self.click(self.place(self.panel.float_button))
        self.assertTrue(self.panel.floating)

    def drag(self, by):
        bar = self.panel.bar.mapTo(self.w, QPoint(30, 8))
        self.press(bar)
        self.move(bar + by / 2)
        self.move(bar + by)
        self.release()

    def test_it_comes_back_to_its_place_when_the_window_is_large_again(self):
        w, panel = self.w, self.panel
        self.drag(QPoint(100, 400))
        place = panel.pos()
        self.assertTrue(panel.floating)
        w.resize(1030, 670)
        self.pump(6)
        self.assertTrue(QRect(QPoint(0, 0), panel.host().size()).contains(panel.geometry()))    # in view
        self.assertNotEqual(panel.pos(), place)
        w.resize(1380, 865)
        self.pump(6)
        self.assertEqual(panel.pos(), place)                        # (it stayed where the small window had pushed it)
        self.type(Qt.Key.Key_F)                                     # full screen hides it, and back
        self.pump(6)
        self.assertFalse(panel.isVisibleTo(w))
        self.type(Qt.Key.Key_F)
        self.pump(6)
        self.assertTrue(panel.isVisibleTo(w))
        self.assertEqual(panel.pos(), place)
        self.assertEqual(w.settings.value('mask_page/list_place'), f'{place.x()},{place.y()}')

    def test_let_go_beyond_the_right_edge_it_is_put_back_and_does_not_lie_on_its_own_page(self):
        w, panel = self.w, self.panel
        self.drag(QPoint(3000, 40))
        self.assertFalse(panel.floating)
        self.assertTrue(self.page.isAncestorOf(panel) and panel.isVisibleTo(w))
        self.assertFalse(w.settings.value('mask_page/list_floating', type=bool))

    def test_through_the_views_and_tools_it_is_shown_only_over_the_photo_of_the_mask_page(self):
        w, panel, page = self.w, self.panel, self.page
        place = panel.pos()

        def shown():
            self.pump(4)
            return panel.isVisibleTo(w)
        for key, back in ((Qt.Key.Key_G, Qt.Key.Key_D), (Qt.Key.Key_C, Qt.Key.Key_C), (Qt.Key.Key_F, Qt.Key.Key_F),
                          (Qt.Key.Key_Y, Qt.Key.Key_Escape)):
            with self.subTest(key=key):
                self.type(key)
                self.assertFalse(shown())
                self.type(back)
                self.assertTrue(shown())
                self.assertIs(w.pages.currentWidget(), page)
                self.assertEqual(panel.pos(), place)
        self.click(self.place(w.tool_rail.buttons['optics']))
        self.assertFalse(shown())
        self.click(self.place(w.tool_rail.buttons['mask']))
        self.assertTrue(shown())
        self.type(Qt.Key.Key_Right)                                 # a photo without masks: nothing to list
        self.settled()
        self.assertFalse(shown())
        self.type(Qt.Key.Key_Left)
        self.settled()
        self.assertTrue(shown())
        for language in ('en', 'zh-Hans', 'zh-Hant'):
            w._select_language(language)
            self.assertTrue(shown() and panel.floating)
            self.assertEqual(panel.pos(), place)
        self.assertEqual((panel.float_button.text(), [item.name.text() for item in panel.items]),
                         ('放回右側', ['遮罩 1', '遮罩 2', '遮罩 3']))


class BroughtBack(Whole):
    def test_off_the_mask_page_nothing_of_a_mask_is_drawn_over_the_photo(self):
        """Owner, 2027-01-03 00:04: once the mask page is left its lines, handles and 顯示遮罩 are gone; back on it they are there again."""
        w, canvas, page = self.w, self.canvas, self.page
        self.open()
        self.put(*THREE)
        self.click(self.place(self.rows()[0].name))
        w.show_light_range.setChecked(True)
        self.settled()
        on = canvas.grab().toImage()
        self.assertIsNotNone(canvas.light_outline)
        self.assertFalse(canvas.grade_overlay.isNull())
        self.assertTrue(page.pins.wanted())
        for leave in (lambda: self.click(self.place(w.tool_rail.buttons['mask'])), lambda: self.click(self.place(w.tool_rail.buttons['edit'])),
                      lambda: self.click(self.place(w.tool_rail.buttons['match'])), lambda: self.type(Qt.Key.Key_E),
                      lambda: self.type(Qt.Key.Key_Escape)):
            leave()
            self.settled()
            self.assertIsNot(w.pages.currentWidget(), page)
            self.assertIsNone(canvas.light_outline)
            self.assertTrue(canvas.grade_overlay.isNull())
            self.assertFalse(page.pins.wanted() or any(pin.isVisible() for pin in page.pins.items))
            w._sync()                                               # (and nothing that brings the window up to date puts them back)
            w._queue_preview(1)
            self.settled()
            self.assertIsNone(canvas.light_outline)
            self.assertTrue(canvas.grade_overlay.isNull())
            # Where the lines and the tint were is the photo, as the preview has it.
            self.assertNotEqual(canvas.grab().toImage(), on)
            self.open()
            self.click(self.place(self.rows()[0].name))
            self.settled()
            self.assertIsNotNone(canvas.light_outline)
            self.assertFalse(canvas.grade_overlay.isNull())
        self.assertEqual(self.masks(), THREE)                       # (only not shown: what they do to the photo stays)

    def test_a_handle_brought_back_to_where_it_was_ends_its_edit(self):
        """Found by the random walk (an edit that was never ended): the release of a handle that lies where it was taken hold of was
        told to nobody, though its steps were an edit: the preview and the history waited for the next one."""
        w, canvas = self.w, self.canvas
        self.open()
        self.put(THREE[0])
        self.click(self.place(self.rows()[0].name))
        self.settled()
        steps = len(w.undo_history)
        at = QPointF(canvas.mapFrom(w, self.on_photo(.45, .4)))          # (its middle: the whole gradient is moved)

        def mouse(kind, place, button, held):
            QApplication.sendEvent(canvas, QMouseEvent(kind, place, QPointF(canvas.mapToGlobal(place)), button, held, NONE))
            self.pump()
        left, none = Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton
        mouse(QEvent.Type.MouseButtonPress, at, left, left)
        self.assertEqual(canvas.drag_kind, 'light_edit')
        mouse(QEvent.Type.MouseMove, at + QPointF(40, 25), none, left)
        self.assertIsNotNone(w.drag_edit)
        mouse(QEvent.Type.MouseMove, at, none, left)
        self.assertEqual(canvas.light_edit, canvas.light_grab[1:3])
        mouse(QEvent.Type.MouseButtonRelease, at, left, none)
        self.assertIsNone(w.drag_edit)
        self.assertIsNone(w.light_drag)
        self.assertEqual(self.masks(), (THREE[0],))
        self.assertEqual(len(w.undo_history), steps)                # (nothing changed: no step)
        self.settled()


class TurnedAndZoomed(Whole):
    """A photo with a light thing at x .25 to .5, y .2 to .8 of its frame, shown turned, mirrored, straightened, cropped,
    enlarged and moved: what is pointed at on the screen is that place of the frame."""
    THING = (.25, .2, .5, .8)

    def setUp(self):
        super().setUp()
        pixels = np.full((500, 800, 3), 30, np.uint8)
        pixels[100:400, 200:400] = 235
        Image.fromarray(pixels).save(self.folder / 'thing.png')
        self.w.add_files([str(self.folder / 'thing.png')])
        self.pump()
        self.show(3)
        self.open()

    def seen(self):
        """Where the thing is drawn on the canvas: left, top, right, bottom."""
        image = self.canvas.grab().toImage()
        light = [(x, y) for y in range(0, image.height(), 3) for x in range(0, image.width(), 3)
                 if min(image.pixelColor(x, y).getRgb()[:3]) > 180]
        xs, ys = [x for x, _ in light], [y for _, y in light]
        return min(xs), min(ys), max(xs), max(ys)

    def views(self):
        w, canvas = self.w, self.canvas
        yield 'fit', lambda: None
        yield '100 %', canvas.actual_size
        yield '250 % and moved', lambda: (canvas.zoom_to(2.5), setattr(canvas, 'pan', QPointF(150, -30)), canvas.update())
        yield 'a quarter turn', lambda: w._turn_photo(1)
        yield 'mirrored and turned back', lambda: (w._mirror_photo(True), w._turn_photo(-1))
        yield 'straightened', lambda: w._set_geometry('幾何', Geometry(angle=4.))
        yield 'cropped, turned and enlarged', lambda: (w._change_photo('裁切', crop=(.1, .1, .7, .9)), w._sync(),
                                                       w._turn_photo(1), self.pump(), canvas.zoom_to(1.6))

    def each_view(self):
        w, canvas = self.w, self.canvas
        for name, arrange in self.views():
            w._reset_selected_photos()
            self.pump()
            canvas.zoom_to(1.)
            canvas.pan = QPointF()
            arrange()
            self.pump(4)
            self.settled()
            w.show_light_range.setChecked(False)
            self.pump(4)
            yield name

    def test_a_rectangle_round_a_thing_is_that_place_of_the_frame_however_the_photo_is_shown(self):
        w, canvas = self.w, self.canvas
        for name in self.each_view():
            with self.subTest(name):
                x0, y0, x1, y1 = self.seen()
                first = QPoint(max(2, x0 - 5), max(2, y0 - 5))
                last = QPoint(min(canvas.width() - 3, x1 + 5), min(canvas.height() - 3, y1 + 5))
                wanted = [canvas.image_point(QPointF(point)) for point in (first, last)]
                self.take_object()
                self.click(self.place(self.entry.mode_buttons['box']))
                self.press(canvas.mapTo(w, first))
                self.move(canvas.mapTo(w, (first + last) / 2))
                self.move(canvas.mapTo(w, last))
                self.release()
                self.pump(4)
                how, box = object_select.parse(self.masks()[-1].kind)
                self.assertEqual(how, 'box')
                (ax, ay), (bx, by) = wanted
                for found, meant in zip(box, (min(ax, bx), min(ay, by), max(ax, bx), max(ay, by))):
                    self.assertAlmostEqual(found, meant, delta=.004)
                # ... and it is the thing: its middle inside, the rectangle not far larger than it
                self.assertTrue(box[0] < .375 < box[2] and box[1] < .5 < box[3], box)
                if name not in ('100 %', '250 % and moved'):                # (there the thing is larger than the view)
                    for found, meant in zip(box, self.THING):
                        self.assertAlmostEqual(found, meant, delta=.06)
                self.settled()
                self.pump(4)
                red = canvas.grab().toImage().pixelColor((x0 + x1) // 2, (y0 + y1) // 2)
                self.assertGreater(red.red(), red.green() + 25, name)       # the thing is shown in red at once

    def test_the_pin_of_a_mask_stands_on_its_place_however_the_photo_is_shown(self):
        w, canvas, page = self.w, self.canvas, self.page
        for name in self.each_view():
            with self.subTest(name):
                self.put(LightMask('radial', (.375, .5), (.5, .6)), LightMask('linear', (.1, .1), (.2, .2)), row=1)
                w.show_light_range.setChecked(False)
                self.pump(6)
                pins = [pin for pin in page.pins.items if pin.isVisible()]
                self.assertEqual([pin.row for pin in pins], [0], name)      # (none at all on a turned photo before)
                middle = pins[0].geometry().center()
                place = canvas.image_point(QPointF(middle))
                self.assertAlmostEqual(place[0], .375, delta=.01)
                self.assertAlmostEqual(place[1], .5, delta=.01)
                x0, y0, x1, y1 = self.seen()
                self.assertTrue(x0 < middle.x() < x1 and y0 < middle.y() < y1)
                self.click(canvas.mapTo(w, middle))                         # a press on it chooses that mask
                self.assertEqual(w.light_picker.currentRow(), 0)

    def test_no_pin_for_a_mask_whose_place_is_cut_off_by_the_crop(self):
        w, page = self.w, self.page
        self.put(LightMask('radial', (.375, .5), (.5, .6)), LightMask('radial', (.9, .5), (.95, .6)),
                 LightMask('linear', (.1, .1), (.2, .2)), row=2)
        self.pump(6)
        self.assertEqual(sorted(pin.row for pin in page.pins.items if pin.isVisible()), [0, 1])
        w._change_photo('裁切', crop=(.1, .1, .7, .9))
        w._sync()
        self.pump(6)
        self.settled()
        self.pump(6)
        self.assertEqual([pin.row for pin in page.pins.items if pin.isVisible()], [0])

    def test_the_object_tool_taken_up_while_the_original_is_shown_shows_what_it_makes(self):
        w, canvas = self.w, self.canvas
        self.type(Qt.Key.Key_Backslash)
        self.assertEqual(canvas.mode, 'before')
        self.take_object()
        self.assertEqual((canvas.mode, w.modes.checkedId()), ('after', 2))     # (the mask and its red were not seen)
        self.press(self.on_photo(.3, .4))
        self.move(self.on_photo(.4, .5))
        self.release()
        self.settled()
        self.pump(4)
        self.assertEqual(len(self.masks()), 1)
        self.assertFalse(canvas.grade_overlay.isNull())


class Rows(Whole):
    def test_a_long_name_ends_in_dots_with_the_whole_name_in_its_tip_and_the_rows_speak_the_language(self):
        w, panel = self.w, self.page.list_panel
        long = '一個很長很長的遮罩名稱 A long mask name that does not fit'
        self.open()
        w._select_language('en')
        self.put(replace(THREE[0], name=long), THREE[1])
        self.pump(6)
        first, second = panel.items
        self.assertTrue(first.name.text().endswith('…') and long.startswith(first.name.text()[:-1]))
        self.assertLessEqual(first.name.fontMetrics().horizontalAdvance(first.name.text()), first.name.width())
        self.assertEqual((first.name.toolTip(), first.name.accessibleName()), (long, long))
        self.assertEqual((second.name.text(), second.name.toolTip()), ('Mask 2', ''))
        self.assertEqual(self.page.mask_title.text(), long)                 # (the heading of its adjustments wraps nothing away)
        for item in panel.items:                                            # (they were left in Chinese)
            self.assertEqual((item.eye.accessibleName(), item.more.accessibleName()), ('Show or hide this mask', 'Mask menu'))
        w._select_language('zh-Hant')
        self.pump(6)
        self.assertEqual(panel.items[0].eye.accessibleName(), '顯示或隱藏這個遮罩')


class Cancelled(Whole):
    def test_a_preview_that_is_cancelled_while_a_person_is_cut_out_leaves_no_coarser_outline_behind(self):
        """Every edit cancels the preview that runs. Cancelled while the fine network worked on a person (15 to 40 s the
        first time), the person was selected once more by the coarser outline, and that one was kept for the photo:
        the screen then showed another edge than the exported file."""
        self.open_with_people()
        image = self.w.current.photo.image
        mask = mask_people.mask_for(self.page.people()[0], ())
        known = {}
        people_select.find(image, known)

        def stop(text):
            raise CancelledError('已取消預覽')
        with self.assertRaises(CancelledError):
            ai_masks.resolve_ai_mattes(image, [mask], known, progress=stop)
        self.assertNotIn(mask.kind, known)
        self.assertNotIn(mask.kind, known.get('_coarse', ()))
        later = ai_masks.resolve_ai_mattes(image, [mask], known)
        fresh = ai_masks.resolve_ai_mattes(image, [mask], {})
        self.assertNotIn(mask.kind, later.get('_coarse', ()))
        self.assertTrue(np.array_equal(later[mask.kind], fresh[mask.kind]))     # what a file of this photo is made with


class Menus(Whole):
    def test_a_menu_of_the_list_left_open_does_nothing_to_the_photo_that_is_shown_next(self):
        """(The random walk: 減去 was open while the photo changed; its entry gave the next photo's first mask a component.)"""
        w, page = self.w, self.page
        self.open()
        self.show(1)
        self.put(*THREE)
        self.show(0)
        self.put(*THREE)
        row = page.list_panel.items[0]
        menus = row.subtract.menu(), row.add.menu(), row.more.menu()
        self.show(1)
        before = self.masks()
        for menu in menus:
            for action in [one for one in menu.actions() if not one.isSeparator() and one.menu() is None]:
                action.trigger()
                self.pump()
        self.assertEqual(self.masks(), before)
        self.assertEqual((self.canvas.draw_light, self.canvas.pick_color, self.entry.in_hand, page.list_panel.editor
                          if hasattr(page.list_panel, 'editor') else None), (None, False, False, None))
        self.show(0)
        self.assertEqual(self.masks(), THREE)
        fresh = page.list_panel.items[0].subtract.menu()            # the menu of the photo that is shown works
        next(one for one in fresh.actions() if '主體' in one.text()).trigger()
        self.pump()
        self.assertEqual([part.kind for part in self.masks()[0].parts], ['subject'])


class Search(Whole):
    def test_the_tool_search_finds_what_the_mask_page_added(self):
        w = self.w
        for words in ('物件', 'object', '顏色範圍', 'color range', 'colour range', '颜色范围', '整個人', '頭髮', 'hair', '所有人',
                      '風景', '地面', '總量', '深度範圍', '遮罩', '筆刷', '人物', '主體', '天空', '漸層'):
            with self.subTest(words):
                self.assertIn('mask', [tool.key for tool in matching_tools(words)])
        for words, key in (('顯影風格', 'look'), ('自適應強度', 'look'), ('adaptive', 'look')):     # (moved to 設定檔)
            self.assertEqual(matching_tools(words)[0].key, key)
        w._open_tool('mask')
        self.assertIs(w.pages.currentWidget(), self.page)
        w._open_tool('look')
        self.pump()
        self.assertEqual(w.pages.currentIndex(), 1)
        self.assertTrue(w.fine_folds['profile'].header.isChecked() and w.look_combo.isVisibleTo(w))
