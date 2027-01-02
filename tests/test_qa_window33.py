"""3.3, deep test of the window (QA round of 2027-01-02): faults found by using the mask page, the keys, the wheel and the
panels as a person does, each with the test that fails without its repair. A real window, real mouse, key and wheel events.

The persons of a photo and the object model are given (as in test_mask_person33 and test_mask_object33); everything else
is the program's own."""
from dataclasses import replace
from unittest.mock import patch

from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtGui import QWheelEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QAbstractSpinBox, QApplication, QLineEdit

import test_mask_page33 as pages
import test_mask_person33 as persons
from test_object_select33 import Decoder, Encoder, FILES
from tone_relay import object_select
from tone_relay.imaging import LightMask, MaskPart
from tone_relay.mask_page import KeyMark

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
